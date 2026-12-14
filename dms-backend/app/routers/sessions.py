"""Driver session lifecycle, batched telemetry ingestion, and 30s identity check routes."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Optional
import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.config import SFACE_COSINE_THRESHOLD
from app.database import get_connection
from app.schemas import (
    CompletedEventsResponse,
    EventBatchRequest,
    EventBatchResponse,
    IdentityCheckRequest,
    IdentityCheckResponse,
    SessionEndRequest,
    SessionStartRequest,
    SessionStartResponse,
    SessionSummaryOut,
    TelemetryEventOut,
)
from app.scoring import compute_gps_metrics, compute_identity_metrics, compute_safety_metrics
from app.security import deserialize_embedding, verify_face_embedding

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _new_session_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"sess_{stamp}_{uuid.uuid4().hex[:6]}"


def _get_active_session_or_error(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session '{session_id}' not found.",
        )
    if row["status"] != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Session '{session_id}' is already {row['status']} and cannot be modified.",
        )
    return row


@router.post("/start", response_model=SessionStartResponse, status_code=status.HTTP_201_CREATED)
def start_session(payload: SessionStartRequest) -> SessionStartResponse:
    """Start an ACTIVE driving session; performs pre-drive face verification when provided."""
    started_at = _utc_now_iso()
    session_id = _new_session_id()

    with get_connection() as conn:
        driver = conn.execute(
            "SELECT id, role, face_embedding FROM users WHERE id = ?",
            (payload.driver_id,),
        ).fetchone()
        if driver is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Driver account not found.",
            )
        if driver["role"] != "driver":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only driver accounts can start driving sessions.",
            )

        initial_verified = False
        initial_score = None

        if payload.face_embedding is not None:
            if not driver["face_embedding"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Driver has no enrolled face embedding.",
                )
            enrolled = deserialize_embedding(driver["face_embedding"])
            initial_verified, initial_score = verify_face_embedding(
                enrolled, payload.face_embedding, threshold=SFACE_COSINE_THRESHOLD
            )
            if not initial_verified:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        f"Pre-drive identity verification failed "
                        f"(cosine={initial_score:.4f} < {SFACE_COSINE_THRESHOLD})."
                    ),
                )

        if payload.health_check_id is not None:
            hc = conn.execute(
                "SELECT id, driver_id, clearance_status, clearance_reasons FROM pre_shift_health_checks WHERE id = ?",
                (payload.health_check_id,),
            ).fetchone()
            if hc is None or int(hc["driver_id"]) != payload.driver_id:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Pre-shift health check not found for this driver.",
                )
            if hc["clearance_status"] == "HOLD":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Medical Hold: {hc['clearance_reasons'] or 'Driver cleared NOT FIT for driving shift.'}",
                )

        conn.execute(
            """
            INSERT INTO sessions (
                id, driver_id, status, started_at, ended_at,
                initial_face_verified, initial_cosine_score,
                total_events, duration_sec, health_check_id, notes
            )
            VALUES (?, ?, 'ACTIVE', ?, NULL, ?, ?, 0, 0.0, ?, ?)
            """,
            (
                session_id,
                payload.driver_id,
                started_at,
                int(initial_verified),
                initial_score,
                payload.health_check_id,
                payload.notes,
            ),
        )
        if payload.health_check_id is not None:
            conn.execute(
                "UPDATE pre_shift_health_checks SET session_id = ? WHERE id = ?",
                (session_id, payload.health_check_id),
            )

        if payload.face_embedding is not None and initial_score is not None:
            conn.execute(
                """
                INSERT INTO identity_checks (
                    session_id, driver_id, checked_at, check_type,
                    cosine_similarity, threshold, is_match, face_detected
                )
                VALUES (?, ?, ?, 'pre_drive', ?, ?, 1, 1)
                """,
                (
                    session_id,
                    payload.driver_id,
                    started_at,
                    initial_score,
                    SFACE_COSINE_THRESHOLD,
                ),
            )

    return SessionStartResponse(
        session_id=session_id,
        driver_id=payload.driver_id,
        status="ACTIVE",
        started_at=started_at,
        initial_face_verified=initial_verified,
        initial_cosine_similarity=initial_score,
    )


@router.post("/{session_id}/events", response_model=EventBatchResponse, status_code=status.HTTP_201_CREATED)
def ingest_events(session_id: str, payload: EventBatchRequest) -> EventBatchResponse:
    """Ingest a batch of computer-vision telemetry events into an ACTIVE session."""
    default_ts = _utc_now_iso()

    with get_connection() as conn:
        session_row = _get_active_session_or_error(conn, session_id)
        driver_id = session_row["driver_id"]

        rows_to_insert = [
            (
                session_id,
                driver_id,
                ev.timestamp or default_ts,
                ev.behavior,
                ev.ear,
                ev.head_pose,
                ev.confidence,
                int(ev.alert),
                ev.duration_sec,
                ev.latitude,
                ev.longitude,
                ev.speed_kmh,
            )
            for ev in payload.events
        ]
        conn.executemany(
            """
            INSERT INTO telemetry_events (
                session_id, driver_id, timestamp, behavior,
                ear, head_pose, confidence, alert, duration_sec,
                latitude, longitude, speed_kmh
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )

        added_duration = sum(ev.duration_sec for ev in payload.events)
        conn.execute(
            """
            UPDATE sessions
            SET total_events = total_events + ?,
                duration_sec = ROUND(duration_sec + ?, 1)
            WHERE id = ?
            """,
            (len(rows_to_insert), added_duration, session_id),
        )
        updated = conn.execute(
            "SELECT total_events FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()

    return EventBatchResponse(
        session_id=session_id,
        ingested_count=len(rows_to_insert),
        total_session_events=updated["total_events"],
    )


@router.post("/{session_id}/identity-check", response_model=IdentityCheckResponse, status_code=status.HTTP_201_CREATED)
def periodic_identity_check(
    session_id: str, payload: IdentityCheckRequest
) -> IdentityCheckResponse:
    """Record a 30-second periodic SFace identity check during an ACTIVE drive."""
    checked_at = payload.checked_at or _utc_now_iso()

    with get_connection() as conn:
        session_row = _get_active_session_or_error(conn, session_id)
        driver_id = session_row["driver_id"]
        driver = conn.execute(
            "SELECT face_embedding FROM users WHERE id = ?", (driver_id,)
        ).fetchone()

        if not payload.face_detected:
            is_match = False
            cosine_score = 0.0
        else:
            if driver is None or not driver["face_embedding"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Driver has no enrolled face embedding.",
                )
            enrolled = deserialize_embedding(driver["face_embedding"])
            is_match, cosine_score = verify_face_embedding(
                enrolled, payload.face_embedding, threshold=SFACE_COSINE_THRESHOLD  # type: ignore[arg-type]
            )

        cursor = conn.execute(
            """
            INSERT INTO identity_checks (
                session_id, driver_id, checked_at, check_type,
                cosine_similarity, threshold, is_match, face_detected
            )
            VALUES (?, ?, ?, 'periodic', ?, ?, ?, ?)
            """,
            (
                session_id,
                driver_id,
                checked_at,
                cosine_score,
                SFACE_COSINE_THRESHOLD,
                int(is_match),
                int(payload.face_detected),
            ),
        )
        row = conn.execute(
            "SELECT * FROM identity_checks WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

    return IdentityCheckResponse(
        id=row["id"],
        session_id=row["session_id"],
        driver_id=row["driver_id"],
        checked_at=row["checked_at"],
        check_type=row["check_type"],
        cosine_similarity=row["cosine_similarity"],
        threshold=row["threshold"],
        is_match=bool(row["is_match"]),
        face_detected=bool(row["face_detected"]),
    )


@router.post("/{session_id}/end", response_model=SessionSummaryOut)
def end_session(
    session_id: str, payload: SessionEndRequest | None = None
) -> SessionSummaryOut:
    """Finalize an ACTIVE session as COMPLETED and persist deterministic scores."""
    ended_at = (payload.ended_at if payload and payload.ended_at else None) or _utc_now_iso()
    notes = payload.notes if payload else None

    with get_connection() as conn:
        session_row = _get_active_session_or_error(conn, session_id)
        events = conn.execute(
            """
            SELECT session_id, driver_id, timestamp, behavior, ear,
                   head_pose, confidence, alert, duration_sec,
                   latitude, longitude, speed_kmh
            FROM telemetry_events
            WHERE session_id = ?
            ORDER BY timestamp ASC, id ASC
            """,
            (session_id,),
        ).fetchall()
        checks = conn.execute(
            """
            SELECT id, session_id, driver_id, checked_at, check_type,
                   cosine_similarity, threshold, is_match, face_detected
            FROM identity_checks
            WHERE session_id = ?
            ORDER BY checked_at ASC, id ASC
            """,
            (session_id,),
        ).fetchall()

        safety = compute_safety_metrics(events)
        identity = compute_identity_metrics(checks)
        gps = compute_gps_metrics(events)

        conn.execute(
            """
            UPDATE sessions
            SET status = 'COMPLETED',
                ended_at = ?,
                total_events = ?,
                duration_sec = ?,
                distance_km = ?,
                avg_speed_kmh = ?,
                max_speed_kmh = ?,
                safety_score = ?,
                grade = ?,
                risk_tier = ?,
                identity_match_pct = ?,
                notes = COALESCE(?, notes)
            WHERE id = ?
            """,
            (
                ended_at,
                safety["total_events"],
                safety["duration_sec"],
                gps["distance_km"] or 0.0,
                gps["avg_speed_kmh"],
                gps["max_speed_kmh"],
                safety["safety_score"],
                safety["grade"],
                safety["risk_tier"],
                identity["identity_match_pct"],
                notes,
                session_id,
            ),
        )
        updated = conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()

    return SessionSummaryOut(
        session_id=updated["id"],
        driver_id=updated["driver_id"],
        status=updated["status"],
        started_at=updated["started_at"],
        ended_at=updated["ended_at"],
        initial_face_verified=bool(updated["initial_face_verified"]),
        initial_cosine_score=updated["initial_cosine_score"],
        total_events=updated["total_events"],
        duration_sec=updated["duration_sec"],
        distance_km=float(updated["distance_km"] or 0.0),
        avg_speed_kmh=updated["avg_speed_kmh"],
        max_speed_kmh=updated["max_speed_kmh"],
        safety_score=updated["safety_score"],
        grade=updated["grade"],
        risk_tier=updated["risk_tier"],
        identity_match_pct=updated["identity_match_pct"],
        alert_count=safety["alert_count"],
        risky_events=safety["risky_events"],
        safe_pct=safety["safe_pct"],
        top_violation=safety["top_violation"],
        violation_episodes=safety["violation_episodes"],
    )


@router.get("/driver/{driver_id}", response_model=list[SessionSummaryOut])
def list_driver_own_sessions(driver_id: int) -> list[SessionSummaryOut]:
    """Driver-facing endpoint returning a driver's own sessions (ACTIVE and COMPLETED)."""
    with get_connection() as conn:
        driver = conn.execute(
            "SELECT id, role FROM users WHERE id = ?", (driver_id,)
        ).fetchone()
        if driver is None or driver["role"] != "driver":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Driver account not found.",
            )
        rows = conn.execute(
            """
            SELECT * FROM sessions
            WHERE driver_id = ?
            ORDER BY started_at DESC
            """,
            (driver_id,),
        ).fetchall()

    return [
        SessionSummaryOut(
            session_id=r["id"],
            driver_id=r["driver_id"],
            status=r["status"],
            started_at=r["started_at"],
            ended_at=r["ended_at"],
            initial_face_verified=bool(r["initial_face_verified"]),
            initial_cosine_score=r["initial_cosine_score"],
            total_events=r["total_events"],
            duration_sec=r["duration_sec"],
            distance_km=float(r["distance_km"] or 0.0),
            avg_speed_kmh=r["avg_speed_kmh"],
            max_speed_kmh=r["max_speed_kmh"],
            safety_score=r["safety_score"],
            grade=r["grade"],
            risk_tier=r["risk_tier"],
            identity_match_pct=r["identity_match_pct"],
        )
        for r in rows
    ]


@router.get("/driver/{driver_id}/events", response_model=CompletedEventsResponse)
def list_driver_own_events(
    driver_id: int,
    session_id: Optional[str] = Query(default=None),
    limit: int = Query(default=1500, ge=1, le=5000),
) -> CompletedEventsResponse:
    """Driver-facing endpoint returning telemetry events for a driver's sessions."""
    with get_connection() as conn:
        driver = conn.execute(
            "SELECT id, role FROM users WHERE id = ?", (driver_id,)
        ).fetchone()
        if driver is None or driver["role"] != "driver":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Driver account not found.",
            )
        sql = """
            SELECT id, session_id, driver_id, timestamp, behavior, ear, head_pose,
                   confidence, alert, duration_sec, latitude, longitude, speed_kmh
            FROM telemetry_events
            WHERE driver_id = ?
        """
        params: list[object] = [driver_id]
        if session_id:
            sql += " AND session_id = ?"
            params.append(session_id)
        sql += " ORDER BY timestamp ASC, id ASC LIMIT ?"
        params.append(limit)
        rows = conn.execute(sql, params).fetchall()

    items = [
        TelemetryEventOut(
            id=int(r["id"]),
            session_id=str(r["session_id"]),
            driver_id=int(r["driver_id"]),
            timestamp=str(r["timestamp"]),
            behavior=str(r["behavior"]),
            ear=r["ear"],
            head_pose=r["head_pose"],
            confidence=r["confidence"],
            alert=bool(r["alert"]),
            duration_sec=float(r["duration_sec"] or 1.0),
            latitude=r["latitude"],
            longitude=r["longitude"],
            speed_kmh=r["speed_kmh"],
        )
        for r in rows
    ]
    return CompletedEventsResponse(
        driver_id=driver_id,
        session_id=session_id,
        total=len(items),
        items=items,
    )
