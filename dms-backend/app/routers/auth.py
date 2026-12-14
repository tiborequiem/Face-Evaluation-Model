"""Authentication, driver/employer signup, profiles, employer links, and SFace routes."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.config import SFACE_COSINE_THRESHOLD
from app.database import get_connection
from app.medical import evaluate_pre_shift_clearance
from app.relations import (
    build_medical_profile_out,
    fetch_driver_employers_map,
    fetch_medical_snapshots,
    link_driver_employer,
    require_employer_row,
    row_to_health_check_out,
    unlink_driver_employer,
)
from app.schemas import (
    DriverEmployerLinkRequest,
    DriverProfileUpdateRequest,
    DriverSignupRequest,
    EmployerPublic,
    EmployerSignupRequest,
    FaceVerifyRequest,
    FaceVerifyResponse,
    LoginRequest,
    MedicalProfileOut,
    MedicalProfileUpdateRequest,
    PreShiftHealthCheckOut,
    PreShiftHealthCheckRequest,
    UserPublic,
)
from app.security import (
    decode_profile_image,
    deserialize_embedding,
    hash_password,
    serialize_embedding,
    verify_face_embedding,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _row_to_user_public(conn: sqlite3.Connection, row: sqlite3.Row) -> UserPublic:
    employers = []
    employer_name = None
    employer_id = row["employer_id"]
    if row["role"] == "driver":
        emp_map = fetch_driver_employers_map(conn, [int(row["id"])])
        employers = emp_map.get(int(row["id"]), [])
        if employer_id is not None:
            primary = next((e for e in employers if e.id == employer_id), None)
            if primary is not None:
                employer_name = primary.company_name or primary.full_name
        elif employers:
            employer_id = employers[0].id
            employer_name = employers[0].company_name or employers[0].full_name

    profile_img = row["profile_image"]
    return UserPublic(
        id=row["id"],
        email=row["email"],
        role=row["role"],
        full_name=row["full_name"],
        company_name=row["company_name"],
        license_number=row["license_number"],
        years_experience=row["years_experience"],
        has_face_enrolled=bool(row["face_embedding"]),
        employer_id=employer_id,
        employer_name=employer_name,
        employers=employers,
        has_profile_image=bool(profile_img),
        profile_image=profile_img,
        created_at=row["created_at"],
    )


@router.get("/employers", response_model=list[EmployerPublic])
def list_employers() -> list[EmployerPublic]:
    """List all registered employers so drivers can select an employer at signup or later."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT e.id,
                   e.full_name,
                   e.company_name,
                   e.email,
                   COUNT(DISTINCT COALESCE(de.driver_id, d.id)) AS driver_count
            FROM users e
            LEFT JOIN driver_employers de
              ON de.employer_id = e.id AND de.status = 'ACTIVE'
            LEFT JOIN users d
              ON d.role = 'driver' AND d.employer_id = e.id
            WHERE e.role = 'employer'
            GROUP BY e.id, e.full_name, e.company_name, e.email
            ORDER BY COALESCE(NULLIF(TRIM(e.company_name), ''), e.full_name) ASC, e.id ASC
            """
        ).fetchall()

    return [
        EmployerPublic(
            id=int(r["id"]),
            full_name=r["full_name"],
            company_name=r["company_name"],
            email=r["email"],
            driver_count=int(r["driver_count"]),
        )
        for r in rows
    ]


@router.post("/driver/signup", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def driver_signup(payload: DriverSignupRequest) -> UserPublic:
    """Register a new driver with scrypt password hash, 128-D SFace embedding, optional portrait, and optional employer."""
    email = payload.email.strip().lower()
    password_hash = hash_password(payload.password)
    embedding_json = serialize_embedding(payload.face_embedding)
    created_at = _utc_now_iso()

    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        if payload.employer_id is not None:
            require_employer_row(conn, payload.employer_id)

        cursor = conn.execute(
            """
            INSERT INTO users (
                email, password_hash, role, full_name, company_name,
                license_number, years_experience, face_embedding,
                employer_id, profile_image, created_at
            )
            VALUES (?, ?, 'driver', ?, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                email,
                password_hash,
                payload.full_name,
                payload.license_number,
                payload.years_experience,
                embedding_json,
                payload.employer_id,
                payload.profile_image,
                created_at,
            ),
        )
        driver_id = int(cursor.lastrowid)
        if payload.employer_id is not None:
            link_driver_employer(
                conn,
                driver_id=driver_id,
                employer_id=payload.employer_id,
                make_primary=True,
                created_at=created_at,
            )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (driver_id,)).fetchone()
        return _row_to_user_public(conn, row)


@router.post("/employer/signup", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def employer_signup(payload: EmployerSignupRequest) -> UserPublic:
    """Register a new employer portal user with scrypt password hash."""
    email = payload.email.strip().lower()
    password_hash = hash_password(payload.password)
    created_at = _utc_now_iso()

    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        cursor = conn.execute(
            """
            INSERT INTO users (
                email, password_hash, role, full_name, company_name,
                license_number, years_experience, face_embedding,
                employer_id, profile_image, created_at
            )
            VALUES (?, ?, 'employer', ?, ?, NULL, 0, NULL, NULL, NULL, ?)
            """,
            (email, password_hash, payload.full_name, payload.company_name, created_at),
        )
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _row_to_user_public(conn, row)


@router.post("/login", response_model=UserPublic)
def login(payload: LoginRequest) -> UserPublic:
    """Authenticate driver or employer via scrypt and return clean user object."""
    email = payload.email.strip().lower()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()

        if row is None or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        return _row_to_user_public(conn, row)


@router.get("/users/{user_id}", response_model=UserPublic)
def get_user_profile(user_id: int) -> UserPublic:
    """Return a user's public profile including face photo and employer affiliations."""
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User {user_id} not found.",
            )
        return _row_to_user_public(conn, row)


@router.get("/users/{user_id}/photo")
def get_user_photo(user_id: int) -> Response:
    """Serve raw JPEG/PNG bytes for a user's stored profile face photo."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, profile_image FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User {user_id} not found.",
        )
    if not row["profile_image"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User has no profile photo.",
        )
    raw_bytes, media_type = decode_profile_image(row["profile_image"])
    return Response(content=raw_bytes, media_type=media_type)


@router.put("/driver/{driver_id}/profile", response_model=UserPublic)
def update_driver_profile(
    driver_id: int, payload: DriverProfileUpdateRequest
) -> UserPublic:
    """Update a driver's profile metadata and/or face profile photo."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ? AND role = 'driver'", (driver_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Driver {driver_id} not found.",
            )

        updates: list[str] = []
        params: list[object] = []
        if payload.full_name is not None:
            updates.append("full_name = ?")
            params.append(payload.full_name)
        if "license_number" in payload.model_fields_set:
            updates.append("license_number = ?")
            params.append(payload.license_number.strip() if payload.license_number else None)
        if payload.years_experience is not None:
            updates.append("years_experience = ?")
            params.append(payload.years_experience)
        if "profile_image" in payload.model_fields_set:
            updates.append("profile_image = ?")
            params.append(payload.profile_image)

        if updates:
            params.append(driver_id)
            conn.execute(
                f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                params,
            )

        updated = conn.execute("SELECT * FROM users WHERE id = ?", (driver_id,)).fetchone()
        return _row_to_user_public(conn, updated)


@router.post("/driver/{driver_id}/employers", response_model=UserPublic)
def add_driver_employer(
    driver_id: int, payload: DriverEmployerLinkRequest
) -> UserPublic:
    """Associate a driver with an employer (supports switching or multi-employer links)."""
    with get_connection() as conn:
        link_driver_employer(
            conn,
            driver_id=driver_id,
            employer_id=payload.employer_id,
            make_primary=payload.make_primary,
            created_at=_utc_now_iso(),
        )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (driver_id,)).fetchone()
        return _row_to_user_public(conn, updated)


@router.delete("/driver/{driver_id}/employers/{employer_id}", response_model=UserPublic)
def remove_driver_employer(driver_id: int, employer_id: int) -> UserPublic:
    """Remove an employer affiliation from a driver (moves driver to Open Pool if none remain)."""
    with get_connection() as conn:
        unlink_driver_employer(conn, driver_id=driver_id, employer_id=employer_id)
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (driver_id,)).fetchone()
        return _row_to_user_public(conn, updated)


@router.post("/verify-face", response_model=FaceVerifyResponse)
def verify_face(payload: FaceVerifyRequest) -> FaceVerifyResponse:
    """Verify a candidate 128-D SFace embedding against a driver's enrolled embedding."""
    with get_connection() as conn:
        if payload.driver_id is not None:
            row = conn.execute(
                "SELECT id, role, face_embedding FROM users WHERE id = ?",
                (payload.driver_id,),
            ).fetchone()
        else:
            email = payload.email.strip().lower()  # type: ignore[union-attr]
            row = conn.execute(
                "SELECT id, role, face_embedding FROM users WHERE email = ?",
                (email,),
            ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Driver account not found.",
        )
    if row["role"] != "driver":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Face verification is only supported for driver accounts.",
        )
    if not row["face_embedding"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Driver does not have an enrolled face embedding.",
        )

    enrolled = deserialize_embedding(row["face_embedding"])
    verified, score = verify_face_embedding(
        enrolled, payload.face_embedding, threshold=SFACE_COSINE_THRESHOLD
    )

    return FaceVerifyResponse(
        driver_id=row["id"],
        verified=verified,
        cosine_similarity=score,
        threshold=SFACE_COSINE_THRESHOLD,
        checked_at=_utc_now_iso(),
    )


def _require_driver_row(conn: sqlite3.Connection, driver_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT id, role FROM users WHERE id = ?", (driver_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Driver {driver_id} not found.",
        )
    if row["role"] != "driver":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"User {driver_id} is not a driver account.",
        )
    return row


@router.get("/driver/{driver_id}/medical-profile", response_model=MedicalProfileOut)
def get_driver_medical_profile(driver_id: int) -> MedicalProfileOut:
    """Return a driver's stored medical profile, conditions, cert expiry, and status."""
    with get_connection() as conn:
        _require_driver_row(conn, driver_id)
        snap = fetch_medical_snapshots(conn, [driver_id]).get(driver_id, {})
        return build_medical_profile_out(
            driver_id,
            snap.get("profile"),
            snap.get("latest_check"),
            include_private_notes=True,
        )


@router.put("/driver/{driver_id}/medical-profile", response_model=MedicalProfileOut)
def update_driver_medical_profile(
    driver_id: int, payload: MedicalProfileUpdateRequest
) -> MedicalProfileOut:
    """Create or update a driver's chronic health profile and medical certificate expiry."""
    updated_at = _utc_now_iso()
    with get_connection() as conn:
        _require_driver_row(conn, driver_id)
        if (
            payload.resting_systolic is not None
            and payload.resting_diastolic is not None
            and payload.resting_diastolic >= payload.resting_systolic
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="resting_diastolic must be lower than resting_systolic.",
            )
        conn.execute(
            """
            INSERT INTO driver_medical_profiles (
                driver_id, has_hypertension, has_diabetes, has_sleep_apnea,
                has_vision_correction, sedating_medication, medical_cert_expiry,
                resting_systolic, resting_diastolic, baseline_glucose_mgdl,
                driver_notes, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(driver_id) DO UPDATE SET
                has_hypertension = excluded.has_hypertension,
                has_diabetes = excluded.has_diabetes,
                has_sleep_apnea = excluded.has_sleep_apnea,
                has_vision_correction = excluded.has_vision_correction,
                sedating_medication = excluded.sedating_medication,
                medical_cert_expiry = excluded.medical_cert_expiry,
                resting_systolic = excluded.resting_systolic,
                resting_diastolic = excluded.resting_diastolic,
                baseline_glucose_mgdl = excluded.baseline_glucose_mgdl,
                driver_notes = excluded.driver_notes,
                updated_at = excluded.updated_at
            """,
            (
                driver_id,
                int(payload.has_hypertension),
                int(payload.has_diabetes),
                int(payload.has_sleep_apnea),
                int(payload.has_vision_correction),
                int(payload.sedating_medication),
                payload.medical_cert_expiry,
                payload.resting_systolic,
                payload.resting_diastolic,
                payload.baseline_glucose_mgdl,
                payload.driver_notes.strip() if payload.driver_notes else None,
                updated_at,
            ),
        )
        snap = fetch_medical_snapshots(conn, [driver_id]).get(driver_id, {})
        return build_medical_profile_out(
            driver_id,
            snap.get("profile"),
            snap.get("latest_check"),
            include_private_notes=True,
        )


@router.post(
    "/driver/{driver_id}/health-checks",
    response_model=PreShiftHealthCheckOut,
    status_code=status.HTTP_201_CREATED,
)
def submit_pre_shift_health_check(
    driver_id: int, payload: PreShiftHealthCheckRequest
) -> PreShiftHealthCheckOut:
    """Record a pre-shift blood pressure / glucose / sleep check and evaluate clearance."""
    checked_at = _utc_now_iso()
    with get_connection() as conn:
        _require_driver_row(conn, driver_id)
        prof = conn.execute(
            "SELECT * FROM driver_medical_profiles WHERE driver_id = ?",
            (driver_id,),
        ).fetchone()
        eval_res = evaluate_pre_shift_clearance(
            systolic_bp=payload.systolic_bp,
            diastolic_bp=payload.diastolic_bp,
            blood_glucose_mgdl=payload.blood_glucose_mgdl,
            hours_slept=payload.hours_slept,
            heart_rate_bpm=payload.heart_rate_bpm,
            symptom_dizziness=payload.symptom_dizziness,
            symptom_vision_blur=payload.symptom_vision_blur,
            symptom_chest_pain=payload.symptom_chest_pain,
            medical_cert_expiry=prof["medical_cert_expiry"] if prof else None,
            has_diabetes=bool(prof["has_diabetes"]) if prof else False,
            sedating_medication=bool(prof["sedating_medication"]) if prof else False,
        )
        cursor = conn.execute(
            """
            INSERT INTO pre_shift_health_checks (
                driver_id, session_id, checked_at, systolic_bp, diastolic_bp,
                blood_glucose_mgdl, heart_rate_bpm, hours_slept,
                symptom_dizziness, symptom_vision_blur, symptom_chest_pain,
                clearance_status, clearance_reasons
            )
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                driver_id,
                checked_at,
                payload.systolic_bp,
                payload.diastolic_bp,
                payload.blood_glucose_mgdl,
                payload.heart_rate_bpm,
                payload.hours_slept,
                int(payload.symptom_dizziness),
                int(payload.symptom_vision_blur),
                int(payload.symptom_chest_pain),
                eval_res["clearance_status"],
                json.dumps(eval_res["reasons"]),
            ),
        )
        row = conn.execute(
            "SELECT * FROM pre_shift_health_checks WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return row_to_health_check_out(row)


@router.get(
    "/driver/{driver_id}/health-checks",
    response_model=list[PreShiftHealthCheckOut],
)
def list_driver_health_checks(
    driver_id: int, limit: int = Query(default=20, ge=1, le=100)
) -> list[PreShiftHealthCheckOut]:
    """List a driver's recent pre-shift wellness checks (newest first)."""
    with get_connection() as conn:
        _require_driver_row(conn, driver_id)
        rows = conn.execute(
            """
            SELECT * FROM pre_shift_health_checks
            WHERE driver_id = ?
            ORDER BY checked_at DESC, id DESC
            LIMIT ?
            """,
            (driver_id, limit),
        ).fetchall()
    return [row_to_health_check_out(r) for r in rows]
