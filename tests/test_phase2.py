import sys
import tempfile
import time
from pathlib import Path
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from behavior_classifier import BehaviorClassifier
from driver_monitor import normalize_behavior_state
from milestone_2_3_alerts import (
    NonBlockingAudioAlert,
    RollingBlinkCounter,
    _synthesize_pattern_wav,
)
from milestone_2_5_dashboard import resolve_csv_path


class Phase2Tests(unittest.TestCase):
    def test_single_blink_not_normalized_to_drowsy(self):
        self.assertEqual(normalize_behavior_state("Normal"), "Normal")
        self.assertEqual(normalize_behavior_state("sleepy"), "Drowsy")
        self.assertEqual(normalize_behavior_state("Using Phone"), "Using Phone")

    def test_blink_counter_no_false_fatigue_early(self):
        bc = RollingBlinkCounter(ear_threshold=0.22)
        bc.reset(now=100.0)
        # Simulate 12 seconds with 2 normal blinks (~10 BPM): should not flag fatigue
        for sec in range(12):
            t = 100.0 + sec
            bc.update(0.32, now=t)
        bc.update(0.15, now=103.0)
        bc.update(0.32, now=103.2)
        bc.update(0.15, now=109.0)
        stats = bc.update(0.32, now=109.2)
        self.assertEqual(stats.total_blinks_in_window, 2)
        self.assertFalse(stats.subtle_fatigue)

    def test_no_driver_alerts_only_after_calibration(self):
        clf = BehaviorClassifier()
        # Before calibration, missing driver stays in Calibrating without alert
        state, _, alert = clf.classify(
            now=2.0,
            calibrated=False,
            face_detected=False,
            person_detected=False,
            drowsy=False,
            distracted=False,
            obj_behavior=None,
            obj_conf=0.0,
            child_detected=False,
        )
        self.assertEqual(state, "Calibrating")
        self.assertFalse(alert)

        # After calibration, full disappearance for >= 1.5s triggers No Driver alert
        clf.classify(10.0, True, False, False, False, False, None, 0.0, False)
        state, _, alert = clf.classify(11.6, True, False, False, False, False, None, 0.0, False)
        self.assertEqual(state, "No Driver")
        self.assertTrue(alert)

    def test_face_disappearance_while_torso_visible_alerts(self):
        clf = BehaviorClassifier()
        clf.classify(10.0, True, False, True, False, False, None, 0.0, False)
        state, _, alert = clf.classify(12.1, True, False, True, False, False, None, 0.0, False)
        self.assertEqual(state, "No Driver")
        self.assertTrue(alert)

    def test_audio_alert_triggers_no_driver_and_builds_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "test.wav"
            _synthesize_pattern_wav([(1500, 120), (1200, 120)], 50, wav_path)
            self.assertTrue(wav_path.exists())
            with wave.open(str(wav_path), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertGreater(wf.getnframes(), 0)

        alert = NonBlockingAudioAlert()
        try:
            self.assertFalse(alert.trigger("Normal", now=1.0))
            self.assertFalse(alert.trigger("Calibrating", now=1.0))
            self.assertTrue(alert.trigger("No Driver", now=1.0))
            # Cooldown prevents immediate re-trigger
            self.assertFalse(alert.trigger("No Driver", now=1.2))
        finally:
            alert.close()

    def test_resolve_csv_latest_and_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            old_csv = log_dir / "events_sess_20261201_000001_aaaaaa.csv"
            new_csv = log_dir / "events_sess_20261202_120000_bbbbbb.csv"
            old_csv.write_text("h\n", encoding="utf-8")
            time.sleep(0.02)
            new_csv.write_text("h\n", encoding="utf-8")

            self.assertEqual(resolve_csv_path(use_latest=True, log_dir=log_dir), new_csv)
            self.assertEqual(
                resolve_csv_path(session_id="sess_20261201_000001_aaaaaa", log_dir=log_dir),
                old_csv,
            )
            self.assertEqual(resolve_csv_path(session_id="bbbbbb", log_dir=log_dir), new_csv)


if __name__ == "__main__":
    unittest.main()
