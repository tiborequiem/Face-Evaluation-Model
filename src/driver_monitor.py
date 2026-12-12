"""Integrated Phase 1 + Phase 2 monitor with alerts and CSV logging. Run from the project root."""
import argparse
from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import cv2
import mediapipe as mp

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from drowsiness_test import (
    create_landmarker,
    calculate_ear,
    draw_ear_indicators,
    RIGHT_EYE_INDICES,
    LEFT_EYE_INDICES,
    DROWSY_CONSECUTIVE_FRAMES,
)
from head_pose import estimate_head_pose
from calibration import StartupCalibration, DistractionDetector, CALIBRATION_SECONDS
from behavior_classifier import (
    CabinPerception,
    BehaviorClassifier,
    EarCallDetector,
    ObjectPersistence,
    build_driver_zone,
    build_ear_zone,
)
from milestone_2_3_alerts import RollingBlinkCounter, NonBlockingAudioAlert

YOLO_EVERY_N_FRAMES = 6
HAND_EVERY_N_FRAMES = 3
DROWSY_ALIASES = {"drowsy", "drowsiness", "sleepy", "eyes_closed", "fatigue"}


class REventLoggerClient:
    """Streams event payloads to the R CSV logger (src/milestone_2_4_logger.R)."""

    def __init__(
        self,
        log_dir: Path | str = "logs",
        session_id: str | None = None,
        flush_every: int = 10,
        file_path: Path | str | None = None,
        defer_write: bool = False,
    ) -> None:
        rscript = shutil.which("Rscript")
        if not rscript:
            raise RuntimeError("Rscript executable not found in PATH.")

        cmd = [
            rscript,
            str(SRC_DIR / "milestone_2_4_logger.R"),
            "--stream",
            "--log-dir",
            str(log_dir),
            "--flush-every",
            str(max(1, int(flush_every))),
        ]
        if session_id:
            cmd.extend(["--session-id", str(session_id)])
        if file_path is not None:
            cmd.extend(["--file-path", str(file_path)])
        if defer_write:
            cmd.append("--defer-write")

        self._lock = threading.Lock()
        self._closed = False
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        handshake_line = self._proc.stdout.readline() if self._proc.stdout else ""
        if self._proc.stdout is not None:
            self._proc.stdout.close()
        if not handshake_line:
            rc = self._proc.poll()
            raise RuntimeError(f"R event logger failed to start (exit code {rc}).")
        meta = json.loads(handshake_line)
        self.session_id: str = str(meta["session_id"])
        self.file_path: Path = Path(meta["file_path"])

    @staticmethod
    def _serialize_pose(head_pose):
        if head_pose is None or isinstance(head_pose, str):
            return head_pose
        if isinstance(head_pose, dict):
            return {k: float(v) for k, v in head_pose.items()}
        if isinstance(head_pose, (tuple, list)):
            return [float(v) for v in head_pose]
        return str(head_pose)

    def log_event(
        self,
        behavior: str,
        ear: float | None = None,
        head_pose=None,
        confidence: float | None = None,
        alert: bool = False,
        timestamp: str | None = None,
    ) -> None:
        payload = {
            "behavior": str(behavior),
            "ear": None if ear is None else float(ear),
            "head_pose": self._serialize_pose(head_pose),
            "confidence": None if confidence is None else float(confidence),
            "alert": bool(alert),
            "timestamp": timestamp,
        }
        line = json.dumps(payload) + "\n"
        with self._lock:
            if not self._closed and self._proc.stdin is not None:
                self._proc.stdin.write(line)
                self._proc.stdin.flush()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._proc.stdin is not None:
                try:
                    self._proc.stdin.write(json.dumps({"__cmd__": "close"}) + "\n")
                    self._proc.stdin.flush()
                    self._proc.stdin.close()
                except OSError:
                    pass
        try:
            self._proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()


class AsyncSnapshotWriter:
    """Writes JPEG preview frames and JSON live state off the camera thread."""

    def __init__(self, preview_path: Path | None, state_path: Path | None) -> None:
        self.preview_path = preview_path
        self.state_path = state_path
        self._queue: queue.Queue = queue.Queue(maxsize=1)
        self._stop = threading.Event()
        self._thread = None
        if preview_path is not None or state_path is not None:
            if preview_path is not None:
                preview_path.parent.mkdir(parents=True, exist_ok=True)
            if state_path is not None:
                state_path.parent.mkdir(parents=True, exist_ok=True)
            self._thread = threading.Thread(target=self._worker, daemon=True)
            self._thread.start()

    def submit(self, frame, payload: dict | None) -> None:
        if self._thread is None:
            return
        item = (frame.copy() if frame is not None else None, payload)
        if self._queue.full():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            pass

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                frame, payload = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if frame is not None and self.preview_path is not None:
                tmp_preview = self.preview_path.with_name(
                    f".{self.preview_path.stem}.tmp{self.preview_path.suffix}"
                )
                if cv2.imwrite(str(tmp_preview), frame, [cv2.IMWRITE_JPEG_QUALITY, 75]):
                    os.replace(tmp_preview, self.preview_path)
            if payload is not None and self.state_path is not None:
                tmp_state = self.state_path.with_name(
                    f".{self.state_path.stem}.tmp{self.state_path.suffix}"
                )
                tmp_state.write_text(json.dumps(payload), encoding="utf-8")
                os.replace(tmp_state, self.state_path)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


def describe_violation(
    state: str,
    relative,
    drowsy: bool,
    subtle_fatigue: bool,
    calibration_elapsed: float,
    extreme_turn: bool = False,
    turn_direction: str | None = None,
    phone_at_ear: bool = False,
) -> tuple[str, str, tuple[int, int, int]]:
    """Returns (video_banner_title, subtitle, BGR_color) for a driver state."""
    if state == "Calibrating":
        return (
            f"CALIBRATING BASELINE ({min(calibration_elapsed, CALIBRATION_SECONDS):.1f}/5.0s)",
            "Look straight ahead with eyes open",
            (82, 82, 78),
        )
    if state == "Drowsy":
        if drowsy:
            return (
                "VIOLATION: DROWSY - EYES CLOSED",
                "Prolonged eye closure detected - pull over or rest",
                (38, 38, 220),
            )
        return (
            "VIOLATION: DROWSY - FATIGUE BLINKS",
            "Abnormal blink rate detected - stay alert",
            (38, 38, 220),
        )
    if state == "Distracted":
        if extreme_turn:
            detail = "LOOKING AWAY (90 DEG / PROFILE)"
        elif turn_direction:
            detail = f"LOOKING AWAY ({turn_direction})"
        else:
            detail = "LOOKING AWAY / DISTRACTED"
            if relative is not None:
                pitch, yaw, _ = relative
                if abs(yaw) > 25.0 and abs(pitch) > 20.0:
                    detail = "LOOKING AWAY (SIDE & DOWN/UP)"
                elif abs(yaw) > 25.0:
                    detail = "LOOKING AWAY (HEAD TURNED)"
                elif abs(pitch) > 20.0:
                    detail = "LOOKING AWAY (HEAD UP/DOWN)"
        return (
            f"VIOLATION: {detail}",
            "Eyes / head turned off the road - focus ahead",
            (6, 119, 217),
        )
    if state == "Using Phone":
        if phone_at_ear:
            return (
                "VIOLATION: PHONE CALL AT EAR",
                "Phone / hand held to ear - use hands-free or pull over",
                (12, 88, 234),
            )
        return (
            "VIOLATION: MOBILE PHONE USE",
            "Handheld phone detected - put phone away",
            (12, 88, 234),
        )
    if state == "Eating":
        return (
            "VIOLATION: EATING WHILE DRIVING",
            "Eating behavior detected - keep hands on wheel",
            (235, 99, 37),
        )
    if state == "Drinking":
        return (
            "VIOLATION: DRINKING WHILE DRIVING",
            "Drinking behavior detected - keep eyes on road",
            (110, 118, 15),
        )
    if state == "No Driver":
        return (
            "VIOLATION: NO DRIVER DETECTED",
            "Driver absent from seat - immediate attention required",
            (38, 38, 220),
        )
    if state == "Possible Child":
        return (
            "ADVISORY: SECONDARY OCCUPANT",
            "Smaller passenger detected in cabin",
            (6, 119, 217),
        )
    return (
        "SAFE DRIVING",
        "No active violations detected",
        (61, 128, 21),
    )


def normalize_behavior_state(state: str) -> str:
    cleaned = (state or "Normal").strip()
    if cleaned.lower() in DROWSY_ALIASES:
        return "Drowsy"
    return cleaned


def run_driver_monitor(
    camera_index=0,
    width=640,
    height=480,
    log_every_n_frames=5,
    csv_path=None,
    session_id=None,
    headless=False,
    preview_jpg=None,
    stop_file=None,
    state_json=None,
    save_on_stop=False,
    clean_feed=False,
):
    cap = cv2.VideoCapture(camera_index)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    landmarker = None
    calibration = StartupCalibration()
    distraction = DistractionDetector()
    yolo_path = str(PROJECT_ROOT / "yolov8n.pt") if (PROJECT_ROOT / "yolov8n.pt").exists() else "yolov8n.pt"
    perception = CabinPerception(model_name=yolo_path, conf_threshold=0.45, phone_ear_conf=0.22, imgsz=416)
    ear_call_detector = EarCallDetector()
    obj_smoother = ObjectPersistence(confirm_cycles=2, hold_seconds=0.45)
    classifier = BehaviorClassifier()
    blink_counter = RollingBlinkCounter(ear_threshold=0.21)
    audio_alert = NonBlockingAudioAlert()
    flush_every = 10 if (csv_path is None and not headless) else 25
    logger = REventLoggerClient(
        log_dir=PROJECT_ROOT / "logs",
        session_id=session_id,
        flush_every=flush_every,
        file_path=csv_path,
        defer_write=save_on_stop,
    )

    stop_requested = False

    def _handle_sig(signum, frame_obj):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)

    preview_path = Path(preview_jpg) if preview_jpg else None
    state_path = Path(state_json) if state_json else None
    snapshot_writer = AsyncSnapshotWriter(preview_path, state_path)
    stop_path = Path(stop_file) if stop_file else None
    logged_rows = 0
    last_state_push = 0.0

    closed_frames = 0
    was_calibrated = False
    frame_count = 0
    last_yolo = (None, 0.0, False, [], False)
    smoothed_obj = (None, 0.0)
    last_ear_call = (False, 0.0)
    last_person_seen = -1e9
    last_timestamp = -1
    previous = time.monotonic()
    fps = 0.0
    last_sound_state = None
    event_history = deque(maxlen=6)
    last_history_state = None

    try:
        if not cap.isOpened():
            print("Error: unable to access camera.")
            return
        landmarker = create_landmarker()
        print("Notice     : Educational prototype only - not a certified safety system.")
        print(f"Session ID : {logger.session_id}")
        print(f"Logging to : {logger.file_path}")

        while not stop_requested:
            if stop_path is not None and stop_path.exists():
                break
            ok, frame = cap.read()
            if not ok or frame is None:
                print("Warning: camera frame unavailable.")
                break

            h, w = frame.shape[:2]
            now = time.monotonic()
            delta = now - previous
            previous = now
            if delta > 0:
                fps = 1 / delta if fps == 0 else 0.9 * fps + 0.1 / delta

            timestamp = max(last_timestamp + 1, int(now * 1000))
            last_timestamp = timestamp
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = landmarker.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), timestamp
            )
            landmarks = result.face_landmarks[0] if result.face_landmarks else None

            ear = None
            angles = None
            relative = None
            if landmarks is not None:
                right, rp = calculate_ear(landmarks, RIGHT_EYE_INDICES, w, h)
                left, lp = calculate_ear(landmarks, LEFT_EYE_INDICES, w, h)
                ear = (right + left) / 2
                pose = estimate_head_pose(landmarks, w, h)
                if pose is not None:
                    angles, nose, tip = pose
                    if not clean_feed:
                        cv2.line(frame, nose, tip, (255, 180, 0), 2, cv2.LINE_AA)
                active_thresh = calibration.ear_threshold if calibration.ready else blink_counter.ear_threshold
                if not clean_feed:
                    ear_color = (0, 0, 255) if ear < active_thresh else (0, 255, 0)
                    draw_ear_indicators(frame, rp, ear_color)
                    draw_ear_indicators(frame, lp, ear_color)

            if calibration.ready and not was_calibrated:
                was_calibrated = True
                if calibration.ear_threshold is not None:
                    blink_counter.ear_threshold = calibration.ear_threshold
                blink_counter.reset(now)
            elif calibration.ready and calibration.ear_threshold is not None:
                blink_counter.ear_threshold = calibration.ear_threshold

            blink_stats = blink_counter.update(ear, now=now) if calibration.ready else blink_counter.update(None, now=now)

            if not calibration.ready:
                calibration.update(now, ear if ear is not None else float("nan"), angles)

            frame_count += 1
            driver_zone = build_driver_zone(landmarks, w, h)
            ear_zone = build_ear_zone(landmarks, w, h)
            if frame_count % YOLO_EVERY_N_FRAMES == 0:
                last_yolo = perception.detect(frame, driver_zone, ear_zone=ear_zone)
                smoothed_obj = obj_smoother.update(now, last_yolo[0], last_yolo[1])
            _, _, child_detected, obj_boxes, person_detected = last_yolo
            if person_detected:
                last_person_seen = now
            person_present = person_detected or ((now - last_person_seen) <= 0.6)
            obj_behavior, obj_conf = smoothed_obj

            if calibration.ready and (frame_count % HAND_EVERY_N_FRAMES == 0):
                last_ear_call = ear_call_detector.detect(rgb, timestamp, landmarks, w, h, now)
            elif not calibration.ready:
                last_ear_call = (False, 0.0)
            ear_call_active, ear_call_conf = last_ear_call

            if ear_call_active:
                obj_behavior = "Using Phone"
                obj_conf = max(obj_conf, ear_call_conf)

            drowsy = False
            distracted = False
            if calibration.ready:
                if ear is not None and ear < calibration.ear_threshold:
                    closed_frames += 1
                else:
                    closed_frames = 0
                drowsy = closed_frames >= DROWSY_CONSECUTIVE_FRAMES
                if angles is not None:
                    relative = calibration.relative_angles(angles)
                distracted = distraction.update(now, relative, person_detected=person_present)

            if not clean_feed:
                for (x1, y1, x2, y2), label, bgr in obj_boxes:
                    cv2.rectangle(frame, (x1, y1), (x2, y2), bgr, 2)
                    cv2.putText(
                        frame, label, (x1, max(20, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, bgr, 2
                    )

            raw_state, conf, alert_on = classifier.classify(
                now=now,
                calibrated=calibration.ready,
                face_detected=landmarks is not None,
                person_detected=person_detected,
                drowsy=drowsy,
                distracted=distracted,
                obj_behavior=obj_behavior,
                obj_conf=obj_conf,
                child_detected=child_detected,
                subtle_fatigue=blink_stats.subtle_fatigue,
            )

            state = normalize_behavior_state(raw_state)

            sound_fired = False
            if calibration.ready:
                if state == "Drowsy" and not drowsy and blink_stats.subtle_fatigue:
                    sound_fired = audio_alert.trigger("SubtleFatigue", now=now)
                    if sound_fired:
                        last_sound_state = "SubtleFatigue"
                else:
                    sound_fired = audio_alert.trigger(state, now=now)
                    if sound_fired:
                        last_sound_state = state

            effective_alert = alert_on or sound_fired
            if state != "Calibrating" and state != last_history_state:
                stamp = datetime.now().strftime("%H:%M:%S")
                tag = " [!]" if effective_alert else ""
                event_history.appendleft(f"{stamp} {state}{tag}")
                last_history_state = state

            should_log = (
                effective_alert
                or state != "Normal"
                or (frame_count % max(1, log_every_n_frames) == 0)
            )
            if should_log:
                logger.log_event(
                    behavior=state,
                    ear=ear,
                    head_pose=relative if relative is not None else angles,
                    confidence=conf,
                    alert=effective_alert,
                )
                logged_rows += 1

            viol_title, viol_subtitle, viol_bgr = describe_violation(
                state=state,
                relative=relative,
                drowsy=drowsy,
                subtle_fatigue=blink_stats.subtle_fatigue,
                calibration_elapsed=calibration.elapsed,
                extreme_turn=distraction.extreme_turn,
                turn_direction=distraction.last_direction,
                phone_at_ear=ear_call_active,
            )

            if clean_feed:
                # Draw only a clean violation callout bar directly on the video (no landmark clutter)
                if effective_alert:
                    cv2.rectangle(frame, (0, 0), (w - 1, h - 1), viol_bgr, 4)
                    banner_txt = f"{viol_title}  ({int(round(conf * 100))}%)"
                else:
                    banner_txt = viol_title
                cv2.rectangle(frame, (0, h - 36), (w, h), viol_bgr, -1)
                cv2.putText(
                    frame,
                    banner_txt,
                    (12, h - 12),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.56,
                    (255, 255, 255),
                    2 if effective_alert else 1,
                    cv2.LINE_AA,
                )
            else:
                if state == "Calibrating":
                    status = "CALIBRATING: look ahead, eyes open"
                    color = (0, 130, 190)
                elif state == "No Driver":
                    status = "ALERT: NO DRIVER DETECTED!"
                    color = (0, 0, 220)
                elif effective_alert:
                    status = f"{viol_title} ({conf:.2f})"
                    color = (0, 0, 210)
                elif ear is None or angles is None:
                    status = f"STATE: {state} (limited face/pose)"
                    color = (0, 130, 190)
                else:
                    status = f"STATE: {state} | ALERT: OFF"
                    color = (0, 150, 0)

                ear_text = "--" if ear is None else f"{ear:.3f}"
                threshold = "--" if not calibration.ready else f"{calibration.ear_threshold:.3f}"
                sound_status = last_sound_state if last_sound_state else "Ready"
                lines = [
                    f"Session: {logger.session_id} | FPS: {fps:.1f}",
                    f"EAR: {ear_text} | Threshold: {threshold}",
                    f"Closed frames: {closed_frames}/{DROWSY_CONSECUTIVE_FRAMES}",
                    f"Blinks/min: {blink_stats.bpm:.1f} ({blink_stats.total_blinks_in_window}) | Sound: {sound_status}",
                ]
                shown = relative if relative is not None else angles
                lines.append(
                    "Pose: unavailable"
                    if shown is None
                    else f"Pitch: {shown[0]:.1f}  Yaw: {shown[1]:.1f}  Roll: {shown[2]:.1f}"
                )
                lines.append("Pose relative to baseline" if relative is not None else "Raw pose (degrees)")
                if not calibration.ready:
                    lines.append(
                        f"Calibration: {min(calibration.elapsed, CALIBRATION_SECONDS):.1f}/5 s | {len(calibration.samples)} samples"
                    )
                lines.append("Q: quit | R: recalibrate")
                lines.append("Prototype only - not a certified safety system")

                cv2.rectangle(frame, (8, 8), (min(w - 1, 395), 15 + 22 * len(lines)), (0, 0, 0), -1)
                for i, line in enumerate(lines):
                    cv2.putText(
                        frame,
                        line,
                        (15, 28 + 22 * i),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.44,
                        (230, 230, 230),
                        1,
                        cv2.LINE_AA,
                    )

                if w >= 600 and event_history:
                    hx1 = max(402, w - 230)
                    hy2 = 15 + 21 * (len(event_history) + 1)
                    cv2.rectangle(frame, (hx1, 8), (w - 8, hy2), (0, 0, 0), -1)
                    cv2.putText(
                        frame,
                        "Recent Events",
                        (hx1 + 8, 26),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.46,
                        (120, 220, 255),
                        1,
                        cv2.LINE_AA,
                    )
                    for idx, item in enumerate(event_history, start=1):
                        item_color = (120, 140, 255) if "[!]" in item else (220, 220, 220)
                        cv2.putText(
                            frame,
                            item,
                            (hx1 + 8, 26 + 21 * idx),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.41,
                            item_color,
                            1,
                            cv2.LINE_AA,
                        )

                cv2.rectangle(frame, (0, h - 36), (w, h), color, -1)
                cv2.putText(
                    frame,
                    status,
                    (10, h - 12),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )

            send_preview = preview_path is not None and (frame_count % 3 == 0)
            send_state = state_path is not None and ((now - last_state_push) >= 0.45)
            if send_preview or send_state:
                payload = None
                if send_state:
                    last_state_push = now
                    shown_pose = relative if relative is not None else angles
                    pose_str = (
                        "Unavailable"
                        if shown_pose is None
                        else f"P:{shown_pose[0]:.1f} | Y:{shown_pose[1]:.1f} | R:{shown_pose[2]:.1f}"
                    )
                    payload = {
                        "session_id": logger.session_id,
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                        "behavior": state,
                        "violation_title": viol_title,
                        "violation_subtitle": viol_subtitle,
                        "ear": None if ear is None else round(float(ear), 4),
                        "ear_threshold": None if not calibration.ready else round(float(calibration.ear_threshold), 4),
                        "head_pose": pose_str,
                        "confidence": round(float(conf), 3),
                        "alert": bool(effective_alert),
                        "fps": round(float(fps), 1),
                        "bpm": round(float(blink_stats.bpm), 1),
                        "calibrating": not calibration.ready,
                        "calibration_pct": round(min(100.0, (calibration.elapsed / CALIBRATION_SECONDS) * 100.0), 1),
                        "logged_rows": logged_rows,
                        "csv_path": str(logger.file_path),
                    }
                snapshot_writer.submit(frame if send_preview else None, payload)

            if not headless:
                cv2.imshow("DMS - Monitor", frame)
                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
                if key == ord("r"):
                    calibration.reset()
                    was_calibrated = False
                    distraction = DistractionDetector()
                    ear_call_detector.reset()
                    obj_smoother.reset()
                    classifier = BehaviorClassifier()
                    blink_counter.reset(now)
                    closed_frames = 0
                    last_sound_state = None
                    last_yolo = (None, 0.0, False, [], False)
                    smoothed_obj = (None, 0.0)
                    last_ear_call = (False, 0.0)
                    event_history.clear()
                    last_history_state = None
            else:
                time.sleep(0.005)
    finally:
        snapshot_writer.close()
        audio_alert.close()
        logger.close()
        ear_call_detector.close()
        if landmarker is not None:
            landmarker.close()
        cap.release()
        if not headless:
            cv2.destroyAllWindows()
        if stop_path is not None and stop_path.exists():
            try:
                stop_path.unlink()
            except OSError:
                pass
        print(f"\nSession ID : {logger.session_id}")
        print(f"CSV log    : {logger.file_path}")
        print(f"Report cmd : Rscript src/milestone_2_5_dashboard.R --csv {logger.file_path} --out reports")
        print("Or latest  : Rscript src/milestone_2_5_dashboard.R --latest --out reports")


def main():
    parser = argparse.ArgumentParser(description="Real-Time Driver Monitoring System")
    parser.add_argument("--camera", type=int, default=0, help="Camera device index")
    parser.add_argument("--width", type=int, default=640, help="Frame width")
    parser.add_argument("--height", type=int, default=480, help="Frame height")
    parser.add_argument("--log-every", type=int, default=5, help="Log Normal frame every N frames")
    parser.add_argument("--csv", type=str, default=None, help="Explicit output CSV path")
    parser.add_argument("--session-id", type=str, default=None, help="Explicit Session_ID")
    parser.add_argument("--headless", action="store_true", help="Run without OpenCV GUI window")
    parser.add_argument("--preview-jpg", type=str, default=None, help="Optional JPEG preview output path")
    parser.add_argument("--stop-file", type=str, default=None, help="Optional stop-signal file path")
    parser.add_argument("--state-json", type=str, default=None, help="Optional atomic live state JSON path")
    parser.add_argument("--save-on-stop", action="store_true", help="Buffer CSV rows in memory and write on session end")
    parser.add_argument("--clean-feed", action="store_true", help="Do not draw landmarks, boxes, or HUD overlays on camera frames")
    args = parser.parse_args()

    run_driver_monitor(
        camera_index=args.camera,
        width=args.width,
        height=args.height,
        log_every_n_frames=args.log_every,
        csv_path=args.csv,
        session_id=args.session_id,
        headless=args.headless,
        preview_jpg=args.preview_jpg,
        stop_file=args.stop_file,
        state_json=args.state_json,
        save_on_stop=args.save_on_stop,
        clean_feed=args.clean_feed,
    )


if __name__ == "__main__":
    main()