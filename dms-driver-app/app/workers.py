"""QThread background workers for camera capture, DMS evaluation, 30s ID checks, and event batching."""

from __future__ import annotations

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


def bgr_to_qimage(frame_bgr: np.ndarray) -> QImage:
    """Convert an OpenCV BGR frame to an owned RGB QImage safe across threads."""
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    return QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()


class EnrollmentScanWorker(QThread):
    """Captures 5 valid single-face SFace embeddings from the webcam and averages them."""

    frame_ready = Signal(QImage)
    progress_update = Signal(str, str)  # (status_text, badge_level: ok|warn|alert)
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
            cap = cv2.VideoCapture(self.camera_index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            if not cap.isOpened():
                self.error_occurred.emit("Unable to access webcam for face enrollment.")
                return

            captured: list[list[float]] = []
            last_capture_ts = 0.0

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue

                preview = frame.copy()
                h, w = preview.shape[:2]
                # Draw subtle alignment guide box
                gx1, gy1 = int(w * 0.28), int(h * 0.16)
                gx2, gy2 = int(w * 0.72), int(h * 0.84)
                cv2.rectangle(preview, (gx1, gy1), (gx2, gy2), (17, 17, 17), 2)

                now = time.monotonic()
                if (now - last_capture_ts) >= 0.35:
                    last_capture_ts = now
                    emb, status = biometrics.extract_embedding(frame)
                    if status == "OK" and emb is not None:
                        captured.append(emb)
                        self.progress_update.emit(
                            f"Captured {len(captured)} / {self.required_frames} frames...",
                            "ok",
                        )
                        if len(captured) >= self.required_frames:
                            averaged = average_embeddings(captured)
                            self.frame_ready.emit(bgr_to_qimage(preview))
                            self.enrollment_complete.emit(averaged)
                            return
                    elif status == "NO_FACE":
                        self.progress_update.emit(
                            "No face detected - look at camera",
                            "warn",
                        )
                    elif status == "MULTIPLE_FACES":
                        self.progress_update.emit(
                            "Multiple faces detected - ensure only the driver is in frame",
                            "alert",
                        )

                self.frame_ready.emit(bgr_to_qimage(preview))
                time.sleep(0.03)
        except Exception as exc:
            self.error_occurred.emit(f"Face enrollment error: {exc}")
        finally:
            if cap is not None:
                cap.release()


class CheckInCameraWorker(QThread):
    """Streams live webcam frames on Screen 2 and retains latest frame for check-in."""

    frame_ready = Signal(QImage)
    error_occurred = Signal(str)

    def __init__(self, camera_index: int = 0, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self._stop_event = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None

    def stop(self) -> None:
        self._stop_event.set()

    def get_latest_frame(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            return None if self._latest_frame is None else self._latest_frame.copy()

    def run(self) -> None:
        cap = None
        try:
            cap = cv2.VideoCapture(self.camera_index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            if not cap.isOpened():
                self.error_occurred.emit("Unable to access webcam for pre-drive check-in.")
                return

            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.05)
                    continue
                with self._frame_lock:
                    self._latest_frame = frame.copy()

                preview = frame.copy()
                h, w = preview.shape[:2]
                cv2.rectangle(
                    preview,
                    (int(w * 0.28), int(h * 0.16)),
                    (int(w * 0.72), int(h * 0.84)),
                    (17, 17, 17),
                    2,
                )
                self.frame_ready.emit(bgr_to_qimage(preview))
                time.sleep(0.035)
        except Exception as exc:
            self.error_occurred.emit(f"Camera error: {exc}")
        finally:
            if cap is not None:
                cap.release()


class PreDriveVerifyWorker(QThread):
    """Extracts 128-D probe embedding and calls POST /api/sessions/start off GUI thread."""

    finished_result = Signal(dict)

    def __init__(
        self,
        api_client: DriverApiClient,
        driver_id: int,
        frame_bgr: Optional[np.ndarray],
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.driver_id = driver_id
        self.frame_bgr = frame_bgr

    def run(self) -> None:
        if self.frame_bgr is None:
            self.finished_result.emit(
                {"ok": False, "message": "No webcam frame captured yet. Wait a moment and retry."}
            )
            return
        try:
            biometrics = FaceBiometrics(auto_download=True)
            probe, status = biometrics.extract_embedding(self.frame_bgr)
            if status == "NO_FACE":
                self.finished_result.emit(
                    {"ok": False, "message": "No face detected - look directly at the camera."}
                )
                return
            if status == "MULTIPLE_FACES":
                self.finished_result.emit(
                    {"ok": False, "message": "Multiple faces detected - ensure only the driver is in frame."}
                )
                return
            assert probe is not None
            res = self.api_client.start_session(
                driver_id=self.driver_id,
                face_embedding=probe,
            )
            self.finished_result.emit(res)
        except Exception as exc:
            self.finished_result.emit({"ok": False, "message": f"Verification error: {exc}"})


class DriveCameraWorker(QThread):
    """Runs webcam capture + existing src/ DMS evaluator off the Qt GUI thread."""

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
            evaluator = ExistingDMSEvaluator(enable_yolo=True)
            cap = cv2.VideoCapture(self.camera_index)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            if not cap.isOpened():
                self.error_occurred.emit("Unable to access webcam for active driving session.")
                return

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

                annotated, telemetry = evaluator.process_frame(
                    frame,
                    timestamp_ms=int(now * 1000),
                    show_landmarks=show_lm,
                    ear_threshold_override=ear_ovr,
                    simulated_behavior=sim_beh,
                )
                self.telemetry_ready.emit(telemetry)
                if show_cam:
                    self.frame_ready.emit(bgr_to_qimage(annotated))
                time.sleep(0.01)
        except Exception as exc:
            self.error_occurred.emit(f"DMS evaluator error: {exc}")
        finally:
            if evaluator is not None:
                evaluator.close()
            if cap is not None:
                cap.release()


class IdentityCheckWorker(QThread):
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
        try:
            biometrics = FaceBiometrics(auto_download=True)
        except Exception as exc:
            self.check_completed.emit(
                {"ok": False, "status": "ERROR", "message": str(exc)}
            )
            return

        remaining = self.interval_sec
        while not self._stop_event.is_set():
            self.countdown_tick.emit(remaining)
            if not self._sleep_interruptible(1.0):
                break
            remaining -= 1
            if remaining > 0:
                continue

            # Perform periodic identity check with NO_FACE grace retries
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

            if status == "OK" and probe is not None:
                res = self.api_client.post_identity_check(
                    self.session_id, face_embedding=probe, face_detected=True
                )
            else:
                res = self.api_client.post_identity_check(
                    self.session_id, face_embedding=None, face_detected=False
                )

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


class TelemetryBatchWorker(QThread):
    """Thread-safe queue flushing telemetry batches to FastAPI every 3 seconds."""

    flush_status = Signal(int, str)  # (total_uploaded, error_or_empty)

    def __init__(
        self,
        api_client: DriverApiClient,
        session_id: str,
        flush_interval_sec: float = BATCH_FLUSH_INTERVAL_SEC,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.session_id = session_id
        self.flush_interval_sec = flush_interval_sec
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._queue: deque[dict[str, Any]] = deque()
        self.total_uploaded = 0

    def enqueue(self, telemetry: dict[str, Any], duration_sec: float = 1.0) -> None:
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "behavior": str(telemetry.get("Behavior", "Normal")),
            "ear": telemetry.get("EAR"),
            "head_pose": str(telemetry.get("Head_Pose", "Unavailable")),
            "confidence": telemetry.get("Confidence"),
            "alert": bool(telemetry.get("alert_bool", False)),
            "duration_sec": float(duration_sec),
        }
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
            self.flush_status.emit(self.total_uploaded, "")
        else:
            # Re-queue failed batch at front for retry
            with self._lock:
                for item in reversed(batch):
                    self._queue.appendleft(item)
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
                # Backend unreachable; avoid infinite hang on shutdown
                break

    def run(self) -> None:
        while not self._stop_event.is_set():
            end = time.monotonic() + self.flush_interval_sec
            while not self._stop_event.is_set() and time.monotonic() < end:
                time.sleep(0.1)
            self._flush_once()
        self.flush_all()
