"""Application configuration, thresholds, and deterministic scoring weights."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "dms_platform.db"


def get_db_path() -> Path:
    """Resolve the active SQLite database path (supports DMS_DB_PATH override)."""
    env_path = os.getenv("DMS_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


# CORS configuration
def get_cors_origins() -> list[str]:
    raw = os.getenv("DMS_CORS_ORIGINS", "*")
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["*"]


# OpenCV SFace 128-D face embedding verification settings
FACE_EMBEDDING_DIM = 128
SFACE_COSINE_THRESHOLD = 0.363

# Telemetry behavior vocabulary (aligned with CV pipeline & R Shiny portal)
BEHAVIOR_LEVELS = (
    "Normal",
    "Drowsy",
    "Distracted",
    "Using Phone",
    "Eating",
    "Drinking",
    "No Driver",
    "Possible Child",
    "Incapacitation",
    "Calibrating",
)

RISKY_BEHAVIORS = (
    "Drowsy",
    "Distracted",
    "Using Phone",
    "Eating",
    "Drinking",
    "No Driver",
    "Incapacitation",
)

BEHAVIOR_ALIASES: dict[str, str] = {
    "normal": "Normal",
    "drowsy": "Drowsy",
    "drowsiness": "Drowsy",
    "sleepy": "Drowsy",
    "fatigue": "Drowsy",
    "distracted": "Distracted",
    "distraction": "Distracted",
    "using phone": "Using Phone",
    "using_phone": "Using Phone",
    "phone": "Using Phone",
    "mobile phone": "Using Phone",
    "eating": "Eating",
    "eat": "Eating",
    "drinking": "Drinking",
    "drink": "Drinking",
    "no driver": "No Driver",
    "no_driver": "No Driver",
    "possible child": "Possible Child",
    "possible_child": "Possible Child",
    "incapacitation": "Incapacitation",
    "medical emergency": "Incapacitation",
    "medical_emergency": "Incapacitation",
    "slump": "Incapacitation",
    "calibrating": "Calibrating",
}

# Scoring penalties aligned with dms-shiny-dashboard/global.R
VIOLATION_SPECS: dict[str, dict[str, object]] = {
    "Drowsy": {
        "title": "Prolonged Eye Closure / Fatigue",
        "severity": "Critical",
        "ep_penalty": 2.5,
        "sec_penalty": 0.25,
    },
    "Using Phone": {
        "title": "Handheld Mobile Phone Use",
        "severity": "High",
        "ep_penalty": 2.0,
        "sec_penalty": 0.18,
    },
    "Distracted": {
        "title": "Eyes / Head Turned Off Road",
        "severity": "Moderate-High",
        "ep_penalty": 1.4,
        "sec_penalty": 0.12,
    },
    "Eating": {
        "title": "Eating While Driving",
        "severity": "Moderate",
        "ep_penalty": 0.8,
        "sec_penalty": 0.06,
    },
    "Drinking": {
        "title": "Drinking While Driving",
        "severity": "Low-Moderate",
        "ep_penalty": 0.6,
        "sec_penalty": 0.05,
    },
    "No Driver": {
        "title": "Driver Absent From Seat",
        "severity": "Critical",
        "ep_penalty": 3.5,
        "sec_penalty": 0.30,
    },
    "Incapacitation": {
        "title": "Acute Medical / Unresponsive Slump",
        "severity": "Critical",
        "ep_penalty": 5.0,
        "sec_penalty": 0.45,
    },
    "Possible Child": {
        "title": "Secondary Small Occupant Advisory",
        "severity": "Advisory",
        "ep_penalty": 0.0,
        "sec_penalty": 0.0,
    },
    "Normal": {
        "title": "Compliant — Eyes on Road",
        "severity": "None",
        "ep_penalty": 0.0,
        "sec_penalty": 0.0,
    },
    "Calibrating": {
        "title": "Baseline Calibration",
        "severity": "Info",
        "ep_penalty": 0.0,
        "sec_penalty": 0.0,
    },
}

EPISODE_GAP_SECONDS = 5.0
MIN_BLOCK_10M = 0.5

GRADE_TIERS: tuple[tuple[float, str, str], ...] = (
    (90.0, "A", "Safe"),
    (75.0, "B", "Guarded"),
    (60.0, "C", "Caution"),
    (40.0, "D", "High Risk"),
    (0.0, "F", "Critical"),
)
