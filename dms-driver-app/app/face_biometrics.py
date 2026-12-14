"""OpenCV YuNet face detection and SFace 128-D face recognition wrapper."""

from __future__ import annotations

import base64
import math
from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np

from app.config import (
    FACE_EMBEDDING_DIM,
    SFACE_COSINE_THRESHOLD,
    SFACE_MODEL_PATH,
    YUNET_MODEL_PATH,
)


def normalize_embedding(embedding: Sequence[float]) -> list[float]:
    """Validate and L2-normalize a 128-D SFace embedding vector."""
    if len(embedding) != FACE_EMBEDDING_DIM:
        raise ValueError(
            f"Expected {FACE_EMBEDDING_DIM}-D embedding; got {len(embedding)}."
        )
    vec = [float(x) for x in embedding]
    if any(not math.isfinite(x) for x in vec):
        raise ValueError("Face embedding contains non-finite values.")
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        raise ValueError("Face embedding L2 norm must be non-zero.")
    return [x / norm for x in vec]


def average_embeddings(embeddings: Sequence[Sequence[float]]) -> list[float]:
    """Compute an L2-normalized mean 128-D vector across multiple captures."""
    if not embeddings:
        raise ValueError("Cannot average an empty list of embeddings.")
    normalized = [normalize_embedding(emb) for emb in embeddings]
    n = len(normalized)
    mean_vec = [sum(vec[i] for vec in normalized) / n for i in range(FACE_EMBEDDING_DIM)]
    return normalize_embedding(mean_vec)


def cosine_similarity(emb_a: Sequence[float], emb_b: Sequence[float]) -> float:
    """Compute L2-normalized cosine similarity in [-1.0, 1.0]."""
    a = normalize_embedding(emb_a)
    b = normalize_embedding(emb_b)
    dot = sum(x * y for x, y in zip(a, b))
    return max(-1.0, min(1.0, dot))


class FaceBiometrics:
    """Wrapper around cv2.FaceDetectorYN (YuNet) and cv2.FaceRecognizerSF (SFace)."""

    def __init__(
        self,
        yunet_path: Path | str = YUNET_MODEL_PATH,
        sface_path: Path | str = SFACE_MODEL_PATH,
        score_threshold: float = 0.85,
        nms_threshold: float = 0.30,
        auto_download: bool = False,
    ) -> None:
        self.yunet_path = Path(yunet_path)
        self.sface_path = Path(sface_path)

        if (not self.yunet_path.exists() or not self.sface_path.exists()) and auto_download:
            from scripts.download_models import ensure_models

            ensure_models(force=False)

        if not self.yunet_path.exists() or not self.sface_path.exists():
            raise FileNotFoundError(
                f"Missing OpenCV ONNX models in '{self.yunet_path.parent}'. "
                "Run: python scripts/download_models.py"
            )

        self.detector = cv2.FaceDetectorYN.create(
            str(self.yunet_path),
            "",
            (320, 240),
            score_threshold=score_threshold,
            nms_threshold=nms_threshold,
            top_k=10,
        )
        self.recognizer = cv2.FaceRecognizerSF.create(str(self.sface_path), "")

    def detect_faces(self, frame_bgr: np.ndarray) -> list[np.ndarray]:
        """Detect faces in a BGR frame and return list of YuNet detection rows."""
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        h, w = frame_bgr.shape[:2]
        if h <= 0 or w <= 0:
            return []
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame_bgr)
        if faces is None or len(faces) == 0:
            return []
        return [faces[i] for i in range(len(faces))]

    def extract_embedding(
        self, frame_bgr: np.ndarray
    ) -> tuple[Optional[list[float]], str]:
        """Extract L2-normalized 128-D SFace embedding when exactly one face is visible."""
        faces = self.detect_faces(frame_bgr)
        if len(faces) == 0:
            return None, "NO_FACE"
        if len(faces) > 1:
            return None, "MULTIPLE_FACES"

        aligned = self.recognizer.alignCrop(frame_bgr, faces[0])
        feature = self.recognizer.feature(aligned)
        flat = [float(x) for x in feature.reshape(-1).tolist()]
        return normalize_embedding(flat), "OK"

    def extract_profile_portrait_b64(
        self, frame_bgr: np.ndarray, size: int = 240
    ) -> Optional[str]:
        """Crop a square head-and-shoulders JPEG portrait data URI for a single detected face."""
        faces = self.detect_faces(frame_bgr)
        if len(faces) != 1:
            return None

        img_h, img_w = frame_bgr.shape[:2]
        x, y, w, h = [float(v) for v in faces[0][:4]]
        if w <= 1.0 or h <= 1.0:
            return None

        cx = x + w * 0.5
        cy = y + h * 0.46
        side = max(w, h) * 1.85
        half = side * 0.5

        x1 = max(0, int(round(cx - half)))
        y1 = max(0, int(round(cy - half)))
        x2 = min(img_w, int(round(cx + half)))
        y2 = min(img_h, int(round(cy + half)))
        if x2 <= x1 or y2 <= y1:
            return None

        crop = frame_bgr[y1:y2, x1:x2]
        interp = (
            cv2.INTER_AREA
            if crop.shape[0] > size or crop.shape[1] > size
            else cv2.INTER_LINEAR
        )
        resized = cv2.resize(crop, (size, size), interpolation=interp)
        ok, buf = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            return None
        b64 = base64.b64encode(buf.tobytes()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"

    @staticmethod
    def verify_match(
        enrolled: Sequence[float],
        probe: Sequence[float],
        threshold: float = SFACE_COSINE_THRESHOLD,
    ) -> tuple[bool, float]:
        score = cosine_similarity(enrolled, probe)
        return (score >= threshold, round(score, 6))
