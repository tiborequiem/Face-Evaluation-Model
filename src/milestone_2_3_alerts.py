from collections import deque
from dataclasses import dataclass
import math
from pathlib import Path
import queue
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Optional
import wave


@dataclass
class BlinkStats:
    bpm: float
    total_blinks_in_window: int
    subtle_fatigue: bool
    last_blink_timestamp: Optional[float]


class RollingBlinkCounter:
    """Computes rolling Blinks Per Minute (BPM) from Eye Aspect Ratio (EAR)."""

    def __init__(
        self,
        ear_threshold: float = 0.21,
        min_blink_sec: float = 0.08,
        max_blink_sec: float = 0.45,
        window_sec: float = 60.0,
        low_bpm_threshold: Optional[float] = None,
        high_bpm_threshold: float = 32.0,
        min_samples_for_fatigue: float = 60.0,
    ) -> None:
        self.ear_threshold = ear_threshold
        self.min_blink_sec = min_blink_sec
        self.max_blink_sec = max_blink_sec
        self.window_sec = window_sec
        self.low_bpm_threshold = low_bpm_threshold
        self.high_bpm_threshold = high_bpm_threshold
        self.min_samples_for_fatigue = min_samples_for_fatigue

        self._eye_closed = False
        self._close_start_time: Optional[float] = None
        self._blink_timestamps: deque[float] = deque()
        self._last_blink_time: Optional[float] = None
        self._session_start = time.monotonic()

    def reset(self, now: Optional[float] = None) -> None:
        self._eye_closed = False
        self._close_start_time = None
        self._blink_timestamps.clear()
        self._last_blink_time = None
        self._session_start = time.monotonic() if now is None else now

    def _prune_old_blinks(self, now: float) -> None:
        cutoff = now - self.window_sec
        while self._blink_timestamps and self._blink_timestamps[0] < cutoff:
            self._blink_timestamps.popleft()

    def update(self, ear: Optional[float], now: Optional[float] = None) -> BlinkStats:
        if now is None:
            now = time.monotonic()

        self._prune_old_blinks(now)

        if ear is None:
            self._eye_closed = False
            self._close_start_time = None
        else:
            if ear < self.ear_threshold and not self._eye_closed:
                self._eye_closed = True
                self._close_start_time = now
            elif ear >= self.ear_threshold and self._eye_closed:
                self._eye_closed = False
                if self._close_start_time is not None:
                    duration = now - self._close_start_time
                    if self.min_blink_sec <= duration <= self.max_blink_sec:
                        self._blink_timestamps.append(now)
                        self._last_blink_time = now
                self._close_start_time = None

        self._prune_old_blinks(now)
        count = len(self._blink_timestamps)

        elapsed_window = max(1.0, min(self.window_sec, now - self._session_start))
        bpm = (count / elapsed_window) * 60.0

        elapsed_total = now - self._session_start
        low_triggered = self.low_bpm_threshold is not None and bpm < self.low_bpm_threshold
        high_triggered = bpm > self.high_bpm_threshold
        subtle_fatigue = (
            elapsed_total >= self.min_samples_for_fatigue
            and (low_triggered or high_triggered)
        )

        return BlinkStats(
            bpm=round(bpm, 1),
            total_blinks_in_window=count,
            subtle_fatigue=subtle_fatigue,
            last_blink_timestamp=self._last_blink_time,
        )


def _synthesize_pattern_wav(
    notes: list[tuple[int, int]],
    gap_ms: int,
    out_path: Path,
    sample_rate: int = 44100,
    volume: float = 0.35,
) -> None:
    """Writes a smooth 16-bit mono PCM WAV file for an alert tone sequence."""
    frames = bytearray()
    fade_samples = int(sample_rate * 0.008)
    gap_samples = int(sample_rate * max(0, gap_ms) / 1000.0)
    silence = b"\x00\x00" * gap_samples

    for idx, (freq, dur_ms) in enumerate(notes):
        n_samples = max(1, int(sample_rate * max(10, dur_ms) / 1000.0))
        for i in range(n_samples):
            env = 1.0
            if fade_samples > 0:
                if i < fade_samples:
                    env = i / fade_samples
                elif i >= n_samples - fade_samples:
                    env = (n_samples - 1 - i) / fade_samples
            val = math.sin(2.0 * math.pi * freq * (i / sample_rate))
            sample = int(max(-32767, min(32767, val * volume * env * 32767)))
            frames.extend(struct.pack("<h", sample))
        if idx < len(notes) - 1 and gap_samples > 0:
            frames.extend(silence)

    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


class NonBlockingAudioAlert:
    """Plays non-blocking catered voice & tone alerts on Linux & Windows with per-state cooldowns."""

    VOICE_MAP = {
        "No Driver": ("no_driver.wav", "Driver not detected. Please return to the seat."),
        "Drowsy": ("drowsy.wav", "Wake up! Drowsiness detected. Please pull over and rest."),
        "Using Phone": ("using_phone.wav", "Stop using the phone, please."),
        "Distracted": ("distracted.wav", "Eyes on the road, please. Stay focused ahead."),
        "Drinking": ("drinking.wav", "Stop drinking, please. Keep your eyes on the road."),
        "Eating": ("eating.wav", "Stop eating, please."),
        "SubtleFatigue": ("subtle_fatigue.wav", "Fatigue detected. Stay alert and consider resting."),
        "Possible Child": ("possible_child.wav", "Caution. Secondary passenger detected in cabin."),
    }

    def __init__(
        self,
        cooldowns: Optional[dict[str, float]] = None,
        patterns: Optional[dict[str, list[tuple[int, int]]]] = None,
        gap_ms: int = 70,
        voices_dir: Optional[Path] = None,
        use_voice: bool = True,
    ) -> None:
        self.cooldowns = cooldowns or {
            "No Driver": 4.0,
            "Drowsy": 4.5,
            "Using Phone": 4.0,
            "Distracted": 4.0,
            "Drinking": 5.0,
            "Eating": 5.0,
            "SubtleFatigue": 10.0,
            "Possible Child": 10.0,
        }
        self.patterns = patterns or {
            "No Driver": [(1800, 180), (1350, 180), (1800, 180), (1350, 180)],
            "Drowsy": [(1500, 220), (1500, 220), (1750, 320)],
            "Using Phone": [(1150, 180), (950, 180)],
            "Distracted": [(1000, 220), (1000, 220)],
            "Drinking": [(800, 140)],
            "Eating": [(720, 140)],
            "SubtleFatigue": [(650, 250)],
            "Possible Child": [(760, 140)],
        }
        self.gap_ms = gap_ms
        self.use_voice = use_voice
        project_root = Path(__file__).resolve().parents[1]
        self.voices_dir = Path(voices_dir) if voices_dir is not None else (
            project_root / "dms-driver-app" / "assets" / "voices"
        )

        self._last_played: dict[str, float] = {}
        self._last_global_played = -1e9
        self._queue: queue.Queue[Optional[tuple[str, list[tuple[int, int]]]]] = queue.Queue()
        self._stop_event = threading.Event()
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="dms_audio_")
        self._wav_cache: dict[str, Path] = {}
        self._linux_player = self._detect_linux_player()

        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def _voice_wav_for(self, state: str) -> Optional[Path]:
        if not self.use_voice:
            return None
        entry = self.VOICE_MAP.get(state)
        if not entry:
            return None
        candidate = self.voices_dir / entry[0]
        return candidate if candidate.exists() else None

    @staticmethod
    def _detect_linux_player() -> Optional[str]:
        for cmd in ("pw-play", "paplay", "aplay"):
            if shutil.which(cmd):
                return cmd
        return None

    def _get_wav_path(self, state: str, notes: list[tuple[int, int]]) -> Path:
        if state not in self._wav_cache:
            safe_name = "".join(c if c.isalnum() else "_" for c in state)
            wav_path = Path(self._tmp_dir.name) / f"{safe_name}.wav"
            _synthesize_pattern_wav(notes, self.gap_ms, wav_path)
            self._wav_cache[state] = wav_path
        return self._wav_cache[state]

    def _play_windows_pattern(self, state: str, notes: list[tuple[int, int]]) -> None:
        import winsound

        beep_succeeded = False
        for freq, dur_ms in notes:
            try:
                winsound.Beep(int(freq), int(dur_ms))
                beep_succeeded = True
            except RuntimeError:
                pass
            if self.gap_ms > 0:
                time.sleep(self.gap_ms / 1000.0)

        if not beep_succeeded:
            alias = (
                "SystemHand"
                if state in ("No Driver", "Drowsy", "Using Phone")
                else "SystemExclamation"
            )
            try:
                winsound.PlaySound(alias, winsound.SND_ALIAS | winsound.SND_NODEFAULT)
            except RuntimeError:
                subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        "[System.Media.SystemSounds]::Exclamation.Play()",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                )

    def _play_linux_pattern(self, state: str, notes: list[tuple[int, int]]) -> bool:
        wav_path = self._voice_wav_for(state) or self._get_wav_path(state, notes)

        if self._linux_player is not None:
            try:
                res = subprocess.run(
                    [self._linux_player, str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                )
                if res.returncode == 0:
                    return True
            except (subprocess.SubprocessError, OSError):
                pass

        try:
            import numpy as np
            import sounddevice as sd

            with wave.open(str(wav_path), "rb") as wf:
                sr = wf.getframerate()
                pcm = wf.readframes(wf.getnframes())
            audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32767.0
            sd.play(audio, sr, blocking=True)
            return True
        except Exception:
            return False

    def _emit_sound(self, state: str, notes: list[tuple[int, int]]) -> None:
        if sys.platform.startswith("win"):
            voice_wav = self._voice_wav_for(state)
            if voice_wav is not None:
                try:
                    import winsound

                    winsound.PlaySound(str(voice_wav), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                    return
                except Exception:
                    pass
            try:
                self._play_windows_pattern(state, notes)
                return
            except Exception as exc:
                print(f"[ALERT:{state}] Audio playback error: {exc}")
                return

        if self._play_linux_pattern(state, notes):
            return

        for freq, dur_ms in notes:
            print(f"\a[ALERT:{state}] {freq}Hz ({dur_ms}ms)")
            time.sleep((dur_ms + self.gap_ms) / 1000.0)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if item is None:
                break

            state, notes = item
            try:
                self._emit_sound(state, notes)
            finally:
                self._queue.task_done()

    def trigger(self, state: str, now: Optional[float] = None) -> bool:
        if state in ("Normal", "Calibrating"):
            return False

        if now is None:
            now = time.monotonic()

        cooldown = self.cooldowns.get(state, 3.0)
        last_time = self._last_played.get(state, -1e9)

        if (now - last_time) < cooldown:
            return False

        self._last_played[state] = now
        notes = self.patterns.get(state, [(880, 200)])

        if self._queue.qsize() < 2:
            self._queue.put((state, notes))
        return True

    def close(self) -> None:
        self._stop_event.set()
        self._queue.put(None)
        self._worker.join(timeout=1.5)
        self._tmp_dir.cleanup()
