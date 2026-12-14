"""QThread background workers for camera capture, DMS evaluation, async API calls, and batching."""

from __future__ import annotations

import atexit
from collections import deque
from datetime import datetime, timezone
import threading
import time
from typing import Any, Callable, Optional

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from app.api_client import DriverApiClient
from app.config import (
    BATCH_FLUSH_INTERVAL_SEC,
    ENROLLMENT_FRAMES_REQUIRED,
    IDENTITY_CHECK_INTERVAL_SEC,
    IDENTITY_RETRY_INTERVAL_SEC,
    IDENTITY_RETRY_MAX,
)
from app.dms_adapter import ExistingDMSEvaluator
from app.face_biometrics import FaceBiometrics, average_embeddings
from app.liveness import check_frame_liveness

_RETIRED_THREADS: list[QThread] = []
_LIVE_THREADS: set[QThread] = set()
_RETIRED_LOCK = threading.Lock()


def track_qthread(worker: QThread) -> None:
    """Hold a Python reference until QThread.finished so GC never destroys a live QThread."""
    with _RETIRED_LOCK:
        _LIVE_THREADS.add(worker)

    def _release() -> None:
        with _RETIRED_LOCK:
            _LIVE_THREADS.discard(worker)
            if worker in _RETIRED_THREADS:
                _RETIRED_THREADS.remove(worker)
        try:
            worker.deleteLater()
        except Exception:
            pass

    worker.finished.connect(_release)


def wait_for_background_threads(wait_ms: int = 4000) -> None:
    """Wait briefly for any still-running background workers before app exit."""
    with _RETIRED_LOCK:
        pending = list(_LIVE_THREADS | set(_RETIRED_THREADS))
    for w in pending:
        try:
            if hasattr(w, "stop"):
                w.stop()  # type: ignore[attr-defined]
        except Exception:
            pass
    deadline = time.monotonic() + max(0.05, wait_ms / 1000.0)
    finished: list[QThread] = []
    for w in pending:
        remaining = int(max(50, (deadline - time.monotonic()) * 1000))
        try:
            if w.isRunning():
                w.wait(remaining)
            if not w.isRunning():
                finished.append(w)
        except Exception:
            finished.append(w)
    with _RETIRED_LOCK:
        for w in finished:
            _LIVE_THREADS.discard(w)
            if w in _RETIRED_THREADS:
                _RETIRED_THREADS.remove(w)


atexit.register(wait_for_background_threads, 8000)


def retire_qthread(worker: Optional[QThread], wait_ms: int = 2500) -> None:
    """Stop & wait on a QThread safely, detaching any slow-exiting thread until finished."""
    if worker is None:
        return
    if hasattr(worker, "stop"):
        try:
            worker.stop()  # type: ignore[attr-defined]
        except Exception:
            pass
    try:
        if worker.isRunning():
            worker.wait(wait_ms)
    except Exception:
        pass
    try:
        worker.setParent(None)
    except Exception:
        pass
    try:
        still_running = worker.isRunning()
    except Exception:
        still_running = False
    if still_running:
        track_qthread(worker)
        with _RETIRED_LOCK:
            if worker not in _RETIRED_THREADS:
                _RETIRED_THREADS.append(worker)


def open_camera_with_retry(
    camera_index: int = 0,
    width: int = 640,
    height: int = 480,
    retries: int = 8,
    delay_sec: float = 0.14,
    stop_event: Optional[threading.Event] = None,
) -> Optional[cv2.VideoCapture]:
    """Open a webcam device with retry backoff to avoid V4L2/DirectShow release races."""
    for attempt in range(max(1, retries)):
        if stop_event is not None and stop_event.is_set():
            return None
        cap = cv2.VideoCapture(int(camera_index))
        if cap is not None and cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            return cap
        if cap is not None:
            cap.release()
        if attempt < retries - 1:
            if stop_event is not None:
                if stop_event.wait(delay_sec):
                    return None
            else:
                time.sleep(delay_sec)
    return None


def probe_camera_indices(max_index: int = 3) -> list[int]:
    """Return camera indices that open cleanly (used on explicit user refresh)."""
    found: list[int] = []
    for idx in range(max(1, int(max_index) + 1)):
        cap = cv2.VideoCapture(idx)
        try:
            if cap is not None and cap.isOpened():
                found.append(idx)
        finally:
            if cap is not None:
                cap.release()
    return found or [0]


def bgr_to_qimage(frame_bgr: np.ndarray) -> QImage:
    """Convert an OpenCV BGR frame to an owned RGB QImage safe across threads."""
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    return QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()


class _TrackedQThread(QThread):
    """QThread base that tracks started instances until Qt emits finished."""

    def __init__(self, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self._tracked = False

    def start(self, priority: QThread.Priority = QThread.Priority.InheritPriority) -> None:
        if not self._tracked:
            self._tracked = True
            track_qthread(self)
        super().start(priority)


class ApiCallWorker(_TrackedQThread):
    """Generic background worker executing any blocking API call off the Qt GUI thread."""

    completed = Signal(object)

    def __init__(self, fn: Callable[[], Any], parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self._fn = fn
        self._cancelled = threading.Event()

    def stop(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        try:
            res = self._fn()
        except Exception as exc:
            res = {"ok": False, "status": 0, "data": None, "message": str(exc)}
        if not self._cancelled.is_set():
            self.completed.emit(res)


class EnrollmentScanWorker(_TrackedQThread):
    """Captures 5 valid single-face SFace embeddings from the webcam and averages them."""

    frame_ready = Signal(QImage)
    progress_update = Signal(str, str)  # (status_text, badge_level: ok|warn|alert)
    profile_image_ready = Signal(str)
    enrollment_complete = Signal(list)
    error_occurred = Signal(str)

    def __init__(
        self,
        camera_index: int = 0,
        required_frames: int = ENROLLMENT_FRAMES_REQUIRED,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self.required_frames = required_frames
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        cap = None
        try:
            biometrics = FaceBiometrics(auto_download=True)
            cap = open_camera_with_retry(self.camera_index, 640, 480, stop_event=self._stop_event)
            if self._stop_event.is_set():
                return
            if cap is None:
                self.error_occurred.emit(
                    f"Unable to access camera {self.camera_index} for face enrollment."
                )
                return

            captured: list[list[float]] = []
            portrait_b64: Optional[str] = None
            last_capture_ts = 0.0

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue

                now = time.monotonic()
                if (now - last_capture_ts) >= 0.35:
                    last_capture_ts = now
                    emb, status = biometrics.extract_embedding(frame)
                    if status == "OK" and emb is not None:
                        captured.append(emb)
                        if portrait_b64 is None or len(captured) == (self.required_frames // 2 + 1):
                            snap = biometrics.extract_profile_portrait_b64(frame)
                            if snap:
                                portrait_b64 = snap
                        self.progress_update.emit(
                            f"Captured {len(captured)} / {self.required_frames} frames...",
                            "ok",
                        )
                        if len(captured) >= self.required_frames:
                            averaged = average_embeddings(captured)
                            self.frame_ready.emit(bgr_to_qimage(frame))
                            if portrait_b64:
                                self.profile_image_ready.emit(portrait_b64)
                            self.enrollment_complete.emit(averaged)
                            return
                    elif status == "NO_FACE":
                        self.progress_update.emit(
                            "No face detected - look directly at camera",
                            "warn",
                        )
                    elif status == "MULTIPLE_FACES":
                        self.progress_update.emit(
                            "Multiple faces detected - ensure only you are in frame",
                            "alert",
                        )

                self.frame_ready.emit(bgr_to_qimage(frame))
                time.sleep(0.03)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(f"Face enrollment error: {exc}")
        finally:
            if cap is not None:
                cap.release()


class ProfilePhotoCaptureWorker(_TrackedQThread):
    """Streams live preview frames and captures a clean single-face portrait for driver profile."""

    frame_ready = Signal(QImage)
    portrait_captured = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, camera_index: int = 0, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self._stop_event = threading.Event()
        self._capture_requested = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def request_capture(self) -> None:
        self._capture_requested.set()

    def run(self) -> None:
        cap = None
        try:
            biometrics = FaceBiometrics(auto_download=True)
            cap = open_camera_with_retry(self.camera_index, 640, 480, stop_event=self._stop_event)
            if self._stop_event.is_set():
                return
            if cap is None:
                self.error_occurred.emit("Unable to access webcam for profile photo capture.")
                return

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.04)
                    continue
                self.frame_ready.emit(bgr_to_qimage(frame))
                if self._capture_requested.is_set():
                    portrait = biometrics.extract_profile_portrait_b64(frame)
                    if portrait:
                        self.portrait_captured.emit(portrait)
                        return
                time.sleep(0.035)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(f"Profile photo capture error: {exc}")
        finally:
            if cap is not None:
                cap.release()


class CheckInCameraWorker(_TrackedQThread):
    """Streams live webcam frames on Check-In, tracks face alignment, and retains distinct recent frames."""

    frame_ready = Signal(QImage)
    face_status_changed = Signal(str)  # READY | NO_FACE | MULTIPLE_FACES | WARMING
    error_occurred = Signal(str)

    def __init__(self, camera_index: int = 0, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self._stop_event = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._recent_frames: deque[np.ndarray] = deque(maxlen=18)
        self._last_probe_ts = 0.0
        self._last_status = "WARMING"

    def stop(self) -> None:
        self._stop_event.set()

    def get_latest_frame(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            return None if self._latest_frame is None else self._latest_frame.copy()

    def get_recent_frames(self) -> list[np.ndarray]:
        with self._frame_lock:
            return [f.copy() for f in self._recent_frames]

    def run(self) -> None:
        cap = None
        biometrics: Optional[FaceBiometrics] = None
        try:
            if self._stop_event.is_set():
                return
            try:
                biometrics = FaceBiometrics(auto_download=False)
            except Exception:
                biometrics = None
            if self._stop_event.is_set():
                return

            cap = open_camera_with_retry(self.camera_index, 640, 480, stop_event=self._stop_event)
            if self._stop_event.is_set():
                return
            if cap is None:
                self.error_occurred.emit(
                    f"Unable to access camera {self.camera_index} for pre-drive check-in."
                )
                return

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.04)
                    continue

                with self._frame_lock:
                    self._latest_frame = frame.copy()
                    # Avoid storing duplicate buffer frames from lower-fps webcams
                    if not self._recent_frames or float(
                        np.mean(np.abs(frame.astype(np.int16) - self._recent_frames[-1].astype(np.int16)))
                    ) > 0.05:
                        self._recent_frames.append(frame.copy())

                now = time.monotonic()
                if biometrics is not None and (now - self._last_probe_ts) >= 0.35:
                    self._last_probe_ts = now
                    faces = biometrics.detect_faces(frame)
                    if len(faces) == 1:
                        status = "READY"
                    elif len(faces) == 0:
                        status = "NO_FACE"
                    else:
                        status = "MULTIPLE_FACES"
                    if status != self._last_status:
                        self._last_status = status
                        self.face_status_changed.emit(status)

                self.frame_ready.emit(bgr_to_qimage(frame))
                time.sleep(0.03)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(f"Camera error: {exc}")
        finally:
            if cap is not None:
                cap.release()


class PreDriveVerifyWorker(_TrackedQThread):
    """Extracts 128-D probe embedding and calls POST /api/sessions/start off GUI thread."""

    finished_result = Signal(dict)

    def __init__(
        self,
        api_client: DriverApiClient,
        driver_id: int,
        frame_bgr: Optional[np.ndarray],
        recent_frames: Optional[list[np.ndarray]] = None,
        health_check_id: Optional[int] = None,
        health_payload: Optional[dict[str, Any]] = None,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.driver_id = driver_id
        self.frame_bgr = frame_bgr
        self.recent_frames = recent_frames or ([frame_bgr] if frame_bgr is not None else [])
        self.health_check_id = health_check_id
        self.health_payload = health_payload
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        if self._stop_event.is_set():
            return
        if self.frame_bgr is None:
            self.finished_result.emit(
                {"ok": False, "status": 0, "message": "No webcam frame captured yet. Wait a moment and retry."}
            )
            return
        try:
            biometrics = FaceBiometrics(auto_download=True)
            is_live, liveness_msg = check_frame_liveness(self.recent_frames, biometrics)
            if self._stop_event.is_set():
                return
            if not is_live:
                self.finished_result.emit({"ok": False, "status": 0, "message": liveness_msg})
                return
            probe, status = biometrics.extract_embedding(self.frame_bgr)
            if self._stop_event.is_set():
                return
            if status == "NO_FACE":
                self.finished_result.emit(
                    {"ok": False, "status": 0, "message": "No face detected - look directly at the camera."}
                )
                return
            if status == "MULTIPLE_FACES":
                self.finished_result.emit(
                    {"ok": False, "status": 0, "message": "Multiple faces detected - ensure only the driver is in frame."}
                )
                return
            assert probe is not None
            hc_id = self.health_check_id
            if hc_id is None and self.health_payload is not None:
                hc_res = self.api_client.submit_pre_shift_health_check(
                    self.driver_id,
                    **self.health_payload,
                )
                if not hc_res.get("ok") or not isinstance(hc_res.get("data"), dict):
                    if not self._stop_event.is_set():
                        self.finished_result.emit(
                            {
                                "ok": False,
                                "status": hc_res.get("status", 0),
                                "message": hc_res.get("message") or "Pre-shift health evaluation failed.",
                            }
                        )
                    return
                hc_data = hc_res["data"]
                hc_id = int(hc_data["id"])
                if hc_data.get("clearance_status") == "HOLD":
                    reasons = "; ".join(hc_data.get("clearance_reasons") or [])
                    if not self._stop_event.is_set():
                        self.finished_result.emit(
                            {
                                "ok": False,
                                "status": 403,
                                "health_check": hc_data,
                                "message": f"Medical Hold: {reasons or 'Driver vitals outside safe threshold.'}",
                            }
                        )
                    return

            res = self.api_client.start_session(
                driver_id=self.driver_id,
                face_embedding=probe,
                health_check_id=hc_id,
            )
            if not self._stop_event.is_set():
                self.finished_result.emit(res)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.finished_result.emit({"ok": False, "status": 0, "message": f"Verification error: {exc}"})


class DriveCameraWorker(_TrackedQThread):
    """Runs webcam capture + existing src/ DMS evaluator off the Qt GUI thread."""

    camera_ready = Signal()
    frame_ready = Signal(QImage)
    telemetry_ready = Signal(dict)
    error_occurred = Signal(str)

    def __init__(self, camera_index: int = 0, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._latest_raw_frame: Optional[np.ndarray] = None
        self._show_landmarks = True
        self._show_camera = True
        self._ear_threshold_override: Optional[float] = None
        self._sim_behavior: Optional[str] = None
        self._sim_until: float = 0.0
        self._recalibrate_requested = False

    def stop(self) -> None:
        self._stop_event.set()

    def set_show_landmarks(self, enabled: bool) -> None:
        with self._state_lock:
            self._show_landmarks = bool(enabled)

    def set_show_camera(self, enabled: bool) -> None:
        with self._state_lock:
            self._show_camera = bool(enabled)

    def set_ear_threshold_override(self, value: Optional[float]) -> None:
        with self._state_lock:
            self._ear_threshold_override = None if value is None else float(value)

    def request_recalibrate(self) -> None:
        with self._state_lock:
            self._recalibrate_requested = True

    def trigger_simulated_behavior(self, behavior: Optional[str], duration_sec: float = 4.0) -> None:
        with self._state_lock:
            self._sim_behavior = behavior
            self._sim_until = time.monotonic() + duration_sec if behavior else 0.0

    def get_latest_raw_frame(self) -> Optional[np.ndarray]:
        with self._state_lock:
            return None if self._latest_raw_frame is None else self._latest_raw_frame.copy()

    def run(self) -> None:
        cap = None
        evaluator: Optional[ExistingDMSEvaluator] = None
        try:
            if self._stop_event.is_set():
                return
            evaluator = ExistingDMSEvaluator(enable_yolo=True)
            if self._stop_event.is_set():
                return
            cap = open_camera_with_retry(self.camera_index, 640, 480, stop_event=self._stop_event)
            if self._stop_event.is_set():
                return
            if cap is None:
                self.error_occurred.emit(
                    f"Unable to access camera {self.camera_index} for active driving session."
                )
                return

            self.camera_ready.emit()

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.04)
                    continue

                now = time.monotonic()
                with self._state_lock:
                    self._latest_raw_frame = frame.copy()
                    show_lm = self._show_landmarks
                    show_cam = self._show_camera
                    ear_ovr = self._ear_threshold_override
                    sim_beh = self._sim_behavior if now <= self._sim_until else None
                    if sim_beh is None and self._sim_behavior is not None:
                        self._sim_behavior = None
                    do_recal = self._recalibrate_requested
                    self._recalibrate_requested = False

                if do_recal:
                    evaluator.reset(now)

                annotated, telemetry = evaluator.process_frame(
                    frame,
                    timestamp_ms=int(now * 1000),
                    show_landmarks=show_lm,
                    ear_threshold_override=ear_ovr,
                    simulated_behavior=sim_beh,
                )
                if self._stop_event.is_set():
                    break
                self.telemetry_ready.emit(telemetry)
                if show_cam:
                    self.frame_ready.emit(bgr_to_qimage(annotated))
                time.sleep(0.01)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(f"DMS evaluator error: {exc}")
        finally:
            if evaluator is not None:
                evaluator.close()
            if cap is not None:
                cap.release()


class IdentityCheckWorker(_TrackedQThread):
    """Non-blocking 30-second background SFace identity verification worker."""

    countdown_tick = Signal(int)
    check_completed = Signal(dict)

    def __init__(
        self,
        api_client: DriverApiClient,
        session_id: str,
        get_frame_fn: Callable[[], Optional[np.ndarray]],
        interval_sec: int = IDENTITY_CHECK_INTERVAL_SEC,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.session_id = session_id
        self.get_frame_fn = get_frame_fn
        self.interval_sec = max(5, int(interval_sec))
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def _sleep_interruptible(self, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while not self._stop_event.is_set():
            rem = end - time.monotonic()
            if rem <= 0:
                return True
            time.sleep(min(0.1, rem))
        return False

    def run(self) -> None:
        if self._stop_event.is_set():
            return
        try:
            biometrics = FaceBiometrics(auto_download=True)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.check_completed.emit(
                    {"ok": False, "status": "ERROR", "message": str(exc)}
                )
            return
        if self._stop_event.is_set():
            return

        remaining = self.interval_sec
        while not self._stop_event.is_set():
            self.countdown_tick.emit(remaining)
            if not self._sleep_interruptible(1.0):
                break
            remaining -= 1
            if remaining > 0:
                continue

            # Wait briefly if camera has not produced a first frame yet
            first_frame = self.get_frame_fn()
            if first_frame is None:
                remaining = 5
                continue

            probe: Optional[list[float]] = None
            status = "NO_FACE"
            for attempt in range(IDENTITY_RETRY_MAX + 1):
                if self._stop_event.is_set():
                    return
                frame = self.get_frame_fn()
                if frame is not None:
                    probe, status = biometrics.extract_embedding(frame)
                    if status == "OK" and probe is not None:
                        break
                if attempt < IDENTITY_RETRY_MAX:
                    if not self._sleep_interruptible(IDENTITY_RETRY_INTERVAL_SEC):
                        return

            if self._stop_event.is_set():
                return

            if status == "OK" and probe is not None:
                res = self.api_client.post_identity_check(
                    self.session_id, face_embedding=probe, face_detected=True
                )
            else:
                res = self.api_client.post_identity_check(
                    self.session_id, face_embedding=None, face_detected=False
                )

            if self._stop_event.is_set():
                return

            if res.get("ok") and res.get("data"):
                data = res["data"]
                face_det = bool(data.get("face_detected", True))
                is_match = bool(data.get("is_match", False))
                badge = "NO_FACE" if not face_det else ("MATCH" if is_match else "MISMATCH")
                self.check_completed.emit(
                    {
                        "ok": True,
                        "status": badge,
                        "cosine_similarity": float(data.get("cosine_similarity", 0.0)),
                        "is_match": is_match,
                        "face_detected": face_det,
                        "checked_at": data.get("checked_at", ""),
                    }
                )
            else:
                self.check_completed.emit(
                    {
                        "ok": False,
                        "status": "ERROR",
                        "message": res.get("message", "Identity check request failed."),
                    }
                )

            remaining = self.interval_sec


class TelemetryBatchWorker(_TrackedQThread):
    """Thread-safe queue flushing telemetry batches to FastAPI every 3 seconds."""

    flush_status = Signal(int, str)  # (total_uploaded, error_or_empty)

    def __init__(
        self,
        api_client: DriverApiClient,
        session_id: str,
        flush_interval_sec: float = BATCH_FLUSH_INTERVAL_SEC,
        gps_provider: Optional[Any] = None,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.session_id = session_id
        self.flush_interval_sec = flush_interval_sec
        self.gps_provider = gps_provider
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._queue: deque[dict[str, Any]] = deque()
        self.total_uploaded = 0

    def enqueue(self, telemetry: dict[str, Any], duration_sec: float = 1.0) -> None:
        event: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "behavior": str(telemetry.get("Behavior", "Normal")),
            "ear": telemetry.get("EAR"),
            "head_pose": str(telemetry.get("Head_Pose", "Unavailable")),
            "confidence": telemetry.get("Confidence"),
            "alert": bool(telemetry.get("alert_bool", False)),
            "duration_sec": float(duration_sec),
        }
        if self.gps_provider is not None:
            fix, _ = self.gps_provider.get_snapshot()
            if fix is not None:
                event["latitude"] = fix.latitude
                event["longitude"] = fix.longitude
                event["speed_kmh"] = fix.speed_kmh
        with self._lock:
            self._queue.append(event)

    def stop(self) -> None:
        self._stop_event.set()

    def _flush_once(self) -> None:
        with self._lock:
            if not self._queue:
                return
            batch: list[dict[str, Any]] = []
            while self._queue and len(batch) < 200:
                batch.append(self._queue.popleft())

        res = self.api_client.post_events(self.session_id, batch)
        if res.get("ok"):
            self.total_uploaded += len(batch)
            if not self._stop_event.is_set():
                self.flush_status.emit(self.total_uploaded, "")
        else:
            with self._lock:
                for item in reversed(batch):
                    self._queue.appendleft(item)
            if not self._stop_event.is_set():
                self.flush_status.emit(
                    self.total_uploaded, str(res.get("message", "Upload retry pending"))
                )

    def flush_all(self) -> None:
        while True:
            with self._lock:
                has_items = len(self._queue) > 0
            if not has_items:
                break
            prev = self.total_uploaded
            self._flush_once()
            if self.total_uploaded == prev:
                break

    def run(self) -> None:
        while not self._stop_event.is_set():
            end = time.monotonic() + self.flush_interval_sec
            while not self._stop_event.is_set() and time.monotonic() < end:
                time.sleep(0.1)
            self._flush_once()
        self.flush_all()
