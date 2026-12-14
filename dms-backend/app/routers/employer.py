"""Read-only Employer Portal endpoints (STRICTLY COMPLETED sessions only)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.database import get_connection
from app.relations import (
    build_employer_medical_summary,
    fetch_driver_employers_map,
    fetch_medical_snapshots,
    link_driver_employer,
    unlink_driver_employer,
)
from app.schemas import (
    CompletedEventsResponse,
    CompletedIdentityChecksResponse,
    DriverDirectoryItem,
    DriverSummaryResponse,
    EmployerMedicalSummaryOut,
    EmployerSummary,
    IdentityCheckResponse,
    IdentitySummaryOut,
    SessionSummaryOut,
    TelemetryEventOut,
    ViolationBreakdownItem,
)
from app.scoring import compute_gps_metrics, compute_identity_metrics, compute_safety_metrics
from app.security import decode_profile_image

router = APIRouter(prefix="/employer", tags=["employer"])


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _verify_employer_role(
    x_user_id: Optional[int] = Header(default=None, alias="X-User-Id"),
) -> Optional[int]:
    """Enforce employer role when X-User-Id header is supplied by the client."""
    if x_user_id is None:
        return None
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
    return int(user["id"])


def _require_employer_id(
    viewer_employer_id: Optional[int] = Depends(_verify_employer_role),
) -> int:
    if viewer_employer_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-User-Id header required for fleet roster actions.",
        )
    return viewer_employer_id


def _build_driver_directory_item(
    drv: sqlite3.Row,
    drv_employers: list[EmployerSummary],
    d_sessions: list[sqlite3.Row],
    d_events: list[sqlite3.Row],
    d_checks: list[sqlite3.Row],
    med_snapshot: Optional[dict[str, object]] = None,
) -> DriverDirectoryItem:
    if d_sessions:
        safety = compute_safety_metrics(d_events)
        identity = compute_identity_metrics(d_checks)
        safety_score = safety["safety_score"]
        drv_grade = safety["grade"]
        risk_tier = safety["risk_tier"]
        total_dur = round(sum(float(s["duration_sec"] or 0.0) for s in d_sessions), 1)
        total_dist = round(sum(float(s["distance_km"] or 0.0) for s in d_sessions), 2)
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
        total_dist = 0.0
        total_ev = 0
        id_match_pct = None
        id_mismatches = 0
        top_viol = None
        last_completed = None

    primary_emp_id = drv["employer_id"]
    primary_emp_name = None
    if primary_emp_id is not None:
        match = next((e for e in drv_employers if e.id == primary_emp_id), None)
        if match is not None:
            primary_emp_name = match.company_name or match.full_name
    elif drv_employers:
        primary_emp_id = drv_employers[0].id
        primary_emp_name = drv_employers[0].company_name or drv_employers[0].full_name

    incap_count = sum(
        1 for ev in d_events if str(ev["behavior"]) == "Incapacitation"
    )
    med_snap = med_snapshot or {}
    latest_hc = med_snap.get("latest_check")
    latest_bp = (
        f"{int(latest_hc['systolic_bp'])}/{int(latest_hc['diastolic_bp'])}"
        if latest_hc is not None
        else None
    )
    latest_glu = (
        float(latest_hc["blood_glucose_mgdl"])
        if latest_hc is not None and latest_hc["blood_glucose_mgdl"] is not None
        else None
    )

    profile_img = drv["profile_image"]
    return DriverDirectoryItem(
        driver_id=int(drv["id"]),
        full_name=drv["full_name"],
        email=drv["email"],
        license_number=drv["license_number"],
        years_experience=drv["years_experience"],
        has_face_enrolled=bool(drv["face_embedding"]),
        employer_id=primary_emp_id,
        employer_name=primary_emp_name,
        employers=drv_employers,
        has_profile_image=bool(profile_img),
        profile_image=profile_img,
        completed_sessions=len(d_sessions),
        total_drive_duration_sec=total_dur,
        total_distance_km=total_dist,
        total_completed_events=total_ev,
        safety_score=safety_score,
        grade=drv_grade,
        risk_tier=risk_tier,
        identity_match_pct=id_match_pct,
        identity_mismatches=id_mismatches,
        top_violation=top_viol,
        last_completed_at=last_completed,
        medical_status=str(med_snap.get("medical_status", "UNRECORDED")),  # type: ignore[arg-type]
        medical_cert_expiry=med_snap.get("medical_cert_expiry"),  # type: ignore[arg-type]
        medical_cert_days_remaining=med_snap.get("medical_cert_days_remaining"),  # type: ignore[arg-type]
        monitored_conditions=list(med_snap.get("monitored_conditions", [])),  # type: ignore[arg-type]
        latest_bp=latest_bp,
        latest_glucose_mgdl=latest_glu,
        incapacitation_alerts=incap_count,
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
)
def list_drivers(
    grade: Optional[str] = Query(default=None, min_length=1, max_length=2),
    min_score: Optional[float] = Query(default=None, ge=0.0, le=100.0),
    min_experience: Optional[int] = Query(default=None, ge=0),
    min_identity_match: Optional[float] = Query(default=None, ge=0.0, le=100.0),
    search: Optional[str] = Query(default=None, max_length=120),
    scope: Literal["my_and_open", "my_fleet", "open_pool", "all"] = Query(
        default="my_and_open"
    ),
    viewer_employer_id: Optional[int] = Depends(_verify_employer_role),
) -> list[DriverDirectoryItem]:
    """Read-only driver hiring directory aggregated strictly from COMPLETED sessions."""
    with get_connection() as conn:
        driver_rows = conn.execute(
            "SELECT * FROM users WHERE role = 'driver' ORDER BY full_name ASC, id ASC"
        ).fetchall()

        driver_ids = [int(r["id"]) for r in driver_rows]
        employers_by_driver = fetch_driver_employers_map(conn, driver_ids)
        med_by_driver = fetch_medical_snapshots(conn, driver_ids)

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
        d_id = int(drv["id"])
        drv_employers = employers_by_driver.get(d_id, [])
        affiliated_ids = {e.id for e in drv_employers}
        if drv["employer_id"] is not None:
            affiliated_ids.add(int(drv["employer_id"]))

        if viewer_employer_id is not None:
            if scope == "my_fleet" and viewer_employer_id not in affiliated_ids:
                continue
            if scope == "open_pool" and affiliated_ids:
                continue
            if (
                scope == "my_and_open"
                and affiliated_ids
                and viewer_employer_id not in affiliated_ids
            ):
                continue
        elif scope == "open_pool" and affiliated_ids:
            continue

        if search_filter:
            haystack = " ".join(
                filter(
                    None,
                    [
                        drv["full_name"],
                        drv["email"],
                        drv["license_number"],
                        *(e.company_name or e.full_name for e in drv_employers),
                    ],
                )
            ).lower()
            if search_filter not in haystack:
                continue

        item = _build_driver_directory_item(
            drv,
            drv_employers,
            sessions_by_driver.get(d_id, []),
            events_by_driver.get(d_id, []),
            checks_by_driver.get(d_id, []),
            med_snapshot=med_by_driver.get(d_id),
        )

        if grade_filter and item.grade != grade_filter:
            continue
        if min_score is not None and (
            item.safety_score is None or item.safety_score < min_score
        ):
            continue
        if min_experience is not None and item.years_experience < min_experience:
            continue
        if min_identity_match is not None and (
            item.identity_match_pct is None
            or item.identity_match_pct < min_identity_match
        ):
            continue

        directory.append(item)

    return directory


@router.post(
    "/drivers/{driver_id}/claim",
    response_model=DriverDirectoryItem,
)
def claim_driver_for_employer(
    driver_id: int,
    employer_id: int = Depends(_require_employer_id),
) -> DriverDirectoryItem:
    """Attach a driver to the signed-in employer's fleet."""
    with get_connection() as conn:
        _require_driver(conn, driver_id)
        link_driver_employer(
            conn,
            driver_id=driver_id,
            employer_id=employer_id,
            make_primary=False,
            created_at=_utc_now_iso(),
        )
    return get_driver_summary(driver_id).driver


@router.delete(
    "/drivers/{driver_id}/claim",
    response_model=DriverDirectoryItem,
)
def release_driver_from_employer(
    driver_id: int,
    employer_id: int = Depends(_require_employer_id),
) -> DriverDirectoryItem:
    """Release a driver from the signed-in employer's fleet."""
    with get_connection() as conn:
        _require_driver(conn, driver_id)
        unlink_driver_employer(conn, driver_id=driver_id, employer_id=employer_id)
    return get_driver_summary(driver_id).driver


@router.get(
    "/drivers/{driver_id}/photo",
    dependencies=[Depends(_verify_employer_role)],
)
def get_driver_photo(driver_id: int) -> Response:
    """Serve raw JPEG/PNG bytes for a driver's registered profile photo."""
    with get_connection() as conn:
        drv = _require_driver(conn, driver_id)
    if not drv["profile_image"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Driver does not have a profile photo.",
        )
    raw_bytes, media_type = decode_profile_image(drv["profile_image"])
    return Response(content=raw_bytes, media_type=media_type)


@router.get(
    "/drivers/{driver_id}/summary",
    response_model=DriverSummaryResponse,
    dependencies=[Depends(_verify_employer_role)],
)
def get_driver_summary(driver_id: int) -> DriverSummaryResponse:
    """Return full COMPLETED-only safety and identity summary for one driver."""
    with get_connection() as conn:
        drv = _require_driver(conn, driver_id)
        drv_employers = fetch_driver_employers_map(conn, [driver_id]).get(driver_id, [])
        med_snap = fetch_medical_snapshots(conn, [driver_id]).get(driver_id)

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
                   e.ear, e.head_pose, e.confidence, e.alert, e.duration_sec,
                   e.latitude, e.longitude, e.speed_kmh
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
        s_gps = compute_gps_metrics(s_ev)
        dist_val = float(s["distance_km"]) if s["distance_km"] is not None else float(s_gps["distance_km"] or 0.0)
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
                distance_km=dist_val,
                avg_speed_kmh=s["avg_speed_kmh"] if s["avg_speed_kmh"] is not None else s_gps["avg_speed_kmh"],
                max_speed_kmh=s["max_speed_kmh"] if s["max_speed_kmh"] is not None else s_gps["max_speed_kmh"],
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

    driver_item = _build_driver_directory_item(
        drv, drv_employers, d_sessions, d_events, d_checks, med_snapshot=med_snap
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
    "/drivers/{driver_id}/medical",
    response_model=EmployerMedicalSummaryOut,
    dependencies=[Depends(_verify_employer_role)],
)
def get_driver_medical_evaluation(
    driver_id: int, limit: int = Query(default=20, ge=1, le=100)
) -> EmployerMedicalSummaryOut:
    """Return employer-safe medical clearance, vitals trend, and completed incapacitation count."""
    with get_connection() as conn:
        _require_driver(conn, driver_id)
        incap_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM telemetry_events e
            INNER JOIN sessions s ON s.id = e.session_id
            WHERE e.driver_id = ? AND s.status = 'COMPLETED' AND e.behavior = 'Incapacitation'
            """,
            (driver_id,),
        ).fetchone()
        incap_count = int(incap_row["cnt"]) if incap_row is not None else 0
        return build_employer_medical_summary(
            conn, driver_id, incapacitation_alerts=incap_count, limit=limit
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
                   e.ear, e.head_pose, e.confidence, e.alert, e.duration_sec,
                   e.latitude, e.longitude, e.speed_kmh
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
                latitude=r["latitude"],
                longitude=r["longitude"],
                speed_kmh=r["speed_kmh"],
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
