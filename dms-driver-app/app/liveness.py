"""Anti-spoof stillness and liveness verification for Check-In and Active Driving."""

from __future__ import annotations

from collections import deque
import math
from typing import Any, Optional, Sequence

import numpy as np


def _std(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / n
    return math.sqrt(var)


class StillnessDetector:
    """Detects unnaturally frozen facial landmarks (e.g., static photo held to camera)."""

    def __init__(
        self,
        window_sec: float = 12.0,
        min_samples: int = 35,
        min_span_sec: float = 10.0,
        ear_range_thresh: float = 0.012,
        pose_std_thresh: float = 0.35,
    ) -> None:
        self.window_sec = window_sec
        self.min_samples = min_samples
        self.min_span_sec = min_span_sec
        self.ear_range_thresh = ear_range_thresh
        self.pose_std_thresh = pose_std_thresh
        self._samples: deque[tuple[float, float, float, float, float]] = deque()

    def reset(self) -> None:
        self._samples.clear()

    def update(
        self,
        now: float,
        ear: Optional[float],
        angles: Optional[tuple[float, float, float]],
    ) -> dict[str, Any]:
        """Record one face-present frame and return liveness/stillness status."""
        if ear is not None and angles is not None:
            pitch, yaw, roll = angles
            self._samples.append((float(now), float(ear), float(pitch), float(yaw), float(roll)))

        cutoff = float(now) - self.window_sec
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        if len(self._samples) < self.min_samples:
            return {
                "status": "WARMING",
                "is_still": False,
                "ear_range": 0.0,
                "pose_std": 0.0,
                "span_sec": 0.0,
            }

        span = self._samples[-1][0] - self._samples[0][0]
        if span < self.min_span_sec:
            return {
                "status": "WARMING",
                "is_still": False,
                "ear_range": 0.0,
                "pose_std": 0.0,
                "span_sec": round(span, 1),
            }

        ears = [s[1] for s in self._samples]
        pitches = [s[2] for s in self._samples]
        yaws = [s[3] for s in self._samples]
        rolls = [s[4] for s in self._samples]

        ear_range = max(ears) - min(ears)
        pose_std = max(_std(pitches), _std(yaws), _std(rolls))
        is_still = ear_range < self.ear_range_thresh and pose_std < self.pose_std_thresh

        return {
            "status": "STILLNESS_ALERT" if is_still else "LIVE",
            "is_still": is_still,
            "ear_range": round(ear_range, 4),
            "pose_std": round(pose_std, 4),
            "span_sec": round(span, 1),
        }


def check_frame_liveness(
    frames: Sequence[np.ndarray],
    biometrics: Optional[Any] = None,
) -> tuple[bool, str]:
    """Verify a short check-in burst is not a frozen/injected static image."""
    if len(frames) < 4:
        return True, "OK"

    first = frames[0].astype(np.float32)
    last = frames[-1].astype(np.float32)
    if first.shape == last.shape:
        mean_diff = float(np.mean(np.abs(last - first)))
        if mean_diff < 0.35:
            return (
                False,
                "Stillness check failed: static/frozen image detected. Please blink or move slightly.",
            )

    if biometrics is not None and len(frames) >= 6:
        sample_indices = [0, len(frames) // 2, len(frames) - 1]
        norm_points: list[np.ndarray] = []
        for idx in sample_indices:
            faces = biometrics.detect_faces(frames[idx])
            if len(faces) == 1:
                det = faces[0]
                x, y, w, h = float(det[0]), float(det[1]), max(1.0, float(det[2])), max(1.0, float(det[3]))
                if len(det) >= 14:
                    pts = np.array(
                        [
                            (float(det[4]) - x) / w,
                            (float(det[5]) - y) / h,
                            (float(det[6]) - x) / w,
                            (float(det[7]) - y) / h,
                            (float(det[8]) - x) / w,
                            (float(det[9]) - y) / h,
                            (float(det[10]) - x) / w,
                            (float(det[11]) - y) / h,
                            (float(det[12]) - x) / w,
                            (float(det[13]) - y) / h,
                        ],
                        dtype=np.float32,
                    )
                    norm_points.append(pts)

        if len(norm_points) >= 2:
            stacked = np.stack(norm_points, axis=0)
            max_jitter = float(np.max(np.std(stacked, axis=0)))
            if max_jitter < 1e-4:
                return (
                    False,
                    "Stillness check failed: no natural facial micro-motion detected.",
                )

    return True, "OK"
