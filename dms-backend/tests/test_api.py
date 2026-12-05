"""End-to-end API, scoring, face match, seeder, and privacy boundary tests."""

from __future__ import annotations

import math
from pathlib import Path
import random
import sys

from fastapi.testclient import TestClient
import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import FACE_EMBEDDING_DIM, SFACE_COSINE_THRESHOLD
from app.database import get_connection, init_db
from app.main import create_app
from app.scoring import compute_safety_metrics
from app.security import cosine_similarity, hash_password, verify_password
from scripts.seed_db import seed_database


def _make_unit_vector(seed: int) -> list[float]:
    rng = random.Random(seed)
    vec = [rng.gauss(0.0, 1.0) for _ in range(FACE_EMBEDDING_DIM)]
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec]


def _orthogonal_vector(base: list[float]) -> list[float]:
    """Create a 128-D vector nearly orthogonal (cosine ~ 0.0) to `base`."""
    candidate = [(-base[i + 1] if i % 2 == 0 else base[i - 1]) for i in range(len(base))]
    # Gram-Schmidt orthogonalization against base
    dot = sum(a * b for a, b in zip(base, candidate))
    orth = [c - dot * b for c, b in zip(candidate, base)]
    norm = math.sqrt(sum(x * x for x in orth))
    return [x / norm for x in orth]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_dms.db"
    monkeypatch.setenv("DMS_DB_PATH", str(db_file))
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Health & Security Unit Tests
# ---------------------------------------------------------------------------


def test_healthcheck_and_wal_mode(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "sqlite"
    assert body["journal_mode"] == "wal"
    assert body["sface_cosine_threshold"] == pytest.approx(SFACE_COSINE_THRESHOLD)


def test_scrypt_password_hash_unique_salts() -> None:
    h1 = hash_password("Secret123!")
    h2 = hash_password("Secret123!")
    assert h1 != h2
    assert h1.startswith("scrypt$")
    assert verify_password("Secret123!", h1)
    assert verify_password("Secret123!", h2)
    assert not verify_password("WrongPass!", h1)


def test_cosine_similarity_l2_normalization() -> None:
    base = _make_unit_vector(7)
    scaled = [x * 17.5 for x in base]
    assert cosine_similarity(base, scaled) == pytest.approx(1.0, abs=1e-6)

    orth = _orthogonal_vector(base)
    assert abs(cosine_similarity(base, orth)) < 1e-6


# ---------------------------------------------------------------------------
# Auth & Face Verification Tests
# ---------------------------------------------------------------------------


def test_auth_signup_login_and_face_verify(client: TestClient) -> None:
    emb = _make_unit_vector(42)
    impostor = _orthogonal_vector(emb)

    # Invalid embedding dimension
    bad_resp = client.post(
        "/api/auth/driver/signup",
        json={
            "email": "bad@example.com",
            "password": "Password123!",
            "full_name": "Bad Vector",
            "face_embedding": [0.1, 0.2, 0.3],
        },
    )
    assert bad_resp.status_code == 422

    # Zero-norm embedding
    zero_resp = client.post(
        "/api/auth/driver/signup",
        json={
            "email": "zero@example.com",
            "password": "Password123!",
            "full_name": "Zero Vector",
            "face_embedding": [0.0] * FACE_EMBEDDING_DIM,
        },
    )
    assert zero_resp.status_code == 422

    # Driver signup
    drv_resp = client.post(
        "/api/auth/driver/signup",
        json={
            "email": "Alice.Driver@Example.com",
            "password": "DriverPassword1!",
            "full_name": "Alice Mercer",
            "license_number": "CDL-A-1001",
            "years_experience": 4,
            "face_embedding": [x * 3.0 for x in emb],
        },
    )
    assert drv_resp.status_code == 201
    drv = drv_resp.json()
    assert drv["email"] == "alice.driver@example.com"
    assert drv["role"] == "driver"
    assert drv["has_face_enrolled"] is True
    assert "password_hash" not in drv
    assert "face_embedding" not in drv

    # Duplicate email conflict
    dup_resp = client.post(
        "/api/auth/driver/signup",
        json={
            "email": "alice.driver@example.com",
            "password": "DriverPassword1!",
            "full_name": "Alice Duplicate",
            "face_embedding": emb,
        },
    )
    assert dup_resp.status_code == 409

    # Employer signup
    emp_resp = client.post(
        "/api/auth/employer/signup",
        json={
            "email": "hiring@acme.io",
            "password": "EmployerPassword1!",
            "full_name": "Bob Recruiter",
            "company_name": "Acme Logistics",
        },
    )
    assert emp_resp.status_code == 201
    emp = emp_resp.json()
    assert emp["role"] == "employer"
    assert emp["has_face_enrolled"] is False
    assert emp["company_name"] == "Acme Logistics"

    # Login success & failure
    login_ok = client.post(
        "/api/auth/login",
        json={"email": "alice.driver@example.com", "password": "DriverPassword1!"},
    )
    assert login_ok.status_code == 200
    assert login_ok.json()["id"] == drv["id"]

    login_bad = client.post(
        "/api/auth/login",
        json={"email": "alice.driver@example.com", "password": "WrongPassword"},
    )
    assert login_bad.status_code == 401

    # Face verify: genuine vs impostor
    verify_ok = client.post(
        "/api/auth/verify-face",
        json={"driver_id": drv["id"], "face_embedding": emb},
    )
    assert verify_ok.status_code == 200
    assert verify_ok.json()["verified"] is True
    assert verify_ok.json()["cosine_similarity"] == pytest.approx(1.0, abs=1e-5)

    verify_fail = client.post(
        "/api/auth/verify-face",
        json={"email": "alice.driver@example.com", "face_embedding": impostor},
    )
    assert verify_fail.status_code == 200
    assert verify_fail.json()["verified"] is False
    assert verify_fail.json()["cosine_similarity"] < SFACE_COSINE_THRESHOLD


# ---------------------------------------------------------------------------
# Scoring Determinism Tests
# ---------------------------------------------------------------------------


def test_deterministic_scoring_engine() -> None:
    clean_events = [
        {
            "session_id": "s1",
            "timestamp": f"2026-12-01T10:00:{i:02d}.000+00:00",
            "behavior": "Normal",
            "alert": False,
            "duration_sec": 2.0,
        }
        for i in range(10)
    ]
    clean_res = compute_safety_metrics(clean_events)
    assert clean_res["safety_score"] == 100.0
    assert clean_res["grade"] == "A"
    assert clean_res["risk_tier"] == "Safe"
    assert clean_res["violation_episodes"] == 0

    risky_events = [
        # 1 Drowsy episode (3 events * 2s = 6s) -> (1*2.5 + 6*0.25)/0.5 = 8.0 deduction
        {
            "session_id": "s2",
            "timestamp": "2026-12-01T10:00:00.000+00:00",
            "behavior": "Drowsy",
            "alert": True,
            "duration_sec": 2.0,
        },
        {
            "session_id": "s2",
            "timestamp": "2026-12-01T10:00:02.000+00:00",
            "behavior": "Drowsy",
            "alert": True,
            "duration_sec": 2.0,
        },
        {
            "session_id": "s2",
            "timestamp": "2026-12-01T10:00:04.000+00:00",
            "behavior": "Drowsy",
            "alert": True,
            "duration_sec": 2.0,
        },
        # 1 Using Phone episode (2 events * 2s = 4s) -> (1*2.0 + 4*0.18)/0.5 = 5.4 deduction
        {
            "session_id": "s2",
            "timestamp": "2026-12-01T10:00:10.000+00:00",
            "behavior": "Using Phone",
            "alert": True,
            "duration_sec": 2.0,
        },
        {
            "session_id": "s2",
            "timestamp": "2026-12-01T10:00:12.000+00:00",
            "behavior": "Using Phone",
            "alert": True,
            "duration_sec": 2.0,
        },
    ]
    risky_res = compute_safety_metrics(risky_events)
    assert risky_res["total_deduction"] == pytest.approx(13.4, abs=1e-6)
    assert risky_res["safety_score"] == pytest.approx(86.6, abs=1e-6)
    assert risky_res["grade"] == "B"
    assert risky_res["risk_tier"] == "Guarded"
    assert risky_res["violation_episodes"] == 2
    assert risky_res["breakdown"][0]["behavior"] == "Drowsy"


# ---------------------------------------------------------------------------
# Session Lifecycle & Strict Privacy Boundary Tests
# ---------------------------------------------------------------------------


def test_session_lifecycle_and_strict_employer_privacy(client: TestClient) -> None:
    emb = _make_unit_vector(99)
    impostor = _orthogonal_vector(emb)

    drv = client.post(
        "/api/auth/driver/signup",
        json={
            "email": "driver.privacy@example.com",
            "password": "Password123!",
            "full_name": "Privacy Driver",
            "license_number": "CDL-PRIV-01",
            "years_experience": 5,
            "face_embedding": emb,
        },
    ).json()
    emp = client.post(
        "/api/auth/employer/signup",
        json={
            "email": "employer.privacy@example.com",
            "password": "Password123!",
            "full_name": "Employer User",
            "company_name": "SafeFleet",
        },
    ).json()
    driver_id = drv["id"]
    employer_headers = {"X-User-Id": str(emp["id"])}

    # Driver role cannot access employer endpoints when X-User-Id is sent
    forbidden_resp = client.get(
        "/api/employer/drivers", headers={"X-User-Id": str(driver_id)}
    )
    assert forbidden_resp.status_code == 403

    # Pre-drive impostor rejected
    impostor_start = client.post(
        "/api/sessions/start",
        json={"driver_id": driver_id, "face_embedding": impostor},
    )
    assert impostor_start.status_code == 403

    # Start Session 1 (will be COMPLETED)
    s1 = client.post(
        "/api/sessions/start",
        json={"driver_id": driver_id, "face_embedding": emb},
    )
    assert s1.status_code == 201
    s1_id = s1.json()["session_id"]
    assert s1.json()["status"] == "ACTIVE"
    assert s1.json()["initial_face_verified"] is True

    # While Session 1 is ACTIVE, employer directory shows 0 completed sessions & no scores
    dir_while_active = client.get("/api/employer/drivers", headers=employer_headers)
    assert dir_while_active.status_code == 200
    assert len(dir_while_active.json()) == 1
    assert dir_while_active.json()[0]["completed_sessions"] == 0
    assert dir_while_active.json()[0]["safety_score"] is None
    assert dir_while_active.json()[0]["identity_match_pct"] is None

    # Ingest Normal telemetry into Session 1 + 1 passing periodic check
    batch1 = client.post(
        f"/api/sessions/{s1_id}/events",
        json={
            "events": [
                {
                    "timestamp": f"2026-12-05T12:00:{i:02d}.000+00:00",
                    "behavior": "Normal",
                    "ear": 0.31,
                    "head_pose": "P:0.5|Y:-1.2|R:0.2",
                    "confidence": 0.96,
                    "alert": False,
                    "duration_sec": 3.0,
                }
                for i in range(0, 30, 3)
            ]
        },
    )
    assert batch1.status_code == 201
    assert batch1.json()["ingested_count"] == 10

    chk1 = client.post(
        f"/api/sessions/{s1_id}/identity-check",
        json={"face_embedding": emb, "face_detected": True},
    )
    assert chk1.status_code == 201
    assert chk1.json()["is_match"] is True

    # End Session 1 -> COMPLETED
    end1 = client.post(f"/api/sessions/{s1_id}/end", json={})
    assert end1.status_code == 200
    end1_data = end1.json()
    assert end1_data["status"] == "COMPLETED"
    assert end1_data["safety_score"] == 100.0
    assert end1_data["grade"] == "A"
    assert end1_data["identity_match_pct"] == 100.0

    # Mutating COMPLETED session is rejected with 409 Conflict
    assert (
        client.post(
            f"/api/sessions/{s1_id}/events",
            json={"events": [{"behavior": "Normal"}]},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/sessions/{s1_id}/identity-check",
            json={"face_embedding": emb},
        ).status_code
        == 409
    )
    assert client.post(f"/api/sessions/{s1_id}/end").status_code == 409

    # Start Session 2 (REMAINS ACTIVE) with severe violations & failed identity checks
    s2 = client.post(
        "/api/sessions/start",
        json={"driver_id": driver_id, "face_embedding": emb},
    )
    assert s2.status_code == 201
    s2_id = s2.json()["session_id"]

    client.post(
        f"/api/sessions/{s2_id}/events",
        json={
            "events": [
                {
                    "timestamp": f"2026-12-05T13:00:{i:02d}.000+00:00",
                    "behavior": "Using Phone",
                    "ear": 0.25,
                    "head_pose": "P:18.0|Y:12.0|R:2.0",
                    "confidence": 0.92,
                    "alert": True,
                    "duration_sec": 3.0,
                }
                for i in range(0, 15, 3)
            ]
        },
    )
    # Impostor periodic check + missing face periodic check in ACTIVE session
    fail_chk = client.post(
        f"/api/sessions/{s2_id}/identity-check",
        json={"face_embedding": impostor, "face_detected": True},
    )
    assert fail_chk.status_code == 201
    assert fail_chk.json()["is_match"] is False

    noface_chk = client.post(
        f"/api/sessions/{s2_id}/identity-check",
        json={"face_detected": False},
    )
    assert noface_chk.status_code == 201
    assert noface_chk.json()["is_match"] is False
    assert noface_chk.json()["face_detected"] is False

    # STRICT PRIVACY CHECKS: Employer endpoints MUST NOT see Session 2 at all!
    emp_dir = client.get("/api/employer/drivers", headers=employer_headers).json()
    assert len(emp_dir) == 1
    assert emp_dir[0]["completed_sessions"] == 1
    assert emp_dir[0]["total_completed_events"] == 10
    assert emp_dir[0]["safety_score"] == 100.0
    assert emp_dir[0]["grade"] == "A"
    assert emp_dir[0]["identity_match_pct"] == 100.0

    emp_summary = client.get(
        f"/api/employer/drivers/{driver_id}/summary", headers=employer_headers
    )
    assert emp_summary.status_code == 200
    summary_body = emp_summary.json()
    assert len(summary_body["completed_sessions"]) == 1
    assert summary_body["completed_sessions"][0]["session_id"] == s1_id
    assert "Using Phone" not in summary_body["behavior_counts"]
    assert summary_body["identity_summary"]["total_checks"] == 2  # pre_drive + 1 periodic
    assert summary_body["identity_summary"]["failed_checks"] == 0

    emp_events = client.get(
        f"/api/employer/drivers/{driver_id}/events", headers=employer_headers
    ).json()
    assert emp_events["total"] == 10
    assert all(ev["session_id"] == s1_id for ev in emp_events["items"])
    assert all(ev["behavior"] == "Normal" for ev in emp_events["items"])

    emp_checks = client.get(
        f"/api/employer/drivers/{driver_id}/identity-checks", headers=employer_headers
    ).json()
    assert emp_checks["total"] == 2
    assert emp_checks["failed_count"] == 0
    assert all(chk["session_id"] == s1_id for chk in emp_checks["items"])

    # Direct access to ACTIVE session via employer routes returns 404
    assert (
        client.get(
            f"/api/employer/drivers/{driver_id}/events?session_id={s2_id}",
            headers=employer_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/employer/drivers/{driver_id}/identity-checks?session_id={s2_id}",
            headers=employer_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/employer/sessions/{s2_id}/events",
            headers=employer_headers,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/employer/sessions/{s2_id}/identity-checks",
            headers=employer_headers,
        ).status_code
        == 404
    )


# ---------------------------------------------------------------------------
# Seeder Idempotency & Realistic Multi-Driver Data Tests
# ---------------------------------------------------------------------------


def test_seeder_idempotency_and_privacy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "seeded_dms.db"
    monkeypatch.setenv("DMS_DB_PATH", str(db_file))

    first_stats = seed_database(db_path=db_file, reset=True)
    assert first_stats["created_users"] == 7  # 2 employers + 5 drivers
    assert first_stats["created_sessions"] == 13  # 12 completed + 1 active

    # Second run without reset must be a no-op (idempotent)
    second_stats = seed_database(db_path=db_file, reset=False)
    assert second_stats == {
        "created_users": 0,
        "created_sessions": 0,
        "created_events": 0,
        "created_checks": 0,
    }

    init_db(db_file)
    app = create_app()
    with TestClient(app) as seeded_client:
        drivers = seeded_client.get("/api/employer/drivers").json()
        assert len(drivers) == 5

        grades = {d["full_name"]: d["grade"] for d in drivers}
        assert grades["Marcus Vance"] == "A"
        assert grades["Elena Rostova"] == "B"
        assert grades["Devon Brooks"] == "C"
        assert grades["Tariq Al-Mansoor"] == "D"
        assert grades["Chloe Park"] == "A"

        # Chloe Park has 1 COMPLETED + 1 ACTIVE session; employer only sees the 1 COMPLETED
        chloe = next(d for d in drivers if d["full_name"] == "Chloe Park")
        assert chloe["completed_sessions"] == 1
        assert (
            seeded_client.get(
                "/api/employer/sessions/seed_sess_chloe_active_02/events"
            ).status_code
            == 404
        )
