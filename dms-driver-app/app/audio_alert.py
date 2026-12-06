"""Cross-platform non-blocking alert chime (safe on Linux, macOS, and Windows)."""

from __future__ import annotations

import math
import threading
import time

from app.config import AUDIO_COOLDOWN_SEC

try:
    import numpy as np
    import sounddevice as sd

    HAS_SOUNDDEVICE = True
except Exception:
    HAS_SOUNDDEVICE = False


class AlertAudioPlayer:
    """Rate-limited, non-blocking audio chime with mute toggle."""

    def __init__(self, cooldown_sec: float = AUDIO_COOLDOWN_SEC) -> None:
        self.cooldown_sec = cooldown_sec
        self.muted = False
        self._last_played = 0.0
        self._lock = threading.Lock()

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self.muted = bool(muted)

    def trigger(self, alert_active: bool) -> bool:
        if not alert_active:
            return False
        now = time.monotonic()
        with self._lock:
            if self.muted or (now - self._last_played) < self.cooldown_sec:
                return False
            self._last_played = now

        if HAS_SOUNDDEVICE:
            threading.Thread(target=self._play_tone, daemon=True).start()
            return True

        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                app.beep()
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def _play_tone() -> None:
        try:
            sr = 22050
            dur = 0.16
            t = np.linspace(0, dur, int(sr * dur), endpoint=False)
            env = np.minimum(1.0, t / 0.015) * np.minimum(1.0, (dur - t) / 0.03)
            wave = 0.22 * env * np.sin(2.0 * math.pi * 880.0 * t)
            sd.play(wave.astype(np.float32), sr, blocking=True)
        except Exception:
            pass
