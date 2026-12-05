"""Authentication, driver/employer signup, and SFace 128-D face verification routes."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

from fastapi import APIRouter, HTTPException, status

from app.config import SFACE_COSINE_THRESHOLD
from app.database import get_connection
from app.schemas import (
    DriverSignupRequest,
    EmployerSignupRequest,
    FaceVerifyRequest,
    FaceVerifyResponse,
    LoginRequest,
    UserPublic,
)
from app.security import (
    deserialize_embedding,
    hash_password,
    serialize_embedding,
    verify_face_embedding,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _row_to_user_public(row: sqlite3.Row) -> UserPublic:
    return UserPublic(
        id=row["id"],
        email=row["email"],
        role=row["role"],
        full_name=row["full_name"],
        company_name=row["company_name"],
        license_number=row["license_number"],
        years_experience=row["years_experience"],
        has_face_enrolled=bool(row["face_embedding"]),
        created_at=row["created_at"],
    )


@router.post("/driver/signup", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def driver_signup(payload: DriverSignupRequest) -> UserPublic:
    """Register a new driver with scrypt password hash and 128-D SFace embedding."""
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

        cursor = conn.execute(
            """
            INSERT INTO users (
                email, password_hash, role, full_name, company_name,
                license_number, years_experience, face_embedding, created_at
            )
            VALUES (?, ?, 'driver', ?, NULL, ?, ?, ?, ?)
            """,
            (
                email,
                password_hash,
                payload.full_name,
                payload.license_number,
                payload.years_experience,
                embedding_json,
                created_at,
            ),
        )
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

    return _row_to_user_public(row)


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
                license_number, years_experience, face_embedding, created_at
            )
            VALUES (?, ?, 'employer', ?, ?, NULL, 0, NULL, ?)
            """,
            (email, password_hash, payload.full_name, payload.company_name, created_at),
        )
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

    return _row_to_user_public(row)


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

    return _row_to_user_public(row)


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
