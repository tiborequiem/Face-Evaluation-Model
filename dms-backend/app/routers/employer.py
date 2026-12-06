"""Read-only Employer Portal endpoints (STRICTLY COMPLETED sessions only)."""

from __future__ import annotations

from collections import defaultdict
import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from app.database import get_connection
from app.schemas import (
    CompletedEventsResponse,
    CompletedIdentityChecksResponse,
    DriverDirectoryItem,
    DriverSummaryResponse,
    IdentityCheckResponse,
    IdentitySummaryOut,
    SessionSummaryOut,
    TelemetryEventOut,
    ViolationBreakdownItem,
)
from app.scoring import compute_identity_metrics, compute_safety_metrics

router = APIRouter(prefix="/employer", tags=["employer"])


def _verify_employer_role(
    x_user_id: Optional[int] = Header(default=None, alias="X-User-Id"),
) -> None:
    """Enforce employer role when X-User-Id header is supplied by the client."""
    if x_user_id is None:
        return
    with get_connection() as conn:
        user = conn.execute(
            "SELECT id, role FROM users WHERE id = ?", (x_user_id,)
        ).fetchone()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unknown X-User-Id.",
        )
    if user["role"] != "employer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employer role required to access hiring portal endpoints.",
        )


def _require_driver(conn: sqlite3.Connection, driver_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM users WHERE id = ? AND role = 'driver'", (driver_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Driver {driver_id} not found.",
        )
    return row


def _require_completed_session(
    conn: sqlite3.Connection,
    session_id: str,
    driver_id: Optional[int] = None,
) -> sqlite3.Row:
    """Fetch a session ONLY if it is COMPLETED; never reveal ACTIVE sessions."""
    if driver_id is not None:
        row = conn.execute(
            """
            SELECT * FROM sessions
            WHERE id = ? AND driver_id = ? AND status = 'COMPLETED'
            """,
            (session_id, driver_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM sessions WHERE id = ? AND status = 'COMPLETED'",
            (session_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Completed session '{session_id}' not found.",
        )
    return row


@router.get(
    "/drivers",
    response_model=list[DriverDirectoryItem],
    dependencies=[Depends(_verify_employer_role)],
)
def list_drivers(
    grade: Optional[str] = Query(default=None, min_length=1, max_length=2),
    min_score: Optional[float] = Query(default=None, ge=0.0, le=100.0),
    min_experience: Optional[int] = Query(default=None, ge=0),
    min_identity_match: Optional[float] = Query(default=None, ge=0.0, le=100.0),
    search: Optional[str] = Query(default=None, max_length=120),
) -> list[DriverDirectoryItem]:
    """Read-only driver hiring directory aggregated strictly from COMPLETED sessions."""
    with get_connection() as conn:
        driver_rows = conn.execute(
            "SELECT * FROM users WHERE role = 'driver' ORDER BY full_name ASC, id ASC"
        ).fetchall()

        completed_sessions = conn.execute(
            """
            SELECT * FROM sessions
            WHERE status = 'COMPLETED'
            ORDER BY ended_at DESC, started_at DESC
            """
        ).fetchall()

        completed_events = conn.execute(
            """
            SELECT e.session_id, e.driver_id, e.timestamp, e.behavior,
                   e.ear, e.head_pose, e.confidence, e.alert, e.duration_sec
            FROM telemetry_events e
            INNER JOIN sessions s ON s.id = e.session_id
            WHERE s.status = 'COMPLETED'
            ORDER BY e.timestamp ASC, e.id ASC
            """
        ).fetchall()

        completed_checks = conn.execute(
            """
            SELECT c.driver_id, c.cosine_similarity, c.is_match
            FROM identity_checks c
            INNER JOIN sessions s ON s.id = c.session_id
            WHERE s.status = 'COMPLETED'
            """
        ).fetchall()

    sessions_by_driver: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for s in completed_sessions:
        sessions_by_driver[s["driver_id"]].append(s)

    events_by_driver: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for ev in completed_events:
        events_by_driver[ev["driver_id"]].append(ev)

    checks_by_driver: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for chk in completed_checks:
        checks_by_driver[chk["driver_id"]].append(chk)

    grade_filter = grade.strip().upper() if grade else None
    search_filter = search.strip().lower() if search else None

    directory: list[DriverDirectoryItem] = []
    for drv in driver_rows:
        if search_filter:
            haystack = " ".join(
                filter(
                    None,
                    [drv["full_name"], drv["email"], drv["license_number"]],
                )
            ).lower()
            if search_filter not in haystack:
                continue

        d_id = drv["id"]
        d_sessions = sessions_by_driver.get(d_id, [])
        d_events = events_by_driver.get(d_id, [])
        d_checks = checks_by_driver.get(d_id, [])

        if d_sessions:
            safety = compute_safety_metrics(d_events)
            identity = compute_identity_metrics(d_checks)
            safety_score = safety["safety_score"]
            drv_grade = safety["grade"]
            risk_tier = safety["risk_tier"]
            total_dur = round(sum(float(s["duration_sec"] or 0.0) for s in d_sessions), 1)
            total_ev = sum(int(s["total_events"] or 0) for s in d_sessions)
            id_match_pct = identity["identity_match_pct"]
            id_mismatches = identity["failed_checks"]
            top_viol = safety["top_violation"]
            last_completed = max(
                (s["ended_at"] or s["started_at"] for s in d_sessions), default=None
            )
        else:
            safety_score = None
            drv_grade = None
            risk_tier = None
            total_dur = 0.0
            total_ev = 0
            id_match_pct = None
            id_mismatches = 0
            top_viol = None
            last_completed = None

        if grade_filter and drv_grade != grade_filter:
            continue
        if min_score is not None and (safety_score is None or safety_score < min_score):
            continue
        if min_experience is not None and drv["years_experience"] < min_experience:
            continue
        if min_identity_match is not None and (
            id_match_pct is None or id_match_pct < min_identity_match
        ):
            continue

        directory.append(
            DriverDirectoryItem(
                driver_id=d_id,
                full_name=drv["full_name"],
                email=drv["email"],
                license_number=drv["license_number"],
                years_experience=drv["years_experience"],
                has_face_enrolled=bool(drv["face_embedding"]),
                completed_sessions=len(d_sessions),
                total_drive_duration_sec=total_dur,
                total_completed_events=total_ev,
                safety_score=safety_score,
                grade=drv_grade,
                risk_tier=risk_tier,
                identity_match_pct=id_match_pct,
                identity_mismatches=id_mismatches,
                top_violation=top_viol,
                last_completed_at=last_completed,
            )
        )

    return directory


@router.get(
    "/drivers/{driver_id}/summary",
    response_model=DriverSummaryResponse,
    dependencies=[Depends(_verify_employer_role)],
)
def get_driver_summary(driver_id: int) -> DriverSummaryResponse:
    """Return full COMPLETED-only safety and identity summary for one driver."""
    with get_connection() as conn:
        drv = _require_driver(conn, driver_id)

        d_sessions = conn.execute(
            """
            SELECT * FROM sessions
            WHERE driver_id = ? AND status = 'COMPLETED'
            ORDER BY ended_at DESC, started_at DESC
            """,
            (driver_id,),
        ).fetchall()

        d_events = conn.execute(
            """
            SELECT e.id, e.session_id, e.driver_id, e.timestamp, e.behavior,
                   e.ear, e.head_pose, e.confidence, e.alert, e.duration_sec
            FROM telemetry_events e
            INNER JOIN sessions s ON s.id = e.session_id
            WHERE e.driver_id = ? AND s.status = 'COMPLETED'
            ORDER BY e.timestamp ASC, e.id ASC
            """,
            (driver_id,),
        ).fetchall()

        d_checks = conn.execute(
            """
            SELECT c.id, c.session_id, c.driver_id, c.checked_at, c.check_type,
                   c.cosine_similarity, c.threshold, c.is_match, c.face_detected
            FROM identity_checks c
            INNER JOIN sessions s ON s.id = c.session_id
            WHERE c.driver_id = ? AND s.status = 'COMPLETED'
            ORDER BY c.checked_at ASC, c.id ASC
            """,
            (driver_id,),
        ).fetchall()

    events_by_sess: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for ev in d_events:
        events_by_sess[ev["session_id"]].append(ev)

    checks_by_sess: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for chk in d_checks:
        checks_by_sess[chk["session_id"]].append(chk)

    overall_safety = compute_safety_metrics(d_events) if d_sessions else None
    overall_identity = compute_identity_metrics(d_checks)

    session_items: list[SessionSummaryOut] = []
    for s in d_sessions:
        s_ev = events_by_sess.get(s["id"], [])
        s_chk = checks_by_sess.get(s["id"], [])
        s_safety = compute_safety_metrics(s_ev)
        s_id = compute_identity_metrics(s_chk)
        session_items.append(
            SessionSummaryOut(
                session_id=s["id"],
                driver_id=s["driver_id"],
                status=s["status"],
                started_at=s["started_at"],
                ended_at=s["ended_at"],
                initial_face_verified=bool(s["initial_face_verified"]),
                initial_cosine_score=s["initial_cosine_score"],
                total_events=s["total_events"],
                duration_sec=s["duration_sec"],
                safety_score=s["safety_score"] if s["safety_score"] is not None else s_safety["safety_score"],
                grade=s["grade"] or s_safety["grade"],
                risk_tier=s["risk_tier"] or s_safety["risk_tier"],
                identity_match_pct=(
                    s["identity_match_pct"]
                    if s["identity_match_pct"] is not None
                    else s_id["identity_match_pct"]
                ),
                alert_count=s_safety["alert_count"],
                risky_events=s_safety["risky_events"],
                safe_pct=s_safety["safe_pct"],
                top_violation=s_safety["top_violation"],
                violation_episodes=s_safety["violation_episodes"],
            )
        )

    last_completed = max(
        (s["ended_at"] or s["started_at"] for s in d_sessions), default=None
    )

    driver_item = DriverDirectoryItem(
        driver_id=drv["id"],
        full_name=drv["full_name"],
        email=drv["email"],
        license_number=drv["license_number"],
        years_experience=drv["years_experience"],
        has_face_enrolled=bool(drv["face_embedding"]),
        completed_sessions=len(d_sessions),
        total_drive_duration_sec=round(
            sum(float(s["duration_sec"] or 0.0) for s in d_sessions), 1
        ),
        total_completed_events=sum(int(s["total_events"] or 0) for s in d_sessions),
        safety_score=overall_safety["safety_score"] if overall_safety else None,
        grade=overall_safety["grade"] if overall_safety else None,
        risk_tier=overall_safety["risk_tier"] if overall_safety else None,
        identity_match_pct=overall_identity["identity_match_pct"],
        identity_mismatches=overall_identity["failed_checks"],
        top_violation=overall_safety["top_violation"] if overall_safety else None,
        last_completed_at=last_completed,
    )

    breakdown_items = (
        [ViolationBreakdownItem(**item) for item in overall_safety["breakdown"]]
        if overall_safety
        else []
    )

    check_items = [
        IdentityCheckResponse(
            id=r["id"],
            session_id=r["session_id"],
            driver_id=r["driver_id"],
            checked_at=r["checked_at"],
            check_type=r["check_type"],
            cosine_similarity=r["cosine_similarity"],
            threshold=r["threshold"],
            is_match=bool(r["is_match"]),
            face_detected=bool(r["face_detected"]),
        )
        for r in d_checks
    ]

    return DriverSummaryResponse(
        driver=driver_item,
        score_breakdown=breakdown_items,
        behavior_counts=overall_safety["behavior_counts"] if overall_safety else {},
        identity_summary=IdentitySummaryOut(**overall_identity),
        completed_sessions=session_items,
        identity_checks=check_items,
    )


@router.get(
    "/drivers/{driver_id}/events",
    response_model=CompletedEventsResponse,
    dependencies=[Depends(_verify_employer_role)],
)
def get_driver_completed_events(
    driver_id: int,
    session_id: Optional[str] = Query(default=None),
    behavior: Optional[str] = Query(default=None),
    min_confidence: Optional[float] = Query(default=None, ge=0.0, le=1.0),
    alerts_only: bool = Query(default=False),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> CompletedEventsResponse:
    """Return raw telemetry events strictly from COMPLETED sessions of a driver."""
    with get_connection() as conn:
        _require_driver(conn, driver_id)
        if session_id is not None:
            _require_completed_session(conn, session_id, driver_id=driver_id)

        conditions = ["e.driver_id = ?", "s.status = 'COMPLETED'"]
        params: list[object] = [driver_id]
        if session_id is not None:
            conditions.append("e.session_id = ?")
            params.append(session_id)
        if behavior is not None:
            conditions.append("e.behavior = ?")
            params.append(behavior)
        if min_confidence is not None and min_confidence > 0.0:
            conditions.append("COALESCE(e.confidence, 0.0) >= ?")
            params.append(min_confidence)
        if alerts_only:
            conditions.append("e.alert = 1")

        where_clause = " AND ".join(conditions)

        total_row = conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM telemetry_events e
            INNER JOIN sessions s ON s.id = e.session_id
            WHERE {where_clause}
            """,
            params,
        ).fetchone()

        rows = conn.execute(
            f"""
            SELECT e.id, e.session_id, e.driver_id, e.timestamp, e.behavior,
                   e.ear, e.head_pose, e.confidence, e.alert, e.duration_sec
            FROM telemetry_events e
            INNER JOIN sessions s ON s.id = e.session_id
            WHERE {where_clause}
            ORDER BY e.timestamp ASC, e.id ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

    return CompletedEventsResponse(
        driver_id=driver_id,
        session_id=session_id,
        total=int(total_row["cnt"]),
        items=[
            TelemetryEventOut(
                id=r["id"],
                session_id=r["session_id"],
                driver_id=r["driver_id"],
                timestamp=r["timestamp"],
                behavior=r["behavior"],
                ear=r["ear"],
                head_pose=r["head_pose"],
                confidence=r["confidence"],
                alert=bool(r["alert"]),
                duration_sec=r["duration_sec"],
            )
            for r in rows
        ],
    )


@router.get(
    "/drivers/{driver_id}/identity-checks",
    response_model=CompletedIdentityChecksResponse,
    dependencies=[Depends(_verify_employer_role)],
)
def get_driver_completed_identity_checks(
    driver_id: int,
    session_id: Optional[str] = Query(default=None),
    failed_only: bool = Query(default=False),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> CompletedIdentityChecksResponse:
    """Return face identity verification checks strictly from COMPLETED sessions."""
    with get_connection() as conn:
        _require_driver(conn, driver_id)
        if session_id is not None:
            _require_completed_session(conn, session_id, driver_id=driver_id)

        base_conditions = ["c.driver_id = ?", "s.status = 'COMPLETED'"]
        base_params: list[object] = [driver_id]
        if session_id is not None:
            base_conditions.append("c.session_id = ?")
            base_params.append(session_id)
        base_where = " AND ".join(base_conditions)

        all_checks = conn.execute(
            f"""
            SELECT c.is_match, c.cosine_similarity
            FROM identity_checks c
            INNER JOIN sessions s ON s.id = c.session_id
            WHERE {base_where}
            """,
            base_params,
        ).fetchall()
        id_metrics = compute_identity_metrics(all_checks)

        query_conditions = list(base_conditions)
        if failed_only:
            query_conditions.append("c.is_match = 0")
        query_where = " AND ".join(query_conditions)

        total_matching_row = conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM identity_checks c
            INNER JOIN sessions s ON s.id = c.session_id
            WHERE {query_where}
            """,
            base_params,
        ).fetchone()

        rows = conn.execute(
            f"""
            SELECT c.id, c.session_id, c.driver_id, c.checked_at, c.check_type,
                   c.cosine_similarity, c.threshold, c.is_match, c.face_detected
            FROM identity_checks c
            INNER JOIN sessions s ON s.id = c.session_id
            WHERE {query_where}
            ORDER BY c.checked_at ASC, c.id ASC
            LIMIT ? OFFSET ?
            """,
            [*base_params, limit, offset],
        ).fetchall()

    return CompletedIdentityChecksResponse(
        driver_id=driver_id,
        session_id=session_id,
        total=int(total_matching_row["cnt"]),
        passed_count=id_metrics["passed_checks"],
        failed_count=id_metrics["failed_checks"],
        identity_match_pct=id_metrics["identity_match_pct"],
        items=[
            IdentityCheckResponse(
                id=r["id"],
                session_id=r["session_id"],
                driver_id=r["driver_id"],
                checked_at=r["checked_at"],
                check_type=r["check_type"],
                cosine_similarity=r["cosine_similarity"],
                threshold=r["threshold"],
                is_match=bool(r["is_match"]),
                face_detected=bool(r["face_detected"]),
            )
            for r in rows
        ],
    )


@router.get(
    "/sessions/{session_id}/events",
    response_model=CompletedEventsResponse,
    dependencies=[Depends(_verify_employer_role)],
)
def get_completed_session_events(
    session_id: str,
    behavior: Optional[str] = Query(default=None),
    alerts_only: bool = Query(default=False),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> CompletedEventsResponse:
    """Return events for one COMPLETED session; returns 404 for ACTIVE sessions."""
    with get_connection() as conn:
        sess = _require_completed_session(conn, session_id)
    return get_driver_completed_events(
        driver_id=sess["driver_id"],
        session_id=session_id,
        behavior=behavior,
        alerts_only=alerts_only,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/sessions/{session_id}/identity-checks",
    response_model=CompletedIdentityChecksResponse,
    dependencies=[Depends(_verify_employer_role)],
)
def get_completed_session_identity_checks(
    session_id: str,
    failed_only: bool = Query(default=False),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> CompletedIdentityChecksResponse:
    """Return identity checks for one COMPLETED session; returns 404 for ACTIVE sessions."""
    with get_connection() as conn:
        sess = _require_completed_session(conn, session_id)
    return get_driver_completed_identity_checks(
        driver_id=sess["driver_id"],
        session_id=session_id,
        failed_only=failed_only,
        limit=limit,
        offset=offset,
    )
