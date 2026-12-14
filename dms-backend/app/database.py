"""SQLite WAL connection manager, schema creation, and indexing."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Iterator, Optional, Union

from app.config import get_db_path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('driver', 'employer')),
    full_name TEXT NOT NULL,
    company_name TEXT,
    license_number TEXT,
    years_experience INTEGER NOT NULL DEFAULT 0,
    face_embedding TEXT,
    employer_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    profile_image TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS driver_employers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    driver_id INTEGER NOT NULL,
    employer_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'PENDING')),
    created_at TEXT NOT NULL,
    UNIQUE(driver_id, employer_id),
    FOREIGN KEY (driver_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (employer_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    driver_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'COMPLETED')),
    started_at TEXT NOT NULL,
    ended_at TEXT,
    initial_face_verified INTEGER NOT NULL DEFAULT 0,
    initial_cosine_score REAL,
    total_events INTEGER NOT NULL DEFAULT 0,
    duration_sec REAL NOT NULL DEFAULT 0.0,
    distance_km REAL NOT NULL DEFAULT 0.0,
    avg_speed_kmh REAL,
    max_speed_kmh REAL,
    safety_score REAL,
    grade TEXT,
    risk_tier TEXT,
    identity_match_pct REAL,
    notes TEXT,
    FOREIGN KEY (driver_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS telemetry_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    driver_id INTEGER NOT NULL,
    timestamp TEXT NOT NULL,
    behavior TEXT NOT NULL,
    ear REAL,
    head_pose TEXT,
    confidence REAL,
    alert INTEGER NOT NULL DEFAULT 0,
    duration_sec REAL NOT NULL DEFAULT 1.0,
    latitude REAL,
    longitude REAL,
    speed_kmh REAL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (driver_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS identity_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    driver_id INTEGER NOT NULL,
    checked_at TEXT NOT NULL,
    check_type TEXT NOT NULL DEFAULT 'periodic' CHECK (check_type IN ('pre_drive', 'periodic')),
    cosine_similarity REAL NOT NULL,
    threshold REAL NOT NULL DEFAULT 0.363,
    is_match INTEGER NOT NULL CHECK (is_match IN (0, 1)),
    face_detected INTEGER NOT NULL DEFAULT 1 CHECK (face_detected IN (0, 1)),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (driver_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
CREATE INDEX IF NOT EXISTS idx_sessions_driver_status ON sessions(driver_id, status, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_events_session_ts ON telemetry_events(session_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_driver_session ON telemetry_events(driver_id, session_id);
CREATE INDEX IF NOT EXISTS idx_identity_session_ts ON identity_checks(session_id, checked_at);
CREATE INDEX IF NOT EXISTS idx_identity_driver_session ON identity_checks(driver_id, session_id);
"""


def _resolve_path(db_path: Optional[Union[str, Path]] = None) -> Path:
    return Path(db_path) if db_path is not None else get_db_path()


@contextmanager
def get_connection(db_path: Optional[Union[str, Path]] = None) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection configured for WAL mode and safe transactions."""
    resolved = _resolve_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Idempotently add new columns/indexes to pre-existing SQLite databases."""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    if "employer_id" not in cols:
        conn.execute(
            "ALTER TABLE users ADD COLUMN employer_id INTEGER REFERENCES users(id) ON DELETE SET NULL;"
        )
    if "profile_image" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN profile_image TEXT;")

    sess_cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
    }
    if "distance_km" not in sess_cols:
        conn.execute(
            "ALTER TABLE sessions ADD COLUMN distance_km REAL NOT NULL DEFAULT 0.0;"
        )
    if "avg_speed_kmh" not in sess_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN avg_speed_kmh REAL;")
    if "max_speed_kmh" not in sess_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN max_speed_kmh REAL;")

    ev_cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(telemetry_events)").fetchall()
    }
    if "latitude" not in ev_cols:
        conn.execute("ALTER TABLE telemetry_events ADD COLUMN latitude REAL;")
    if "longitude" not in ev_cols:
        conn.execute("ALTER TABLE telemetry_events ADD COLUMN longitude REAL;")
    if "speed_kmh" not in ev_cols:
        conn.execute("ALTER TABLE telemetry_events ADD COLUMN speed_kmh REAL;")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_users_employer ON users(employer_id);"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_driver_employers_driver ON driver_employers(driver_id);"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_driver_employers_employer ON driver_employers(employer_id);"
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO driver_employers (driver_id, employer_id, status, created_at)
        SELECT id, employer_id, 'ACTIVE', created_at
        FROM users
        WHERE role = 'driver' AND employer_id IS NOT NULL
        """
    )


def init_db(db_path: Optional[Union[str, Path]] = None) -> Path:
    """Create schema tables and indexes idempotently; returns resolved DB path."""
    resolved = _resolve_path(db_path)
    with get_connection(resolved) as conn:
        conn.executescript(SCHEMA_SQL)
        _migrate_schema(conn)
    return resolved


def reset_db(db_path: Optional[Union[str, Path]] = None) -> Path:
    """Remove existing database + WAL sidecar files and initialize a fresh schema."""
    resolved = _resolve_path(db_path)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{resolved}{suffix}")
        if candidate.exists():
            candidate.unlink()
    return init_db(resolved)
