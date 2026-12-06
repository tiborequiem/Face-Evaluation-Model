"""Unit and backend integration tests for the DMS Driver Desktop Client."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import time
from typing import Iterator

import httpx
import numpy as np
import pytest

DRIVER_APP_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = DRIVER_APP_ROOT.parent
BACKEND_ROOT = REPO_ROOT / "dms-backend"

if str(DRIVER_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(DRIVER_APP_ROOT))

from app.api_client import DriverApiClient
from app.config import FACE_EMBEDDING_DIM, SFACE_COSINE_THRESHOLD, SFACE_MODEL_PATH, YUNET_MODEL_PATH
from app.dms_engine import DMSEngine, calculate_ear, classify_head_pose_label
from app.face_biometrics import (
    FaceBiometrics,
    average_embeddings,
    cosine_similarity,
    normalize_embedding,
)


@dataclass
class _MockLandmark:
    x: float
    y: float
    z: float = 0.0


def _make_unit_vector(seed: int) -> list[float]:
    rng = random.Random(seed)
    vec = [rng.gauss(0.0, 1.0) for _ in range(FACE_EMBEDDING_DIM)]
    return normalize_embedding(vec)


def _orthogonal_vector(base: list[float]) -> list[float]:
    cand = [(-base[i + 1] if i % 2 == 0 else base[i - 1]) for i in range(len(base))]
    dot = sum(a * b for a, b in zip(base, cand))
    orth = [c - dot * b for c, b in zip(cand, base)]
    return normalize_embedding(orth)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ---------------------------------------------------------------------------
# 1. EAR Math & Head Pose Classification Tests
# ---------------------------------------------------------------------------


def test_ear_open_vs_closed_eyes() -> None:
    # Build 468-slot landmark array; populate RIGHT_EYE_INDICES = [33, 160, 158, 133, 153, 144]
    lms = [_MockLandmark(0.0, 0.0) for _ in range(468)]
    indices = [33, 160, 158, 133, 153, 144]

    # Open eye: wide vertical separation vs horizontal width
    open_coords = [
        (0.20, 0.50),  # P1 left corner
        (0.25, 0.44),  # P2 top1
        (0.30, 0.44),  # P3 top2
        (0.35, 0.50),  # P4 right corner
        (0.30, 0.56),  # P5 bot2
        (0.25, 0.56),  # P6 bot1
    ]
    for idx, (x, y) in zip(indices, open_coords):
        lms[idx] = _MockLandmark(x, y)
    open_ear, _ = calculate_ear(lms, indices, width=640, height=480)
    assert open_ear > 0.25

    # Closed eye: narrow vertical gap
    closed_coords = [
        (0.20, 0.50),
        (0.25, 0.49),
        (0.30, 0.49),
        (0.35, 0.50),
        (0.30, 0.51),
        (0.25, 0.51),
    ]
    for idx, (x, y) in zip(indices, closed_coords):
        lms[idx] = _MockLandmark(x, y)
    closed_ear, _ = calculate_ear(lms, indices, width=640, height=480)
    assert closed_ear < 0.18


def test_head_pose_label_mapping() -> None:
    assert classify_head_pose_label(None) == "Unavailable"
    assert classify_head_pose_label((2.0, -3.0, 1.0)) == "Forward"
    assert classify_head_pose_label((1.0, -22.0, 0.0)) == "Left"
    assert classify_head_pose_label((1.0, 24.0, 0.0)) == "Right"
    assert classify_head_pose_label((16.0, 2.0, 0.0)) == "Down"
    assert classify_head_pose_label((18.0, 20.0, 0.0)) == "Down/Side"


# ---------------------------------------------------------------------------
# 2. FaceBiometrics Normalization, Averaging & ONNX Loading Tests
# ---------------------------------------------------------------------------


def test_face_embedding_normalization_and_averaging() -> None:
    raw = [float(i + 1) for i in range(FACE_EMBEDDING_DIM)]
    normed = normalize_embedding(raw)
    assert len(normed) == FACE_EMBEDDING_DIM
    assert math.sqrt(sum(x * x for x in normed)) == pytest.approx(1.0, abs=1e-6)

    v1 = _make_unit_vector(11)
    v2 = [x * 3.0 for x in v1]
    avg = average_embeddings([v1, v2, v1])
    assert cosine_similarity(v1, avg) == pytest.approx(1.0, abs=1e-6)

    with pytest.raises(ValueError):
        normalize_embedding([0.0] * FACE_EMBEDDING_DIM)
    with pytest.raises(ValueError):
        normalize_embedding([1.0, 2.0, 3.0])


def test_onnx_models_load_and_extract_no_face() -> None:
    assert YUNET_MODEL_PATH.exists(), "Run scripts/download_models.py first"
    assert SFACE_MODEL_PATH.exists(), "Run scripts/download_models.py first"
    bio = FaceBiometrics(auto_download=False)
    blank = np.zeros((240, 320, 3), dtype=np.uint8)
    emb, status = bio.extract_embedding(blank)
    assert emb is None
    assert status == "NO_FACE"


def test_dms_engine_adapter_blank_frame() -> None:
    engine = DMSEngine(enable_yolo=False)
    try:
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        annotated, telemetry = engine.process_frame(blank, timestamp_ms=100, show_landmarks=True)
        assert annotated.shape == (480, 640, 3)
        assert telemetry["Behavior"] == "Calibrating"
        assert telemetry["Head_Pose"] == "Unavailable"
        assert telemetry["Alert"] == "OFF"
    finally:
        engine.close()


# ---------------------------------------------------------------------------
# 3. Live FastAPI Backend Integration Test
# ---------------------------------------------------------------------------


@pytest.fixture()
def live_backend_url(tmp_path: Path) -> Iterator[str]:
    db_path = tmp_path / "driver_integration.db"
    port = _find_free_port()
    env = os.environ.copy()
    env["DMS_DB_PATH"] = str(db_path)

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(BACKEND_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    url = f"http://127.0.0.1:{port}"
    ready = False
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            r = httpx.get(f"{url}/health", timeout=0.5)
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.1)

    if not ready:
        out, err = proc.communicate(timeout=2)
        pytest.fail(f"Backend server failed to start on {url}: {err.decode(errors='ignore')}")

    try:
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def test_driver_api_client_full_session_flow(live_backend_url: str) -> None:
    client = DriverApiClient(base_url=live_backend_url)
    emb = _make_unit_vector(77)
    impostor = _orthogonal_vector(emb)

    # 1. Signup driver with 128-D embedding
    signup_res = client.signup_driver(
        email="driver.test@fleet.io",
        password="DriverPass123!",
        full_name="Test Driver",
        license_number="CDL-TEST-99",
        years_experience=4,
        face_embedding=emb,
    )
    assert signup_res["ok"] is True, signup_res
    driver_id = signup_res["data"]["id"]

    # 2. Login
    login_res = client.login("driver.test@fleet.io", "DriverPass123!")
    assert login_res["ok"] is True
    assert login_res["data"]["role"] == "driver"

    # 3. Start session rejects impostor (403) and accepts genuine embedding (201)
    bad_start = client.start_session(driver_id=driver_id, face_embedding=impostor)
    assert bad_start["ok"] is False
    assert bad_start["status"] == 403

    good_start = client.start_session(driver_id=driver_id, face_embedding=emb)
    assert good_start["ok"] is True
    assert good_start["status"] == 201
    session_id = good_start["data"]["session_id"]

    # 4. Batch event upload
    batch_res = client.post_events(
        session_id,
        [
            {
                "behavior": "Normal",
                "ear": 0.31,
                "head_pose": "Forward",
                "confidence": 0.96,
                "alert": False,
                "duration_sec": 2.0,
            },
            {
                "behavior": "Drowsy",
                "ear": 0.14,
                "head_pose": "Down",
                "confidence": 0.91,
                "alert": True,
                "duration_sec": 2.0,
            },
        ],
    )
    assert batch_res["ok"] is True
    assert batch_res["data"]["ingested_count"] == 2

    # 5. 30s identity check
    chk_ok = client.post_identity_check(session_id, face_embedding=emb, face_detected=True)
    assert chk_ok["ok"] is True
    assert chk_ok["data"]["is_match"] is True
    assert chk_ok["data"]["cosine_similarity"] >= SFACE_COSINE_THRESHOLD

    # 6. End session -> visible in GET /api/employer/drivers
    end_res = client.end_session(session_id)
    assert end_res["ok"] is True
    assert end_res["data"]["status"] == "COMPLETED"
    assert end_res["data"]["identity_match_pct"] == 100.0

    emp_drivers = httpx.get(f"{live_backend_url}/api/employer/drivers", timeout=5.0).json()
    assert len(emp_drivers) == 1
    assert emp_drivers[0]["full_name"] == "Test Driver"
    assert emp_drivers[0]["completed_sessions"] == 1


# ---------------------------------------------------------------------------
# 4. PySide6 MainWindow Offscreen Launch & Clean Shutdown
# ---------------------------------------------------------------------------


def test_pyside6_mainwindow_clean_launch_and_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.styles import STARK_LIGHT_QSS
    from app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STARK_LIGHT_QSS)
    win = MainWindow()
    win.show()
    app.processEvents()
    win.close()
    app.processEvents()
