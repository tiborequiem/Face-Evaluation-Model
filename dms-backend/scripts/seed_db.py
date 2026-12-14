"""Idempotent multi-driver realistic database seeder for the DMS Platform."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
import sys
from typing import Any, Optional, Union

# Ensure `app` package is importable when invoked as `python scripts/seed_db.py`
BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import FACE_EMBEDDING_DIM, SFACE_COSINE_THRESHOLD, get_db_path
from app.database import get_connection, init_db, reset_db
from app.scoring import compute_gps_metrics, compute_identity_metrics, compute_safety_metrics
from app.security import hash_password, normalize_embedding, serialize_embedding


def _make_embedding(seed: int) -> list[float]:
    rng = random.Random(seed)
    vec = [rng.gauss(0.0, 1.0) for _ in range(FACE_EMBEDDING_DIM)]
    return normalize_embedding(vec)


def _generate_session_events(
    *,
    session_id: str,
    start_dt: datetime,
    num_events: int,
    step_seconds: float,
    behavior_segments: list[tuple[int, int, str]],
    seed: int,
) -> list[dict[str, Any]]:
    """Build realistic telemetry events with correlated EAR, Head_Pose, and Confidence."""
    rng = random.Random(seed)
    events: list[dict[str, Any]] = []

    segment_map: dict[int, str] = {}
    for start_idx, end_idx, beh in behavior_segments:
        for idx in range(start_idx, min(end_idx, num_events)):
            segment_map[idx] = beh

    base_lat = 31.2001 + (seed % 7) * 0.015
    base_lon = 29.9187 + (seed % 5) * 0.018
    lat = base_lat
    lon = base_lon
    heading = (seed % 360) * 0.0174533

    for i in range(num_events):
        behavior = segment_map.get(i, "Normal")
        ts = (start_dt + timedelta(seconds=i * step_seconds)).isoformat(timespec="milliseconds")
        # Smooth realistic speed & gentle road curve
        speed_kmh = round(max(18.0, min(105.0, 58.0 + 18.0 * rng.uniform(-0.6, 0.8) + (i % 15) * 0.7)), 1)
        dist_step_deg = (speed_kmh * (step_seconds / 3600.0)) / 111.0
        heading += rng.uniform(-0.04, 0.05)
        lat = round(lat + dist_step_deg * (0.7 if (i // 25) % 2 == 0 else 0.4), 6)
        lon = round(lon + dist_step_deg * (0.6 if (i // 30) % 2 == 0 else -0.35), 6)

        if behavior == "Normal":
            ear = round(rng.uniform(0.27, 0.35), 4)
            pitch = round(rng.uniform(-4.0, 4.0), 1)
            yaw = round(rng.uniform(-7.0, 7.0), 1)
            roll = round(rng.uniform(-3.0, 3.0), 1)
            conf = round(rng.uniform(0.88, 0.99), 3)
            alert = False
        elif behavior == "Drowsy":
            ear = round(rng.uniform(0.12, 0.19), 4)
            pitch = round(rng.uniform(6.0, 16.0), 1)
            yaw = round(rng.uniform(-8.0, 8.0), 1)
            roll = round(rng.uniform(-6.0, 6.0), 1)
            conf = round(rng.uniform(0.84, 0.96), 3)
            alert = True
        elif behavior == "Distracted":
            ear = round(rng.uniform(0.25, 0.33), 4)
            pitch = round(rng.uniform(-8.0, 12.0), 1)
            yaw = round(rng.choice([-1.0, 1.0]) * rng.uniform(26.0, 39.0), 1)
            roll = round(rng.uniform(-6.0, 6.0), 1)
            conf = round(rng.uniform(0.81, 0.94), 3)
            alert = True
        elif behavior == "Using Phone":
            ear = round(rng.uniform(0.23, 0.30), 4)
            pitch = round(rng.uniform(10.0, 22.0), 1)
            yaw = round(rng.uniform(-18.0, 18.0), 1)
            roll = round(rng.uniform(-5.0, 5.0), 1)
            conf = round(rng.uniform(0.80, 0.95), 3)
            alert = True
        elif behavior == "Eating":
            ear = round(rng.uniform(0.24, 0.32), 4)
            pitch = round(rng.uniform(4.0, 14.0), 1)
            yaw = round(rng.uniform(-14.0, 14.0), 1)
            roll = round(rng.uniform(-4.0, 4.0), 1)
            conf = round(rng.uniform(0.76, 0.90), 3)
            alert = True
        elif behavior == "Drinking":
            ear = round(rng.uniform(0.24, 0.32), 4)
            pitch = round(rng.uniform(-14.0, -4.0), 1)
            yaw = round(rng.uniform(-10.0, 10.0), 1)
            roll = round(rng.uniform(-4.0, 4.0), 1)
            conf = round(rng.uniform(0.77, 0.91), 3)
            alert = True
        else:
            ear = round(rng.uniform(0.26, 0.34), 4)
            pitch = 0.0
            yaw = 0.0
            roll = 0.0
            conf = 0.85
            alert = behavior == "No Driver"

        events.append(
            {
                "session_id": session_id,
                "timestamp": ts,
                "behavior": behavior,
                "ear": ear,
                "head_pose": f"P:{pitch:.1f}|Y:{yaw:.1f}|R:{roll:.1f}",
                "confidence": conf,
                "alert": alert,
                "duration_sec": step_seconds,
                "latitude": lat,
                "longitude": lon,
                "speed_kmh": speed_kmh,
            }
        )

    return events


def _generate_identity_checks(
    *,
    session_id: str,
    start_dt: datetime,
    total_duration_sec: float,
    failed_indices: set[int],
    seed: int,
) -> list[dict[str, Any]]:
    """Generate pre_drive + 30-second periodic SFace verification checks."""
    rng = random.Random(seed)
    checks: list[dict[str, Any]] = []
    num_periodic = max(1, int(total_duration_sec // 30))

    for idx in range(num_periodic + 1):
        check_type = "pre_drive" if idx == 0 else "periodic"
        checked_at = (start_dt + timedelta(seconds=idx * 30)).isoformat(
            timespec="milliseconds"
        )
        is_fail = idx in failed_indices and idx > 0
        if is_fail:
            face_detected = idx % 2 == 1
            cosine = round(rng.uniform(0.14, 0.29), 4) if face_detected else 0.0
            is_match = False
        else:
            face_detected = True
            cosine = round(rng.uniform(0.56, 0.84), 4)
            is_match = True

        checks.append(
            {
                "session_id": session_id,
                "checked_at": checked_at,
                "check_type": check_type,
                "cosine_similarity": cosine,
                "threshold": SFACE_COSINE_THRESHOLD,
                "is_match": is_match,
                "face_detected": face_detected,
            }
        )
    return checks


def seed_database(
    db_path: Optional[Union[str, Path]] = None, reset: bool = False
) -> dict[str, int]:
    """Populate SQLite DB with realistic employers, drivers, sessions, events, and checks."""
    resolved = Path(db_path) if db_path is not None else get_db_path()
    if reset:
        reset_db(resolved)
    else:
        init_db(resolved)

    base_time = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)

    employers = [
        {
            "email": "hr@fleetguard.io",
            "password": "EmployerPass123!",
            "full_name": "Sarah Jenkins",
            "company_name": "FleetGuard Logistics",
            "created_at": (base_time - timedelta(days=30)).isoformat(timespec="milliseconds"),
        },
        {
            "email": "safety@northstarfreight.com",
            "password": "EmployerPass123!",
            "full_name": "David Chen",
            "company_name": "NorthStar Freight",
            "created_at": (base_time - timedelta(days=20)).isoformat(timespec="milliseconds"),
        },
    ]

    drivers_spec = [
        {
            "email": "marcus.vance@fleetguard.io",
            "password": "DriverPass123!",
            "full_name": "Marcus Vance",
            "license_number": "CDL-A-88412",
            "years_experience": 9,
            "employer_email": "hr@fleetguard.io",
            "emb_seed": 101,
            "sessions": [
                {
                    "id": "seed_sess_marcus_01",
                    "offset_hours": 0,
                    "status": "COMPLETED",
                    "num_events": 180,
                    "step_sec": 3.0,
                    "segments": [(60, 62, "Drinking")],
                    "failed_checks": set(),
                    "notes": "Morning interstate corridor run",
                },
                {
                    "id": "seed_sess_marcus_02",
                    "offset_hours": 26,
                    "status": "COMPLETED",
                    "num_events": 200,
                    "step_sec": 3.0,
                    "segments": [(95, 97, "Distracted")],
                    "failed_checks": set(),
                    "notes": "Regional hub delivery",
                },
                {
                    "id": "seed_sess_marcus_03",
                    "offset_hours": 50,
                    "status": "COMPLETED",
                    "num_events": 180,
                    "step_sec": 3.0,
                    "segments": [],
                    "failed_checks": set(),
                    "notes": "Clean expressway shift",
                },
            ],
        },
        {
            "email": "elena.rostova@fleetguard.io",
            "password": "DriverPass123!",
            "full_name": "Elena Rostova",
            "license_number": "CDL-B-44901",
            "years_experience": 5,
            "employer_email": "hr@fleetguard.io",
            "emb_seed": 202,
            "sessions": [
                {
                    "id": "seed_sess_elena_01",
                    "offset_hours": 4,
                    "status": "COMPLETED",
                    "num_events": 180,
                    "step_sec": 3.0,
                    "segments": [
                        (20, 26, "Eating"),
                        (50, 56, "Distracted"),
                        (88, 94, "Distracted"),
                        (120, 125, "Using Phone"),
                        (148, 154, "Drinking"),
                    ],
                    "failed_checks": set(),
                    "notes": "Metro distribution route",
                },
                {
                    "id": "seed_sess_elena_02",
                    "offset_hours": 29,
                    "status": "COMPLETED",
                    "num_events": 180,
                    "step_sec": 3.0,
                    "segments": [
                        (25, 31, "Distracted"),
                        (62, 68, "Using Phone"),
                        (95, 101, "Drowsy"),
                        (125, 131, "Eating"),
                        (155, 160, "Drinking"),
                    ],
                    "failed_checks": {9},
                    "notes": "Afternoon port shuttle",
                },
                {
                    "id": "seed_sess_elena_03",
                    "offset_hours": 53,
                    "status": "COMPLETED",
                    "num_events": 180,
                    "step_sec": 3.0,
                    "segments": [
                        (30, 36, "Distracted"),
                        (70, 76, "Using Phone"),
                        (110, 116, "Eating"),
                        (145, 150, "Drinking"),
                    ],
                    "failed_checks": set(),
                    "notes": "Cross-town freight haul",
                },
            ],
        },
        {
            "email": "devon.brooks@fleetguard.io",
            "password": "DriverPass123!",
            "full_name": "Devon Brooks",
            "license_number": "CDL-A-31094",
            "years_experience": 3,
            "employer_email": "hr@fleetguard.io",
            "emb_seed": 303,
            "sessions": [
                {
                    "id": "seed_sess_devon_01",
                    "offset_hours": 6,
                    "status": "COMPLETED",
                    "num_events": 160,
                    "step_sec": 3.0,
                    "segments": [
                        (15, 25, "Using Phone"),
                        (42, 52, "Distracted"),
                        (70, 79, "Drowsy"),
                        (96, 105, "Using Phone"),
                        (122, 130, "Eating"),
                    ],
                    "failed_checks": {4},
                    "notes": "Suburban parcel loop",
                },
                {
                    "id": "seed_sess_devon_02",
                    "offset_hours": 31,
                    "status": "COMPLETED",
                    "num_events": 160,
                    "step_sec": 3.0,
                    "segments": [
                        (12, 22, "Distracted"),
                        (40, 50, "Using Phone"),
                        (68, 78, "Drowsy"),
                        (98, 108, "Using Phone"),
                        (128, 136, "Drinking"),
                    ],
                    "failed_checks": {6, 11},
                    "notes": "Late evening return leg",
                },
                {
                    "id": "seed_sess_devon_03",
                    "offset_hours": 56,
                    "status": "COMPLETED",
                    "num_events": 160,
                    "step_sec": 3.0,
                    "segments": [
                        (18, 28, "Using Phone"),
                        (50, 60, "Distracted"),
                        (82, 92, "Drowsy"),
                        (115, 124, "Eating"),
                    ],
                    "failed_checks": {8},
                    "notes": "Industrial park route",
                },
            ],
        },
        {
            "email": "tariq.mansoor@fleetguard.io",
            "password": "DriverPass123!",
            "full_name": "Tariq Al-Mansoor",
            "license_number": "CDL-B-77215",
            "years_experience": 2,
            "employer_email": "safety@northstarfreight.com",
            "emb_seed": 404,
            "sessions": [
                {
                    "id": "seed_sess_tariq_01",
                    "offset_hours": 10,
                    "status": "COMPLETED",
                    "num_events": 150,
                    "step_sec": 3.0,
                    "segments": [
                        (10, 18, "Drowsy"),
                        (35, 42, "Using Phone"),
                        (58, 66, "Drowsy"),
                        (82, 90, "Distracted"),
                        (106, 113, "Eating"),
                        (128, 134, "Drowsy"),
                    ],
                    "failed_checks": {3, 7, 11},
                    "notes": "Overnight long-haul segment",
                },
                {
                    "id": "seed_sess_tariq_02",
                    "offset_hours": 36,
                    "status": "COMPLETED",
                    "num_events": 150,
                    "step_sec": 3.0,
                    "segments": [
                        (12, 20, "Drowsy"),
                        (38, 45, "Using Phone"),
                        (62, 70, "Distracted"),
                        (88, 96, "Drowsy"),
                        (112, 119, "Using Phone"),
                        (134, 141, "Eating"),
                    ],
                    "failed_checks": {2, 5, 9, 13},
                    "notes": "Early dawn depot transfer",
                },
            ],
        },
        {
            "email": "chloe.park@fleetguard.io",
            "password": "DriverPass123!",
            "full_name": "Chloe Park",
            "license_number": "CDL-A-55820",
            "years_experience": 6,
            "employer_email": "safety@northstarfreight.com",
            "emb_seed": 505,
            "sessions": [
                {
                    "id": "seed_sess_chloe_01",
                    "offset_hours": 14,
                    "status": "COMPLETED",
                    "num_events": 180,
                    "step_sec": 3.0,
                    "segments": [(75, 77, "Eating")],
                    "failed_checks": set(),
                    "notes": "Completed coastal freight leg",
                },
                {
                    "id": "seed_sess_chloe_active_02",
                    "offset_hours": 72,
                    "status": "ACTIVE",
                    "num_events": 60,
                    "step_sec": 3.0,
                    "segments": [(15, 25, "Using Phone"), (35, 45, "Drowsy")],
                    "failed_checks": {2, 4},
                    "notes": "In-progress live telemetry (must never leak to Employer API)",
                },
            ],
        },
    ]

    created_users = 0
    created_sessions = 0
    created_events = 0
    created_checks = 0

    with get_connection(resolved) as conn:
        employer_id_by_email: dict[str, int] = {}
        for emp in employers:
            existing = conn.execute(
                "SELECT id FROM users WHERE email = ?", (emp["email"],)
            ).fetchone()
            if existing is None:
                cur = conn.execute(
                    """
                    INSERT INTO users (
                        email, password_hash, role, full_name, company_name,
                        license_number, years_experience, face_embedding,
                        employer_id, profile_image, created_at
                    )
                    VALUES (?, ?, 'employer', ?, ?, NULL, 0, NULL, NULL, NULL, ?)
                    """,
                    (
                        emp["email"],
                        hash_password(emp["password"]),
                        emp["full_name"],
                        emp["company_name"],
                        emp["created_at"],
                    ),
                )
                employer_id_by_email[emp["email"]] = int(cur.lastrowid)
                created_users += 1
            else:
                employer_id_by_email[emp["email"]] = int(existing["id"])

        for drv_idx, drv in enumerate(drivers_spec, start=1):
            existing = conn.execute(
                "SELECT id FROM users WHERE email = ?", (drv["email"],)
            ).fetchone()
            emp_id = employer_id_by_email.get(drv.get("employer_email", ""))
            drv_created_at = (base_time - timedelta(days=14 - drv_idx)).isoformat(
                timespec="milliseconds"
            )
            if existing is None:
                emb_json = serialize_embedding(_make_embedding(drv["emb_seed"]))
                cursor = conn.execute(
                    """
                    INSERT INTO users (
                        email, password_hash, role, full_name, company_name,
                        license_number, years_experience, face_embedding,
                        employer_id, profile_image, created_at
                    )
                    VALUES (?, ?, 'driver', ?, NULL, ?, ?, ?, ?, NULL, ?)
                    """,
                    (
                        drv["email"],
                        hash_password(drv["password"]),
                        drv["full_name"],
                        drv["license_number"],
                        drv["years_experience"],
                        emb_json,
                        emp_id,
                        drv_created_at,
                    ),
                )
                driver_id = int(cursor.lastrowid)
                if emp_id is not None:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO driver_employers (
                            driver_id, employer_id, status, created_at
                        )
                        VALUES (?, ?, 'ACTIVE', ?)
                        """,
                        (driver_id, emp_id, drv_created_at),
                    )
                created_users += 1
            else:
                driver_id = int(existing["id"])

            for s_idx, s_spec in enumerate(drv["sessions"], start=1):
                existing_sess = conn.execute(
                    "SELECT id FROM sessions WHERE id = ?", (s_spec["id"],)
                ).fetchone()
                if existing_sess is not None:
                    continue

                start_dt = base_time + timedelta(hours=s_spec["offset_hours"])
                events = _generate_session_events(
                    session_id=s_spec["id"],
                    start_dt=start_dt,
                    num_events=s_spec["num_events"],
                    step_seconds=s_spec["step_sec"],
                    behavior_segments=s_spec["segments"],
                    seed=drv["emb_seed"] * 100 + s_idx,
                )
                total_dur = s_spec["num_events"] * s_spec["step_sec"]
                checks = _generate_identity_checks(
                    session_id=s_spec["id"],
                    start_dt=start_dt,
                    total_duration_sec=total_dur,
                    failed_indices=s_spec["failed_checks"],
                    seed=drv["emb_seed"] * 1000 + s_idx,
                )

                is_completed = s_spec["status"] == "COMPLETED"
                ended_at = (
                    (start_dt + timedelta(seconds=total_dur)).isoformat(
                        timespec="milliseconds"
                    )
                    if is_completed
                    else None
                )
                safety = compute_safety_metrics(events) if is_completed else None
                identity = compute_identity_metrics(checks) if is_completed else None
                gps = compute_gps_metrics(events) if is_completed else None

                conn.execute(
                    """
                    INSERT INTO sessions (
                        id, driver_id, status, started_at, ended_at,
                        initial_face_verified, initial_cosine_score,
                        total_events, duration_sec, distance_km,
                        avg_speed_kmh, max_speed_kmh, safety_score, grade,
                        risk_tier, identity_match_pct, notes
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        s_spec["id"],
                        driver_id,
                        s_spec["status"],
                        start_dt.isoformat(timespec="milliseconds"),
                        ended_at,
                        1,
                        checks[0]["cosine_similarity"],
                        len(events),
                        round(total_dur, 1),
                        gps["distance_km"] if gps else 0.0,
                        gps["avg_speed_kmh"] if gps else None,
                        gps["max_speed_kmh"] if gps else None,
                        safety["safety_score"] if safety else None,
                        safety["grade"] if safety else None,
                        safety["risk_tier"] if safety else None,
                        identity["identity_match_pct"] if identity else None,
                        s_spec["notes"],
                    ),
                )
                created_sessions += 1

                conn.executemany(
                    """
                    INSERT INTO telemetry_events (
                        session_id, driver_id, timestamp, behavior,
                        ear, head_pose, confidence, alert, duration_sec,
                        latitude, longitude, speed_kmh
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            ev["session_id"],
                            driver_id,
                            ev["timestamp"],
                            ev["behavior"],
                            ev["ear"],
                            ev["head_pose"],
                            ev["confidence"],
                            int(ev["alert"]),
                            ev["duration_sec"],
                            ev["latitude"],
                            ev["longitude"],
                            ev["speed_kmh"],
                        )
                        for ev in events
                    ],
                )
                created_events += len(events)

                conn.executemany(
                    """
                    INSERT INTO identity_checks (
                        session_id, driver_id, checked_at, check_type,
                        cosine_similarity, threshold, is_match, face_detected
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            chk["session_id"],
                            driver_id,
                            chk["checked_at"],
                            chk["check_type"],
                            chk["cosine_similarity"],
                            chk["threshold"],
                            int(chk["is_match"]),
                            int(chk["face_detected"]),
                        )
                        for chk in checks
                    ],
                )
                created_checks += len(checks)

    return {
        "created_users": created_users,
        "created_sessions": created_sessions,
        "created_events": created_events,
        "created_checks": created_checks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotent multi-driver database seeder for DMS Platform."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing database and WAL sidecars before seeding.",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=None,
        help="Optional override path for SQLite database file.",
    )
    args = parser.parse_args()
    stats = seed_database(db_path=args.db_path, reset=args.reset)
    target = Path(args.db_path) if args.db_path else get_db_path()
    print(f"Seeded database at {target}: {stats}")


if __name__ == "__main__":
    main()
