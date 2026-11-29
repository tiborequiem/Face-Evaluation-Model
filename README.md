# Real-Time Driver Monitoring System (DMS)

A computer vision-based Driver Monitoring System using Python, OpenCV, and MediaPipe to detect driver drowsiness, distraction, and unsafe behaviors in real time on standard consumer hardware (CPU-only, desktop/laptop webcam).

---

## 🚀 Phase 1: Complete! 🎉

**Phase 1 (Core Facial Geometry, Drowsiness, Head Pose & Calibration) is officially complete and verified.**

All 5 foundational milestones have been implemented, tested, and verified with automated test suites:

- [x] **Step 1.1: Project Setup & OpenCV Webcam Feed**
  - Robust video capture pipeline at 640x480 resolution.
  - Exponential Moving Average (EMA) live FPS calculation.
  - Clean resource management and cross-platform key handling.
- [x] **Step 1.2: MediaPipe Face Mesh Integration**
  - Integrated MediaPipe's modern `FaceLandmarker` Tasks API (468 3D landmarks).
  - Real-time rendering of eye contours and 3D facial anchor points (nose tip, chin, eye corners, mouth corners).
- [x] **Step 1.3: Eye Aspect Ratio (EAR) & Drowsiness Logic**
  - Scale-invariant 6-point Euclidean Eye Aspect Ratio (EAR) computation.
  - State machine distinguishing between natural micro-blinks (100–300 ms) and sustained eye closure.
- [x] **Step 1.4: 3D Head Pose Estimation & Distraction Logic**
  - 3D head orientation tracking using `cv2.solvePnP` and Rodrigues rotation vectors.
  - Continuous extraction of Pitch, Yaw, and Roll angles.
  - Distraction detection when driver looks away from the road (Yaw $> 25^\circ$ or Pitch $> 20^\circ$ for $\ge 1.0$ s).
- [x] **Step 1.5: 5-Second Startup Calibration**
  - 5-second dynamic calibration phase at startup to measure individual neutral head pose and resting EAR.
  - Dynamic personalized thresholding: $\text{EAR}_{\text{threshold}} = \text{median}(\text{EAR}) \times 0.75$.
  - Rejection filters for excessive head motion or interrupted samples during baseline capture.
  - Live on-the-fly recalibration trigger (`r` key).

---

## 🔮 Phase 2 Roadmap: Advanced Behaviors, Logging & Analytics

In accordance with the project specification, Phase 2 expands the system to full multi-behavior classification, event logging, and statistical analytics:

- [ ] **Milestone 2.1: Phone, Drinking & Eating Perception (YOLOv8)**
  - Integrate a lightweight YOLO model to detect `cell phone`, `cup`, `bottle`, and `food`.
  - Spatial proximity heuristics (detecting object interaction near the driver's face/mouth).
- [ ] **Milestone 2.2: Unified 6-State Behavior Classifier**
  - Classify driver state into: `Normal`, `Drowsy`, `Distracted`, `Using Phone`, `Eating`, and `Drinking`.
  - Priority-based conflict arbitration.
- [ ] **Milestone 2.3: Blink Rate & Audio Alerts**
  - Rolling blink frequency counter (blinks per minute) for subtle fatigue detection.
  - Non-blocking audio warning buzzers.
- [ ] **Milestone 2.4: Structured CSV Event Logging**
  - Stream detection events to disk using the required schema:
    `Session_ID, Timestamp, Behavior, EAR, Head_Pose, Confidence, Alert`
- [ ] **Milestone 2.5: Statistical Analysis & Visualization Dashboard**
  - Session reports, behavior frequency distributions, time-based pattern analysis, and confusion matrices.

---

## 🛠️ Installation & Setup

1. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv .venv

   # Activate based on your shell:
   source .venv/bin/activate       # Bash / Zsh
   source .venv/bin/activate.fish  # Fish shell
   .venv\Scripts\activate          # Windows PowerShell/CMD
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

---

## 🖥️ Running the Application

### 1. Integrated Master System (Phase 1 Full Pipeline)
Runs the unified driver monitor with automatic 5-second calibration, EAR eye-tracking, and 3D head pose distraction alerts:
```bash
python src/driver_monitor.py
# Or directly without activation:
./.venv/bin/python src/driver_monitor.py
```

* **Instructions:**
  * Sit naturally and look straight ahead for the first 5 seconds while calibration completes.
  * Press **`R`** at any time to recalibrate.
  * Press **`Q`** to exit cleanly.

### 2. Standalone Test Units
Each component can also be tested in isolation:
* **Webcam & FPS Test (Step 1.1):**
  ```bash
  python src/camera_test.py
  ```
* **Face Mesh Landmarks Test (Step 1.2):**
  ```bash
  python src/face_mesh_test.py
  ```
* **Drowsiness & EAR Prototype (Step 1.3):**
  ```bash
  python src/drowsiness_test.py
  ```

---

## 🧪 Automated Testing

Unit tests verify head pose estimation, calibration convergence, motion rejection, and distraction persistence:

```bash
python -m unittest discover -s tests -v
```
## 🧩 Phase 2 Additions: Object Perception & State Arbitration

- **YOLOv8 Object & Cabin Perception (`src/behavior_classifier.py`)**
  - Added `CabinPerception` using `ultralytics` (`yolov8n.pt`) to detect `cell phone` (`Using Phone`), `bottle` / `wine glass` / `cup` (`Drinking`), food and utensil classes (`Eating`), and `person` detections.
  - Added `build_driver_zone` and bounding-box overlap checks so phone, drink, and food detections only trigger when near the driver's face and upper torso rather than anywhere in the background.
  - Added cabin heuristics for `No Driver` after sustained absence of face and person detections, and `Possible Child` when a secondary, noticeably smaller `person` box appears alongside the primary occupant.
- **Unified State Arbitration (`BehaviorClassifier` in `src/behavior_classifier.py`)**
  - Added priority-based conflict resolution across cabin/calibration status and active behaviors (`Drowsy`, `Using Phone`, `Distracted`, `Eating`, `Drinking`, `Possible Child`, `Normal`) to output a single state, confidence score, and alert flag.
- **Integrated Monitor Updates (`src/driver_monitor.py`)**
  - Connected `CabinPerception`, `BehaviorClassifier`, and `build_driver_zone` into the main loop while preserving Phase 1 calibration, EAR drowsiness tracking, and relative head-pose distraction checks.
  - Throttled YOLOv8 inference to run every `YOLO_EVERY_N_FRAMES` frames (`3` by default) for smoother CPU frame rates, drawing bounding boxes/labels and showing the active state, confidence, and alert status on the HUD.
  - Reset classifier and cached object detections when recalibrating (`R`).
- **Reusable Prompt Storage (`prompts/`)**
  - Added a `prompts/` folder workflow for storing and reusing project prompts.