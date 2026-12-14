"""Thin adapter reusing the existing src/ DMS evaluation pipeline without rewriting it."""

from __future__ import annotations

import sys
import time
from typing import Any, Optional

import cv2
import mediapipe as mp
import numpy as np

from app.config import REPO_ROOT, SRC_DIR
from app.liveness import StillnessDetector

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from behavior_classifier import (  # noqa: E402
    BehaviorClassifier,
    EarCallDetector,
    ObjectPersistence,
    build_driver_zone,
    build_ear_zone,
)
from calibration import (  # noqa: E402
    CALIBRATION_SECONDS,
    DistractionDetector,
    StartupCalibration,
)
from driver_monitor import (  # noqa: E402
    HAND_EVERY_N_FRAMES,
    YOLO_EVERY_N_FRAMES,
    describe_violation,
    normalize_behavior_state,
)
from drowsiness_test import (  # noqa: E402
    DROWSY_CONSECUTIVE_FRAMES,
    LEFT_EYE_INDICES,
    RIGHT_EYE_INDICES,
    calculate_ear,
    create_landmarker,
    draw_ear_indicators,
)
from head_pose import estimate_head_pose  # noqa: E402
from milestone_2_3_alerts import RollingBlinkCounter  # noqa: E402

try:
    from behavior_classifier import CabinPerception  # noqa: E402
except Exception:
    CabinPerception = None


def classify_head_pose_label(angles: Optional[tuple[float, float, float]]) -> str:
    """Map (pitch, yaw, roll) degrees into clean Head_Pose bucket labels."""
    if angles is None:
        return "Unavailable"
    pitch, yaw, _ = angles
    if abs(pitch) > 14.0 and abs(yaw) > 14.0:
        return "Down/Side"
    if pitch > 12.0:
        return "Down"
    if yaw <= -15.0:
        return "Left"
    if yaw >= 15.0:
        return "Right"
    return "Forward"


class ExistingDMSEvaluator:
    """Per-frame wrapper around existing src/ MediaPipe, EAR, Head Pose, and YOLO modules."""

    def __init__(self, enable_yolo: bool = True) -> None:
        self.landmarker = create_landmarker()
        self.calibration = StartupCalibration()
        self.distraction = DistractionDetector()
        self.classifier = BehaviorClassifier()
        self.ear_call_detector = EarCallDetector()
        self.obj_smoother = ObjectPersistence(confirm_cycles=2, hold_seconds=0.45)
        self.blink_counter = RollingBlinkCounter(ear_threshold=0.21)
        self.stillness = StillnessDetector()

        self.perception = None
        if enable_yolo and CabinPerception is not None:
            yolo_weights = REPO_ROOT / "yolov8n.pt"
            if yolo_weights.exists():
                try:
                    self.perception = CabinPerception(
                        model_name=str(yolo_weights),
                        conf_threshold=0.45,
                        phone_ear_conf=0.22,
                        imgsz=416,
                    )
                except Exception:
                    self.perception = None

        self.closed_frames = 0
        self.was_calibrated = False
        self.frame_count = 0
        self.last_yolo: tuple[Any, float, bool, list[Any], bool] = (None, 0.0, False, [], False)
        self.smoothed_obj: tuple[Optional[str], float] = (None, 0.0)
        self.last_ear_call: tuple[bool, float] = (False, 0.0)
        self.last_person_seen = -1e9
        self.last_timestamp_ms = -1
        self._incap_since: Optional[float] = None

    def reset(self, now: Optional[float] = None) -> None:
        ts = now if now is not None else time.monotonic()
        self.calibration.reset()
        self.distraction = DistractionDetector()
        self.classifier = BehaviorClassifier()
        self.ear_call_detector.reset()
        self.obj_smoother.reset()
        self.blink_counter.reset(ts)
        self.stillness.reset()
        self.closed_frames = 0
        self.was_calibrated = False
        self.last_yolo = (None, 0.0, False, [], False)
        self.smoothed_obj = (None, 0.0)
        self.last_ear_call = (False, 0.0)
        self.last_person_seen = -1e9
        self._incap_since = None

    def process_frame(
        self,
        frame_bgr: np.ndarray,
        timestamp_ms: Optional[int] = None,
        show_landmarks: bool = True,
        ear_threshold_override: Optional[float] = None,
        simulated_behavior: Optional[str] = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        """Evaluate one BGR frame using existing src/ logic and return (annotated_bgr, telemetry)."""
        now = time.monotonic()
        if timestamp_ms is None:
            timestamp_ms = int(now * 1000)
        timestamp_ms = max(self.last_timestamp_ms + 1, int(timestamp_ms))
        self.last_timestamp_ms = timestamp_ms

        annotated = frame_bgr.copy()
        h, w = annotated.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self.landmarker.detect_for_video(mp_image, timestamp_ms)
        landmarks = result.face_landmarks[0] if result.face_landmarks else None

        ear: Optional[float] = None
        angles: Optional[tuple[float, float, float]] = None
        relative: Optional[tuple[float, float, float]] = None

        if landmarks is not None:
            right, rp = calculate_ear(landmarks, RIGHT_EYE_INDICES, w, h)
            left, lp = calculate_ear(landmarks, LEFT_EYE_INDICES, w, h)
            ear = (right + left) / 2.0

            pose = estimate_head_pose(landmarks, w, h)
            if pose is not None:
                angles, nose, tip = pose
                if show_landmarks:
                    cv2.line(annotated, nose, tip, (255, 180, 0), 2, cv2.LINE_AA)

            active_thresh = (
                float(ear_threshold_override)
                if ear_threshold_override is not None
                else (self.calibration.ear_threshold if self.calibration.ready else self.blink_counter.ear_threshold)
            )
            if show_landmarks:
                ear_color = (0, 0, 255) if ear < active_thresh else (0, 255, 0)
                draw_ear_indicators(annotated, rp, ear_color)
                draw_ear_indicators(annotated, lp, ear_color)

        if self.calibration.ready and not self.was_calibrated:
            self.was_calibrated = True
            if self.calibration.ear_threshold is not None:
                self.blink_counter.ear_threshold = self.calibration.ear_threshold
            self.blink_counter.reset(now)
        elif self.calibration.ready and self.calibration.ear_threshold is not None:
            self.blink_counter.ear_threshold = self.calibration.ear_threshold

        blink_stats = (
            self.blink_counter.update(ear, now=now)
            if self.calibration.ready
            else self.blink_counter.update(None, now=now)
        )

        if not self.calibration.ready:
            self.calibration.update(now, ear if ear is not None else float("nan"), angles)

        self.frame_count += 1
        driver_zone = build_driver_zone(landmarks, w, h)
        ear_zone = build_ear_zone(landmarks, w, h)

        if self.perception is not None and (self.frame_count % YOLO_EVERY_N_FRAMES == 0):
            self.last_yolo = self.perception.detect(frame_bgr, driver_zone, ear_zone=ear_zone)
            self.smoothed_obj = self.obj_smoother.update(now, self.last_yolo[0], self.last_yolo[1])
        elif self.perception is None:
            self.last_yolo = (None, 0.0, False, [], landmarks is not None)

        _, _, child_detected, obj_boxes, person_detected = self.last_yolo
        if person_detected or landmarks is not None:
            self.last_person_seen = now
        person_present = person_detected or ((now - self.last_person_seen) <= 0.6)
        obj_behavior, obj_conf = self.smoothed_obj

        if self.calibration.ready and (self.frame_count % HAND_EVERY_N_FRAMES == 0):
            self.last_ear_call = self.ear_call_detector.detect(
                rgb, timestamp_ms, landmarks, w, h, now
            )
        elif not self.calibration.ready:
            self.last_ear_call = (False, 0.0)
        ear_call_active, ear_call_conf = self.last_ear_call

        if ear_call_active:
            obj_behavior = "Using Phone"
            obj_conf = max(obj_conf, ear_call_conf)

        if simulated_behavior in ("Using Phone", "Eating", "Drinking"):
            obj_behavior = simulated_behavior
            obj_conf = max(obj_conf, 0.91)

        drowsy = False
        distracted = False
        effective_ear_thresh = (
            float(ear_threshold_override)
            if ear_threshold_override is not None
            else (self.calibration.ear_threshold if self.calibration.ready else 0.20)
        )
        if self.calibration.ready:
            if ear is not None and ear < effective_ear_thresh:
                self.closed_frames += 1
            else:
                self.closed_frames = 0
            drowsy = self.closed_frames >= DROWSY_CONSECUTIVE_FRAMES
            if angles is not None:
                relative = self.calibration.relative_angles(angles)
            distracted = self.distraction.update(now, relative, person_detected=person_present)

        # Deterministic simulation overrides for testing alerts & telemetry
        sim_active = simulated_behavior in (
            "Using Phone",
            "Eating",
            "Drinking",
            "Drowsy",
            "Distracted",
            "Incapacitation",
        )
        if simulated_behavior == "Drowsy":
            drowsy = True
        elif simulated_behavior == "Distracted":
            distracted = True
        elif simulated_behavior in ("Using Phone", "Eating", "Drinking"):
            # Ensure clicking the demo button doesn't mask the simulated action with Distracted/Drowsy
            drowsy = False
            distracted = False

        # Mid-drive acute incapacitation / medical slump check (forward slump + closed eyes or prolonged closure)
        slump_pitch = relative[0] >= 20.0 if relative is not None else False
        prolonged_unresponsive = (
            self.calibration.ready
            and landmarks is not None
            and (
                (drowsy and slump_pitch)
                or self.closed_frames >= max(45, DROWSY_CONSECUTIVE_FRAMES * 3)
            )
        )
        if prolonged_unresponsive:
            if self._incap_since is None:
                self._incap_since = now
            incapacitated = (now - self._incap_since) >= 2.2
        else:
            self._incap_since = None
            incapacitated = False

        if simulated_behavior == "Incapacitation":
            incapacitated = True

        if show_landmarks:
            for (x1, y1, x2, y2), label, bgr in obj_boxes:
                cv2.rectangle(annotated, (x1, y1), (x2, y2), bgr, 2)
                cv2.putText(
                    annotated,
                    label,
                    (x1, max(20, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    bgr,
                    2,
                )

        raw_state, conf, alert_on = self.classifier.classify(
            now=now,
            calibrated=True if sim_active else self.calibration.ready,
            face_detected=True if sim_active else (landmarks is not None),
            person_detected=True if sim_active else person_present,
            drowsy=drowsy,
            distracted=distracted,
            obj_behavior=obj_behavior,
            obj_conf=obj_conf,
            child_detected=child_detected,
            subtle_fatigue=False if sim_active else blink_stats.subtle_fatigue,
        )
        state = normalize_behavior_state(raw_state)

        viol_title, viol_subtitle, _ = describe_violation(
            state=state,
            relative=relative,
            drowsy=drowsy,
            subtle_fatigue=blink_stats.subtle_fatigue,
            calibration_elapsed=self.calibration.elapsed,
            extreme_turn=self.distraction.extreme_turn,
            turn_direction=self.distraction.last_direction,
            phone_at_ear=ear_call_active,
        )
        if incapacitated:
            state = "Incapacitation"
            conf = max(float(conf), 0.96)
            alert_on = True
            viol_title = "EMERGENCY: MEDICAL / INCAPACITATION"
            viol_subtitle = "Unresponsive slump or blackout risk detected - pull over safely!"

        shown_pose = relative if relative is not None else angles
        head_pose_label = classify_head_pose_label(shown_pose)
        calibration_pct = round(
            min(100.0, (self.calibration.elapsed / CALIBRATION_SECONDS) * 100.0), 1
        )
        liveness_info = (
            self.stillness.update(now, ear, shown_pose)
            if self.calibration.ready and landmarks is not None
            else {"status": "WARMING", "is_still": False, "span_sec": 0.0}
        )

        telemetry = {
            "Behavior": state,
            "EAR": None if ear is None else round(float(ear), 4),
            "Head_Pose": head_pose_label,
            "head_pose_angles": None if shown_pose is None else tuple(round(float(v), 1) for v in shown_pose),
            "Confidence": round(float(conf), 3),
            "Alert": "ON" if alert_on else "OFF",
            "alert_bool": bool(alert_on),
            "violation_title": viol_title,
            "violation_subtitle": viol_subtitle,
            "calibrating": (not sim_active) and (not self.calibration.ready),
            "calibration_pct": calibration_pct,
            "ear_threshold": round(float(effective_ear_thresh), 3),
            "ear_calibrated": bool(self.calibration.ready),
            "face_detected": landmarks is not None,
            "closed_frames": int(self.closed_frames),
            "subtle_fatigue": bool(blink_stats.subtle_fatigue and not drowsy and not sim_active),
            "phone_at_ear": bool(ear_call_active),
            "liveness_status": liveness_info["status"],
            "stillness_alert": bool(liveness_info["is_still"]),
            "liveness_span_sec": liveness_info["span_sec"],
            "medical_emergency": bool(incapacitated),
        }
        return annotated, telemetry

    def close(self) -> None:
        self.ear_call_detector.close()
        if self.landmarker is not None:
            self.landmarker.close()
            self.landmarker = None
