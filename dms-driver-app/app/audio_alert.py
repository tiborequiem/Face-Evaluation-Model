"""Cross-platform non-blocking catered voice & chime alerts for the Driver Client."""

from __future__ import annotations

import math
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable, Optional
import wave

from app.config import AUDIO_COOLDOWN_SEC, AUDIO_GLOBAL_MIN_GAP_SEC, VOICE_WARNINGS, VOICES_DIR

try:
    import numpy as np
    import sounddevice as sd

    HAS_SOUNDDEVICE = True
except Exception:
    np = None  # type: ignore[assignment]
    sd = None  # type: ignore[assignment]
    HAS_SOUNDDEVICE = False


def resolve_voice_spec(state: str, *, phone_at_ear: bool = False) -> Optional[dict[str, object]]:
    """Map a behavior or alert state to its catered voice warning metadata."""
    cleaned = (state or "").strip()
    if not cleaned or cleaned in ("Normal", "Calibrating"):
        return None
    if cleaned == "Using Phone" and phone_at_ear and "PhoneAtEar" in VOICE_WARNINGS:
        return VOICE_WARNINGS["PhoneAtEar"]
    if cleaned in VOICE_WARNINGS:
        return VOICE_WARNINGS[cleaned]
    lower = cleaned.lower()
    for key, spec in VOICE_WARNINGS.items():
        if key.lower() == lower:
            return spec
    return None


class AlertAudioPlayer:
    """Rate-limited, serialized, non-blocking voice warning & chime alert player."""

    def __init__(
        self,
        cooldown_sec: float = AUDIO_COOLDOWN_SEC,
        global_min_gap_sec: float = AUDIO_GLOBAL_MIN_GAP_SEC,
        voices_dir: Optional[Path] = None,
        on_spoken: Optional[Callable[[str, str], None]] = None,
        on_finished: Optional[Callable[[], None]] = None,
    ) -> None:
        self.cooldown_sec = float(cooldown_sec)
        self.global_min_gap_sec = float(global_min_gap_sec)
        self.voices_dir = Path(voices_dir) if voices_dir is not None else VOICES_DIR
        self.muted = False
        self.volume = 0.90
        self._last_played_by_state: dict[str, float] = {}
        self._last_global_played = 0.0
        self._lock = threading.Lock()
        self._on_spoken = on_spoken
        self._on_finished = on_finished

        self._linux_player = self._detect_linux_player()
        self._tts_cmd = self._detect_tts_cmd()
        self._queue: queue.Queue[Optional[tuple[str, dict[str, object]]]] = queue.Queue(maxsize=3)
        self._stop_event = threading.Event()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    @staticmethod
    def _detect_linux_player() -> Optional[str]:
        for cmd in ("pw-play", "paplay", "aplay"):
            if shutil.which(cmd):
                return cmd
        return None

    @staticmethod
    def _detect_tts_cmd() -> Optional[str]:
        if sys.platform == "darwin" and shutil.which("say"):
            return "say"
        if sys.platform.startswith("win"):
            return "powershell"
        for cmd in ("espeak-ng", "espeak", "spd-say"):
            if shutil.which(cmd):
                return cmd
        return None

    def set_callbacks(
        self,
        on_spoken: Optional[Callable[[str, str], None]] = None,
        on_finished: Optional[Callable[[], None]] = None,
    ) -> None:
        with self._lock:
            self._on_spoken = on_spoken
            self._on_finished = on_finished

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self.muted = bool(muted)

    def set_volume(self, volume: float) -> None:
        with self._lock:
            self.volume = max(0.0, min(1.0, float(volume)))

    def get_phrase(self, state: str, *, phone_at_ear: bool = False) -> str:
        spec = resolve_voice_spec(state, phone_at_ear=phone_at_ear)
        if spec is None:
            return ""
        return str(spec.get("phrase", ""))

    def trigger(
        self,
        state_or_active: str | bool,
        *,
        phone_at_ear: bool = False,
        force: bool = False,
        now: Optional[float] = None,
    ) -> bool:
        """Queue a catered voice warning for the given state (or generic chime if bool True)."""
        if isinstance(state_or_active, bool):
            if not state_or_active:
                return False
            state = "Distracted"
        else:
            state = str(state_or_active or "").strip()

        spec = resolve_voice_spec(state, phone_at_ear=phone_at_ear)
        if spec is None:
            return False

        ts = time.monotonic() if now is None else float(now)
        state_cooldown = float(spec.get("cooldown_sec", self.cooldown_sec))
        state_key = str(spec.get("voice_key", state))

        with self._lock:
            if self.muted or self.volume <= 0.01:
                return False
            if not force:
                last_state = self._last_played_by_state.get(state_key, -1e9)
                if (ts - last_state) < state_cooldown:
                    return False
                if (ts - self._last_global_played) < self.global_min_gap_sec:
                    return False
            self._last_played_by_state[state_key] = ts
            self._last_global_played = ts

        if force:
            # Clear pending queued warnings when testing a voice manually
            while True:
                try:
                    self._queue.get_nowait()
                    self._queue.task_done()
                except queue.Empty:
                    break

        try:
            self._queue.put_nowait((state, spec))
            return True
        except queue.Full:
            return False

    def _wav_path_for(self, voice_key: str) -> Path:
        return self.voices_dir / f"{voice_key}.wav"

    def _play_wav_file(self, wav_path: Path, volume: float) -> bool:
        if not wav_path.exists():
            return False

        if HAS_SOUNDDEVICE and np is not None and sd is not None:
            try:
                with wave.open(str(wav_path), "rb") as wf:
                    sr = wf.getframerate()
                    channels = wf.getnchannels()
                    pcm = wf.readframes(wf.getnframes())
                audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
                if channels > 1:
                    audio = audio.reshape(-1, channels)
                audio = np.clip(audio * volume, -1.0, 1.0)
                sd.play(audio, sr, blocking=True)
                return True
            except Exception:
                pass

        if sys.platform.startswith("win"):
            try:
                import winsound

                winsound.PlaySound(str(wav_path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                return True
            except Exception:
                return False

        if sys.platform == "darwin" and shutil.which("afplay"):
            try:
                res = subprocess.run(
                    ["afplay", str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                )
                return res.returncode == 0
            except Exception:
                return False

        if self._linux_player is not None:
            try:
                res = subprocess.run(
                    [self._linux_player, str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                )
                return res.returncode == 0
            except Exception:
                return False
        return False

    def _speak_runtime_tts(self, phrase: str) -> bool:
        if not phrase or self._tts_cmd is None:
            return False
        try:
            if self._tts_cmd == "powershell":
                escaped = phrase.replace("'", "''")
                cmd = [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"Add-Type -AssemblyName System.Speech; "
                    f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{escaped}')",
                ]
            elif self._tts_cmd == "say":
                cmd = ["say", phrase]
            elif self._tts_cmd == "spd-say":
                cmd = ["spd-say", "--wait", phrase]
            else:
                cmd = [self._tts_cmd, phrase]
            res = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
            return res.returncode == 0
        except Exception:
            return False

    def _play_fallback_chime(self, notes: list[tuple[int, int]], volume: float) -> None:
        if HAS_SOUNDDEVICE and np is not None and sd is not None:
            try:
                sr = 22050
                parts = []
                gap = np.zeros(int(sr * 0.05), dtype=np.float32)
                for idx, (freq, dur_ms) in enumerate(notes):
                    dur = max(0.04, dur_ms / 1000.0)
                    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
                    env = np.minimum(1.0, t / 0.012) * np.minimum(1.0, (dur - t) / 0.025)
                    parts.append((0.25 * volume * env * np.sin(2.0 * math.pi * freq * t)).astype(np.float32))
                    if idx < len(notes) - 1:
                        parts.append(gap)
                wave_arr = np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32)
                sd.play(wave_arr, sr, blocking=True)
                return
            except Exception:
                pass
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                app.beep()
        except Exception:
            pass

    def _emit_alert(self, state: str, spec: dict[str, object]) -> None:
        with self._lock:
            if self.muted:
                return
            vol = self.volume
            on_spoken = self._on_spoken
            on_finished = self._on_finished

        phrase = str(spec.get("phrase", state))
        voice_key = str(spec.get("voice_key", ""))
        notes = list(spec.get("notes", [(880, 160)]))  # type: ignore[arg-type]

        if on_spoken is not None:
            try:
                on_spoken(state, phrase)
            except Exception:
                pass

        try:
            wav_path = self._wav_path_for(voice_key)
            if not self._play_wav_file(wav_path, vol):
                if not self._speak_runtime_tts(phrase):
                    self._play_fallback_chime(notes, vol)
        finally:
            if on_finished is not None:
                try:
                    on_finished()
                except Exception:
                    pass

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.15)
            except queue.Empty:
                continue
            if item is None:
                self._queue.task_done()
                break
            state, spec = item
            try:
                self._emit_alert(state, spec)
            finally:
                self._queue.task_done()

    def close(self) -> None:
        self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._worker.is_alive():
            self._worker.join(timeout=2.0)
