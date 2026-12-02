# === START UPDATED SECTION: milestone_2_3_alerts.py (Audio Alert Patterns, Speaker Playback & State Guard) ===
from collections import deque
from dataclasses import dataclass
import queue
import subprocess
import threading
import time
from typing import Optional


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
        min_blink_sec: float = 0.05,
        max_blink_sec: float = 0.45,
        window_sec: float = 60.0,
        low_bpm_threshold: float = 8.0,
        min_samples_for_fatigue: int = 10,
    ) -> None:
        self.ear_threshold = ear_threshold
        self.min_blink_sec = min_blink_sec
        self.max_blink_sec = max_blink_sec
        self.window_sec = window_sec
        self.low_bpm_threshold = low_bpm_threshold
        self.min_samples_for_fatigue = min_samples_for_fatigue

        self._eye_closed = False
        self._close_start_time: Optional[float] = None
        self._blink_timestamps: deque[float] = deque()
        self._last_blink_time: Optional[float] = None
        self._session_start = time.monotonic()

    def _prune_old_blinks(self, now: float) -> None:
        cutoff = now - self.window_sec
        while self._blink_timestamps and self._blink_timestamps[0] < cutoff:
            self._blink_timestamps.popleft()

    def update(self, ear: Optional[float], now: Optional[float] = None) -> BlinkStats:
        if now is None:
            now = time.monotonic()

        self._prune_old_blinks(now)

        if ear is not None:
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
        subtle_fatigue = (
            elapsed_total >= self.min_samples_for_fatigue
            and bpm < self.low_bpm_threshold
        )

        return BlinkStats(
            bpm=round(bpm, 1),
            total_blinks_in_window=count,
            subtle_fatigue=subtle_fatigue,
            last_blink_timestamp=self._last_blink_time,
        )


class NonBlockingAudioAlert:
    """Plays non-blocking laptop speaker sounds with per-state cooldowns and patterns."""

    def __init__(
        self,
        cooldowns: Optional[dict[str, float]] = None,
        patterns: Optional[dict[str, list[tuple[int, int]]]] = None,
        gap_ms: int = 70,
    ) -> None:
        self.cooldowns = cooldowns or {
            "Drowsy": 2.0,
            "Using Phone": 3.0,
            "Distracted": 3.0,
            "Drinking": 4.5,
            "Eating": 4.5,
            "SubtleFatigue": 8.0,
        }
        self.patterns = patterns or {
            "Drowsy": [(1500, 220), (1500, 220), (1750, 320)],
            "Using Phone": [(1150, 180), (950, 180)],
            "Distracted": [(1000, 220), (1000, 220)],
            "Drinking": [(800, 140)],
            "Eating": [(720, 140)],
            "SubtleFatigue": [(650, 250)],
        }
        self.gap_ms = gap_ms

        self._last_played: dict[str, float] = {}
        self._queue: queue.Queue[Optional[tuple[str, list[tuple[int, int]]]]] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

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
                if state in ("Drowsy", "Using Phone")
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

    def _emit_sound(self, state: str, notes: list[tuple[int, int]]) -> None:
        try:
            self._play_windows_pattern(state, notes)
        except ImportError:
            for freq, dur_ms in notes:
                print(f"\a[ALERT:{state}] {freq}Hz ({dur_ms}ms)")
                time.sleep((dur_ms + self.gap_ms) / 1000.0)
        except Exception as exc:
            print(f"[ALERT:{state}] Audio playback error: {exc}")

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if item is None:
                break

            state, notes = item
            self._emit_sound(state, notes)
            self._queue.task_done()

    def trigger(self, state: str, now: Optional[float] = None) -> bool:
        if state in ("Normal", "Calibrating", "No Driver"):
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
# === END UPDATED SECTION: milestone_2_3_alerts.py ===