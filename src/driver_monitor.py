"""Integrated Phase 1 + Phase 2 monitor with alerts and CSV logging. Run from the project root."""
from pathlib import Path
import sys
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
from behavior_classifier import CabinPerception, BehaviorClassifier, build_driver_zone
from milestone_2_3_alerts import RollingBlinkCounter, NonBlockingAudioAlert
from milestone_2_4_logger import CsvEventLogger

YOLO_EVERY_N_FRAMES = 3
DROWSY_ALIASES = {"drowsy", "drowsiness", "sleepy", "eyes_closed", "fatigue"}


def normalize_behavior_state(state: str) -> str:
    cleaned = (state or "Normal").strip()
    if cleaned.lower() in DROWSY_ALIASES:
        return "Drowsy"
    return cleaned


def run_driver_monitor(camera_index=0, width=640, height=480, log_every_n_frames=5):
    cap = cv2.VideoCapture(camera_index)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    landmarker = None
    calibration = StartupCalibration()
    distraction = DistractionDetector()
    perception = CabinPerception(model_name="yolov8n.pt", conf_threshold=0.45, imgsz=480)
    classifier = BehaviorClassifier()
    blink_counter = RollingBlinkCounter(ear_threshold=0.21)
    audio_alert = NonBlockingAudioAlert()
    logger = CsvEventLogger()

    closed_frames = 0
    was_calibrated = False
    frame_count = 0
    last_yolo = (None, 0.0, False, [], False)
    last_timestamp = -1
    previous = time.monotonic()
    fps = 0.0
    last_sound_state = None

    try:
        if not cap.isOpened():
            print("Error: unable to access camera.")
            return
        landmarker = create_landmarker()
        print(f"Session ID: {logger.session_id}")
        print(f"Logging to: {logger.file_path}")

        while True:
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
                    cv2.line(frame, nose, tip, (255, 180, 0), 2, cv2.LINE_AA)
                active_thresh = calibration.ear_threshold if calibration.ready else blink_counter.ear_threshold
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
                distracted = distraction.update(now, relative)

            frame_count += 1
            driver_zone = build_driver_zone(landmarks, w, h)
            if frame_count % YOLO_EVERY_N_FRAMES == 0:
                last_yolo = perception.detect(frame, driver_zone)
            obj_behavior, obj_conf, child_detected, obj_boxes, person_detected = last_yolo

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
            )

            state = normalize_behavior_state(raw_state)

            sound_fired = False
            if calibration.ready:
                sound_fired = audio_alert.trigger(state, now=now)
                if not sound_fired and blink_stats.subtle_fatigue and state == "Normal":
                    sound_fired = audio_alert.trigger("SubtleFatigue", now=now)
                if sound_fired:
                    last_sound_state = state if state != "Normal" else "SubtleFatigue"

            should_log = (
                alert_on
                or sound_fired
                or state != "Normal"
                or (frame_count % max(1, log_every_n_frames) == 0)
            )
            if should_log:
                logger.log_event(
                    behavior=state,
                    ear=ear,
                    head_pose=relative if relative is not None else angles,
                    confidence=conf,
                    alert=alert_on or sound_fired,
                )

            if state == "Calibrating":
                status = "CALIBRATING: look ahead, eyes open"
                color = (0, 130, 190)
            elif state == "No Driver":
                status = "ALERT: NO DRIVER DETECTED!"
                color = (0, 0, 220)
            elif alert_on or sound_fired:
                status = f"ALERT: {state} (conf: {conf:.2f})"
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

            cv2.rectangle(frame, (8, 8), (min(w - 1, 500), 15 + 23 * len(lines)), (0, 0, 0), -1)
            for i, line in enumerate(lines):
                cv2.putText(
                    frame,
                    line,
                    (15, 29 + 23 * i),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.48,
                    (230, 230, 230),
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
            cv2.imshow("DMS - Monitor", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                calibration.reset()
                was_calibrated = False
                distraction = DistractionDetector()
                classifier = BehaviorClassifier()
                blink_counter.reset(now)
                closed_frames = 0
                last_sound_state = None
                last_yolo = (None, 0.0, False, [], False)
    finally:
        audio_alert.close()
        logger.close()
        if landmarker is not None:
            landmarker.close()
        cap.release()
        cv2.destroyAllWindows()
        print(f"\nSession ID : {logger.session_id}")
        print(f"CSV log    : {logger.file_path}")
        print(f"Report cmd : ./.venv/bin/python src/milestone_2_5_dashboard.py --csv {logger.file_path} --out reports")
        print("Or latest  : ./.venv/bin/python src/milestone_2_5_dashboard.py --latest --out reports")


if __name__ == "__main__":
    run_driver_monitor()