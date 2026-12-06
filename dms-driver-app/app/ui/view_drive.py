"""Screen 3: Active Drive & Violation HUD with 30s background identity check and batch uploader."""

from __future__ import annotations

import time
from typing import Any, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.audio_alert import AlertAudioPlayer
from app.config import DEFAULT_EAR_THRESHOLD, IDENTITY_CHECK_INTERVAL_SEC, VIOLATION_COPY
from app.ui.dialog_receipt import PostDriveReceiptDialog
from app.workers import DriveCameraWorker, IdentityCheckWorker, TelemetryBatchWorker


class DriveView(QWidget):
    """Real-time driver violation HUD, telemetry readout, 30s ID check, and session finalizer."""

    session_ended = Signal()

    def __init__(self, api_client: DriverApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.audio_player = AlertAudioPlayer()

        self._session_id: Optional[str] = None
        self._driver: Optional[dict[str, Any]] = None
        self._start_mono = 0.0
        self._last_enqueued_mono = 0.0
        self._last_enqueued_behavior: Optional[str] = None
        self._manual_ear_override: Optional[float] = None
        self._latest_telemetry: dict[str, Any] = {}

        self._cam_worker: Optional[DriveCameraWorker] = None
        self._id_worker: Optional[IdentityCheckWorker] = None
        self._batch_worker: Optional[TelemetryBatchWorker] = None

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed_clock)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top Bar
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(20, 10, 20, 10)

        brand = QLabel("DMS // ACTIVE DRIVE MONITOR")
        brand.setObjectName("BrandTitle")
        top_layout.addWidget(brand)
        top_layout.addStretch(1)

        self.upload_status_lbl = QLabel("Queue synced (0 events)")
        self.upload_status_lbl.setObjectName("MonoSmall")
        top_layout.addWidget(self.upload_status_lbl)
        top_layout.addSpacing(12)

        self.mute_btn = QPushButton("Audio: ON")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(self._on_mute_toggled)
        top_layout.addWidget(self.mute_btn)

        root.addWidget(topbar)

        # Main Page Content
        page = QWidget()
        page.setObjectName("PageContainer")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(18, 16, 18, 16)
        page_layout.setSpacing(14)

        # 1. Full-Width Hero Violation Banner
        self.hero_banner = QFrame()
        self.hero_banner.setObjectName("Card")
        hero_layout = QVBoxLayout(self.hero_banner)
        hero_layout.setContentsMargins(18, 14, 18, 14)
        hero_layout.setSpacing(4)

        self.hero_title = QLabel("CALIBRATING BASELINE")
        self.hero_title.setStyleSheet(
            "font-size: 20px; font-weight: 700; color: #52524E; letter-spacing: 0.4px;"
        )
        self.hero_sub = QLabel("Look straight ahead naturally with eyes open (~5s)")
        self.hero_sub.setStyleSheet("font-size: 13px; color: #52524E;")
        hero_layout.addWidget(self.hero_title)
        hero_layout.addWidget(self.hero_sub)
        page_layout.addWidget(self.hero_banner)

        # 2. Main 2-Column Content Row (Left: Camera, Right: Telemetry Cards)
        cols = QHBoxLayout()
        cols.setSpacing(14)

        # Left Column: Camera Preview Card
        cam_card = QFrame()
        cam_card.setObjectName("Card")
        cam_layout = QVBoxLayout(cam_card)
        cam_layout.setContentsMargins(14, 12, 14, 12)
        cam_layout.setSpacing(10)

        cam_hdr = QHBoxLayout()
        cam_hdr_lbl = QLabel("CABIN CAMERA FEED")
        cam_hdr_lbl.setObjectName("SectionHeading")
        cam_hdr.addWidget(cam_hdr_lbl)
        cam_hdr.addStretch(1)

        self.chk_landmarks = QCheckBox("Show Landmarks")
        self.chk_landmarks.setChecked(True)
        self.chk_landmarks.toggled.connect(self._on_landmarks_toggled)
        cam_hdr.addWidget(self.chk_landmarks)

        self.chk_camera = QCheckBox("Show Camera")
        self.chk_camera.setChecked(True)
        self.chk_camera.toggled.connect(self._on_camera_toggled)
        cam_hdr.addWidget(self.chk_camera)
        cam_layout.addLayout(cam_hdr)

        self.cam_preview = QLabel("Starting camera stream...")
        self.cam_preview.setObjectName("CameraPreview")
        self.cam_preview.setMinimumSize(520, 380)
        self.cam_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cam_layout.addWidget(self.cam_preview, stretch=1)

        cols.addWidget(cam_card, stretch=6)

        # Right Column: Stacked Telemetry Readout Cards
        right_col = QVBoxLayout()
        right_col.setSpacing(10)

        # Card A: Session & Timer
        sess_card = QFrame()
        sess_card.setObjectName("Card")
        sess_grid = QGridLayout(sess_card)
        sess_grid.setContentsMargins(14, 12, 14, 12)
        sess_grid.setVerticalSpacing(4)

        lbl_sid = QLabel("SESSION ID")
        lbl_sid.setObjectName("SectionHeading")
        lbl_tmr = QLabel("ELAPSED")
        lbl_tmr.setObjectName("SectionHeading")
        self.session_id_val = QLabel("--")
        self.session_id_val.setObjectName("MonoSmall")
        self.session_id_val.setStyleSheet("color: #111111; font-weight: 700;")
        self.elapsed_val = QLabel("00:00")
        self.elapsed_val.setObjectName("MonoValue")

        sess_grid.addWidget(lbl_sid, 0, 0)
        sess_grid.addWidget(lbl_tmr, 0, 1)
        sess_grid.addWidget(self.session_id_val, 1, 0)
        sess_grid.addWidget(self.elapsed_val, 1, 1)
        right_col.addWidget(sess_card)

        # Card B: Live EAR & Threshold
        ear_card = QFrame()
        ear_card.setObjectName("Card")
        ear_grid = QGridLayout(ear_card)
        ear_grid.setContentsMargins(14, 12, 14, 12)

        lbl_ear = QLabel("LIVE EAR")
        lbl_ear.setObjectName("SectionHeading")
        lbl_eth = QLabel("EAR THRESHOLD")
        lbl_eth.setObjectName("SectionHeading")

        self.ear_val = QLabel("--")
        self.ear_val.setObjectName("MonoValue")

        self.ear_spin = QDoubleSpinBox()
        self.ear_spin.setRange(0.08, 0.38)
        self.ear_spin.setSingleStep(0.01)
        self.ear_spin.setDecimals(2)
        self.ear_spin.setValue(DEFAULT_EAR_THRESHOLD)
        self.ear_spin.valueChanged.connect(self._on_ear_spin_changed)

        ear_grid.addWidget(lbl_ear, 0, 0)
        ear_grid.addWidget(lbl_eth, 0, 1)
        ear_grid.addWidget(self.ear_val, 1, 0)
        ear_grid.addWidget(self.ear_spin, 1, 1)
        right_col.addWidget(ear_card)

        # Card C: Head Pose & Confidence
        pose_card = QFrame()
        pose_card.setObjectName("Card")
        pose_grid = QGridLayout(pose_card)
        pose_grid.setContentsMargins(14, 12, 14, 12)

        lbl_pose = QLabel("HEAD POSE")
        lbl_pose.setObjectName("SectionHeading")
        lbl_conf = QLabel("CONFIDENCE")
        lbl_conf.setObjectName("SectionHeading")
        self.pose_val = QLabel("--")
        self.pose_val.setObjectName("MonoValue")
        self.conf_val = QLabel("--%")
        self.conf_val.setObjectName("MonoValue")

        pose_grid.addWidget(lbl_pose, 0, 0)
        pose_grid.addWidget(lbl_conf, 0, 1)
        pose_grid.addWidget(self.pose_val, 1, 0)
        pose_grid.addWidget(self.conf_val, 1, 1)
        right_col.addWidget(pose_card)

        # Card D: 30-Second Periodic Identity Check
        id_card = QFrame()
        id_card.setObjectName("Card")
        id_layout = QVBoxLayout(id_card)
        id_layout.setContentsMargins(14, 12, 14, 12)
        id_layout.setSpacing(6)

        id_hdr = QHBoxLayout()
        id_title = QLabel("30S IDENTITY VERIFICATION")
        id_title.setObjectName("SectionHeading")
        self.id_countdown_lbl = QLabel(f"Next check in: {IDENTITY_CHECK_INTERVAL_SEC}s")
        self.id_countdown_lbl.setObjectName("MonoSmall")
        id_hdr.addWidget(id_title)
        id_hdr.addStretch(1)
        id_hdr.addWidget(self.id_countdown_lbl)
        id_layout.addLayout(id_hdr)

        id_status_row = QHBoxLayout()
        self.id_badge = QLabel("PRE-DRIVE VERIFIED")
        self.id_badge.setObjectName("StatusBadgeOk")
        self.id_sim_val = QLabel("Similarity: --")
        self.id_sim_val.setObjectName("MonoSmall")
        id_status_row.addWidget(self.id_badge)
        id_status_row.addStretch(1)
        id_status_row.addWidget(self.id_sim_val)
        id_layout.addLayout(id_status_row)

        self.id_mismatch_flag = QLabel("IDENTITY MISMATCH FLAGGED")
        self.id_mismatch_flag.setObjectName("StatusBadgeAlert")
        self.id_mismatch_flag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.id_mismatch_flag.hide()
        id_layout.addWidget(self.id_mismatch_flag)
        right_col.addWidget(id_card)

        # Compact Demo Simulation Row
        sim_card = QFrame()
        sim_card.setObjectName("SubtleSurface")
        sim_layout = QVBoxLayout(sim_card)
        sim_layout.setContentsMargins(10, 8, 10, 8)
        sim_layout.setSpacing(6)

        sim_lbl = QLabel("DEMO OVERRIDE (4S TEST INJECTION)")
        sim_lbl.setObjectName("SectionHeading")
        sim_layout.addWidget(sim_lbl)

        sim_btns = QHBoxLayout()
        sim_btns.setSpacing(6)
        for label, beh in [
            ("Sim: Phone", "Using Phone"),
            ("Sim: Eating", "Eating"),
            ("Sim: Drinking", "Drinking"),
            ("Clear", None),
        ]:
            btn = QPushButton(label)
            btn.setObjectName("SimBtn")
            btn.clicked.connect(lambda _=False, b=beh: self._trigger_sim(b))
            sim_btns.addWidget(btn)
        sim_layout.addLayout(sim_btns)
        right_col.addWidget(sim_card)

        right_col.addStretch(1)
        cols.addLayout(right_col, stretch=4)
        page_layout.addLayout(cols, stretch=1)

        # 3. Bottom Action Bar
        bottom_bar = QHBoxLayout()
        self.error_lbl = QLabel()
        self.error_lbl.setObjectName("InlineError")
        self.error_lbl.hide()
        bottom_bar.addWidget(self.error_lbl, stretch=1)
        bottom_bar.addStretch(1)

        self.end_btn = QPushButton("End Driving Session")
        self.end_btn.setObjectName("DangerBtn")
        self.end_btn.setMinimumWidth(210)
        self.end_btn.clicked.connect(self._handle_end_session)
        bottom_bar.addWidget(self.end_btn)

        page_layout.addLayout(bottom_bar)
        root.addWidget(page, stretch=1)

    def start_session(self, driver: dict[str, Any], session_data: dict[str, Any]) -> None:
        self.stop_workers()
        self._driver = driver
        self._session_id = str(session_data["session_id"])
        self._start_mono = time.monotonic()
        self._last_enqueued_mono = 0.0
        self._last_enqueued_behavior = None
        self._manual_ear_override = None
        self._latest_telemetry = {}

        self.session_id_val.setText(self._session_id)
        self.elapsed_val.setText("00:00")
        self.upload_status_lbl.setText("Queue synced (0 events)")
        self.error_lbl.hide()
        self.id_mismatch_flag.hide()
        self.end_btn.setEnabled(True)
        self.end_btn.setText("End Driving Session")

        init_cos = session_data.get("initial_cosine_similarity")
        self.id_sim_val.setText(
            f"Similarity: {float(init_cos):.3f}" if init_cos is not None else "Similarity: --"
        )
        self._set_id_badge("PRE-DRIVE VERIFIED", "ok")
        self._apply_banner_style("Calibrating")

        # Start workers
        cam_worker = DriveCameraWorker(camera_index=0, parent=self)
        cam_worker.set_show_landmarks(self.chk_landmarks.isChecked())
        cam_worker.set_show_camera(self.chk_camera.isChecked())
        cam_worker.frame_ready.connect(self._on_frame)
        cam_worker.telemetry_ready.connect(self._on_telemetry)
        cam_worker.error_occurred.connect(self._show_error)
        self._cam_worker = cam_worker

        batch_worker = TelemetryBatchWorker(
            api_client=self.api_client, session_id=self._session_id, parent=self
        )
        batch_worker.flush_status.connect(self._on_flush_status)
        self._batch_worker = batch_worker

        id_worker = IdentityCheckWorker(
            api_client=self.api_client,
            session_id=self._session_id,
            get_frame_fn=cam_worker.get_latest_raw_frame,
            interval_sec=IDENTITY_CHECK_INTERVAL_SEC,
            parent=self,
        )
        id_worker.countdown_tick.connect(
            lambda sec: self.id_countdown_lbl.setText(f"Next check in: {sec}s")
        )
        id_worker.check_completed.connect(self._on_identity_check_result)
        self._id_worker = id_worker

        cam_worker.start()
        batch_worker.start()
        id_worker.start()
        self._elapsed_timer.start()

    def _on_mute_toggled(self, muted: bool) -> None:
        self.audio_player.set_muted(muted)
        self.mute_btn.setText("Audio: MUTED" if muted else "Audio: ON")

    def _on_landmarks_toggled(self, checked: bool) -> None:
        if self._cam_worker is not None:
            self._cam_worker.set_show_landmarks(checked)

    def _on_camera_toggled(self, checked: bool) -> None:
        if self._cam_worker is not None:
            self._cam_worker.set_show_camera(checked)
        if not checked:
            self.cam_preview.clear()
            self.cam_preview.setText("Camera preview hidden (DMS active in background)")

    def _on_ear_spin_changed(self, value: float) -> None:
        self._manual_ear_override = float(value)
        if self._cam_worker is not None:
            self._cam_worker.set_ear_threshold_override(self._manual_ear_override)

    def _trigger_sim(self, behavior: Optional[str]) -> None:
        if self._cam_worker is not None:
            self._cam_worker.trigger_simulated_behavior(behavior, duration_sec=4.0)

    def _update_elapsed_clock(self) -> None:
        secs = max(0, int(time.monotonic() - self._start_mono))
        self.elapsed_val.setText(f"{secs // 60:02d}:{secs % 60:02d}")

    def _on_frame(self, img: QImage) -> None:
        if not self.chk_camera.isChecked():
            return
        pix = QPixmap.fromImage(img).scaled(
            self.cam_preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.cam_preview.setPixmap(pix)

    def _apply_banner_style(self, behavior: str, custom_title: str = "", custom_sub: str = "") -> None:
        spec = VIOLATION_COPY.get(behavior, VIOLATION_COPY["Normal"])
        title = custom_title or spec["title"]
        sub = custom_sub or spec["subtitle"]
        accent = spec["accent"]
        bg = spec["bg"]

        self.hero_banner.setStyleSheet(
            f"QFrame#Card {{ background-color: {bg}; border: 1px solid #D4D4CE; "
            f"border-left: 6px solid {accent}; border-radius: 2px; }}"
        )
        self.hero_title.setText(title)
        self.hero_title.setStyleSheet(
            f"font-size: 19px; font-weight: 700; color: {accent}; letter-spacing: 0.4px;"
        )
        self.hero_sub.setText(sub)

    def _on_telemetry(self, telemetry: dict[str, Any]) -> None:
        self._latest_telemetry = telemetry
        behavior = str(telemetry.get("Behavior", "Normal"))
        ear = telemetry.get("EAR")
        pose = str(telemetry.get("Head_Pose", "Unavailable"))
        conf = float(telemetry.get("Confidence", 0.0) or 0.0)
        alert_on = bool(telemetry.get("alert_bool", False))
        calibrating = bool(telemetry.get("calibrating", False))
        thresh = float(telemetry.get("ear_threshold", DEFAULT_EAR_THRESHOLD))

        if calibrating:
            pct = float(telemetry.get("calibration_pct", 0.0))
            self._apply_banner_style(
                "Calibrating",
                custom_title=f"CALIBRATING BASELINE ({pct:.0f}%)",
                custom_sub=str(telemetry.get("violation_subtitle", "")),
            )
        else:
            self._apply_banner_style(behavior)

        if ear is None:
            self.ear_val.setText("--")
            self.ear_val.setStyleSheet("color: #52524E;")
        else:
            self.ear_val.setText(f"{float(ear):.3f}")
            ear_color = "#DC2626" if float(ear) < thresh else "#111111"
            self.ear_val.setStyleSheet(f"color: {ear_color};")

        self.pose_val.setText(pose)
        self.conf_val.setText(f"{int(round(conf * 100))}%")

        if not calibrating and alert_on:
            self.audio_player.trigger(True)

        # Record 1 event/sec or immediately on behavior transition
        now = time.monotonic()
        changed = (
            self._last_enqueued_behavior is not None
            and behavior != self._last_enqueued_behavior
        )
        if self._batch_worker is not None and (changed or (now - self._last_enqueued_mono) >= 1.0):
            dur = 1.0 if self._last_enqueued_mono == 0.0 else min(5.0, max(0.2, round(now - self._last_enqueued_mono, 2)))
            self._last_enqueued_mono = now
            self._last_enqueued_behavior = behavior
            self._batch_worker.enqueue(telemetry, duration_sec=dur)

    def _set_id_badge(self, text: str, level: str) -> None:
        name_map = {
            "ok": "StatusBadgeOk",
            "warn": "StatusBadgeWarn",
            "alert": "StatusBadgeAlert",
        }
        self.id_badge.setObjectName(name_map.get(level, "StatusBadgeOk"))
        self.id_badge.style().unpolish(self.id_badge)
        self.id_badge.style().polish(self.id_badge)
        self.id_badge.setText(text)

    def _on_identity_check_result(self, res: dict[str, Any]) -> None:
        status = str(res.get("status", "ERROR"))
        if status == "MATCH":
            cos = float(res.get("cosine_similarity", 0.0))
            self._set_id_badge("MATCH", "ok")
            self.id_sim_val.setText(f"Similarity: {cos:.3f}")
            self.id_mismatch_flag.hide()
        elif status == "MISMATCH":
            cos = float(res.get("cosine_similarity", 0.0))
            self._set_id_badge("MISMATCH", "alert")
            self.id_sim_val.setText(f"Similarity: {cos:.3f}")
            self.id_mismatch_flag.show()
        elif status == "NO_FACE":
            self._set_id_badge("NO_FACE", "warn")
            self.id_sim_val.setText("Similarity: 0.000")
            self.id_mismatch_flag.hide()
        else:
            self._set_id_badge("CHECK ERR", "warn")

    def _on_flush_status(self, uploaded: int, err: str) -> None:
        if err:
            self.upload_status_lbl.setText(f"Uploaded {uploaded} (retry pending)")
        else:
            self.upload_status_lbl.setText(f"Uploaded {uploaded} events")

    def _show_error(self, msg: str) -> None:
        self.error_lbl.setText(msg)
        self.error_lbl.show()

    def _handle_end_session(self) -> None:
        if self._session_id is None:
            return
        self.end_btn.setEnabled(False)
        self.end_btn.setText("Finalizing Session...")
        session_id = self._session_id

        self.stop_workers()

        res = self.api_client.end_session(session_id)
        if res.get("ok") and res.get("data"):
            dlg = PostDriveReceiptDialog(res["data"], parent=self)
            dlg.exec()
            self._session_id = None
            self.session_ended.emit()
        else:
            self._show_error(res.get("message") or "Could not finalize session.")
            self.end_btn.setEnabled(True)
            self.end_btn.setText("End Driving Session")

    def stop_workers(self) -> None:
        self._elapsed_timer.stop()
        if self._id_worker is not None:
            self._id_worker.stop()
            self._id_worker.wait(2500)
            self._id_worker = None
        if self._cam_worker is not None:
            self._cam_worker.stop()
            self._cam_worker.wait(3000)
            self._cam_worker = None
        if self._batch_worker is not None:
            self._batch_worker.stop()
            self._batch_worker.wait(4000)
            self._batch_worker = None
