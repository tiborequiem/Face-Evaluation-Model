# Real-Time Driver Monitoring System (DMS)

A computer vision-based Driver Monitoring System using Python, OpenCV, and MediaPipe on CPU.

## Roadmap (Phase 1)
- [x] **Step 1.1: Project Setup & OpenCV Webcam Feed**
- [x] **Step 1.2: MediaPipe Face Mesh Integration**
- [x] **Step 1.3: Eye Aspect Ratio (EAR) & Drowsiness Logic**
- [x] **Step 1.4: 3D Head Pose Estimation & Distraction Logic**
- [x] **Step 1.5: 5-Second Startup Calibration**

## Installation & Setup

1. Create and activate a Python virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate       # Bash / Zsh
   source .venv/bin/activate.fish  # Fish shell
   # or: .venv\Scripts\activate    # Windows
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Run the scripts:
   - Camera test (Step 1.1):
     ```bash
     python src/camera_test.py
     ```
   - Face Mesh test (Step 1.2):
     ```bash
     python src/face_mesh_test.py
     ```
   - Drowsiness Detection test (Step 1.3):
     ```bash
     python src/drowsiness_test.py
     ```

   - Integrated monitor (Steps 1.1–1.5):
     ```bash
     python src/driver_monitor.py
     ```

## Steps 1.4 and 1.5

Run from the project root. Sit still, look straight ahead with eyes naturally
open for five seconds. The calibration requires at least 15 valid samples;
missing face/pose or clearly closed eyes restart the window, and excessive head
motion rejects the window. Press **R** to recalibrate or **Q** to quit.

- `src/head_pose.py`: six facial landmarks, generic 3D face, OpenCV solvePnP,
  Rodrigues rotation matrix and pitch/yaw/roll angles. The blue line shows
  estimated head direction, not eye gaze.
- `src/calibration.py`: median neutral angles and median EAR; personalized EAR
  threshold = 75% of median, bounded to [0.10, 0.35]. Median and percentile
  spread reduce outlier influence. Distraction requires relative yaw > 25°
  or relative pitch > 20° in absolute value for one continuous second.
- `src/driver_monitor.py`: integrates the original EAR functions and original
  25 consecutive closed-frame rule with calibration and distraction alerts.
  Roll is displayed but does not trigger distraction. Missing face/pose is
  explicitly reported; it is not evidence of alertness.

All cutoffs are initial heuristic choices, not validated clinical or automotive
thresholds. The 25-frame rule depends on FPS. Camera intrinsics and face geometry
are approximate, so angles are estimates; head direction is not gaze or proof
of distraction. Calibration assumes the user really looks straight ahead.
This is a classroom prototype, not a safety system; test while stationary only.

## Testing

```bash
python -m unittest discover -s tests -v
```

Synthetic tests cover pose recovery, calibration, interrupted calibration,
head motion rejection, distraction persistence and angle wraparound. For a
manual webcam test, calibrate, briefly turn your head and return, then turn it
for over one second; test sustained eye closure while seated safely, and press
R to repeat calibration. Live webcam performance has not been verified in the
build environment.
