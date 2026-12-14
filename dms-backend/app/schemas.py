"""Pydantic v2 request and response schemas for the DMS Platform API."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.config import FACE_EMBEDDING_DIM
from app.medical import parse_cert_expiry
from app.scoring import normalize_behavior, parse_timestamp
from app.security import normalize_embedding, normalize_profile_image


def _validate_embedding_list(value: list[float]) -> list[float]:
    if len(value) != FACE_EMBEDDING_DIM:
        raise ValueError(f"face_embedding must contain exactly {FACE_EMBEDDING_DIM} floats.")
    return normalize_embedding(value)


# ---------------------------------------------------------------------------
# Auth & Face Enrollment / Verification
# ---------------------------------------------------------------------------


class EmployerSummary(BaseModel):
    id: int
    full_name: str
    company_name: Optional[str] = None
    email: EmailStr
    is_primary: bool = False


class EmployerPublic(BaseModel):
    id: int
    full_name: str
    company_name: Optional[str] = None
    email: EmailStr
    driver_count: int = 0


class DriverSignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    license_number: Optional[str] = Field(default=None, max_length=64)
    years_experience: int = Field(default=0, ge=0, le=70)
    employer_id: Optional[int] = Field(default=None, ge=1)
    profile_image: Optional[str] = Field(default=None, max_length=400_000)
    face_embedding: list[float] = Field(
        min_length=FACE_EMBEDDING_DIM, max_length=FACE_EMBEDDING_DIM
    )

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("full_name must not be blank.")
        return cleaned

    @field_validator("face_embedding")
    @classmethod
    def validate_face_embedding(cls, v: list[float]) -> list[float]:
        return _validate_embedding_list(v)

    @field_validator("profile_image")
    @classmethod
    def validate_profile_image(cls, v: Optional[str]) -> Optional[str]:
        return normalize_profile_image(v)


class DriverProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    license_number: Optional[str] = Field(default=None, max_length=64)
    years_experience: Optional[int] = Field(default=None, ge=0, le=70)
    profile_image: Optional[str] = Field(default=None, max_length=400_000)

    @field_validator("full_name")
    @classmethod
    def strip_optional_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("full_name must not be blank.")
        return cleaned

    @field_validator("profile_image")
    @classmethod
    def validate_profile_image(cls, v: Optional[str]) -> Optional[str]:
        return normalize_profile_image(v)


class DriverEmployerLinkRequest(BaseModel):
    employer_id: int = Field(ge=1)
    make_primary: bool = True


class EmployerSignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    company_name: Optional[str] = Field(default=None, max_length=120)

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("full_name must not be blank.")
        return cleaned


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserPublic(BaseModel):
    id: int
    email: EmailStr
    role: Literal["driver", "employer"]
    full_name: str
    company_name: Optional[str] = None
    license_number: Optional[str] = None
    years_experience: int = 0
    has_face_enrolled: bool
    employer_id: Optional[int] = None
    employer_name: Optional[str] = None
    employers: list[EmployerSummary] = []
    has_profile_image: bool = False
    profile_image: Optional[str] = None
    created_at: str


class FaceVerifyRequest(BaseModel):
    driver_id: Optional[int] = Field(default=None, ge=1)
    email: Optional[EmailStr] = None
    face_embedding: list[float] = Field(
        min_length=FACE_EMBEDDING_DIM, max_length=FACE_EMBEDDING_DIM
    )

    @field_validator("face_embedding")
    @classmethod
    def validate_face_embedding(cls, v: list[float]) -> list[float]:
        return _validate_embedding_list(v)

    @model_validator(mode="after")
    def require_identifier(self) -> "FaceVerifyRequest":
        if self.driver_id is None and self.email is None:
            raise ValueError("Either driver_id or email must be provided.")
        return self


class FaceVerifyResponse(BaseModel):
    driver_id: int
    verified: bool
    cosine_similarity: float
    threshold: float
    checked_at: str


# ---------------------------------------------------------------------------
# Driving Sessions & Telemetry Ingestion
# ---------------------------------------------------------------------------


class SessionStartRequest(BaseModel):
    driver_id: int = Field(ge=1)
    face_embedding: Optional[list[float]] = Field(
        default=None, min_length=FACE_EMBEDDING_DIM, max_length=FACE_EMBEDDING_DIM
    )
    health_check_id: Optional[int] = Field(default=None, ge=1)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("face_embedding")
    @classmethod
    def validate_optional_embedding(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        if v is None:
            return None
        return _validate_embedding_list(v)


class SessionStartResponse(BaseModel):
    session_id: str
    driver_id: int
    status: Literal["ACTIVE", "COMPLETED"]
    started_at: str
    initial_face_verified: bool
    initial_cosine_similarity: Optional[float] = None


class TelemetryEventIn(BaseModel):
    timestamp: Optional[str] = None
    behavior: str = Field(min_length=1, max_length=64)
    ear: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    head_pose: Optional[str] = Field(default=None, max_length=120)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    alert: bool = False
    duration_sec: float = Field(default=1.0, gt=0.0, le=300.0)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    speed_kmh: Optional[float] = Field(default=None, ge=0.0, le=300.0)

    @field_validator("behavior")
    @classmethod
    def validate_behavior(cls, v: str) -> str:
        return normalize_behavior(v)

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        parsed = parse_timestamp(v)
        return parsed.isoformat(timespec="milliseconds")


class EventBatchRequest(BaseModel):
    events: list[TelemetryEventIn] = Field(min_length=1, max_length=2000)


class EventBatchResponse(BaseModel):
    session_id: str
    ingested_count: int
    total_session_events: int


class IdentityCheckRequest(BaseModel):
    face_embedding: Optional[list[float]] = Field(
        default=None, min_length=FACE_EMBEDDING_DIM, max_length=FACE_EMBEDDING_DIM
    )
    face_detected: bool = True
    checked_at: Optional[str] = None

    @field_validator("face_embedding")
    @classmethod
    def validate_optional_embedding(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        if v is None:
            return None
        return _validate_embedding_list(v)

    @field_validator("checked_at")
    @classmethod
    def validate_checked_at(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return parse_timestamp(v).isoformat(timespec="milliseconds")

    @model_validator(mode="after")
    def require_embedding_when_face_detected(self) -> "IdentityCheckRequest":
        if self.face_detected and self.face_embedding is None:
            raise ValueError("face_embedding is required when face_detected is True.")
        return self


class IdentityCheckResponse(BaseModel):
    id: int
    session_id: str
    driver_id: int
    checked_at: str
    check_type: Literal["pre_drive", "periodic"]
    cosine_similarity: float
    threshold: float
    is_match: bool
    face_detected: bool


class SessionEndRequest(BaseModel):
    ended_at: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("ended_at")
    @classmethod
    def validate_ended_at(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return parse_timestamp(v).isoformat(timespec="milliseconds")


class SessionSummaryOut(BaseModel):
    session_id: str
    driver_id: int
    status: Literal["ACTIVE", "COMPLETED"]
    started_at: str
    ended_at: Optional[str] = None
    initial_face_verified: bool
    initial_cosine_score: Optional[float] = None
    total_events: int
    duration_sec: float
    distance_km: float = 0.0
    avg_speed_kmh: Optional[float] = None
    max_speed_kmh: Optional[float] = None
    safety_score: Optional[float] = None
    grade: Optional[str] = None
    risk_tier: Optional[str] = None
    identity_match_pct: Optional[float] = None
    alert_count: int = 0
    risky_events: int = 0
    safe_pct: Optional[float] = None
    top_violation: Optional[str] = None
    violation_episodes: int = 0


# ---------------------------------------------------------------------------
# Employer Portal (COMPLETED Sessions Only)
# ---------------------------------------------------------------------------


class DriverDirectoryItem(BaseModel):
    driver_id: int
    full_name: str
    email: EmailStr
    license_number: Optional[str] = None
    years_experience: int
    has_face_enrolled: bool
    employer_id: Optional[int] = None
    employer_name: Optional[str] = None
    employers: list[EmployerSummary] = []
    has_profile_image: bool = False
    profile_image: Optional[str] = None
    completed_sessions: int
    total_drive_duration_sec: float
    total_distance_km: float = 0.0
    total_completed_events: int
    safety_score: Optional[float] = None
    grade: Optional[str] = None
    risk_tier: Optional[str] = None
    identity_match_pct: Optional[float] = None
    identity_mismatches: int = 0
    top_violation: Optional[str] = None
    last_completed_at: Optional[str] = None
    medical_status: Literal["FIT", "CAUTION", "HOLD", "EXPIRED", "UNRECORDED"] = "UNRECORDED"
    medical_cert_expiry: Optional[str] = None
    medical_cert_days_remaining: Optional[int] = None
    monitored_conditions: list[str] = []
    latest_bp: Optional[str] = None
    latest_glucose_mgdl: Optional[float] = None
    incapacitation_alerts: int = 0


# ---------------------------------------------------------------------------
# Driver Medical Profiles & Pre-Shift Health Clearance
# ---------------------------------------------------------------------------


class MedicalProfileUpdateRequest(BaseModel):
    has_hypertension: bool = False
    has_diabetes: bool = False
    has_sleep_apnea: bool = False
    has_vision_correction: bool = False
    sedating_medication: bool = False
    medical_cert_expiry: Optional[str] = Field(default=None, max_length=32)
    resting_systolic: Optional[int] = Field(default=None, ge=60, le=260)
    resting_diastolic: Optional[int] = Field(default=None, ge=40, le=160)
    baseline_glucose_mgdl: Optional[float] = Field(default=None, ge=20.0, le=600.0)
    driver_notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("medical_cert_expiry")
    @classmethod
    def validate_cert_expiry(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        iso_date, _, _ = parse_cert_expiry(v)
        return iso_date


class MedicalProfileOut(BaseModel):
    driver_id: int
    has_hypertension: bool = False
    has_diabetes: bool = False
    has_sleep_apnea: bool = False
    has_vision_correction: bool = False
    sedating_medication: bool = False
    medical_cert_expiry: Optional[str] = None
    medical_cert_days_remaining: Optional[int] = None
    resting_systolic: Optional[int] = None
    resting_diastolic: Optional[int] = None
    baseline_glucose_mgdl: Optional[float] = None
    driver_notes: Optional[str] = None
    medical_status: Literal["FIT", "CAUTION", "HOLD", "EXPIRED", "UNRECORDED"] = "UNRECORDED"
    monitored_conditions: list[str] = []
    updated_at: Optional[str] = None


class PreShiftHealthCheckRequest(BaseModel):
    systolic_bp: int = Field(ge=60, le=260)
    diastolic_bp: int = Field(ge=40, le=160)
    blood_glucose_mgdl: Optional[float] = Field(default=None, ge=20.0, le=600.0)
    heart_rate_bpm: Optional[int] = Field(default=None, ge=35, le=220)
    hours_slept: float = Field(ge=0.0, le=24.0)
    symptom_dizziness: bool = False
    symptom_vision_blur: bool = False
    symptom_chest_pain: bool = False

    @model_validator(mode="after")
    def validate_bp_order(self) -> "PreShiftHealthCheckRequest":
        if self.diastolic_bp >= self.systolic_bp:
            raise ValueError("diastolic_bp must be lower than systolic_bp.")
        return self


class PreShiftHealthCheckOut(BaseModel):
    id: int
    driver_id: int
    session_id: Optional[str] = None
    checked_at: str
    systolic_bp: int
    diastolic_bp: int
    bp_category: str
    blood_glucose_mgdl: Optional[float] = None
    glucose_category: str
    heart_rate_bpm: Optional[int] = None
    hours_slept: float
    symptom_dizziness: bool = False
    symptom_vision_blur: bool = False
    symptom_chest_pain: bool = False
    clearance_status: Literal["FIT", "CAUTION", "HOLD"]
    clearance_reasons: list[str] = []


class EmployerMedicalSummaryOut(BaseModel):
    driver_id: int
    medical_status: Literal["FIT", "CAUTION", "HOLD", "EXPIRED", "UNRECORDED"] = "UNRECORDED"
    medical_cert_expiry: Optional[str] = None
    medical_cert_days_remaining: Optional[int] = None
    monitored_conditions: list[str] = []
    resting_systolic: Optional[int] = None
    resting_diastolic: Optional[int] = None
    baseline_glucose_mgdl: Optional[float] = None
    incapacitation_alerts: int = 0
    latest_check: Optional[PreShiftHealthCheckOut] = None
    recent_checks: list[PreShiftHealthCheckOut] = []


class ViolationBreakdownItem(BaseModel):
    behavior: str
    violation: str
    severity: str
    episodes: int
    duration_sec: float
    score_deduction: float


class IdentitySummaryOut(BaseModel):
    total_checks: int
    passed_checks: int
    failed_checks: int
    identity_match_pct: Optional[float] = None
    mean_cosine_similarity: Optional[float] = None


class DriverSummaryResponse(BaseModel):
    driver: DriverDirectoryItem
    score_breakdown: list[ViolationBreakdownItem]
    behavior_counts: dict[str, int]
    identity_summary: IdentitySummaryOut
    completed_sessions: list[SessionSummaryOut]
    identity_checks: list[IdentityCheckResponse] = []


class TelemetryEventOut(BaseModel):
    id: int
    session_id: str
    driver_id: int
    timestamp: str
    behavior: str
    ear: Optional[float] = None
    head_pose: Optional[str] = None
    confidence: Optional[float] = None
    alert: bool
    duration_sec: float
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    speed_kmh: Optional[float] = None


class CompletedEventsResponse(BaseModel):
    driver_id: int
    session_id: Optional[str] = None
    total: int
    items: list[TelemetryEventOut]


class CompletedIdentityChecksResponse(BaseModel):
    driver_id: int
    session_id: Optional[str] = None
    total: int
    passed_count: int
    failed_count: int
    identity_match_pct: Optional[float] = None
    items: list[IdentityCheckResponse]
