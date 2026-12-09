# Real-Time Driver Monitoring & Verified Hiring Platform

A computer vision-based **Driver Monitoring System (DMS)** and **Verified Hiring Platform** built with Python, OpenCV, MediaPipe, YOLOv8, PySide6, FastAPI, SQLite, and R Shiny. It runs on standard consumer hardware (CPU-only, desktop/laptop webcam) and provides both a **full 3-part connected platform** and a **standalone CLI pipeline**.

---

## Table of Contents

1. [System Components](#-system-components)
2. [Prerequisites](#-prerequisites)
3. [Installation & Setup](#%EF%B8%8F-installation--setup)
4. [Quick Start: Running the Full Platform (3 Terminals)](#-quick-start-running-the-full-platform-3-terminals)
5. [Step-by-Step Usage Instructions](#-step-by-step-usage-instructions)
6. [Standalone CLI Mode & R Reports (Phase 1 + Phase 2)](#-standalone-cli-mode--r-reports-phase-1--phase-2)
7. [Automated Testing](#-automated-testing)
8. [Maintenance & Environment Variables](#-maintenance--environment-variables)
9. [Troubleshooting](#-troubleshooting)
10. [Architecture & Core Features](#-architecture--core-features)
11. [Disclaimer](#%EF%B8%8F-disclaimer)

---

## 🧩 System Components

The repository contains the core CV pipeline plus three connected platform services:

| Component | Directory | Stack | Role |
| :--- | :--- | :--- | :--- |
| **Core CV & DMS Pipeline** | `src/` | OpenCV, MediaPipe, YOLOv8, R | 5s calibration, EAR drowsiness, 3D head pose, hand/object detection, audio alerts, CSV/R reporting |
| **Central Backend API** | `dms-backend/` | FastAPI, Uvicorn, SQLite (WAL) | Auth (`scrypt`), SFace 128-D face matching, telemetry ingestion, deterministic safety scoring |
| **Driver Desktop Client** | `dms-driver-app/` | PySide6, OpenCV YuNet/SFace | Driver sign-up/check-in with face verification, live DMS webcam HUD, 30s ID checks, batched uploads |
| **Employer Evaluation Portal** | `dms-shiny-dashboard/` | R Shiny (`bslib`, `plotly`, `DT`) | Employer login, driver directory, safety scorecards, session inspector, validation analytics |

For a deep technical breakdown (database schema, privacy boundary, API routes, and scoring math), see [`PLATFORM_ARCHITECTURE.md`](PLATFORM_ARCHITECTURE.md).

---

## 📋 Prerequisites

- **Python** `3.10+` with `venv` and `pip`
- **R** `4.x` (`Rscript` available on `PATH` — required for the Employer Shiny Portal and R CLI logger/reports)
- **Webcam** (required for live driver monitoring and biometric face enrollment/check-in)
- **System audio** (optional, for spoken alerts via `src/milestone_2_3_alerts.py` and `dms-driver-app/app/audio_alert.py`)

---

## 🛠️ Installation & Setup

Run all commands from the repository root (`Face Evaluation Model/`).

### 1. Create and Activate a Python Virtual Environment

```bash
python3 -m venv .venv

# Activate based on your shell:
source .venv/bin/activate       # Bash / Zsh
source .venv/bin/activate.fish  # Fish shell
.venv\Scripts\activate          # Windows PowerShell / CMD
```

### 2. Install Python Dependencies

Install the core CV pipeline, FastAPI backend, and PySide6 driver client requirements into the virtual environment:

```bash
pip install -r requirements.txt
pip install -r dms-backend/requirements.txt
pip install -r dms-driver-app/requirements.txt
```

> **Note on OpenCV & PySide6:** `requirements.txt` installs `opencv-python` (for standalone OpenCV GUI windows in `src/driver_monitor.py`), while `dms-driver-app/requirements.txt` specifies `opencv-python-headless`. `dms-driver-app/main.py` automatically strips conflicting `cv2` Qt plugin paths at startup so both can coexist in `.venv`. If you only want the Desktop Client and encounter Qt plugin issues, uninstall `opencv-python` and reinstall `opencv-python-headless`.

### 3. Install R Packages (for Employer Portal & R Reports)

Install the required CRAN packages in R:

```bash
Rscript -e 'install.packages(c("shiny", "bslib", "dplyr", "tidyr", "readr", "lubridate", "ggplot2", "plotly", "DT", "scales", "jsonlite", "httr2"), repos = "https://cloud.r-project.org")'
```

*(Optional)* Install `yardstick` if you want additional classification metric helpers in the Employer Portal:

```bash
Rscript -e 'install.packages("yardstick", repos = "https://cloud.r-project.org")'
```

### 4. Verify Models & Seed Demo Database

The required biometric ONNX models (`face_detection_yunet_2023mar.onnx` and `face_recognition_sface_2021dec.onnx`) are stored in `dms-driver-app/models/`, and the sample SQLite database lives at `dms-backend/data/dms_platform.db`. If either is missing or you want a fresh demo dataset:

```bash
# Download YuNet & SFace ONNX models (no-op if already present)
.venv/bin/python dms-driver-app/scripts/download_models.py

# Initialize or reset and seed the SQLite database with demo accounts & sessions
.venv/bin/python dms-backend/scripts/seed_db.py --reset
```

---

## 🚀 Quick Start: Running the Full Platform (3 Terminals)

To run the complete platform, open **3 separate terminals** from the repository root (`Face Evaluation Model/`).

### Terminal 1 — Start the Central FastAPI Backend (`:8000`)

```bash
cd dms-backend && ../.venv/bin/uvicorn app.main:app --port 8000
```

- **Swagger API Docs:** `http://127.0.0.1:8000/docs`
- **Healthcheck:** `http://127.0.0.1:8000/health`

### Terminal 2 — Start the R Shiny Employer Portal (`:8501`)

```bash
Rscript -e 'shiny::runApp("dms-shiny-dashboard", port = 8501, launch.browser = FALSE)'
```

- Open **`http://127.0.0.1:8501`** in your browser.
- **Demo Employer Login** (or click **Fill Demo Employer**): `hr@fleetguard.io` / `EmployerPass123!`

### Terminal 3 — Start the PySide6 Driver Desktop Client

```bash
.venv/bin/python dms-driver-app/main.py
```

- **Demo Driver Login** (or click **Fill Demo Driver (Marcus Vance)**): `marcus.vance@fleetguard.io` / `DriverPass123!`

> **Tip:** Seeded demo drivers use synthetic face embeddings in `dms_platform.db`. For live webcam face verification (`Verify Face & Start Drive`), register a new driver in the **Register Driver** tab so your real face is enrolled!

---

## 📖 Step-by-Step Usage Instructions

### A. Driver Desktop Client (`dms-driver-app`)

1. **Sign In or Register Driver**
   - **Existing driver:** Enter email & password (or click **Fill Demo Driver (Marcus Vance)**) and click **Sign In to Driver Client**.
   - **New driver (recommended for live camera check-in):** Open the **Register Driver** tab, fill in Full Name, Email, Password (min 6 characters), License ID, Age, and Years of Experience, then click **Open Camera & Scan Face**. Hold still looking into the camera until **5 / 5 valid single-face frames** are captured to build your 128-D SFace template, then click **Create Driver Account**.
2. **Pre-Drive Biometric Check-In**
   - Look at the webcam and click **Verify Face & Start Drive**.
   - The backend compares your live SFace embedding against your enrolled template (cosine similarity $\ge 0.363$ required). Impostors or mismatches are blocked (`403 Forbidden`).
3. **Active Drive Monitoring**
   - **Baseline Calibration (~5s):** Keep your head upright and look straight ahead with your eyes open while the system calibrates your resting EAR and neutral head pose.
   - **Live Controls:**
     - **EAR Threshold** spinbox (`0.08`–`0.38`, default `0.20`) to tune drowsiness sensitivity live.
     - **Audio: ON / MUTED** toggle in the top bar.
     - **Show Landmarks** and **Show Camera** checkboxes (unchecking *Show Camera* hides the preview while keeping DMS evaluation active in the background).
     - **Demo Override (4S Test Injection):** Buttons (`Sim: Phone`, `Sim: Eating`, `Sim: Drinking`, `Clear`) allow quick testing of violation alerts and telemetry uploads without holding physical objects.
   - **Background Tasks:**
     - Every **3 seconds**, buffered telemetry events are batched and uploaded to `/api/sessions/{id}/events`.
     - Every **30 seconds**, a silent face identity check runs against your enrolled template (retrying up to 3 times if no face is visible) and logs `MATCH`, `MISMATCH`, or `NO_FACE`.
4. **End Session & Post-Drive Receipt**
   - Click **End Driving Session** to flush pending telemetry, finalize your deterministic safety score (`0–100`, Grade `A–F`), and publish the completed session.
   - A **Post-Drive Receipt** modal displays your Session ID, Total Duration, Final Safety Score, Total Alerts, Top Violation, and Identity Match %.

### B. Employer Evaluation Portal (`dms-shiny-dashboard`)

1. **Authenticate**
   - Open `http://127.0.0.1:8501`, sign in with `hr@fleetguard.io` / `EmployerPass123!` (or click **Fill Demo Employer**), or switch to **Create Employer Account** to register a new hiring manager.
2. **Browse Driver Directory**
   - View all registered drivers along with their completed session count, safety score, grade, risk tier, and identity match rate.
   - Click any driver row to inspect their detailed evaluation dashboard.
3. **Evaluate Driver Telemetry**
   - **Overview:** Safety Score KPI cards, behavior breakdown, normalized session comparison, temporal risk heatmap, and session leaderboard.
   - **Session Inspector:** Select any completed session to inspect the Gantt behavior timeline, EAR trace with threshold line and alert shading, event log, and head pose breakdown.
   - **Analytics & Validation:** Drowsiness/distraction episodes, unsafe action counts (`Using Phone`, `Eating`, `Drinking`), confidence distributions, and confusion matrix / precision / recall / F1 evaluation (auto-loads `dms-shiny-dashboard/data/labeled_eval.csv` or accepts a custom labeled CSV upload).
4. **Privacy Boundary**
   - Only **`COMPLETED`** sessions are visible to employers. Active in-progress drives are never exposed to `/api/employer/*`.

---

## 💻 Standalone CLI Mode & R Reports (Phase 1 + Phase 2)

You can also run the computer vision monitor locally without the FastAPI backend or PySide6 UI.

### 1. Integrated Standalone Driver Monitor

Runs 5-second calibration, EAR eye tracking, 3D head pose distraction alerts, YOLOv8 cabin perception (`yolov8n.pt`), MediaPipe hand/ear phone detection, non-blocking audio alerts, and CSV event logging (`logs/events_<session_id>.csv`):

```bash
.venv/bin/python src/driver_monitor.py
```

**Live Keyboard Controls:**
- Look straight ahead naturally for the first **5 seconds** while calibration completes.
- Press **`R`** at any time to reset and recalibrate.
- Press **`Q`** to exit cleanly and finalize the CSV log.

**Useful CLI Options:**
```bash
.venv/bin/python src/driver_monitor.py \
  --camera 0 \
  --width 640 \
  --height 480 \
  --log-every 5 \
  --save-on-stop
```
Additional flags: `--session-id <id>`, `--csv <path>`, `--headless`, `--clean-feed`, `--preview-jpg <path>`, `--state-json <path>`, `--stop-file <path>`.

### 2. R Session Analysis & Visualization Reports

After recording session CSVs in `logs/`, generate charts (`behavior_distribution.png`, `time_patterns.png`, `confidence_distribution.png`, `session_comparison.png`, optional `confusion_matrix.png`) and summaries (`session_report.json`, `session_report.md`) in `reports/`:

```bash
# Automatically pick the newest session in logs/:
Rscript src/milestone_2_5_dashboard.R --latest --out reports

# Compare and aggregate ALL sessions in logs/:
Rscript src/milestone_2_5_dashboard.R --all --out reports

# Target a specific Session ID (printed on exit by driver_monitor.py):
Rscript src/milestone_2_5_dashboard.R --session <session_id> --out reports

# Evaluate accuracy, precision, recall, F1, and confusion matrix against ground-truth labels:
Rscript src/milestone_2_5_dashboard.R --csv path/to/labeled.csv --truth-col Ground_Truth --out reports
```

### 3. Standalone Component Prototypes (Phase 1)

Test individual CV modules in isolation:

```bash
# Step 1.1: Webcam & FPS test
.venv/bin/python src/camera_test.py

# Step 1.2: MediaPipe Face Mesh landmarks test
.venv/bin/python src/face_mesh_test.py

# Step 1.3: Drowsiness & EAR prototype
.venv/bin/python src/drowsiness_test.py
```

---

## 🧪 Automated Testing

Run each test suite from the repository root (`Face Evaluation Model/`):

```bash
# 1. Core CV, Calibration, Phase 2 Classifier, Audio & R Dashboard tests
.venv/bin/python -m unittest discover -s tests -v

# 2. FastAPI Backend API, Biometric Verification, Scoring & Privacy tests
.venv/bin/pytest dms-backend/tests/test_api.py -v

# 3. Driver Desktop Client Core & Integration tests
.venv/bin/pytest dms-driver-app/tests/test_driver_core.py -v
```

---

## 🔧 Maintenance & Environment Variables

### Database & Model Maintenance

```bash
# Reset SQLite database (deletes existing DB + WAL sidecars) and re-seed demo data
.venv/bin/python dms-backend/scripts/seed_db.py --reset

# Seed using a custom SQLite path
.venv/bin/python dms-backend/scripts/seed_db.py --db-path /tmp/custom_dms.db

# Force re-download of YuNet & SFace ONNX models
.venv/bin/python dms-driver-app/scripts/download_models.py --force
```

### Environment Variables

| Variable | Default | Used By | Purpose |
| :--- | :--- | :--- | :--- |
| `DMS_API_URL` | `http://127.0.0.1:8000` | `dms-driver-app`, `dms-shiny-dashboard` | Base URL of the FastAPI backend |
| `DMS_DB_PATH` | `dms-backend/data/dms_platform.db` | `dms-backend` | Override SQLite database file path |
| `DMS_CORS_ORIGINS` | `*` | `dms-backend` | Comma-separated allowed CORS origins |

---

## 🩺 Troubleshooting

- **Shiny Portal shows backend connection error:** Make sure Terminal 1 (`uvicorn app.main:app --port 8000`) is running and reachable at `http://127.0.0.1:8000/health`.
- **Pre-Drive Check-In fails with `403` on a demo account:** Demo drivers (`marcus.vance@fleetguard.io`, etc.) were seeded with synthetic random embeddings for portal evaluation. Use **Register Driver** in the Driver Client to enroll your own live face via webcam.
- **Webcam fails to open (`--camera`):** If you have multiple cameras or virtual webcams, pass `--camera 1` (or `2`) to `src/driver_monitor.py`, or ensure no other application is holding `/dev/video0`.
- **PySide6 / OpenCV Qt plugin conflict on Linux:** Run the Driver Client via `.venv/bin/python dms-driver-app/main.py` (which clears `cv2` Qt paths automatically), or ensure `opencv-python-headless` is installed instead of `opencv-python` if using only the desktop client.
- **Missing R packages:** Re-run the `Rscript -e 'install.packages(...)'` command from Step 3 of Installation & Setup.

---

## 🏗️ Architecture & Core Features

- **Phase 1 — Facial Geometry, Drowsiness, Head Pose & Calibration:**
  - `640x480` webcam capture with EMA FPS calculation (`src/camera_test.py`).
  - MediaPipe `FaceLandmarker` (468 3D landmarks) (`src/face_mesh_test.py`).
  - Scale-invariant 6-point Eye Aspect Ratio (EAR) distinguishing natural micro-blinks from sustained drowsiness (`src/drowsiness_test.py`).
  - 3D head pose estimation (`cv2.solvePnP`) for Pitch, Yaw, and Roll distraction detection (`src/head_pose.py`).
  - Dynamic 5-second startup calibration with motion rejection and personalized EAR threshold (`median(EAR) * 0.75`) (`src/calibration.py`).
- **Phase 2 — Cabin Perception, Arbitration, Alerts & R Reporting:**
  - YOLOv8 (`yolov8n.pt`) and MediaPipe Hand Landmarker (`models/hand_landmarker.task`) detection for `Using Phone` (including ear-call geometry), `Drinking`, `Eating`, `No Driver`, and `Possible Child`, scoped to the driver zone (`src/behavior_classifier.py`).
  - Rolling Blinks Per Minute (`RollingBlinkCounter`) and non-blocking threaded audio alerts (`NonBlockingAudioAlert`) (`src/milestone_2_3_alerts.py`).
  - Structured CSV event logging (`src/milestone_2_4_logger.R`) and ggplot2 statistical reporting (`src/milestone_2_5_dashboard.R`).
- **Platform Layer — Biometric Verification & Verified Hiring:**
  - OpenCV YuNet + SFace 128-D face enrollment and cosine similarity verification (`>= 0.363`) (`dms-driver-app/app/face_biometrics.py`).
  - Deterministic safety score (`0–100`, Grade `A–F`) shared across `dms-backend/app/scoring.py` and `dms-shiny-dashboard/R/data_utils.R`.
  - Strict privacy rule: active driving sessions are never exposed to employer endpoints until completed.

---

## ⚠️ Disclaimer

This project is an **educational prototype**, not a certified vehicle safety system. It must not distract the driver or be used as a substitute for safe driving.
