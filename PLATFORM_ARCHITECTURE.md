# Driver Monitoring & Verified Hiring Platform — Architecture & Operations Guide

A two-sided driver safety and biometric verification platform built from three connected components:

1. **Central Backend (`dms-backend/`)** — FastAPI + SQLite (WAL mode)
2. **Employer Evaluation Portal (`dms-shiny-dashboard/`)** — R Shiny (`httr2`, `bslib`, `plotly`, `DT`)
3. **Driver Desktop Client (`dms-driver-app/`)** — PySide6 + OpenCV YuNet/SFace + existing `src/` MediaPipe/YOLO DMS pipeline

---

## 1. The 3 Commands You Always Need

These work **regardless of which folder your terminal is currently in** (just open 3 separate terminals):

### Terminal 1 — Start the Central FastAPI Backend (`:8000`)
```bash
cd ~/tiborequiem/"Face Evaluation Model"/dms-backend && ../.venv/bin/uvicorn app.main:app --port 8000
```
- API Docs (Swagger UI): `http://127.0.0.1:8000/docs`
- Healthcheck: `http://127.0.0.1:8000/health`

### Terminal 2 — Start the R Shiny Employer Portal (`:8501`)
```bash
cd ~/tiborequiem/"Face Evaluation Model" && Rscript -e 'shiny::runApp("dms-shiny-dashboard", port = 8501, launch.browser = FALSE)'
```
- Open in browser: `http://127.0.0.1:8501`
- Demo Employer login (or click **Fill Demo Employer**): `hr@fleetguard.io` / `EmployerPass123!`

### Terminal 3 — Start the PySide6 Driver Desktop App
```bash
cd ~/tiborequiem/"Face Evaluation Model" && .venv/bin/python dms-driver-app/main.py
```
- Demo Driver login (or click **Fill Demo Driver**): `marcus.vance@fleetguard.io` / `DriverPass123!`

---

## 2. How the Connection Works

```text
+-----------------------------------+          HTTP/JSON (:8000)          +-----------------------------------+
|   Driver Desktop App (PySide6)    |  ------------------------------->   |     FastAPI Backend (uvicorn)     |
|   dms-driver-app/main.py          |                                     |     dms-backend/app/main.py       |
|                                   |  POST /api/auth/driver/signup       |                                   |
|  - YuNet + SFace 128-D enrollment |  POST /api/auth/login               |  - scrypt password auth           |
|  - Pre-drive face check-in        |  POST /api/sessions/start           |  - L2 cosine verify (>= 0.363)    |
|  - Existing src/ MediaPipe EAR +  |  POST /api/sessions/{id}/events     |  - Deterministic Safety Score     |
|    Head Pose + optional YOLO      |  POST /api/sessions/{id}/identity-check                                 |
|  - 30s background ID checks       |  POST /api/sessions/{id}/end        |                                   |
|  - 3s batched event uploader      |                                     |                                   |
+-----------------------------------+                                     +-----------------+-----------------+
                                                                                            |
                                                                                            | SQLite WAL
                                                                                            v
+-----------------------------------+          HTTP/JSON (:8000)          +-----------------------------------+
|  Employer Web Portal (R Shiny)    |  <-------------------------------   |  dms-backend/data/dms_platform.db |
|  dms-shiny-dashboard/app.R        |                                     |                                   |
|                                   |  POST /api/auth/login               |  - users                          |
|  - Employer Auth Gate             |  POST /api/auth/employer/signup     |  - sessions (ACTIVE | COMPLETED)  |
|  - Driver Directory + Filters     |  GET  /api/employer/drivers         |  - telemetry_events               |
|  - Overview / Session / Analytics |  GET  /api/employer/drivers/{id}/summary                                |
|  - 30s Identity Check Timeline    |  GET  /api/employer/drivers/{id}/events                                 |
+-----------------------------------+                                     +-----------------------------------+
```

### Client ↔ Backend Wiring
- **PySide6 Driver Client (`dms-driver-app/app/api_client.py`):** Uses `httpx.Client` (10s timeout) pointing to `DMS_API_URL` (default `http://127.0.0.1:8000`). Camera capture, DMS evaluation, 30s identity checks, and 3s telemetry batch uploads all run on `QThread` background workers (`dms-driver-app/app/workers.py`) so the UI never freezes.
- **R Shiny Employer Portal (`dms-shiny-dashboard/R/api_client.R`):** Uses `httr2` (10s timeout) pointing to `DMS_API_URL` (default `http://127.0.0.1:8000`), sending the logged-in employer's `X-User-Id` header and converting JSON responses into typed `tibble`s in `dms-shiny-dashboard/R/data_utils.R`. If FastAPI is offline, Shiny renders a clean inline error banner instead of crashing.

---

## 3. Database Design & Privacy Boundary (SQLite WAL)

Configured in `dms-backend/app/database.py` with:
- `PRAGMA journal_mode=WAL;` (allows concurrent reads from the Employer Portal while Driver Clients write telemetry)
- `PRAGMA synchronous=NORMAL;`
- `PRAGMA foreign_keys=ON;`
- `PRAGMA busy_timeout=5000;`

Database file location: `dms-backend/data/dms_platform.db` (overridable via `DMS_DB_PATH`).

### Tables
1. **`users`**
   - `id`, `email` (unique, lowercased), `password_hash` (`scrypt$<salt>$<hex>`), `role` (`'driver'` or `'employer'`)
   - `full_name`, `company_name`, `license_number`, `years_experience`
   - `face_embedding` (JSON-serialized L2-normalized 128-D float list; required for drivers, `NULL` for employers)
2. **`sessions`**
   - `id` (e.g. `sess_YYYYMMDD_HHMMSS_xxxxxx`), `driver_id`, `status` (`'ACTIVE'` or `'COMPLETED'`)
   - `started_at`, `ended_at`, `initial_face_verified`, `initial_cosine_score`
   - Finalized aggregates computed on `/end`: `total_events`, `duration_sec`, `safety_score`, `grade`, `risk_tier`, `identity_match_pct`
3. **`telemetry_events`**
   - `id`, `session_id`, `driver_id`, `timestamp` (UTC ISO8601), `behavior`, `ear`, `head_pose`, `confidence`, `alert` (`0`/`1`), `duration_sec`
4. **`identity_checks`**
   - `id`, `session_id`, `driver_id`, `checked_at`, `check_type` (`'pre_drive'` or `'periodic'`)
   - `cosine_similarity`, `threshold` (`0.363`), `is_match` (`0`/`1`), `face_detected` (`0`/`1`)

### Strict Privacy Rule
Every query in `dms-backend/app/routers/employer.py` filters explicitly on `sessions.status = 'COMPLETED'`:
- In-progress (`ACTIVE`) sessions, live telemetry events, and live identity checks are **never** exposed, counted, or aggregated in `/api/employer/*`.
- Requesting `/api/employer/sessions/{active_session_id}/events` or `.../identity-checks` returns `404 Not Found`.
- Passing a driver's `X-User-Id` header to `/api/employer/*` returns `403 Forbidden`.

---

## 4. Security & Face Biometrics

- **Password Hashing (`dms-backend/app/security.py`):** Stdlib `hashlib.scrypt` (`n=16384, r=8, p=1, dklen=32`) with a random 16-byte hex salt (`secrets.token_hex(16)`) per user and constant-time `hmac.compare_digest`.
- **Face Detection & Embeddings (`dms-driver-app/app/face_biometrics.py`):**
  - **YuNet** (`face_detection_yunet_2023mar.onnx`) detects faces and rejects `NO_FACE` or `MULTIPLE_FACES`.
  - **SFace** (`face_recognition_sface_2021dec.onnx`) extracts a 128-D embedding, L2-normalized to unit length.
  - **Sign-Up Enrollment:** Captures 5 valid single-face frames and stores their L2-normalized average vector.
  - **Verification Threshold:** Cosine similarity `>= 0.363` is a `MATCH`; `< 0.363` is a `MISMATCH`.
  - **Pre-Drive Check-In:** `POST /api/sessions/start` verifies the probe embedding inline and rejects impostors with `403`.
  - **30-Second Periodic Check:** Retries up to 3 times on `NO_FACE` before logging `face_detected=False` (`NO_FACE`) to `POST /api/sessions/{id}/identity-check`.

---

## 5. Reusing the Existing `src/` DMS Pipeline

`dms-driver-app/app/dms_adapter.py` wraps the original `src/` modules directly without modifying them:
- `src/drowsiness_test.py` (`create_landmarker`, `calculate_ear`, `draw_ear_indicators`, `DROWSY_CONSECUTIVE_FRAMES`)
- `src/head_pose.py` (`estimate_head_pose`)
- `src/calibration.py` (`StartupCalibration`, `DistractionDetector`)
- `src/behavior_classifier.py` (`BehaviorClassifier`, `EarCallDetector`, `ObjectPersistence`, optional `CabinPerception` YOLOv8)
- `src/milestone_2_3_alerts.py` (`RollingBlinkCounter`)
- `src/driver_monitor.py` (`describe_violation`, `normalize_behavior_state`)

---

## 6. Deterministic Safety Score Formula

Shared between Python (`dms-backend/app/scoring.py`) and R (`dms-shiny-dashboard/R/data_utils.R`):
- Consecutive same-behavior risky events separated by `<= 5.0` seconds group into one **episode**.
- Duration is normalized to 10-minute blocks: `blocks_10m = max(total_dur_sec / 600.0, 0.5)`.
- Deductions per risky behavior: `(episodes * ep_penalty + duration_sec * sec_penalty) / blocks_10m`.
  - `Drowsy`: 2.5 / ep + 0.25 / sec
  - `Using Phone`: 2.0 / ep + 0.18 / sec
  - `Distracted`: 1.4 / ep + 0.12 / sec
  - `Eating`: 0.8 / ep + 0.06 / sec
  - `Drinking`: 0.6 / ep + 0.05 / sec
  - `No Driver`: 3.5 / ep + 0.30 / sec
- `safety_score = clamp(100.0 - total_deduction, 0.0, 100.0)`
- Grades: `>= 90` **A (Safe)**, `>= 75` **B (Guarded)**, `>= 60` **C (Caution)**, `>= 40` **D (High Risk)**, `< 40` **F (Critical)**.

---

## 7. Maintenance & Test Commands

Run from `~/tiborequiem/"Face Evaluation Model"`:

```bash
# Reset and re-seed the SQLite database with sample employers & drivers
.venv/bin/python dms-backend/scripts/seed_db.py --reset

# Re-download OpenCV YuNet & SFace ONNX models (if missing)
.venv/bin/python dms-driver-app/scripts/download_models.py

# Run Backend API & Privacy tests
.venv/bin/pytest dms-backend/tests/test_api.py -v

# Run Driver Client core & integration tests
.venv/bin/pytest dms-driver-app/tests/test_driver_core.py -v
```
