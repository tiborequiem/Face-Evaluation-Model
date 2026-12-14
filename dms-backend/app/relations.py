"""Shared helpers for driver-employer affiliations and profile enrichment."""

from __future__ import annotations

from collections import defaultdict
import sqlite3
from typing import Optional

from fastapi import HTTPException, status

from app.schemas import EmployerSummary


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
