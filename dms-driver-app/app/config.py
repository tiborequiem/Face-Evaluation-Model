"""Configuration constants, thresholds, colors, and model paths for the Driver Client."""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
BASE_DIR = APP_DIR.parent
REPO_ROOT = BASE_DIR.parent
SRC_DIR = REPO_ROOT / "src"

MODELS_DIR = BASE_DIR / "models"
ASSETS_DIR = BASE_DIR / "assets"
VOICES_DIR = ASSETS_DIR / "voices"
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
AUDIO_COOLDOWN_SEC = 4.5
AUDIO_GLOBAL_MIN_GAP_SEC = 0.8

VOICE_WARNINGS: dict[str, dict[str, object]] = {
    "Eating": {
        "voice_key": "eating",
        "phrase": "Stop eating, please.",
        "cooldown_sec": 5.0,
        "notes": [(720, 110), (880, 120)],
    },
    "Using Phone": {
        "voice_key": "using_phone",
        "phrase": "Stop using the phone, please.",
        "cooldown_sec": 4.5,
        "notes": [(1150, 130), (950, 140)],
    },
    "PhoneAtEar": {
        "voice_key": "phone_at_ear",
        "phrase": "Stop using the phone, please. Use hands-free.",
        "cooldown_sec": 4.5,
        "notes": [(1150, 130), (950, 140)],
    },
    "Drinking": {
        "voice_key": "drinking",
        "phrase": "Stop drinking, please. Keep your eyes on the road.",
        "cooldown_sec": 5.0,
        "notes": [(800, 110), (920, 120)],
    },
    "Drowsy": {
        "voice_key": "drowsy",
        "phrase": "Wake up! Drowsiness detected. Please pull over and rest.",
        "cooldown_sec": 5.0,
        "notes": [(1500, 160), (1500, 160), (1750, 220)],
    },
    "SubtleFatigue": {
        "voice_key": "subtle_fatigue",
        "phrase": "Fatigue detected. Stay alert and consider resting.",
        "cooldown_sec": 10.0,
        "notes": [(680, 180)],
    },
    "Distracted": {
        "voice_key": "distracted",
        "phrase": "Eyes on the road, please. Stay focused ahead.",
        "cooldown_sec": 4.5,
        "notes": [(1000, 150), (1000, 150)],
    },
    "No Driver": {
        "voice_key": "no_driver",
        "phrase": "Driver not detected. Please return to the seat.",
        "cooldown_sec": 4.5,
        "notes": [(1800, 150), (1350, 150)],
    },
    "Possible Child": {
        "voice_key": "possible_child",
        "phrase": "Caution. Secondary passenger detected in cabin.",
        "cooldown_sec": 10.0,
        "notes": [(760, 140)],
    },
    "Stillness": {
        "voice_key": "stillness",
        "phrase": "Static face detected. Please blink or move naturally.",
        "cooldown_sec": 6.5,
        "notes": [(1100, 140), (880, 140)],
    },
    "Incapacitation": {
        "voice_key": "incapacitation",
        "phrase": "Medical check! Are you okay? Please pull over safely.",
        "cooldown_sec": 4.0,
        "notes": [(1700, 180), (1300, 180), (1700, 220)],
    },
    "Critical Vitals": {
        "voice_key": "critical_vitals",
        "phrase": "Critical medical sensor alert! Vitals outside safe range. Please pull over safely.",
        "cooldown_sec": 6.0,
        "notes": [(1650, 160), (1250, 160), (1650, 200)],
    },
}

BEHAVIOR_COLORS: dict[str, str] = {
    "Normal": "#15803D",
    "Drowsy": "#DC2626",
    "Distracted": "#D97706",
    "Using Phone": "#EA580C",
    "Eating": "#2563EB",
    "Drinking": "#0F766E",
    "No Driver": "#DC2626",
    "Possible Child": "#D97706",
    "Incapacitation": "#B91C1C",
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
    "Incapacitation": {
        "title": "EMERGENCY: MEDICAL / INCAPACITATION",
        "subtitle": "Unresponsive slump or blackout risk detected - pull over safely!",
        "accent": "#B91C1C",
        "bg": "#FEE2E2",
    },
    "Critical Vitals": {
        "title": "EMERGENCY: CABIN SENSOR CRITICAL VITALS",
        "subtitle": "Cabin BP/glucose telemetry critically unsafe - pull over safely!",
        "accent": "#B91C1C",
        "bg": "#FEE2E2",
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
