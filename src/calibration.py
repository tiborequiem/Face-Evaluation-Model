"""Five continuous seconds of valid samples to personalize thresholds."""
import numpy as np
from head_pose import angle_difference

CALIBRATION_SECONDS = 5.0
MIN_SAMPLES = 15
YAW_THRESHOLD = 25.0
PITCH_THRESHOLD = 20.0
DISTRACTION_SECONDS = 1.0


class StartupCalibration:
    def __init__(self):
        self.reset()

    def reset(self):
        self.start = None
        self.samples = []
        self.baseline = None
        self.ear_threshold = None
        self.elapsed = 0.0

    @property
    def ready(self):
        return self.baseline is not None

    def update(self, now, ear, angles):
        if self.ready:
            return
        # Missing face, invalid pose or clearly closed eyes: restart the window.
        if angles is None or not np.isfinite(ear) or ear < 0.12:
            self.reset()
            return
        if self.start is None:
            self.start = now
        self.samples.append((ear, *angles))
        self.elapsed = now - self.start
        if self.elapsed < CALIBRATION_SECONDS or len(self.samples) < MIN_SAMPLES:
            return
        data = np.asarray(self.samples)
        # Unwrap around the first sample so angles near +/-180 work correctly.
        offsets = (data[:, 1:] - data[0, 1:] + 180) % 360 - 180
        # Reject large head motion during baseline measurement.
        if np.any(np.percentile(offsets, 90, axis=0) - np.percentile(offsets, 10, axis=0) > 15):
            self.reset()
            return
        self.baseline = tuple((data[0, 1:] + np.median(offsets, axis=0) + 180) % 360 - 180)
        self.ear_threshold = float(np.clip(np.median(data[:, 0]) * 0.75, 0.10, 0.35))

    def relative_angles(self, angles):
        return tuple(angle_difference(a, b) for a, b in zip(angles, self.baseline))


class DistractionDetector:
    def __init__(self):
        self.since = None

    def update(self, now, relative_angles):
        if relative_angles is None:
            self.since = None
            return False
        pitch, yaw, _ = relative_angles
        if abs(yaw) <= YAW_THRESHOLD and abs(pitch) <= PITCH_THRESHOLD:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= DISTRACTION_SECONDS
