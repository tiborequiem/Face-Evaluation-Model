"""YOLOv8 object perception, MediaPipe hand-to-ear call detection, and behavior arbitration."""
import math
from pathlib import Path
import mediapipe as mp
from mediapipe.tasks.python import vision
from ultralytics import YOLO

PHONE_CLASS_ID = 67
DRINK_CLASS_IDS = {39, 40, 41}  # bottle, wine glass, cup
EAT_CLASS_IDS = {42, 43, 44, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55}  # utensils & food
PERSON_CLASS_ID = 0

NO_DRIVER_SECONDS = 1.5
NO_FACE_SECONDS = 2.0
CHILD_AREA_RATIO_MAX = 0.45  # Secondary person box much smaller than primary driver box
EAR_CALL_HOLD_SECONDS = 0.90
EAR_CALL_GRACE_SECONDS = 0.25
HAND_MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "hand_landmarker.task"


def build_driver_zone(landmarks, width, height):
    """Returns (x1, y1, x2, y2) around the driver's face and upper torso."""
    if not landmarks:
        return (int(width * 0.2), int(height * 0.1), int(width * 0.8), int(height * 0.95))

    xs = [lm.x * width for lm in landmarks]
    ys = [lm.y * height for lm in landmarks]
    fx1, fy1, fx2, fy2 = min(xs), min(ys), max(xs), max(ys)
    box_w = max(1.0, fx2 - fx1)
    box_h = max(1.0, fy2 - fy1)

    return (
        max(0, int(fx1 - box_w * 1.1)),
        max(0, int(fy1 - box_h * 0.5)),
        min(width, int(fx2 + box_w * 1.1)),
        min(height, int(fy2 + box_h * 2.2)),
    )


def build_ear_zone(landmarks, width, height):
    """Returns (x1, y1, x2, y2) around the driver's head and ear/cheek sides."""
    if not landmarks:
        return None

    xs = [lm.x * width for lm in landmarks]
    ys = [lm.y * height for lm in landmarks]
    fx1, fy1, fx2, fy2 = min(xs), min(ys), max(xs), max(ys)
    box_w = max(1.0, fx2 - fx1)
    box_h = max(1.0, fy2 - fy1)

    return (
        max(0, int(fx1 - box_w * 0.60)),
        max(0, int(fy1 - box_h * 0.15)),
        min(width, int(fx2 + box_w * 0.60)),
        min(height, int(fy2 + box_h * 0.25)),
    )


def boxes_overlap(box_a, box_b):
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    return not (ax2 < bx1 or ax1 > bx2 or ay2 < by1 or ay1 > by2)


def box_area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def box_center(box):
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


class CabinPerception:
    def __init__(self, model_name="yolov8n.pt", conf_threshold=0.45, phone_ear_conf=0.22, imgsz=416):
        self.model = YOLO(model_name)
        self.conf_threshold = conf_threshold
        self.phone_ear_conf = min(conf_threshold, phone_ear_conf)
        self.imgsz = imgsz

    def detect(self, frame, driver_zone, ear_zone=None):
        """Runs YOLOv8 and returns (obj_behavior, obj_conf, child_detected, annotated_boxes, person_detected)."""
        results = self.model(frame, verbose=False, conf=self.phone_ear_conf, imgsz=self.imgsz)[0]

        obj_behavior = None
        obj_conf = 0.0
        person_boxes = []
        annotated = []

        for box in results.boxes:
            cls_id = int(box.cls[0])
            conf = float(box.conf[0])
            x1, y1, x2, y2 = map(int, box.xyxy[0])
            bbox = (x1, y1, x2, y2)

            if cls_id == PERSON_CLASS_ID:
                if conf >= self.conf_threshold:
                    person_boxes.append(bbox)
                continue

            if cls_id == PHONE_CLASS_ID:
                in_driver = conf >= self.conf_threshold and boxes_overlap(bbox, driver_zone)
                in_ear = ear_zone is not None and conf >= self.phone_ear_conf and boxes_overlap(bbox, ear_zone)
                if not (in_driver or in_ear):
                    continue
                if obj_behavior != "Using Phone" or conf > obj_conf:
                    obj_behavior = "Using Phone"
                    obj_conf = conf
                annotated.append((bbox, f"Phone {conf:.2f}", (0, 0, 255)))
                continue

            if conf < self.conf_threshold or not boxes_overlap(bbox, driver_zone):
                continue

            if cls_id in DRINK_CLASS_IDS:
                if obj_behavior not in ("Using Phone", "Drinking") or conf > obj_conf:
                    if obj_behavior != "Using Phone":
                        obj_behavior = "Drinking"
                        obj_conf = conf
                annotated.append((bbox, f"Drink {conf:.2f}", (0, 165, 255)))
            elif cls_id in EAT_CLASS_IDS:
                if obj_behavior is None or (obj_behavior == "Eating" and conf > obj_conf):
                    obj_behavior = "Eating"
                    obj_conf = conf
                annotated.append((bbox, f"Food {conf:.2f}", (0, 255, 255)))

        child_detected = False
        if len(person_boxes) >= 2:
            zone_center = box_center(driver_zone)
            # Rank people by closeness to driver zone, then largest area
            ranked = sorted(
                person_boxes,
                key=lambda b: (math.dist(box_center(b), zone_center), -box_area(b)),
            )
            primary_area = box_area(ranked[0])
            for extra in ranked[1:]:
                if primary_area > 0 and (box_area(extra) / primary_area) <= CHILD_AREA_RATIO_MAX:
                    child_detected = True
                    annotated.append((extra, "Possible Child", (255, 0, 255)))

        return obj_behavior, obj_conf, child_detected, annotated, len(person_boxes) > 0


def is_hand_at_ear(face_landmarks, hand_landmarks, width, height) -> bool:
    """Returns True when a hand is positioned at the left or right ear/temple (phone call posture)."""
    if not face_landmarks or not hand_landmarks:
        return False

    right_ear = (face_landmarks[234].x * width, face_landmarks[234].y * height)
    left_ear = (face_landmarks[454].x * width, face_landmarks[454].y * height)
    forehead = (face_landmarks[10].x * width, face_landmarks[10].y * height)
    chin = (face_landmarks[152].x * width, face_landmarks[152].y * height)
    mouth = (face_landmarks[13].x * width, face_landmarks[13].y * height)

    face_w = max(20.0, math.hypot(left_ear[0] - right_ear[0], left_ear[1] - right_ear[1]))
    face_h = max(20.0, math.hypot(chin[0] - forehead[0], chin[1] - forehead[1]))

    # Palm grip center (wrist + MCP knuckles) and wrist anchor
    palm_idxs = (0, 5, 9, 13, 17)
    hx = sum(hand_landmarks[i].x * width for i in palm_idxs) / len(palm_idxs)
    hy = sum(hand_landmarks[i].y * height for i in palm_idxs) / len(palm_idxs)
    wrist_y = hand_landmarks[0].y * height
    mid_mcp_y = hand_landmarks[9].y * height

    d_ear = min(math.hypot(hx - right_ear[0], hy - right_ear[1]), math.hypot(hx - left_ear[0], hy - left_ear[1]))
    d_mouth = math.hypot(hx - mouth[0], hy - mouth[1])

    in_vertical_band = (forehead[1] - 0.15 * face_h) <= hy <= (chin[1] + 0.25 * face_h)
    near_ear_side = d_ear <= 0.70 * face_w and d_ear < (d_mouth * 1.15)
    # Typical phone-call orientation: wrist sits below or beside knuckles (not resting chin from top)
    arm_from_below = wrist_y >= (mid_mcp_y - 0.15 * face_h)

    return in_vertical_band and near_ear_side and arm_from_below


class EarCallDetector:
    """Detects sustained hand-near-ear phone call posture via MediaPipe HandLandmarker."""

    def __init__(
        self,
        model_path: Path | str = HAND_MODEL_PATH,
        hold_seconds: float = EAR_CALL_HOLD_SECONDS,
        grace_seconds: float = EAR_CALL_GRACE_SECONDS,
    ) -> None:
        self.hold_seconds = hold_seconds
        self.grace_seconds = grace_seconds
        self._since = None
        self._last_match = -1e9
        self.active = False
        self.landmarker = None

        mp_path = Path(model_path)
        if mp_path.exists():
            try:
                base_options = mp.tasks.BaseOptions(model_asset_path=str(mp_path))
                options = vision.HandLandmarkerOptions(
                    base_options=base_options,
                    running_mode=vision.RunningMode.VIDEO,
                    num_hands=2,
                    min_hand_detection_confidence=0.45,
                    min_hand_presence_confidence=0.45,
                    min_tracking_confidence=0.45,
                )
                self.landmarker = vision.HandLandmarker.create_from_options(options)
            except Exception as exc:
                print(f"Warning: HandLandmarker unavailable ({exc}); ear-call gesture disabled.")
                self.landmarker = None

    def reset(self) -> None:
        self._since = None
        self._last_match = -1e9
        self.active = False

    def update_from_match(self, now: float, matched: bool) -> tuple[bool, float]:
        if matched:
            self._last_match = now
            if self._since is None:
                self._since = now
            self.active = (now - self._since) >= self.hold_seconds
        else:
            if (now - self._last_match) > self.grace_seconds:
                self._since = None
                self.active = False
        return (self.active, 0.84 if self.active else 0.0)

    def detect(self, rgb_frame, timestamp_ms: int, face_landmarks, width: int, height: int, now: float) -> tuple[bool, float]:
        if self.landmarker is None or face_landmarks is None:
            return self.update_from_match(now, False)

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        res = self.landmarker.detect_for_video(mp_image, timestamp_ms)
        matched = False
        if res and res.hand_landmarks:
            for hand_lms in res.hand_landmarks:
                if is_hand_at_ear(face_landmarks, hand_lms, width, height):
                    matched = True
                    break
        return self.update_from_match(now, matched)

    def close(self) -> None:
        if self.landmarker is not None:
            self.landmarker.close()
            self.landmarker = None


class ObjectPersistence:
    """Debounces flickering YOLO detections over consecutive perception cycles."""

    def __init__(self, confirm_cycles: int = 2, hold_seconds: float = 0.45):
        self.confirm_cycles = max(1, confirm_cycles)
        self.hold_seconds = max(0.0, hold_seconds)
        self.reset()

    def reset(self):
        self._candidate = None
        self._streak = 0
        self._active_behavior = None
        self._active_conf = 0.0
        self._last_seen = -1e9

    def update(self, now: float, raw_behavior, raw_conf: float):
        if raw_behavior is None:
            self._candidate = None
            self._streak = 0
            if self._active_behavior is not None and (now - self._last_seen) <= self.hold_seconds:
                return self._active_behavior, self._active_conf
            self._active_behavior = None
            self._active_conf = 0.0
            return None, 0.0

        if raw_behavior == self._candidate:
            self._streak += 1
        else:
            self._candidate = raw_behavior
            self._streak = 1

        if self._streak >= self.confirm_cycles or raw_behavior == self._active_behavior:
            self._active_behavior = raw_behavior
            self._active_conf = float(raw_conf)
            self._last_seen = now
            return self._active_behavior, self._active_conf

        if self._active_behavior is not None and (now - self._last_seen) <= self.hold_seconds:
            return self._active_behavior, self._active_conf

        return None, 0.0


class BehaviorClassifier:
    """Arbitrates face, pose, object, and cabin signals into a single state."""

    def __init__(self):
        self.no_person_since = None
        self.no_face_since = None

    def classify(
        self,
        now,
        calibrated,
        face_detected,
        person_detected,
        drowsy,
        distracted,
        obj_behavior,
        obj_conf,
        child_detected,
        subtle_fatigue=False,
    ):
        if not calibrated:
            self.no_person_since = None
            self.no_face_since = None
            return "Calibrating", 0.0, False

        if not person_detected and not face_detected:
            if self.no_person_since is None:
                self.no_person_since = now
            if (now - self.no_person_since) >= NO_DRIVER_SECONDS:
                return "No Driver", 0.95, True
        else:
            self.no_person_since = None

        if not face_detected:
            if self.no_face_since is None:
                self.no_face_since = now
        else:
            self.no_face_since = None

        if drowsy:
            return "Drowsy", 0.92, True
        if obj_behavior == "Using Phone":
            return "Using Phone", round(obj_conf, 2), True
        if distracted:
            return "Distracted", 0.88, True
        if self.no_face_since is not None and (now - self.no_face_since) >= NO_FACE_SECONDS:
            return "No Driver", 0.90, True
        if subtle_fatigue:
            return "Drowsy", 0.78, True
        if obj_behavior in ("Eating", "Drinking"):
            return obj_behavior, round(obj_conf, 2), True
        if child_detected:
            return "Possible Child", 0.70, True

        return "Normal", 0.96, False