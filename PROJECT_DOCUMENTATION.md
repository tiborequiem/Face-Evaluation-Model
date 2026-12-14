<div align="center">

**Arab Academy for Science, Technology, and Maritime Transport**  
**College of Computing and Information Technology - Cairo**  
Computer Science, Software Engineering, and Information Systems  
**(EBA3201) Advanced Statistics**

# Driver Monitoring System for Drowsiness, Distraction, and Unsafe Behaviors Using Computer Vision

**Presented By:**

| Student Name | Registration ID |
| :--- | :--- |
| &nbsp; | &nbsp; |
| &nbsp; | &nbsp; |

**Supervised By:**  
Dr. Mohamed Fathy

**MAY – 2026**

</div>

---

## Table of Contents

1. [ABSTRACT](#abstract)
2. [Project Statement & Objectives](#1-project-statement--objectives)
3. [Implementation](#2-implementation)
   - [2.1 Methodology](#21-methodology)
   - [2.2 Tools and Technologies](#22-tools-and-technologies)
4. [System Architecture & Expected Dataset Structure](#3-system-architecture--expected-dataset-structure)
5. [Statistical Analysis, Results & Evaluation](#4-statistical-analysis-results--evaluation)
6. [Requirements Verification & Implementation Notes](#5-requirements-verification--implementation-notes)
7. [References](#references)

---

## ABSTRACT

Distracted and fatigued driving remains one of the primary contributors to traffic collisions worldwide, motivating accessible software-based monitoring solutions that operate without specialized embedded hardware. This project presents a real-time **Driver Monitoring System (DMS)** that analyzes driver facial geometry, head orientation, hand posture, and cabin object interactions using a standard webcam connected directly to a desktop or laptop computer. Built on a hybrid Python and R architecture, the system combines **OpenCV** video acquisition, **MediaPipe Face Mesh** (`FaceLandmarker`, 468 landmarks) for scale-invariant **Eye Aspect Ratio (EAR)** calculation and **Perspective-n-Point (`solvePnP`)** 3D head-pose estimation, **MediaPipe HandLandmarker** for geometric ear-call detection, and **YOLOv8** (`yolov8n.pt`) for cabin object detection covering mobile phones, drinking containers, and eating utensils/food.

A personalized 5-second startup calibration (`StartupCalibration`) adapts EAR and neutral head-pose thresholds to each driver, while a multi-signal `BehaviorClassifier` categorizes driver states into `Normal`, `Drowsy`, `Distracted`, `Using Phone`, `Eating`, `Drinking`, `No Driver`, `Possible Child`, and `Calibrating`. Upon detecting risky behavior, the system issues real-time on-screen visual banners and non-blocking audible alerts, and streams structured telemetry (`Session_ID`, `Timestamp`, `Behavior`, `EAR`, `Head_Pose`, `Confidence`, `Alert`) to CSV logs via an R streaming logger and optionally to a FastAPI/SQLite backend consumed by a PySide6 driver client and an interactive R Shiny evaluation portal. Across 12 recorded webcam sessions (5,769 events over 870.26 seconds), the R analytics pipeline (`dplyr`, `lubridate`, `ggplot2`) extracted behavior frequencies, episode durations (69 drowsiness episodes totaling 101.48 seconds; 17 distraction episodes totaling 16.27 seconds), temporal risk patterns, and per-class confidence distributions. On the 300-record labeled evaluation benchmark (`labeled_eval.csv`), the statistical validation module achieved **90.33% overall accuracy**, **88.88% macro precision**, **90.07% macro recall**, and **89.34% macro F1-score**.

---

## 1. Project Statement & Objectives

### Project Statement

This project develops a software-based, real-time **Driver Monitoring System (DMS)** using a standard webcam connected directly to a main computer (desktop or laptop), requiring no Raspberry Pi or dedicated embedded hardware. All image processing, facial and upper-body behavior inference, visual/audio alerting, structured logging, and statistical analysis execute on the host computer. The system monitors prolonged eye closure, abnormal blinking frequency, head-orientation distraction, mobile-phone usage, eating, and drinking, displays clear on-screen warnings with optional audible alerts, and persists timestamped records with confidence scores for downstream statistical analysis in R.

### Project Objectives

| # | Objective | Implemented Solution in Repository |
| :-: | :--- | :--- |
| 1 | Develop a real-time DMS using a camera connected directly to a desktop or laptop computer. | `src/camera_test.py`, `src/driver_monitor.py`, and `dms-driver-app/main.py` capture `640x480` frames directly via OpenCV (`cv2.VideoCapture`) on CPU. |
| 2 | Detect drowsiness via prolonged eye closure and repeated blinking using EAR. | `src/drowsiness_test.py` computes 6-point EAR per eye (`DROWSY_CONSECUTIVE_FRAMES = 25`), `src/calibration.py` personalizes `ear_threshold = median(EAR) * 0.75`, and `src/milestone_2_3_alerts.py` (`RollingBlinkCounter`) flags sustained high blink rates (`> 32.0` BPM over a 60s window). |
| 3 | Detect distraction by estimating head orientation and looking-away states. | `src/head_pose.py` estimates Pitch, Yaw, and Roll via `cv2.solvePnP` and `cv2.RQDecomp3x3`; `DistractionDetector` triggers when `|yaw| > 25°` or `|pitch| > 20°` for `>= 1.0s` (plus extreme 60–90° profile fallback when torso is visible). |
| 4 | Detect mobile-phone use near the driver's face or hands. | `src/behavior_classifier.py` combines YOLOv8 COCO class `67` (`cell phone`) in `driver_zone` / `ear_zone` with `EarCallDetector` (MediaPipe `hand_landmarker.task` geometric hand-at-ear check). |
| 5 | Recognize eating and drinking behaviors when visually observable. | `CabinPerception` detects COCO drink classes (`39`: bottle, `40`: wine glass, `41`: cup) and eating/utensil/food classes (`42`–`55`) inside the driver zone, stabilized with `ObjectPersistence`. |
| 6 | Classify driver state into `Normal`, `Drowsy`, `Distracted`, `Using Phone`, `Eating`, and `Drinking`. | `BehaviorClassifier.classify()` arbitrates all signals into canonical states (`Normal`, `Drowsy`, `Distracted`, `Using Phone`, `Eating`, `Drinking`, plus `Calibrating`, `No Driver`, `Possible Child`). |
| 7 | Generate on-screen warnings and optional audio alerts for risky behavior. | `describe_violation()` renders color-coded OpenCV/PySide6 HUD banners; `NonBlockingAudioAlert` and `AlertAudioPlayer` play non-blocking per-state tones with cooldowns and mute control. |
| 8 | Record each detection event with timestamp, behavior, confidence score, and session ID. | `src/milestone_2_4_logger.R` streams rows to `logs/events_<session_id>.csv`; `dms-backend` also stores telemetry in SQLite (`dms-backend/data/dms_platform.db`). |
| 9 | Analyze and visualize collected data using statistical tools. | `src/milestone_2_5_analytics.R` and `src/milestone_2_5_dashboard.R` compute statistics and export `ggplot2` figures; `dms-shiny-dashboard/` provides an interactive R Shiny analytics portal. |

---

## 2. Implementation

### 2.1 Methodology

The system follows a modular, multi-stage computer vision and statistical analytics pipeline designed to run in real time on consumer CPUs:

1. **Video Acquisition & 5-Second Baseline Calibration:**  
   Frames (`640x480`) are captured from the host webcam (`cv2.VideoCapture`) and passed to MediaPipe `FaceLandmarker` (`models/face_landmarker.task`) in `VIDEO` mode. During the first `5.0` seconds (`MIN_SAMPLES >= 15`), `StartupCalibration` (`src/calibration.py`) measures the driver's neutral head angles and resting EAR, rejecting intervals with excessive head motion (`90th - 10th percentile > 15°`) or closed eyes (`EAR < 0.12`). It sets a personalized `ear_threshold = clip(median(EAR) * 0.75, 0.10, 0.35)` and baseline `(pitch, yaw, roll)`.

2. **Drowsiness Detection (EAR & Blink Rate):**  
   Using six facial landmarks per eye (`RIGHT_EYE_INDICES = [33, 160, 158, 133, 153, 144]`, `LEFT_EYE_INDICES = [362, 385, 387, 263, 373, 380]`), `calculate_ear()` (`src/drowsiness_test.py`) computes:
   $$\text{EAR} = \frac{\lVert p_2 - p_6 \rVert + \lVert p_3 - p_5 \rVert}{2 \lVert p_1 - p_4 \rVert}$$
   If average EAR stays below the active threshold for `DROWSY_CONSECUTIVE_FRAMES = 25` consecutive frames, prolonged eye-closure drowsiness is triggered (`Confidence = 0.92`). In parallel, `RollingBlinkCounter` (`src/milestone_2_3_alerts.py`) tracks blink durations (`0.08s–0.45s`) over a 60-second rolling window and flags `subtle_fatigue` (`Confidence = 0.78`) if blink rate exceeds `32.0` BPM after at least 60 seconds of monitoring.

3. **Distraction Detection (3D Head-Pose Estimation):**  
   `estimate_head_pose()` (`src/head_pose.py`) maps six 2D landmarks (`[1, 152, 33, 263, 61, 291]`) to a generic 3D face model via `cv2.solvePnP` (validating reprojection error `<= 3.5%` of frame width) and decomposes the rotation matrix with `cv2.RQDecomp3x3` into `(pitch, yaw, roll)`. Relative angular deviations are computed against the calibrated baseline (`angle_difference`). `DistractionDetector` flags `Distracted` (`Confidence = 0.88`) whenever `|yaw| > 25°` or `|pitch| > 20°` persists for `>= 1.0s`, or when face landmarks disappear during an extreme 60–90° head turn while the driver's torso remains detected.

4. **Phone Use, Eating & Drinking Detection (YOLOv8 + Hand Landmarks):**  
   Every 6th frame (`YOLO_EVERY_N_FRAMES = 6`), `CabinPerception` (`src/behavior_classifier.py`) runs `yolov8n.pt` (`imgsz = 416`, `conf_threshold = 0.45`, `phone_ear_conf = 0.22`) filtered spatially to the driver's bounding zone (`build_driver_zone`) and head/ear zone (`build_ear_zone`). Detections are debounced by `ObjectPersistence` (`confirm_cycles = 2`, `hold_seconds = 0.45`) to eliminate single-frame flicker. Every 3rd frame (`HAND_EVERY_N_FRAMES = 3`), `EarCallDetector` runs MediaPipe `HandLandmarker` (`models/hand_landmarker.task`); `is_hand_at_ear()` identifies sustained phone-call posture (`hold_seconds = 0.90s`, `grace_seconds = 0.25s`) even when the handset is partially occluded by the hand.

5. **Priority Arbitration, Alerts & Structured Logging:**  
   `BehaviorClassifier.classify()` arbitrates concurrent cues in safety-priority order: `Calibrating` → `No Driver` → `Drowsy` (prolonged closure) → `Using Phone` → `Distracted` → `No Driver` (face absent `>= 2.0s`) → `Drowsy` (subtle fatigue) → `Eating` / `Drinking` → `Possible Child` → `Normal`. On-screen violation banners (`describe_violation`) and non-blocking audio alerts (`NonBlockingAudioAlert`, using WAV tone synthesis via `pw-play`/`paplay`/`aplay`/`sounddevice` on Linux and `winsound` on Windows) notify the driver immediately. Events are streamed over `stdin` JSON lines to `src/milestone_2_4_logger.R` for CSV persistence in `logs/`, and optionally uploaded in 3-second batches to the FastAPI backend (`dms-backend/`).

6. **Statistical Analysis & Dashboards:**  
   Offline and interactive R pipelines (`src/milestone_2_5_analytics.R`, `src/milestone_2_5_dashboard.R`, and `dms-shiny-dashboard/`) aggregate event logs into episode-grouped summaries (`5.0s` inter-event gap threshold), compute behavior distributions, temporal risk buckets, confidence boxplots/violin plots, cross-session comparisons, and classification metrics (accuracy, precision, recall, F1, confusion matrix).

### 2.2 Tools and Technologies

| Technology / Tool | Description |
| :--- | :--- |
| **Python (`3.10+`)** | Primary programming language used to implement the real-time computer vision pipeline, behavior arbitration, audio alerting, desktop client, and backend REST API. [1] |
| **OpenCV (`opencv-python`)** | Computer vision library used for webcam video capture (`VideoCapture`), color-space conversion, 3D head-pose estimation (`solvePnP`, `RQDecomp3x3`), HUD overlays, and YuNet/SFace biometric verification. [2] |
| **MediaPipe (`mediapipe`)** | Cross-platform ML framework used via `FaceLandmarker` (468 3D facial landmarks for EAR and head pose) and `HandLandmarker` (21 hand landmarks for ear-call posture detection). [3] |
| **YOLOv8 (`ultralytics`)** | Real-time object detection model (`yolov8n.pt`, COCO pre-trained weights) used to detect mobile phones, bottles/cups, food/utensils, and cabin occupants within the driver zone. [4] |
| **NumPy (`numpy`)** | Numerical computing library used for vectorized landmark geometry, percentile filtering during calibration, L2 normalization of face embeddings, and audio waveform synthesis. [5] |
| **R (`4.x`)** | Statistical computing environment powering the structured CSV event logger (`milestone_2_4_logger.R`), offline analytics/report generator, and interactive web dashboard. [6] |
| **`dplyr`, `lubridate`, `readr`** | Tidyverse R packages used in `milestone_2_5_analytics.R` and `data_utils.R` for fast CSV ingestion, UTC timestamp parsing, episode grouping, and summary aggregation. [7] |
| **`ggplot2` & `plotly`** | Visualization libraries used to produce publication-quality static PNG charts (`behavior_distribution.png`, `time_patterns.png`, `confidence_distribution.png`, `session_comparison.png`, `confusion_matrix.png`) and interactive web plots. [8] |
| **R Shiny (`shiny`, `bslib`, `DT`)** | Web application framework used to build the Employer Evaluation Portal (`dms-shiny-dashboard/`) for session inspection, confidence analysis, and confusion-matrix evaluation. [9] |
| **PySide6 (`PySide6`)** | Qt for Python GUI framework used to build the optional Driver Desktop Client (`dms-driver-app/`) with live webcam HUD, mute/threshold controls, and post-drive safety scorecards. [10] |
| **FastAPI & SQLite (WAL)** | Backend REST framework (`dms-backend/`) and local relational database (`dms_platform.db`) storing users, sessions, telemetry events, and biometric identity checks. [11] |

---

## 3. System Architecture & Expected Dataset Structure

### Dataset Schema

Both the standalone R CSV logger (`src/milestone_2_4_logger.R`) and the backend telemetry pipeline adhere to the required 7-column structure (`Session_ID`, `Timestamp`, `Behavior`, `EAR`, `Head_Pose`, `Confidence`, `Alert`):

| Field | Type / Format | Example (Live R CSV Logger) | Example (Labeled Eval / Desktop) |
| :--- | :--- | :--- | :--- |
| `Session_ID` | String identifier | `sess_20261202_142603_24fc91` | `EVAL_01` |
| `Timestamp` | UTC ISO-8601 / `YYYY-MM-DD HH:MM:SS` | `2026-12-02T14:26:08.125+00:00` | `2026-12-04 10:00:09` |
| `Behavior` | Canonical state label | `Drowsy`, `Using Phone`, `Drinking`, `Normal` | `Drowsy`, `Using Phone`, `Eating`, `Drinking`, `Distracted`, `Normal` |
| `EAR` | Float (4 decimal places) | `0.1682` | `0.164` |
| `Head_Pose` | Euler angles or bucket label | `P:0.3\|Y:-5.8\|R:18.9` | `Forward`, `Down/Side`, `Left`, `Right`, `Down` |
| `Confidence` | Float in `[0.0, 1.0]` | `0.92` | `0.922` |
| `Alert` | Boolean / Flag | `True` / `False` | `ON` / `OFF` |

### End-to-End Pipeline Diagram

```text
+-------------------------------------------------------------------------+
|                  Desktop / Laptop Host Computer (CPU)                   |
|                                                                         |
|  [Webcam] --> [OpenCV Capture 640x480]                                  |
|                    |                                                    |
|                    +--> [MediaPipe FaceLandmarker] --> EAR + solvePnP   |
|                    +--> [MediaPipe HandLandmarker] --> Ear-Call Check   |
|                    +--> [YOLOv8n (every 6 frames)] --> Phone/Eat/Drink  |
|                                  |                                      |
|                                  v                                      |
|                        [BehaviorClassifier]                             |
|                                  |                                      |
|          +-----------------------+-----------------------+              |
|          v                       v                       v              |
|   [On-Screen HUD &]      [R CSV Logger]        [FastAPI + SQLite WAL]   |
|   [Audio Alerts   ]   (logs/events_*.csv)     (dms-backend / PySide6)   |
|                                  |                       |              |
|                                  v                       v              |
|                        [R Analytics & ggplot2]   [R Shiny Dashboard]    |
|                          (reports/*.png,.md)   (dms-shiny-dashboard/)   |
+-------------------------------------------------------------------------+
```

---

## 4. Statistical Analysis, Results & Evaluation

All analyses required by the specification were executed using `src/milestone_2_5_dashboard.R` and `src/milestone_2_5_analytics.R` across **12 recorded live webcam sessions** stored in `logs/` (`5,769` total logged events, `870.26s` total duration, `3,095` alert events [`53.65%`], mean confidence `0.6533`, overall EAR mean `0.2840 ± 0.0624`, range `0.0182–0.7935`).

### 4.1 Behavior Frequency, Percentage & Episode Duration

Consecutive same-behavior events separated by `<= 5.0` seconds are grouped into discrete episodes (`extract_behavior_episodes()`):

| Behavior | Event Count | Percentage | Episodes | Total Duration (s) | Mean Episode (s) | Max Episode (s) | Alerts |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `Drowsy` | 1,554 | 26.94% | 69 | 101.48 | 1.47 | 27.31 | 1,554 |
| `Normal` | 1,338 | 23.19% | 125 | 505.78 | 4.05 | — | 1 |
| `Calibrating` | 1,330 | 23.05% | 13 | 98.78 | 7.60 | — | 0 |
| `Using Phone` | 661 | 11.46% | 30 | 41.28 | 1.38 | 9.68 | 661 |
| `No Driver` | 456 | 7.90% | 14 | 30.88 | 2.21 | — | 449 |
| `Distracted` | 265 | 4.59% | 17 | 16.27 | 0.96 | 2.13 | 265 |
| `Drinking` | 153 | 2.65% | 3 | 9.84 | 3.28 | 6.10 | 153 |
| `Possible Child` | 12 | 0.21% | 3 | 0.44 | 0.15 | — | 12 |

*Note:* In the 12 recorded webcam test sessions, `Using Phone` (30 episodes, 41.28s) and `Drinking` (3 episodes, 9.84s) were actively tested; `Eating` had 0 events in those 12 live captures and is evaluated in the labeled benchmark dataset (`labeled_eval.csv`) below.

### 4.2 Time-Based Risk Patterns

`compute_time_patterns()` aggregates risky events by UTC hour of day and by elapsed minute within each session:
- **By UTC Hour:** `14:00` (`1,296` risky events — peak hour), `19:00` (`449`), `20:00` (`923`), `21:00` (`433`).
- **By Elapsed Session Minute:** `min_0` (`1,984` risky events), `min_1` (`602`), `min_2` (`312`), `min_3` (`203`), reflecting deliberate fault-injection testing conducted early in each capture session.

### 4.3 Confidence Score Distribution by Behavior Category

| Behavior | Count | Mean | Std Dev | Min | Median | Max |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `Normal` | 1,338 | 0.9600 | 0.0000 | 0.9600 | 0.9600 | 0.9600 |
| `No Driver` | 456 | 0.9292 | 0.0247 | 0.9000 | 0.9500 | 0.9500 |
| `Distracted` | 265 | 0.8800 | 0.0000 | 0.8800 | 0.8800 | 0.8800 |
| `Drowsy` | 1,554 | 0.8337 | 0.0785 | 0.7800 | 0.7800 | 0.9600 |
| `Possible Child` | 12 | 0.7000 | 0.0000 | 0.7000 | 0.7000 | 0.7000 |
| `Drinking` | 153 | 0.6722 | 0.0913 | 0.4700 | 0.6800 | 0.8100 |
| `Using Phone` | 661 | 0.6364 | 0.1411 | 0.2900 | 0.6300 | 0.9700 |
| `Calibrating` | 1,330 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |

### 4.4 Session Comparison

| Session_ID | Events | Alerts | Alert Rate | Duration (s) | Drowsy Eps | Distracted Eps | Risky Rate |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sess_20261202_142603_24fc91` | 1,365 | 714 | 52.31% | 207.47 | 55 | 1 | 52.75% |
| `sess_20261202_144406_1c08f1` | 914 | 576 | 63.02% | 134.61 | 2 | 0 | 63.02% |
| `sess_20261204_213326` | 663 | 339 | 51.13% | 81.18 | 3 | 1 | 51.13% |
| `sess_20261204_214112` | 348 | 110 | 31.61% | 57.95 | 1 | 2 | 31.61% |
| `sess_20261204_215105` | 145 | 0 | 0.00% | 25.85 | 0 | 0 | 0.00% |
| `sess_20261204_220232` | 228 | 46 | 20.18% | 43.32 | 0 | 2 | 20.18% |
| `sess_20261204_221154` | 487 | 310 | 63.66% | 61.14 | 2 | 3 | 63.66% |
| `sess_20261204_223514` | 140 | 47 | 33.57% | 29.57 | 0 | 0 | 33.57% |
| `sess_20261204_224116` | 100 | 14 | 14.00% | 21.49 | 0 | 0 | 14.00% |
| `sess_20261204_224541` | 278 | 107 | 38.49% | 85.51 | 1 | 2 | 38.49% |
| `sess_20261204_225857` | 636 | 509 | 80.03% | 67.50 | 1 | 3 | 80.03% |
| `sess_20261204_230010` | 465 | 323 | 69.46% | 54.67 | 4 | 3 | 69.46% |

### 4.5 Classification Performance Evaluation (Labeled Evaluation Dataset)

When labeled ground-truth data are supplied (`dms-shiny-dashboard/data/labeled_eval.csv`, 300 synthetic evaluation records across `EVAL_01`–`EVAL_03` with `Ground_Truth` column), `compute_classification_metrics()` and `plot_confusion_matrix()` compute accuracy, precision, recall, F1, and the full confusion matrix:
- **Overall Accuracy:** `90.33%`
- **Macro Precision / Recall / F1:** `88.88%` / `90.07%` / `89.34%`

| Class | Support | Precision | Recall | F1-Score |
| :--- | ---: | ---: | ---: | ---: |
| `Normal` | 94 | 98.84% | 90.43% | 94.44% |
| `Drowsy` | 47 | 88.24% | 95.74% | 91.84% |
| `Using Phone` | 45 | 89.13% | 91.11% | 90.11% |
| `Distracted` | 45 | 85.11% | 88.89% | 86.96% |
| `Eating` | 36 | 90.91% | 83.33% | 86.96% |
| `Drinking` | 33 | 81.08% | 90.91% | 85.71% |

### 4.6 Real-Time & Analytics Dashboards (Optional Requirement)

- **PySide6 Driver Desktop Client (`dms-driver-app/`):** Displays the live webcam feed with optional landmark overlay, real-time violation banner, EAR threshold tuning (`0.08`–`0.38`), audio mute toggle, 30-second periodic biometric face check-in, and post-drive safety scorecards (`0–100`, Grade `A–F`).
- **R Shiny Evaluation Portal (`dms-shiny-dashboard/`):** Interactive multi-tab dashboard featuring KPI overview cards, normalized session comparisons, temporal risk heatmaps, per-session Gantt timelines and EAR traces, confidence violin plots, and interactive confusion-matrix/error inspection.
- **Static R Report Artifacts (`reports/`):** `behavior_distribution.png`, `time_patterns.png`, `confidence_distribution.png`, `session_comparison.png`, `session_report.json`, and `session_report.md`.

---

## 5. Requirements Verification & Implementation Notes

### Automated Test Verification

All automated test suites in the repository pass:
- **Core CV, Calibration, Phase 2 Classifier, Audio & R Dashboard (`tests/`):** 18 / 18 unit & integration tests passed (`python -m unittest discover -s tests -v`).
- **FastAPI Backend, Biometric Matching, Scoring & Privacy (`dms-backend/tests/test_api.py`):** 7 / 7 tests passed (`pytest dms-backend/tests/test_api.py -v`).
- **PySide6 Driver Client Core & Integration (`dms-driver-app/tests/test_driver_core.py`):** 7 / 7 tests passed (`pytest dms-driver-app/tests/test_driver_core.py -v`).

### Operational & Safety Notes

- **Direct Host Camera Connection:** All detection, alerting, and data persistence execute locally on the main desktop or laptop computer with a directly connected webcam; no Raspberry Pi or external embedded hardware is used.
- **Environmental Sensitivity & Occlusion:** Eating and drinking recognition depends on hand/object visibility within the driver zone and degrades under severe backlighting, low-light noise, or dashboard occlusion. Startup calibration and `DistractionDetector` should be tested across varied lighting conditions, camera mounting angles, and driver postures.
- **Educational Prototype Disclaimer:** This system is an **educational prototype**, not a certified automotive safety system. It must not distract the driver or be relied upon as a substitute for attentive, safe driving.

---

## References

[1] Python Software Foundation, *Python Language Reference, Version 3.10+*. Available: https://www.python.org/  
[2] G. Bradski, "The OpenCV Library," *Dr. Dobb's Journal of Software Tools*, 2000. Available: https://opencv.org/  
[3] C. Lugaresi et al., "MediaPipe: A Framework for Building Perception Pipelines," *arXiv preprint arXiv:1906.08172*, 2019.  
[4] T. Soukupová and J. Čech, "Real-Time Eye Blink Detection using Facial Landmarks," *21st Computer Vision Winter Workshop (CVWW)*, 2016.  
[5] G. Jocher, A. Chaurasia, and J. Qiu, *Ultralytics YOLOv8*, 2023. Available: https://github.com/ultralytics/ultralytics  
[6] R Core Team, *R: A Language and Environment for Statistical Computing*, R Foundation for Statistical Computing, Vienna, Austria. Available: https://www.R-project.org/  
[7] H. Wickham et al., *dplyr: A Grammar of Data Manipulation* & *lubridate* & *readr*, Tidyverse. Available: https://www.tidyverse.org/  
[8] H. Wickham, *ggplot2: Elegant Graphics for Data Analysis*, Springer-Verlag New York, 2016.  
[9] W. Chang et al., *shiny: Web Application Framework for R* & *bslib*, Posit Software, PBC. Available: https://shiny.posit.co/  
[10] The Qt Company, *Qt for Python (PySide6) Documentation*. Available: https://doc.qt.io/qtforpython-6/  
[11] S. Ramírez, *FastAPI Framework*, and D. R. Hipp, *SQLite Database Engine*. Available: https://fastapi.tiangolo.com/ and https://www.sqlite.org/
