"""Configuration constants, thresholds, colors, and model paths for the Driver Client."""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BASE_DIR = APP_DIR.parent
REPO_ROOT = BASE_DIR.parent
SRC_DIR = REPO_ROOT / "src"

MODELS_DIR = BASE_DIR / "models"
YUNET_MODEL_NAME = "face_detection_yunet_2023mar.onnx"
SFACE_MODEL_NAME = "face_recognition_sface_2021dec.onnx"
YUNET_MODEL_PATH = MODELS_DIR / YUNET_MODEL_NAME
SFACE_MODEL_PATH = MODELS_DIR / SFACE_MODEL_NAME

YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
SFACE_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_recognition_sface/face_recognition_sface_2021dec.onnx"
)


def get_api_base_url() -> str:
    return os.getenv("DMS_API_URL", "http://127.0.0.1:8000").rstrip("/")


API_BASE_URL = get_api_base_url()

DEFAULT_EAR_THRESHOLD = 0.20
SFACE_COSINE_THRESHOLD = 0.363
FACE_EMBEDDING_DIM = 128
ENROLLMENT_FRAMES_REQUIRED = 5

IDENTITY_CHECK_INTERVAL_SEC = 30
IDENTITY_RETRY_MAX = 3
IDENTITY_RETRY_INTERVAL_SEC = 1.5
BATCH_FLUSH_INTERVAL_SEC = 3.0
AUDIO_COOLDOWN_SEC = 3.0

BEHAVIOR_COLORS: dict[str, str] = {
    "Normal": "#15803D",
    "Drowsy": "#DC2626",
    "Distracted": "#D97706",
    "Using Phone": "#EA580C",
    "Eating": "#2563EB",
    "Drinking": "#0F766E",
    "No Driver": "#DC2626",
    "Possible Child": "#D97706",
    "Calibrating": "#52524E",
}

VIOLATION_COPY: dict[str, dict[str, str]] = {
    "Normal": {
        "title": "SAFE DRIVING",
        "subtitle": "No active violations detected",
        "accent": "#15803D",
        "bg": "#FFFFFF",
    },
    "Drowsy": {
        "title": "VIOLATION: DROWSINESS DETECTED",
        "subtitle": "Prolonged eye closure / fatigue - pull over or rest",
        "accent": "#DC2626",
        "bg": "#FEF2F2",
    },
    "Distracted": {
        "title": "VIOLATION: DRIVER DISTRACTED",
        "subtitle": "Eyes / head turned off the road - focus ahead",
        "accent": "#D97706",
        "bg": "#FFFBEB",
    },
    "Using Phone": {
        "title": "VIOLATION: MOBILE PHONE USE",
        "subtitle": "Handheld phone detected - put phone away",
        "accent": "#EA580C",
        "bg": "#FFF7ED",
    },
    "Eating": {
        "title": "VIOLATION: EATING WHILE DRIVING",
        "subtitle": "Eating behavior detected - keep hands on wheel",
        "accent": "#2563EB",
        "bg": "#EFF6FF",
    },
    "Drinking": {
        "title": "VIOLATION: DRINKING WHILE DRIVING",
        "subtitle": "Drinking behavior detected - keep eyes on road",
        "accent": "#0F766E",
        "bg": "#F0FDFA",
    },
    "No Driver": {
        "title": "VIOLATION: NO DRIVER DETECTED",
        "subtitle": "Driver absent from seat - immediate attention required",
        "accent": "#DC2626",
        "bg": "#FEF2F2",
    },
    "Possible Child": {
        "title": "ADVISORY: SECONDARY OCCUPANT",
        "subtitle": "Smaller passenger detected in cabin",
        "accent": "#D97706",
        "bg": "#FFFBEB",
    },
    "Calibrating": {
        "title": "CALIBRATING BASELINE",
        "subtitle": "Look straight ahead naturally with eyes open (~5s)",
        "accent": "#52524E",
        "bg": "#ECECE8",
    },
}
