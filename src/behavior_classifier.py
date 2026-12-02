"""YOLOv8 object perception, proximity checks, and unified behavior arbitration."""
import math
from ultralytics import YOLO

PHONE_CLASS_ID = 67
DRINK_CLASS_IDS = {39, 40, 41}  # bottle, wine glass, cup
EAT_CLASS_IDS = {42, 43, 44, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55}  # utensils & food
PERSON_CLASS_ID = 0

NO_DRIVER_SECONDS = 1.5
NO_FACE_SECONDS = 2.0
CHILD_AREA_RATIO_MAX = 0.45  # Secondary person box much smaller than primary driver box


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


def boxes_overlap(box_a, box_b):
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    return not (ax2 < bx1 or ax1 > bx2 or ay2 < by1 or ay1 > by2)


def box_area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def box_center(box):
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


class CabinPerception:
    def __init__(self, model_name="yolov8n.pt", conf_threshold=0.45, imgsz=480):
        self.model = YOLO(model_name)
        self.conf_threshold = conf_threshold
        self.imgsz = imgsz

    def detect(self, frame, driver_zone):
        """Runs YOLOv8 and returns (obj_behavior, obj_conf, child_detected, annotated_boxes)."""
        results = self.model(frame, verbose=False, conf=self.conf_threshold, imgsz=self.imgsz)[0]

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
                person_boxes.append(bbox)
                continue

            if not boxes_overlap(bbox, driver_zone):
                continue

            if cls_id == PHONE_CLASS_ID:
                if obj_behavior != "Using Phone" or conf > obj_conf:
                    obj_behavior = "Using Phone"
                    obj_conf = conf
                annotated.append((bbox, f"Phone {conf:.2f}", (0, 0, 255)))
            elif cls_id in DRINK_CLASS_IDS:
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
        if obj_behavior in ("Eating", "Drinking"):
            return obj_behavior, round(obj_conf, 2), True
        if child_detected:
            return "Possible Child", 0.70, True

        return "Normal", 0.96, False