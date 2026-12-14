"""Shared helpers for driver-employer affiliations and profile enrichment."""

from __future__ import annotations

from collections import defaultdict
import sqlite3
from typing import Any, Optional

from fastapi import HTTPException, status

from app.medical import (
    classify_bp,
    classify_glucose,
    compute_overall_medical_status,
    decode_reasons_json,
)
from app.schemas import (
    EmployerMedicalSummaryOut,
    EmployerSummary,
    MedicalProfileOut,
    PreShiftHealthCheckOut,
)


def employer_display_name(row: sqlite3.Row) -> str:
    """Return company_name when set, otherwise the employer's full_name."""
    comp = row["company_name"]
    if comp and str(comp).strip():
        return str(comp).strip()
    return str(row["full_name"])


def require_employer_row(conn: sqlite3.Connection, employer_id: int) -> sqlite3.Row:
    """Fetch an employer user row or raise 404/400."""
    row = conn.execute(
        "SELECT id, role, full_name, company_name, email FROM users WHERE id = ?",
        (employer_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Employer {employer_id} not found.",
        )
    if row["role"] != "employer":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"User {employer_id} is not an employer account.",
        )
    return row


def fetch_driver_employers_map(
    conn: sqlite3.Connection,
    driver_ids: Optional[list[int]] = None,
) -> dict[int, list[EmployerSummary]]:
    """Load all ACTIVE employer affiliations keyed by driver_id."""
    if driver_ids is not None and not driver_ids:
        return {}

    where_extra = ""
    params: list[object] = []
    if driver_ids is not None:
        placeholders = ",".join("?" for _ in driver_ids)
        where_extra = f"AND de.driver_id IN ({placeholders})"
        params.extend(driver_ids)

    rows = conn.execute(
        f"""
        SELECT de.driver_id,
               emp.id AS employer_id,
               emp.full_name,
               emp.company_name,
               emp.email,
               CASE WHEN drv.employer_id = emp.id THEN 1 ELSE 0 END AS is_primary
        FROM driver_employers de
        INNER JOIN users drv ON drv.id = de.driver_id
        INNER JOIN users emp ON emp.id = de.employer_id
        WHERE de.status = 'ACTIVE' AND emp.role = 'employer'
        {where_extra}
        ORDER BY is_primary DESC, COALESCE(emp.company_name, emp.full_name) ASC, emp.id ASC
        """,
        params,
    ).fetchall()

    grouped: dict[int, list[EmployerSummary]] = defaultdict(list)
    for r in rows:
        grouped[int(r["driver_id"])].append(
            EmployerSummary(
                id=int(r["employer_id"]),
                full_name=r["full_name"],
                company_name=r["company_name"],
                email=r["email"],
                is_primary=bool(r["is_primary"]),
            )
        )
    return grouped


def link_driver_employer(
    conn: sqlite3.Connection,
    *,
    driver_id: int,
    employer_id: int,
    make_primary: bool,
    created_at: str,
) -> None:
    """Attach a driver to an employer in driver_employers and optionally set primary."""
    require_employer_row(conn, employer_id)
    drv = conn.execute(
        "SELECT id, role, employer_id FROM users WHERE id = ?", (driver_id,)
    ).fetchone()
    if drv is None or drv["role"] != "driver":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Driver {driver_id} not found.",
        )

    conn.execute(
        """
        INSERT OR IGNORE INTO driver_employers (driver_id, employer_id, status, created_at)
        VALUES (?, ?, 'ACTIVE', ?)
        """,
        (driver_id, employer_id, created_at),
    )
    conn.execute(
        """
        UPDATE driver_employers
        SET status = 'ACTIVE'
        WHERE driver_id = ? AND employer_id = ?
        """,
        (driver_id, employer_id),
    )
    if make_primary or drv["employer_id"] is None:
        conn.execute(
            "UPDATE users SET employer_id = ? WHERE id = ?",
            (employer_id, driver_id),
        )


def unlink_driver_employer(
    conn: sqlite3.Connection,
    *,
    driver_id: int,
    employer_id: int,
) -> None:
    """Remove an employer affiliation and promote another active link if primary was removed."""
    drv = conn.execute(
        "SELECT id, role, employer_id FROM users WHERE id = ?", (driver_id,)
    ).fetchone()
    if drv is None or drv["role"] != "driver":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Driver {driver_id} not found.",
        )

    conn.execute(
        "DELETE FROM driver_employers WHERE driver_id = ? AND employer_id = ?",
        (driver_id, employer_id),
    )
    if drv["employer_id"] == employer_id:
        next_row = conn.execute(
            """
            SELECT employer_id FROM driver_employers
            WHERE driver_id = ? AND status = 'ACTIVE'
            ORDER BY id ASC
            LIMIT 1
            """,
            (driver_id,),
        ).fetchone()
        next_emp_id = int(next_row["employer_id"]) if next_row is not None else None
        conn.execute(
            "UPDATE users SET employer_id = ? WHERE id = ?",
            (next_emp_id, driver_id),
        )


def row_to_health_check_out(row: sqlite3.Row) -> PreShiftHealthCheckOut:
    """Serialize a pre_shift_health_checks SQLite row into PreShiftHealthCheckOut."""
    sys_bp = int(row["systolic_bp"])
    dia_bp = int(row["diastolic_bp"])
    glu = float(row["blood_glucose_mgdl"]) if row["blood_glucose_mgdl"] is not None else None
    return PreShiftHealthCheckOut(
        id=int(row["id"]),
        driver_id=int(row["driver_id"]),
        session_id=row["session_id"],
        checked_at=str(row["checked_at"]),
        systolic_bp=sys_bp,
        diastolic_bp=dia_bp,
        bp_category=classify_bp(sys_bp, dia_bp),
        blood_glucose_mgdl=glu,
        glucose_category=classify_glucose(glu),
        heart_rate_bpm=int(row["heart_rate_bpm"]) if row["heart_rate_bpm"] is not None else None,
        hours_slept=float(row["hours_slept"]),
        symptom_dizziness=bool(row["symptom_dizziness"]),
        symptom_vision_blur=bool(row["symptom_vision_blur"]),
        symptom_chest_pain=bool(row["symptom_chest_pain"]),
        clearance_status=row["clearance_status"],
        clearance_reasons=decode_reasons_json(row["clearance_reasons"]),
    )


def build_medical_profile_out(
    driver_id: int,
    profile_row: Optional[sqlite3.Row],
    latest_check_row: Optional[sqlite3.Row],
    *,
    include_private_notes: bool = True,
) -> MedicalProfileOut:
    """Build driver MedicalProfileOut with computed status and certificate days."""
    summary = compute_overall_medical_status(profile_row, latest_check_row)
    if profile_row is None:
        return MedicalProfileOut(
            driver_id=int(driver_id),
            medical_status=summary["medical_status"],
            monitored_conditions=[],
        )
    return MedicalProfileOut(
        driver_id=int(driver_id),
        has_hypertension=bool(profile_row["has_hypertension"]),
        has_diabetes=bool(profile_row["has_diabetes"]),
        has_sleep_apnea=bool(profile_row["has_sleep_apnea"]),
        has_vision_correction=bool(profile_row["has_vision_correction"]),
        sedating_medication=bool(profile_row["sedating_medication"]),
        medical_cert_expiry=summary["medical_cert_expiry"],
        medical_cert_days_remaining=summary["medical_cert_days_remaining"],
        resting_systolic=(
            int(profile_row["resting_systolic"])
            if profile_row["resting_systolic"] is not None
            else None
        ),
        resting_diastolic=(
            int(profile_row["resting_diastolic"])
            if profile_row["resting_diastolic"] is not None
            else None
        ),
        baseline_glucose_mgdl=(
            float(profile_row["baseline_glucose_mgdl"])
            if profile_row["baseline_glucose_mgdl"] is not None
            else None
        ),
        driver_notes=profile_row["driver_notes"] if include_private_notes else None,
        medical_status=summary["medical_status"],
        monitored_conditions=summary["monitored_conditions"],
        updated_at=profile_row["updated_at"],
    )


def fetch_medical_snapshots(
    conn: sqlite3.Connection,
    driver_ids: list[int],
) -> dict[int, dict[str, Any]]:
    """Load medical profiles and pre-shift checks per driver without N+1 queries."""
    if not driver_ids:
        return {}
    placeholders = ",".join("?" for _ in driver_ids)
    prof_rows = conn.execute(
        f"SELECT * FROM driver_medical_profiles WHERE driver_id IN ({placeholders})",
        driver_ids,
    ).fetchall()
    prof_map = {int(r["driver_id"]): r for r in prof_rows}

    check_rows = conn.execute(
        f"""
        SELECT * FROM pre_shift_health_checks
        WHERE driver_id IN ({placeholders})
        ORDER BY checked_at DESC, id DESC
        """,
        driver_ids,
    ).fetchall()
    checks_map: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for row in check_rows:
        checks_map[int(row["driver_id"])].append(row)

    out: dict[int, dict[str, Any]] = {}
    for did in driver_ids:
        prof = prof_map.get(did)
        chks = checks_map.get(did, [])
        latest = chks[0] if chks else None
        status_info = compute_overall_medical_status(prof, latest)
        out[did] = {
            "profile": prof,
            "checks": chks,
            "latest_check": latest,
            **status_info,
        }
    return out


def build_employer_medical_summary(
    conn: sqlite3.Connection,
    driver_id: int,
    incapacitation_alerts: int = 0,
    limit: int = 20,
) -> EmployerMedicalSummaryOut:
    """Build employer-facing health clearance summary (excludes private driver_notes)."""
    snap = fetch_medical_snapshots(conn, [driver_id]).get(driver_id, {})
    prof: Optional[sqlite3.Row] = snap.get("profile")
    chks: list[sqlite3.Row] = snap.get("checks", [])[:limit]
    latest_row = snap.get("latest_check")
    return EmployerMedicalSummaryOut(
        driver_id=int(driver_id),
        medical_status=snap.get("medical_status", "UNRECORDED"),
        medical_cert_expiry=snap.get("medical_cert_expiry"),
        medical_cert_days_remaining=snap.get("medical_cert_days_remaining"),
        monitored_conditions=snap.get("monitored_conditions", []),
        resting_systolic=(
            int(prof["resting_systolic"])
            if prof and prof["resting_systolic"] is not None
            else None
        ),
        resting_diastolic=(
            int(prof["resting_diastolic"])
            if prof and prof["resting_diastolic"] is not None
            else None
        ),
        baseline_glucose_mgdl=(
            float(prof["baseline_glucose_mgdl"])
            if prof and prof["baseline_glucose_mgdl"] is not None
            else None
        ),
        incapacitation_alerts=int(incapacitation_alerts),
        latest_check=row_to_health_check_out(latest_row) if latest_row is not None else None,
        recent_checks=[row_to_health_check_out(r) for r in chks],
    )
