"""Unit and backend integration tests for the DMS Driver Desktop Client."""

from __future__ import annotations

from dataclasses import dataclass
import base64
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
from app.liveness import StillnessDetector, check_frame_liveness
from app.gps import GPSProvider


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
    assert bio.extract_profile_portrait_b64(blank) is None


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


def test_stillness_detector_and_frame_liveness() -> None:
    # 1. Identical static frames must fail check_frame_liveness
    static_frame = np.full((120, 160, 3), 128, dtype=np.uint8)
    ok_static, msg_static = check_frame_liveness([static_frame] * 6)
    assert ok_static is False
    assert "static" in msg_static.lower() or "frozen" in msg_static.lower()

    # 2. Frozen EAR + Head Pose over >10s triggers STILLNESS_ALERT
    det = StillnessDetector(window_sec=12.0, min_samples=35, min_span_sec=10.0)
    res = {}
    for i in range(45):
        res = det.update(now=float(i) * 0.3, ear=0.30, angles=(1.0, -0.5, 0.2))
    assert res["status"] == "STILLNESS_ALERT"
    assert res["is_still"] is True

    # 3. Natural blink + subtle head pose variation passes as LIVE
    det.reset()
    for i in range(45):
        ear_val = 0.16 if i in (18, 19, 20) else 0.30 + (i % 3) * 0.004
        yaw_val = -2.0 + (i % 7) * 0.6
        res = det.update(now=float(i) * 0.3, ear=ear_val, angles=(1.0, yaw_val, 0.2))
    assert res["status"] == "LIVE"
    assert res["is_still"] is False


def test_gps_provider_simulation_and_off_mode() -> None:
    gps = GPSProvider(mode="sim_highway", start_lat=31.2001, start_lon=29.9187)
    t0 = time.monotonic()
    fix1, d1 = gps.get_snapshot(now_mono=t0 + 2.0)
    assert fix1 is not None
    assert fix1.source == "SIM_HIGHWAY"
    assert fix1.speed_kmh > 70.0
    assert d1 > 0.0

    fix2, d2 = gps.get_snapshot(now_mono=t0 + 5.0)
    assert fix2 is not None
    assert d2 > d1
    assert (fix2.latitude, fix2.longitude) != (fix1.latitude, fix1.longitude)

    gps.set_mode("off")
    fix_off, d3 = gps.get_snapshot(now_mono=t0 + 7.0)
    assert fix_off is None
    assert d3 == d2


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

    hist = client.list_driver_sessions(driver_id)
    assert hist["ok"] is True
    assert len(hist["data"]) == 1
    assert hist["data"][0]["session_id"] == session_id
    assert hist["data"][0]["status"] == "COMPLETED"


def test_driver_api_client_employer_selection_and_profile(live_backend_url: str) -> None:
    client = DriverApiClient(base_url=live_backend_url)
    emb = _make_unit_vector(55)
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    png_data_uri = "data:image/png;base64," + base64.b64encode(tiny_png).decode("ascii")

    emp1 = httpx.post(
        f"{live_backend_url}/api/auth/employer/signup",
        json={
            "email": "alpha@fleet.io",
            "password": "Password123!",
            "full_name": "Alpha Boss",
            "company_name": "Alpha Fleet",
        },
        timeout=5.0,
    ).json()
    emp2 = httpx.post(
        f"{live_backend_url}/api/auth/employer/signup",
        json={
            "email": "beta@fleet.io",
            "password": "Password123!",
            "full_name": "Beta Boss",
            "company_name": "Beta Fleet",
        },
        timeout=5.0,
    ).json()

    emps = client.list_employers()
    assert emps["ok"] is True
    assert len(emps["data"]) == 2

    reg = client.signup_driver(
        email="multi@fleet.io",
        password="Password123!",
        full_name="Multi Employer Driver",
        license_number="CDL-M-01",
        years_experience=6,
        face_embedding=emb,
        employer_id=emp2["id"],
        profile_image=png_data_uri,
    )
    assert reg["ok"] is True, reg
    drv = reg["data"]
    assert drv["employer_id"] == emp2["id"]
    assert drv["employer_name"] == "Beta Fleet"
    assert drv["has_profile_image"] is True
    assert drv["profile_image"] == png_data_uri

    joined = client.add_driver_employer(drv["id"], emp1["id"], make_primary=True)
    assert joined["ok"] is True
    assert joined["data"]["employer_id"] == emp1["id"]
    assert len(joined["data"]["employers"]) == 2

    left = client.remove_driver_employer(drv["id"], emp2["id"])
    assert left["ok"] is True
    assert len(left["data"]["employers"]) == 1


# ---------------------------------------------------------------------------
# 4. PySide6 MainWindow Offscreen Launch & Clean Shutdown
# ---------------------------------------------------------------------------


def test_catered_voice_warnings_and_audio_player(tmp_path: Path) -> None:
    from app.audio_alert import AlertAudioPlayer, resolve_voice_spec
    from app.config import VOICE_WARNINGS, VOICES_DIR

    expected_phrases = {
        "Eating": "Stop eating, please.",
        "Using Phone": "Stop using the phone, please.",
        "Drinking": "Stop drinking, please. Keep your eyes on the road.",
        "Drowsy": "Wake up! Drowsiness detected. Please pull over and rest.",
        "Distracted": "Eyes on the road, please. Stay focused ahead.",
    }
    for state, phrase in expected_phrases.items():
        spec = resolve_voice_spec(state)
        assert spec is not None
        assert spec["phrase"] == phrase
        wav = VOICES_DIR / f"{spec['voice_key']}.wav"
        assert wav.exists(), f"Missing generated voice asset: {wav}"

    # Verify phone_at_ear specialization
    ear_spec = resolve_voice_spec("Using Phone", phone_at_ear=True)
    assert ear_spec is not None
    assert ear_spec["voice_key"] == "phone_at_ear"
    assert (VOICES_DIR / "phone_at_ear.wav").exists()

    # Use empty temp dir so playback test stays fast and silent without hitting audio hardware
    spoken: list[tuple[str, str]] = []
    player = AlertAudioPlayer(
        cooldown_sec=5.0,
        global_min_gap_sec=0.8,
        voices_dir=tmp_path,
        on_spoken=lambda st, ph: spoken.append((st, ph)),
    )
    try:
        player._play_fallback_chime = lambda *_args, **_kwargs: None  # type: ignore[method-assign]
        player._speak_runtime_tts = lambda *_args, **_kwargs: False  # type: ignore[method-assign]

        assert player.trigger("Normal", now=10.0) is False
        assert player.trigger("Eating", now=10.0) is True
        # Same state within cooldown is suppressed
        assert player.trigger("Eating", now=11.0) is False
        # Distinct violation after global gap triggers immediately
        assert player.trigger("Using Phone", now=11.0) is True
        # Same violation within global gap (< 0.8s) suppressed
        assert player.trigger("Drinking", now=11.2) is False
        player._queue.join()
        # Mute blocks triggers
        player.set_muted(True)
        assert player.trigger("Drowsy", now=20.0) is False
    finally:
        player.close()

    assert ("Eating", VOICE_WARNINGS["Eating"]["phrase"]) in spoken
    assert ("Using Phone", VOICE_WARNINGS["Using Phone"]["phrase"]) in spoken


def test_dms_engine_simulated_violations() -> None:
    engine = DMSEngine(enable_yolo=False)
    try:
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        for beh in ("Eating", "Using Phone", "Drinking", "Drowsy", "Distracted", "Incapacitation"):
            _, tel = engine.process_frame(
                blank, timestamp_ms=200, show_landmarks=False, simulated_behavior=beh
            )
            assert tel["Behavior"] == beh
            assert tel["alert_bool"] is True
            assert "ear_threshold" in tel
            assert "subtle_fatigue" in tel
            assert "phone_at_ear" in tel
            assert tel["medical_emergency"] is (beh == "Incapacitation")
    finally:
        engine.close()


def test_medical_profile_and_pre_shift_vitals_client(live_backend_url: str) -> None:
    from datetime import date, timedelta

    client = DriverApiClient(base_url=live_backend_url)
    emb = _make_unit_vector(88)
    signup_res = client.signup_driver(
        email="vitals.driver@fleet.io",
        password="DriverPass123!",
        full_name="Vitals Driver",
        license_number="CDL-VIT-1",
        years_experience=3,
        face_embedding=emb,
    )
    assert signup_res["ok"] is True
    did = int(signup_res["data"]["id"])

    exp_date = (date.today() + timedelta(days=90)).isoformat()
    prof_save = client.update_medical_profile(
        did,
        has_hypertension=True,
        has_diabetes=True,
        medical_cert_expiry=exp_date,
        resting_systolic=128,
        resting_diastolic=82,
        baseline_glucose_mgdl=115.0,
        driver_notes="Private diet note",
    )
    assert prof_save["ok"] is True
    assert prof_save["data"]["has_diabetes"] is True

    hold_res = client.submit_pre_shift_health_check(
        did,
        systolic_bp=188,
        diastolic_bp=124,
        blood_glucose_mgdl=62.0,
        hours_slept=7.0,
        heart_rate_bpm=92,
    )
    assert hold_res["ok"] is True
    assert hold_res["data"]["clearance_status"] == "HOLD"
    assert client.start_session(did, face_embedding=emb, health_check_id=hold_res["data"]["id"])["ok"] is False

    fit_res = client.submit_pre_shift_health_check(
        did,
        systolic_bp=118,
        diastolic_bp=76,
        blood_glucose_mgdl=98.0,
        hours_slept=7.5,
        heart_rate_bpm=68,
    )
    assert fit_res["ok"] is True
    assert fit_res["data"]["clearance_status"] == "FIT"
    ok_sess = client.start_session(did, face_embedding=emb, health_check_id=fit_res["data"]["id"])
    assert ok_sess["ok"] is True
    assert client.list_driver_health_checks(did)["ok"] is True


def test_cabin_medical_sensor_provider_modes() -> None:
    from app.sensors import CabinMedicalSensorProvider

    prov = CabinMedicalSensorProvider(mode="normal")
    normal = prov.read_snapshot(now=10.0)
    assert normal is not None
    assert not normal.critical
    assert 105 <= normal.systolic_bp <= 135
    payload = normal.to_health_payload()
    assert payload["blood_glucose_mgdl"] == normal.blood_glucose_mgdl

    prov.set_driver_conditions(has_hypertension=True, has_diabetes=True)
    chronic = prov.read_snapshot(now=10.0)
    assert chronic is not None
    assert chronic.systolic_bp >= 122
    assert chronic.blood_glucose_mgdl >= 115.0

    prov.set_mode("hold_bp")
    crisis = prov.read_snapshot(now=10.0)
    assert crisis is not None and crisis.critical is True
    assert crisis.systolic_bp >= 180

    prov.set_mode("hold_hypo")
    hypo = prov.read_snapshot(now=10.0)
    assert hypo is not None and hypo.critical is True
    assert hypo.blood_glucose_mgdl < 70.0

    prov.set_mode("off")
    assert prov.read_snapshot() is None


def test_pyside6_mainwindow_clean_launch_and_close(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from app import workers
    monkeypatch.setattr(workers, "open_camera_with_retry", lambda *a, **kw: None)
    from PySide6.QtCore import QLocale
    from PySide6.QtWidgets import QApplication
    from app.styles import STARK_LIGHT_QSS
    from app.ui.dialog_receipt import PostDriveReceiptDialog
    from app.ui.main_window import MainWindow
    from app.ui.profile_dialog import ProfileDialog

    QLocale.setDefault(QLocale.c())
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STARK_LIGHT_QSS)
    win = MainWindow()
    win.show()
    app.processEvents()

    # Test AuthView mode switching + theme toggling
    win.auth_view._switch_mode(1)
    assert win.auth_view.reg_age.text() == "28"
    win.toggle_theme()
    win.toggle_theme()

    # Test CheckInView preserves real liveness error message without overwriting
    driver = {
        "id": 1,
        "full_name": "Offscreen Driver",
        "email": "offscreen@fleet.io",
        "license_number": "CDL-OFF-1",
        "years_experience": 2,
        "has_face_enrolled": True,
        "employers": [{"id": 9, "company_name": "Test Fleet", "full_name": "Boss", "is_primary": True}],
    }
    win._on_authenticated(driver)
    win.checkin_view.stop_workers()
    win.checkin_view._on_verify_finished(
        {"ok": False, "message": "Stillness check failed: static/frozen image detected."}
    )
    assert "static/frozen image" in win.checkin_view.error_label.text()

    # Test CheckInView pre-shift Medical Hold gating
    win.checkin_view._on_health_check_evaluated(
        {
            "ok": True,
            "data": {
                "id": 99,
                "clearance_status": "HOLD",
                "clearance_reasons": ["Hypertensive crisis reading (185/122 mmHg >= 180/120)."],
            },
        }
    )
    win.checkin_view._handle_verify_and_start()
    assert "Medical Hold" in win.checkin_view.error_label.text()
    win.checkin_view._on_health_check_evaluated(
        {
            "ok": True,
            "data": {
                "id": 100,
                "clearance_status": "FIT",
                "clearance_reasons": ["All vitals within safe range."],
            },
        }
    )
    assert win.checkin_view._health_clearance_status == "FIT"

    # Test DriveView telemetry, calibrated EAR sync, and receipt modal
    win.drive_view.start_session(driver, {"session_id": "sess_ui_1", "initial_cosine_similarity": 0.91})
    win.drive_view.stop_workers()
    win.drive_view._on_telemetry(
        {
            "Behavior": "Eating",
            "EAR": 0.27,
            "Head_Pose": "Down",
            "head_pose_angles": (15.0, 2.0, 0.0),
            "Confidence": 0.91,
            "alert_bool": True,
            "violation_title": "VIOLATION: EATING WHILE DRIVING",
            "violation_subtitle": "Eating behavior detected - keep hands on wheel",
            "calibrating": False,
            "calibration_pct": 100.0,
            "ear_threshold": 0.24,
            "ear_calibrated": True,
            "liveness_status": "LIVE",
            "stillness_alert": False,
            "subtle_fatigue": False,
            "phone_at_ear": False,
        }
    )
    assert win.drive_view.ear_spin.value() == pytest.approx(0.24, abs=1e-3)
    win.drive_view.set_sensor_mode("hold_hypo")
    assert win.drive_view._sensor_critical is True
    assert "mg/dL" in win.drive_view.drive_glu_val.text()
    assert win.drive_view.ecg_waveform._level == "critical"
    assert win.drive_view.aura_overlay._alert_level == "critical"

    win.drive_view.set_sensor_mode("normal")
    assert win.drive_view._sensor_critical is False
    win.drive_view.speed_dial.set_speed(68.5)
    win.drive_view.speed_dial._tick()
    assert win.drive_view.speed_dial._display_speed > 0.0
    win.drive_view.ecg_waveform._tick()
    win.drive_view.aura_overlay.set_calibration(True, 0.55)
    win.drive_view.aura_overlay._tick()
    assert not win.drive_view.grab().isNull()

    win.drive_view.stop_workers()
    assert not win.drive_view.ecg_waveform._timer.isActive()
    assert not win.drive_view.speed_dial._timer.isActive()
    assert not win.drive_view.aura_overlay._timer.isActive()

    rcp = PostDriveReceiptDialog({"session_id": "sess_ui_1", "safety_score": 92.0, "grade": "A"}, parent=win)
    rcp.close()

    dlg = ProfileDialog(win.api_client, driver, parent=win)
    dlg.close()
    win.close()
    app.processEvents()
