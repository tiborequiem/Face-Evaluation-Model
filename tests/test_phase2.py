import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
import unittest
import wave

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from behavior_classifier import (
    BehaviorClassifier,
    EarCallDetector,
    ObjectPersistence,
    build_ear_zone,
    is_hand_at_ear,
)
from calibration import DistractionDetector
from driver_monitor import REventLoggerClient, normalize_behavior_state
from milestone_2_3_alerts import (
    NonBlockingAudioAlert,
    RollingBlinkCounter,
    _synthesize_pattern_wav,
)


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

    def test_blink_counter_low_bpm_no_false_fatigue_and_rapid_triggers(self):
        bc = RollingBlinkCounter(ear_threshold=0.22)
        bc.reset(now=0.0)
        # 65 seconds with only 1 blink (low BPM) should not trigger false fatigue
        bc.update(0.32, now=10.0)
        bc.update(0.15, now=20.0)
        bc.update(0.32, now=20.15)
        stats_low = bc.update(0.32, now=65.0)
        self.assertEqual(stats_low.total_blinks_in_window, 1)
        self.assertFalse(stats_low.subtle_fatigue)

        # Rapid repeated blinking (> 32 BPM over full 60s window) triggers subtle_fatigue
        bc.reset(now=100.0)
        for i in range(36):
            t_open = 100.0 + i * 1.5
            bc.update(0.15, now=t_open)
            bc.update(0.32, now=t_open + 0.12)
        stats_high = bc.update(0.32, now=161.0)
        self.assertGreater(stats_high.bpm, 32.0)
        self.assertTrue(stats_high.subtle_fatigue)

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
        rscript = shutil.which("Rscript")
        self.assertIsNotNone(rscript, "Rscript is required for R dashboard tests")
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            old_csv = log_dir / "events_sess_20261201_000001_aaaaaa.csv"
            new_csv = log_dir / "events_sess_20261202_120000_bbbbbb.csv"
            old_csv.write_text("h\n", encoding="utf-8")
            time.sleep(0.02)
            new_csv.write_text("h\n", encoding="utf-8")

            r_expr = (
                f'source("{ (SRC_DIR / "milestone_2_5_dashboard.R").as_posix() }"); '
                f'log_dir <- "{log_dir.as_posix()}"; '
                'res <- list('
                'latest = resolve_csv_path(use_latest = TRUE, log_dir = log_dir), '
                'exact = resolve_csv_path(session_id = "sess_20261201_000001_aaaaaa", log_dir = log_dir), '
                'suffix = resolve_csv_path(session_id = "bbbbbb", log_dir = log_dir), '
                'all = as.list(resolve_csv_paths(use_all = TRUE, log_dir = log_dir))'
                '); '
                'cat(jsonlite::toJSON(res, auto_unbox = TRUE))'
            )
            proc = subprocess.run([rscript, "-e", r_expr], capture_output=True, text=True, check=True)
            resolved = json.loads(proc.stdout)

            self.assertEqual(Path(resolved["latest"]), new_csv)
            self.assertEqual(Path(resolved["exact"]), old_csv)
            self.assertEqual(Path(resolved["suffix"]), new_csv)
            self.assertEqual([Path(p) for p in resolved["all"]], [old_csv, new_csv])

    def test_object_persistence_debounce_and_subtle_fatigue(self):
        smoother = ObjectPersistence(confirm_cycles=2, hold_seconds=0.4)
        # Single-frame detection should not trigger immediately
        self.assertEqual(smoother.update(1.0, "Using Phone", 0.85), (None, 0.0))
        # Second consecutive detection confirms
        self.assertEqual(smoother.update(1.1, "Using Phone", 0.90), ("Using Phone", 0.90))
        # Brief drop within hold_seconds stays active
        self.assertEqual(smoother.update(1.3, None, 0.0), ("Using Phone", 0.90))
        # Expires after hold_seconds
        self.assertEqual(smoother.update(1.7, None, 0.0), (None, 0.0))

        clf = BehaviorClassifier()
        state, conf, alert = clf.classify(
            now=10.0,
            calibrated=True,
            face_detected=True,
            person_detected=True,
            drowsy=False,
            distracted=False,
            obj_behavior=None,
            obj_conf=0.0,
            child_detected=False,
            subtle_fatigue=True,
        )
        self.assertEqual(state, "Drowsy")
        self.assertTrue(alert)
        self.assertGreater(conf, 0.5)

    def test_dashboard_full_analysis_and_eval_metrics(self):
        rscript = shutil.which("Rscript")
        self.assertIsNotNone(rscript, "Rscript is required for R dashboard tests")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            csv_path = tmp_dir / "events_eval.csv"
            csv_path.write_text(
                "\n".join(
                    [
                        "Session_ID,Timestamp,Behavior,EAR,Head_Pose,Confidence,Alert,Ground_Truth",
                        "S01,08:15:30,Drowsy,0.17,Forward,0.92,ON,Drowsy",
                        "S01,08:15:32,Drowsy,0.16,Forward,0.90,ON,Drowsy",
                        "S01,08:16:05,Using Phone,0.29,Down/Side,0.88,ON,Using Phone",
                        "S01,08:17:20,Normal,0.31,Forward,0.96,OFF,Normal",
                        "S02,08:20:00,Distracted,0.30,Down/Side,0.88,ON,Distracted",
                        "S02,08:20:03,Distracted,0.29,Down/Side,0.86,ON,Normal",
                    ]
                ),
                encoding="utf-8",
            )

            out_dir = tmp_dir / "reports"
            proc = subprocess.run(
                [
                    rscript,
                    str(SRC_DIR / "milestone_2_5_dashboard.R"),
                    "--csv",
                    str(csv_path),
                    "--out",
                    str(out_dir),
                    "--truth-col",
                    "Ground_Truth",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            report = json.loads(proc.stdout)
            self.assertEqual(report["total_alerts"], 5)
            self.assertEqual(report["behavior_percentages"]["Drowsy"], 33.33)
            self.assertEqual(report["drowsiness_summary"]["events"], 1)
            self.assertEqual(report["drowsiness_summary"]["total_duration_sec"], 2.0)
            self.assertEqual(report["distraction_summary"]["events"], 1)
            self.assertEqual(report["distraction_summary"]["total_duration_sec"], 3.0)
            self.assertEqual(len(report["sessions"]), 2)
            self.assertIn("Drowsy", report["confidence_by_behavior"])

            cm = report["confusion_matrix"]
            self.assertAlmostEqual(cm["accuracy"], 5 / 6, places=3)
            self.assertGreater(cm["macro_precision"], 0.0)
            self.assertGreater(cm["macro_recall"], 0.0)
            self.assertIn("per_class", cm)
            self.assertEqual(cm["per_class"]["Distracted"]["precision"], 0.5)
            self.assertEqual(cm["per_class"]["Distracted"]["recall"], 1.0)

            for fname in (
                "behavior_distribution.png",
                "time_patterns.png",
                "confidence_distribution.png",
                "session_comparison.png",
                "confusion_matrix.png",
                "session_report.json",
                "session_report.md",
            ):
                self.assertTrue((out_dir / fname).exists(), f"Missing {fname}")

    def test_deferred_csv_logger_writes_only_on_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "deferred.csv"
            logger = REventLoggerClient(file_path=out_csv, defer_write=True)
            logger.log_event("Normal", ear=0.31, head_pose=(0.0, 0.0, 0.0), confidence=0.96, alert=False)
            logger.log_event("Drowsy", ear=0.16, head_pose=(5.0, 0.0, 0.0), confidence=0.92, alert=True)
            self.assertFalse(out_csv.exists())
            logger.close()
            self.assertTrue(out_csv.exists())
            lines = out_csv.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertIn("Drowsy", lines[2])
            self.assertIn("P:5.0|Y:0.0|R:0.0", lines[2])

    def test_90_degree_head_turn_stays_distracted_when_person_visible(self):
        dd = DistractionDetector()
        clf = BehaviorClassifier()

        # Start turning sideways (35 deg yaw) at t=10.0, then lose face at t=10.6 (90 deg turn)
        self.assertFalse(dd.update(10.0, (0.0, 35.0, 0.0), person_detected=True))
        self.assertFalse(dd.update(10.6, None, person_detected=True))
        # At t=11.1 (>= 1.0s total looking away), distraction triggers even with face lost
        distracted = dd.update(11.1, None, person_detected=True)
        self.assertTrue(distracted)
        self.assertTrue(dd.extreme_turn)

        # Even beyond NO_FACE_SECONDS (2.5s later), torso present + distracted -> Distracted (not No Driver)
        self.assertTrue(dd.update(13.0, None, person_detected=True))
        state, _, alert = clf.classify(
            now=13.0,
            calibrated=True,
            face_detected=False,
            person_detected=True,
            drowsy=False,
            distracted=True,
            obj_behavior=None,
            obj_conf=0.0,
            child_detected=False,
        )
        self.assertEqual(state, "Distracted")
        self.assertTrue(alert)

    def test_ear_call_hand_geometry_and_persistence(self):
        face = [SimpleNamespace(x=0.5, y=0.5) for _ in range(468)]
        face[234] = SimpleNamespace(x=0.38, y=0.45)  # Right ear
        face[454] = SimpleNamespace(x=0.62, y=0.45)  # Left ear
        face[10] = SimpleNamespace(x=0.50, y=0.25)   # Forehead
        face[152] = SimpleNamespace(x=0.50, y=0.70)  # Chin
        face[13] = SimpleNamespace(x=0.50, y=0.56)   # Mouth

        ear_box = build_ear_zone(face, 640, 480)
        self.assertIsNotNone(ear_box)
        self.assertLess(ear_box[0], int(0.38 * 640))
        self.assertGreater(ear_box[2], int(0.62 * 640))

        # Hand held beside left ear (wrist below knuckles)
        hand_at_ear = [SimpleNamespace(x=0.66, y=0.46) for _ in range(21)]
        hand_at_ear[0] = SimpleNamespace(x=0.68, y=0.58)
        hand_at_ear[9] = SimpleNamespace(x=0.65, y=0.43)
        self.assertTrue(is_hand_at_ear(face, hand_at_ear, 640, 480))

        # Hand far down on steering wheel -> False
        hand_low = [SimpleNamespace(x=0.45, y=0.90) for _ in range(21)]
        self.assertFalse(is_hand_at_ear(face, hand_low, 640, 480))

        det = EarCallDetector(model_path="nonexistent_model.task", hold_seconds=0.9, grace_seconds=0.2)
        # Brief 0.4s touch does not trigger
        self.assertEqual(det.update_from_match(1.0, True), (False, 0.0))
        self.assertEqual(det.update_from_match(1.4, True), (False, 0.0))
        # Sustained >= 0.9s triggers Using Phone posture
        active, conf = det.update_from_match(2.0, True)
        self.assertTrue(active)
        self.assertGreater(conf, 0.7)


if __name__ == "__main__":
    unittest.main()
