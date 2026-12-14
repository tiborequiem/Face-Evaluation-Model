"""Screen 3: Active Drive Cockpit with catered voice warnings, live waveforms, and 30s ID check."""

from __future__ import annotations

import time
from typing import Any, Optional

from PySide6.QtCore import QEvent, QLocale, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.audio_alert import AlertAudioPlayer
from app.config import DEFAULT_EAR_THRESHOLD, IDENTITY_CHECK_INTERVAL_SEC, VIOLATION_COPY
from app.gps import GPSProvider
from app.sensors import CabinMedicalSensorProvider
from app.styles import get_theme_tokens
from app.ui.animations import (
    CockpitAlertAuraOverlay,
    EarWaveformWidget,
    EcgPulseWaveformWidget,
    HeadPoseCompassWidget,
    SpeedometerArcGaugeWidget,
    VoiceWaveWidget,
)
from app.ui.dialog_receipt import PostDriveReceiptDialog
from app.ui.icons import make_icon, render_svg_pixmap
from app.workers import (
    ApiCallWorker,
    DriveCameraWorker,
    IdentityCheckWorker,
    TelemetryBatchWorker,
    retire_qthread,
)


class DriveView(QWidget):
    """Real-time driver violation HUD, catered voice warnings, live waveforms, and session finalizer."""

    session_ended = Signal()
    theme_toggle_requested = Signal()
    _voice_started_sig = Signal(str, str)
    _voice_finished_sig = Signal()

    def __init__(self, api_client: DriverApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self._theme = "light"
        self._camera_index = 0
        self.audio_player = AlertAudioPlayer()

        self._session_id: Optional[str] = None
        self._driver: Optional[dict[str, Any]] = None
        self._start_mono = 0.0
        self._last_enqueued_mono = 0.0
        self._last_enqueued_behavior: Optional[str] = None
        self._manual_ear_override: Optional[float] = None
        self._latest_telemetry: dict[str, Any] = {}
        self._last_banner_key: Optional[tuple[str, str, str]] = None
        self._active_sim: Optional[str] = None

        self._cam_worker: Optional[DriveCameraWorker] = None
        self._id_worker: Optional[IdentityCheckWorker] = None
        self._batch_worker: Optional[TelemetryBatchWorker] = None
        self._end_worker: Optional[ApiCallWorker] = None
        self._gps_provider = GPSProvider(mode="auto")
        self._sensor_provider = CabinMedicalSensorProvider(mode="normal")
        self._sensor_critical = False

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed_clock)

        self._voice_started_sig.connect(self._on_voice_started_ui)
        self._voice_finished_sig.connect(self._on_voice_finished_ui)
        self.audio_player.set_callbacks(
            on_spoken=lambda st, ph: self._voice_started_sig.emit(st, ph),
            on_finished=lambda: self._voice_finished_sig.emit(),
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top Bar
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(18, 9, 18, 9)
        top_layout.setSpacing(10)

        brand = QLabel("DMS // ACTIVE DRIVE COCKPIT")
        brand.setObjectName("BrandTitle")
        top_layout.addWidget(brand)
        top_layout.addStretch(1)

        # Animated speaking voice pill
        self.voice_pill = QFrame()
        self.voice_pill.setObjectName("SubtleSurface")
        self.voice_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        voice_pill_l = QHBoxLayout(self.voice_pill)
        voice_pill_l.setContentsMargins(10, 4, 12, 4)
        voice_pill_l.setSpacing(8)
        self.voice_wave = VoiceWaveWidget()
        self.voice_lbl = QLabel("Voice Alerts: Standby")
        self.voice_lbl.setObjectName("MonoSmall")
        self.voice_lbl.setMinimumWidth(210)
        voice_pill_l.addWidget(self.voice_wave)
        voice_pill_l.addWidget(self.voice_lbl)
        top_layout.addWidget(self.voice_pill)

        self.upload_status_lbl = QLabel("Synced (0)")
        self.upload_status_lbl.setObjectName("MonoSmall")
        top_layout.addWidget(self.upload_status_lbl)

        self.mute_btn = QPushButton("Voice: ON")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(self._on_mute_toggled)
        top_layout.addWidget(self.mute_btn)

        self.theme_btn = QPushButton("Night Mode")
        self.theme_btn.setObjectName("ThemeBtn")
        self.theme_btn.clicked.connect(self.theme_toggle_requested.emit)
        top_layout.addWidget(self.theme_btn)

        root.addWidget(topbar)

        # Main Page Content
        page = QWidget()
        page.setObjectName("PageContainer")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 12, 16, 12)
        page_layout.setSpacing(12)

        # 1. Full-Width Hero Violation Banner
        self.hero_banner = QFrame()
        self.hero_banner.setObjectName("Card")
        hero_row = QHBoxLayout(self.hero_banner)
        hero_row.setContentsMargins(16, 12, 16, 12)
        hero_row.setSpacing(12)

        self.hero_icon = QLabel()
        self.hero_icon.setFixedSize(28, 28)
        self.hero_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_row.addWidget(self.hero_icon)

        hero_text_col = QVBoxLayout()
        hero_text_col.setSpacing(2)
        self.hero_title = QLabel("CALIBRATING BASELINE")
        self.hero_sub = QLabel("Look straight ahead naturally with eyes open (~5s)")
        hero_text_col.addWidget(self.hero_title)
        hero_text_col.addWidget(self.hero_sub)
        hero_row.addLayout(hero_text_col, stretch=1)

        self.hero_state_pill = QLabel("STANDBY")
        self.hero_state_pill.setObjectName("StatusBadgeWarn")
        hero_row.addWidget(self.hero_state_pill)

        page_layout.addWidget(self.hero_banner)

        # 2. Main 2-Column Content Row (Left: Camera, Right: Scrollable Telemetry Cards)
        cols = QHBoxLayout()
        cols.setSpacing(14)

        # Left Column: Optical Camera Feed Card
        cam_card = QFrame()
        cam_card.setObjectName("Card")
        cam_layout = QVBoxLayout(cam_card)
        cam_layout.setContentsMargins(14, 12, 14, 12)
        cam_layout.setSpacing(10)

        cam_hdr = QHBoxLayout()
        cam_hdr.setSpacing(8)
        cam_hdr_lbl = QLabel("CABIN CAMERA FEED")
        cam_hdr_lbl.setObjectName("SectionHeading")
        cam_hdr.addWidget(cam_hdr_lbl)
        cam_hdr.addStretch(1)

        self.recal_btn = QPushButton("Recalibrate")
        self.recal_btn.setObjectName("SimBtn")
        self.recal_btn.clicked.connect(self._handle_recalibrate)
        cam_hdr.addWidget(self.recal_btn)

        self.chk_landmarks = QCheckBox("Landmarks")
        self.chk_landmarks.setChecked(True)
        self.chk_landmarks.toggled.connect(self._on_landmarks_toggled)
        cam_hdr.addWidget(self.chk_landmarks)

        self.chk_camera = QCheckBox("Show Video")
        self.chk_camera.setChecked(True)
        self.chk_camera.toggled.connect(self._on_camera_toggled)
        cam_hdr.addWidget(self.chk_camera)
        cam_layout.addLayout(cam_hdr)

        self.cam_preview = QLabel("Starting camera stream and CV models...")
        self.cam_preview.setObjectName("CameraPreview")
        self.cam_preview.setMinimumSize(460, 340)
        self.cam_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.cam_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.aura_overlay = CockpitAlertAuraOverlay(self.cam_preview)
        self.aura_overlay.setGeometry(self.cam_preview.rect())
        self.cam_preview.installEventFilter(self)
        cam_layout.addWidget(self.cam_preview, stretch=1)

        cols.addWidget(cam_card, stretch=6)

        # Right Column: Scrollable Cockpit Cards (prevents clipping at 760px or 680px!)
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(390)

        right_host = QWidget()
        right_host.setObjectName("ScrollContent")
        right_col = QVBoxLayout(right_host)
        right_col.setContentsMargins(0, 0, 4, 0)
        right_col.setSpacing(8)

        # Card A: Session, Elapsed, Pose Compass & Confidence
        sess_card = QFrame()
        sess_card.setObjectName("Card")
        sess_outer = QHBoxLayout(sess_card)
        sess_outer.setContentsMargins(12, 9, 12, 9)
        sess_outer.setSpacing(10)

        sess_grid = QGridLayout()
        sess_grid.setVerticalSpacing(3)
        sess_grid.setHorizontalSpacing(10)

        lbl_sid = QLabel("SESSION")
        lbl_sid.setObjectName("SectionHeading")
        lbl_tmr = QLabel("ELAPSED")
        lbl_tmr.setObjectName("SectionHeading")
        self.session_id_val = QLabel("--")
        self.session_id_val.setObjectName("DriveStatMono")
        self.elapsed_val = QLabel("00:00")
        self.elapsed_val.setObjectName("DriveStatValue")

        lbl_pose = QLabel("HEAD POSE")
        lbl_pose.setObjectName("SectionHeading")
        lbl_conf = QLabel("CONFIDENCE")
        lbl_conf.setObjectName("SectionHeading")
        self.pose_val = QLabel("--")
        self.pose_val.setObjectName("DrivePoseValue")
        self.conf_val = QLabel("--%")
        self.conf_val.setObjectName("DrivePoseValue")

        sess_grid.addWidget(lbl_sid, 0, 0)
        sess_grid.addWidget(lbl_tmr, 0, 1)
        sess_grid.addWidget(self.session_id_val, 1, 0)
        sess_grid.addWidget(self.elapsed_val, 1, 1)
        sess_grid.addWidget(lbl_pose, 2, 0)
        sess_grid.addWidget(lbl_conf, 2, 1)
        sess_grid.addWidget(self.pose_val, 3, 0)
        sess_grid.addWidget(self.conf_val, 3, 1)
        sess_outer.addLayout(sess_grid, stretch=1)

        self.pose_compass = HeadPoseCompassWidget()
        sess_outer.addWidget(self.pose_compass, alignment=Qt.AlignmentFlag.AlignCenter)
        right_col.addWidget(sess_card)

        # Card B: Live EAR, Threshold Spinbox & Real-Time Waveform
        ear_card = QFrame()
        ear_card.setObjectName("Card")
        ear_vbox = QVBoxLayout(ear_card)
        ear_vbox.setContentsMargins(12, 9, 12, 9)
        ear_vbox.setSpacing(6)

        ear_grid = QGridLayout()
        ear_grid.setVerticalSpacing(2)
        lbl_ear = QLabel("LIVE EAR")
        lbl_ear.setObjectName("SectionHeading")
        lbl_eth = QLabel("EAR THRESHOLD")
        lbl_eth.setObjectName("SectionHeading")

        self.ear_val = QLabel("--")
        self.ear_val.setObjectName("DriveStatValue")

        self.ear_spin = QDoubleSpinBox()
        self.ear_spin.setLocale(QLocale.c())
        self.ear_spin.setObjectName("DriveEarSpin")
        self.ear_spin.setRange(0.08, 0.38)
        self.ear_spin.setSingleStep(0.01)
        self.ear_spin.setDecimals(2)
        self.ear_spin.setValue(DEFAULT_EAR_THRESHOLD)
        self.ear_spin.valueChanged.connect(self._on_ear_spin_changed)

        ear_grid.addWidget(lbl_ear, 0, 0)
        ear_grid.addWidget(lbl_eth, 0, 1)
        ear_grid.addWidget(self.ear_val, 1, 0)
        ear_grid.addWidget(self.ear_spin, 1, 1)
        ear_vbox.addLayout(ear_grid)

        self.ear_waveform = EarWaveformWidget()
        ear_vbox.addWidget(self.ear_waveform)
        right_col.addWidget(ear_card)

        # Card C: GPS Speed, Distance & Coordinates
        gps_card = QFrame()
        gps_card.setObjectName("Card")
        gps_layout = QVBoxLayout(gps_card)
        gps_layout.setContentsMargins(12, 8, 12, 8)
        gps_layout.setSpacing(4)

        gps_hdr = QHBoxLayout()
        gps_title = QLabel("GPS ROUTE & SPEED")
        gps_title.setObjectName("SectionHeading")
        self.gps_mode_combo = QComboBox()
        self.gps_mode_combo.setMinimumHeight(26)
        self.gps_mode_combo.addItem("Auto (Sim Fallback)", "auto")
        self.gps_mode_combo.addItem("Sim: City", "sim_city")
        self.gps_mode_combo.addItem("Sim: Highway", "sim_highway")
        self.gps_mode_combo.addItem("GPS Off", "off")
        self.gps_mode_combo.currentIndexChanged.connect(self._on_gps_mode_changed)
        gps_hdr.addWidget(gps_title)
        gps_hdr.addStretch(1)
        gps_hdr.addWidget(self.gps_mode_combo)
        gps_layout.addLayout(gps_hdr)

        gps_body = QHBoxLayout()
        gps_body.setSpacing(10)
        self.speed_dial = SpeedometerArcGaugeWidget()
        gps_body.addWidget(self.speed_dial, 0, Qt.AlignmentFlag.AlignVCenter)

        gps_metrics = QVBoxLayout()
        gps_metrics.setSpacing(4)
        gps_grid = QGridLayout()
        gps_grid.setVerticalSpacing(2)
        lbl_spd = QLabel("SPEED (KM/H)")
        lbl_spd.setObjectName("SectionHeading")
        lbl_dist = QLabel("DISTANCE (KM)")
        lbl_dist.setObjectName("SectionHeading")
        self.gps_speed_val = QLabel("0.0")
        self.gps_speed_val.setObjectName("DriveStatValue")
        self.gps_dist_val = QLabel("0.00")
        self.gps_dist_val.setObjectName("DriveStatValue")
        gps_grid.addWidget(lbl_spd, 0, 0)
        gps_grid.addWidget(lbl_dist, 0, 1)
        gps_grid.addWidget(self.gps_speed_val, 1, 0)
        gps_grid.addWidget(self.gps_dist_val, 1, 1)
        gps_metrics.addLayout(gps_grid)

        self.gps_coord_lbl = QLabel("GPS: --")
        self.gps_coord_lbl.setObjectName("MonoSmall")
        gps_metrics.addWidget(self.gps_coord_lbl)
        gps_body.addLayout(gps_metrics, 1)
        gps_layout.addLayout(gps_body)
        right_col.addWidget(gps_card)

        # Card C2: Live Driving-Cabin Medical Sensors
        sensor_card = QFrame()
        sensor_card.setObjectName("Card")
        sensor_layout = QVBoxLayout(sensor_card)
        sensor_layout.setContentsMargins(12, 8, 12, 8)
        sensor_layout.setSpacing(4)

        sensor_hdr = QHBoxLayout()
        sensor_title = QLabel("CABIN MEDICAL SENSORS")
        sensor_title.setObjectName("SectionHeading")
        self.sensor_mode_combo = QComboBox()
        self.sensor_mode_combo.setMinimumHeight(26)
        self.sensor_mode_combo.addItem("Live Normal", "normal")
        self.sensor_mode_combo.addItem("Sim: Caution BP", "caution")
        self.sensor_mode_combo.addItem("Sim: BP Crisis", "hold_bp")
        self.sensor_mode_combo.addItem("Sim: Hypo <70", "hold_hypo")
        self.sensor_mode_combo.addItem("Sensors Off", "off")
        self.sensor_mode_combo.currentIndexChanged.connect(self._on_sensor_mode_changed)
        sensor_hdr.addWidget(sensor_title)
        sensor_hdr.addStretch(1)
        sensor_hdr.addWidget(self.sensor_mode_combo)
        sensor_layout.addLayout(sensor_hdr)

        sensor_grid = QGridLayout()
        sensor_grid.setVerticalSpacing(2)
        lbl_sbp = QLabel("BP (MMHG)")
        lbl_sbp.setObjectName("SectionHeading")
        lbl_sglu = QLabel("CGM GLUCOSE")
        lbl_sglu.setObjectName("SectionHeading")
        lbl_shr = QLabel("PULSE / SPO2")
        lbl_shr.setObjectName("SectionHeading")
        self.drive_bp_val = QLabel("116/75")
        self.drive_bp_val.setObjectName("DriveStatMono")
        self.drive_glu_val = QLabel("96 mg/dL")
        self.drive_glu_val.setObjectName("DriveStatMono")
        self.drive_hr_val = QLabel("72 bpm · 98%")
        self.drive_hr_val.setObjectName("DriveStatMono")
        sensor_grid.addWidget(lbl_sbp, 0, 0)
        sensor_grid.addWidget(lbl_sglu, 0, 1)
        sensor_grid.addWidget(lbl_shr, 0, 2)
        sensor_grid.addWidget(self.drive_bp_val, 1, 0)
        sensor_grid.addWidget(self.drive_glu_val, 1, 1)
        sensor_grid.addWidget(self.drive_hr_val, 1, 2)
        sensor_layout.addLayout(sensor_grid)

        self.ecg_waveform = EcgPulseWaveformWidget()
        sensor_layout.addWidget(self.ecg_waveform)
        right_col.addWidget(sensor_card)

        # Card D: 30-Second Periodic Identity & Liveness Check
        id_card = QFrame()
        id_card.setObjectName("Card")
        id_layout = QVBoxLayout(id_card)
        id_layout.setContentsMargins(12, 9, 12, 9)
        id_layout.setSpacing(6)

        id_hdr = QHBoxLayout()
        id_title = QLabel("30S IDENTITY & LIVENESS")
        id_title.setObjectName("SectionHeading")
        self.id_countdown_lbl = QLabel(f"Next: {IDENTITY_CHECK_INTERVAL_SEC}s")
        self.id_countdown_lbl.setObjectName("DriveStatMono")
        id_hdr.addWidget(id_title)
        id_hdr.addStretch(1)
        id_hdr.addWidget(self.id_countdown_lbl)
        id_layout.addLayout(id_hdr)

        id_status_row = QHBoxLayout()
        self.id_badge = QLabel("PRE-DRIVE VERIFIED")
        self.id_badge.setObjectName("StatusBadgeOk")
        self.id_sim_val = QLabel("Sim: --")
        self.id_sim_val.setObjectName("DriveStatMono")
        id_status_row.addWidget(self.id_badge)
        id_status_row.addStretch(1)
        id_status_row.addWidget(self.id_sim_val)
        id_layout.addLayout(id_status_row)

        self.liveness_badge = QLabel("LIVENESS: WARMING UP")
        self.liveness_badge.setObjectName("StatusBadgeWarn")
        self.liveness_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        id_layout.addWidget(self.liveness_badge)

        self.id_mismatch_flag = QLabel("IDENTITY MISMATCH FLAGGED")
        self.id_mismatch_flag.setObjectName("StatusBadgeAlert")
        self.id_mismatch_flag.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.id_mismatch_flag.hide()
        id_layout.addWidget(self.id_mismatch_flag)
        right_col.addWidget(id_card)

        # Card E: Violation & Voice Test Simulator
        sim_card = QFrame()
        sim_card.setObjectName("SubtleSurface")
        sim_layout = QVBoxLayout(sim_card)
        sim_layout.setContentsMargins(12, 8, 12, 8)
        sim_layout.setSpacing(5)

        sim_hdr = QHBoxLayout()
        sim_lbl = QLabel("VIOLATION & VOICE TESTER (4S)")
        sim_lbl.setObjectName("SectionHeading")
        self.test_voice_btn = QPushButton("Test Voice")
        self.test_voice_btn.setObjectName("SimBtn")
        self.test_voice_btn.clicked.connect(self._test_voice_alert)
        sim_hdr.addWidget(sim_lbl)
        sim_hdr.addStretch(1)
        sim_hdr.addWidget(self.test_voice_btn)
        sim_layout.addLayout(sim_hdr)

        sim_grid = QGridLayout()
        sim_grid.setSpacing(6)
        self._sim_buttons: dict[Optional[str], QPushButton] = {}
        sim_specs = [
            ("Phone", "Using Phone", 0, 0, 1),
            ("Eating", "Eating", 0, 1, 1),
            ("Drinking", "Drinking", 0, 2, 1),
            ("Drowsy", "Drowsy", 1, 0, 1),
            ("Distracted", "Distracted", 1, 1, 1),
            ("Med Slump", "Incapacitation", 1, 2, 1),
            ("Clear All", None, 2, 0, 3),
        ]
        for label, beh, r, c, cspan in sim_specs:
            btn = QPushButton(label)
            btn.setObjectName("SimBtn")
            if beh is not None:
                btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, b=beh: self._trigger_sim(b))
            self._sim_buttons[beh] = btn
            sim_grid.addWidget(btn, r, c, 1, cspan)
        sim_layout.addLayout(sim_grid)
        right_col.addWidget(sim_card)
        right_col.addStretch(1)

        right_scroll.setWidget(right_host)
        cols.addWidget(right_scroll, stretch=5)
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
        self.end_btn.setMinimumHeight(38)
        self.end_btn.clicked.connect(self._handle_end_session)
        bottom_bar.addWidget(self.end_btn)

        page_layout.addLayout(bottom_bar)
        root.addWidget(page, stretch=1)

        self.apply_theme("light")

    def set_camera_index(self, index: int) -> None:
        self._camera_index = int(index)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.cam_preview and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.aura_overlay.setGeometry(self.cam_preview.rect())
            self.aura_overlay.raise_()
        return super().eventFilter(watched, event)

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = get_theme_tokens(theme)
        self.ear_waveform.set_theme(theme)
        self.pose_compass.set_theme(theme)
        self.speed_dial.set_theme(theme)
        self.ecg_waveform.set_theme(theme)
        self.aura_overlay.set_theme(theme)
        self.theme_btn.setText("Daylight Mode" if theme == "dark" else "Night Mode")
        self.theme_btn.setIcon(make_icon("sun" if theme == "dark" else "moon", t["ink"], 14))
        self.recal_btn.setIcon(make_icon("refresh", t["ink"], 13))
        self.end_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        self._update_mute_icon()
        self._last_banner_key = None
        behavior = str(self._latest_telemetry.get("Behavior") or "Calibrating")
        self._apply_banner_style(behavior)
        ear = self._latest_telemetry.get("EAR")
        thresh = float(self._latest_telemetry.get("ear_threshold", DEFAULT_EAR_THRESHOLD))
        if ear is None:
            self.ear_val.setStyleSheet(f"color: {t['ink_muted']};")
        else:
            ear_color = t["alert"] if float(ear) < thresh else t["ink"]
            self.ear_val.setStyleSheet(f"color: {ear_color};")
        self._refresh_cabin_sensors()

    def _update_mute_icon(self) -> None:
        t = get_theme_tokens(self._theme)
        muted = self.mute_btn.isChecked()
        self.mute_btn.setIcon(make_icon("volume_off" if muted else "volume_on", t["ink"], 14))

    def start_session(
        self,
        driver: dict[str, Any],
        session_data: dict[str, Any],
        sensor_mode: str = "normal",
    ) -> None:
        self.stop_workers()
        self._driver = driver
        self._session_id = str(session_data["session_id"])
        self._sensor_critical = False
        self.set_sensor_mode(sensor_mode)
        self._start_mono = time.monotonic()
        self._last_enqueued_mono = 0.0
        self._last_enqueued_behavior = None
        self._manual_ear_override = None
        self._latest_telemetry = {}
        self._last_banner_key = None
        self._active_sim = None
        self._sync_sim_buttons(None)

        self.ear_waveform.reset()
        self.pose_compass.set_pose(None, distracted=False)
        self.speed_dial.set_speed(0.0)
        self.aura_overlay.set_calibration(True, 0.0)
        self.aura_overlay.set_alert("none")
        self.aura_overlay.setGeometry(self.cam_preview.rect())
        self.aura_overlay.raise_()
        self.ear_spin.blockSignals(True)
        self.ear_spin.setValue(DEFAULT_EAR_THRESHOLD)
        self.ear_spin.blockSignals(False)

        self.session_id_val.setText(self._session_id)
        self.elapsed_val.setText("00:00")
        self.upload_status_lbl.setText("Synced (0)")
        self.voice_lbl.setText("Voice Alerts: Standby")
        self.voice_wave.set_active(False)
        self.error_lbl.hide()
        self.id_mismatch_flag.hide()
        self.end_btn.setEnabled(True)
        self.end_btn.setText("End Driving Session")
        self.cam_preview.clear()
        self.cam_preview.setText("Starting camera stream and CV models...")

        init_cos = session_data.get("initial_cosine_similarity")
        self.id_sim_val.setText(
            f"Sim: {float(init_cos):.3f}" if init_cos is not None else "Sim: --"
        )
        self._set_id_badge("PRE-DRIVE VERIFIED", "ok")
        self._apply_banner_style("Calibrating")

        cam_worker = DriveCameraWorker(camera_index=self._camera_index, parent=None)
        cam_worker.set_show_landmarks(self.chk_landmarks.isChecked())
        cam_worker.set_show_camera(self.chk_camera.isChecked())
        cam_worker.frame_ready.connect(self._on_frame)
        cam_worker.telemetry_ready.connect(self._on_telemetry)
        cam_worker.error_occurred.connect(self._show_error)
        self._cam_worker = cam_worker

        self._gps_provider.set_mode(str(self.gps_mode_combo.currentData() or "auto"))
        self._gps_provider.start()

        batch_worker = TelemetryBatchWorker(
            api_client=self.api_client,
            session_id=self._session_id,
            gps_provider=self._gps_provider,
            parent=None,
        )
        batch_worker.flush_status.connect(self._on_flush_status)
        self._batch_worker = batch_worker

        id_worker = IdentityCheckWorker(
            api_client=self.api_client,
            session_id=self._session_id,
            get_frame_fn=cam_worker.get_latest_raw_frame,
            interval_sec=IDENTITY_CHECK_INTERVAL_SEC,
            parent=None,
        )
        id_worker.countdown_tick.connect(
            lambda sec: self.id_countdown_lbl.setText(f"Next: {sec}s")
        )
        id_worker.check_completed.connect(self._on_identity_check_result)
        self._id_worker = id_worker

        cam_worker.start()
        batch_worker.start()
        id_worker.start()
        self._elapsed_timer.start()

    def _on_voice_started_ui(self, state: str, phrase: str) -> None:
        t = get_theme_tokens(self._theme)
        self.voice_lbl.setText(f'Speaking: "{phrase}"')
        self.voice_wave.set_active(True, color=t["alert"] if state != "Normal" else t["ok"])

    def _on_voice_finished_ui(self) -> None:
        self.voice_wave.set_active(False)
        self.voice_lbl.setText("Voice Alerts: Standby")

    def _on_mute_toggled(self, muted: bool) -> None:
        self.audio_player.set_muted(muted)
        self.mute_btn.setText("Voice: MUTED" if muted else "Voice: ON")
        self._update_mute_icon()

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

    def _handle_recalibrate(self) -> None:
        self._manual_ear_override = None
        self.ear_waveform.reset()
        if self._cam_worker is not None:
            self._cam_worker.set_ear_threshold_override(None)
            self._cam_worker.request_recalibrate()

    def _sync_sim_buttons(self, active: Optional[str]) -> None:
        for beh, btn in self._sim_buttons.items():
            if beh is not None:
                btn.blockSignals(True)
                btn.setChecked(beh == active)
                btn.blockSignals(False)

    def _trigger_sim(self, behavior: Optional[str]) -> None:
        self._active_sim = behavior
        self._sync_sim_buttons(behavior)
        if self._cam_worker is not None:
            self._cam_worker.trigger_simulated_behavior(behavior, duration_sec=4.0)
        if behavior is not None:
            self.audio_player.trigger(behavior, force=True)

    def _test_voice_alert(self) -> None:
        target = self._active_sim or "Eating"
        self.audio_player.trigger(target, force=True)

    def _on_gps_mode_changed(self) -> None:
        mode = str(self.gps_mode_combo.currentData() or "auto")
        self._gps_provider.set_mode(mode)

    def set_sensor_mode(self, mode: str) -> None:
        self._sensor_provider.set_mode(mode)
        idx = self.sensor_mode_combo.findData(mode)
        if idx >= 0:
            self.sensor_mode_combo.blockSignals(True)
            self.sensor_mode_combo.setCurrentIndex(idx)
            self.sensor_mode_combo.blockSignals(False)
        self._refresh_cabin_sensors()

    def _on_sensor_mode_changed(self) -> None:
        mode = str(self.sensor_mode_combo.currentData() or "normal")
        self._sensor_provider.set_mode(mode)
        self._refresh_cabin_sensors()

    def _refresh_cabin_sensors(self) -> None:
        reading = self._sensor_provider.read_snapshot()
        t = get_theme_tokens(self._theme)
        if reading is None:
            self._sensor_critical = False
            self.drive_bp_val.setText("OFF")
            self.drive_glu_val.setText("OFF")
            self.drive_hr_val.setText("--")
            self.ecg_waveform.set_vitals(0.0, "off")
            return
        self.drive_bp_val.setText(f"{reading.systolic_bp}/{reading.diastolic_bp}")
        self.drive_glu_val.setText(f"{reading.blood_glucose_mgdl:.0f} mg/dL")
        self.drive_hr_val.setText(f"{reading.heart_rate_bpm} bpm | {reading.spo2_pct:.0f}%")
        ecg_tier = "critical" if reading.critical else ("caution" if reading.caution else "normal")
        self.ecg_waveform.set_vitals(float(reading.heart_rate_bpm), ecg_tier)
        was_critical = self._sensor_critical
        self._sensor_critical = bool(reading.critical)
        col = t["alert"] if reading.critical else (t["warn"] if reading.caution else t["ink"])
        self.drive_bp_val.setStyleSheet(f"color: {col}; font-weight: 700;")
        self.drive_glu_val.setStyleSheet(f"color: {col}; font-weight: 700;")
        if reading.critical:
            self.aura_overlay.set_alert("critical")
            self._apply_banner_style("Critical Vitals")
            self.audio_player.trigger("Critical Vitals")
        elif was_critical:
            beh = str(self._latest_telemetry.get("Behavior") or "Normal")
            self._apply_banner_style(beh)
            self.aura_overlay.set_alert("none")

    def _update_elapsed_clock(self) -> None:
        secs = max(0, int(time.monotonic() - self._start_mono))
        self.elapsed_val.setText(f"{secs // 60:02d}:{secs % 60:02d}")
        self._refresh_cabin_sensors()
        fix, dist_km = self._gps_provider.get_snapshot()
        if fix is None:
            self.gps_speed_val.setText("--")
            self.gps_dist_val.setText(f"{dist_km:.2f}")
            self.gps_coord_lbl.setText("GPS: OFF")
            self.speed_dial.set_speed(0.0)
        else:
            self.gps_speed_val.setText(f"{fix.speed_kmh:.1f}")
            self.gps_dist_val.setText(f"{dist_km:.2f}")
            self.gps_coord_lbl.setText(
                f"{fix.latitude:.5f}, {fix.longitude:.5f}  [{fix.source}]"
            )
            self.speed_dial.set_speed(fix.speed_kmh)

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
        key = (behavior, custom_title, custom_sub)
        if key == self._last_banner_key:
            return
        self._last_banner_key = key

        t = get_theme_tokens(self._theme)
        spec = VIOLATION_COPY.get(behavior, VIOLATION_COPY["Normal"])
        title = custom_title or spec["title"]
        sub = custom_sub or spec["subtitle"]

        if behavior == "Normal":
            border_col = t["ok_border"]
            bg = t["bg_surface"]
            fg = t["ok"]
            sub_col = t["ink_sec"]
            icon_name = "check"
            pill_txt = "COMPLIANT"
            pill_obj = "StatusBadgeOk"
        elif behavior == "Calibrating":
            border_col = t["border"]
            bg = t["bg_subtle"]
            fg = t["ink"]
            sub_col = t["ink_sec"]
            icon_name = "activity"
            pill_txt = "CALIBRATING"
            pill_obj = "StatusBadgeWarn"
        else:
            border_col = t["alert_border"] if self._theme == "dark" else spec["accent"]
            bg = t["alert_bg"] if self._theme == "dark" else spec["bg"]
            fg = t["alert"] if self._theme == "dark" else spec["accent"]
            sub_col = t["ink_sec"] if self._theme == "dark" else "#475569"
            icon_name = "alert"
            pill_txt = "ALERT ACTIVE"
            pill_obj = "StatusBadgeAlert"

        self.hero_banner.setStyleSheet(
            f"QFrame#Card {{ background-color: {bg}; border: 1.5px solid {border_col}; border-radius: 10px; }}"
        )
        self.hero_icon.setPixmap(render_svg_pixmap(icon_name, fg, 24))
        self.hero_title.setText(title)
        self.hero_title.setStyleSheet(
            f"font-size: 17px; font-weight: 700; color: {fg}; letter-spacing: 0.3px;"
        )
        self.hero_sub.setText(sub)
        self.hero_sub.setStyleSheet(f"font-size: 12px; color: {sub_col};")

        self.hero_state_pill.setObjectName(pill_obj)
        self.hero_state_pill.style().unpolish(self.hero_state_pill)
        self.hero_state_pill.style().polish(self.hero_state_pill)
        self.hero_state_pill.setText(pill_txt)

    def _on_telemetry(self, telemetry: dict[str, Any]) -> None:
        self._latest_telemetry = telemetry
        behavior = str(telemetry.get("Behavior", "Normal"))
        ear = telemetry.get("EAR")
        pose = str(telemetry.get("Head_Pose", "Unavailable"))
        pose_angles = telemetry.get("head_pose_angles")
        conf = float(telemetry.get("Confidence", 0.0) or 0.0)
        alert_on = bool(telemetry.get("alert_bool", False))
        calibrating = bool(telemetry.get("calibrating", False))
        thresh = float(telemetry.get("ear_threshold", DEFAULT_EAR_THRESHOLD))
        ear_calibrated = bool(telemetry.get("ear_calibrated", False))
        stillness_alert = bool(telemetry.get("stillness_alert", False))
        subtle_fatigue = bool(telemetry.get("subtle_fatigue", False))
        phone_at_ear = bool(telemetry.get("phone_at_ear", False))

        # Sync spinbox with calibrated threshold unless user set a manual override
        if ear_calibrated and self._manual_ear_override is None:
            if abs(self.ear_spin.value() - thresh) >= 0.005:
                self.ear_spin.blockSignals(True)
                self.ear_spin.setValue(thresh)
                self.ear_spin.blockSignals(False)

        if calibrating:
            pct = float(telemetry.get("calibration_pct", 0.0))
            self.aura_overlay.set_calibration(True, pct / 100.0)
            self.aura_overlay.set_alert("critical" if self._sensor_critical else "none")
            self._apply_banner_style(
                "Calibrating",
                custom_title=f"CALIBRATING BASELINE ({pct:.0f}%)",
                custom_sub=str(telemetry.get("violation_subtitle", "")),
            )
        elif stillness_alert:
            self.aura_overlay.set_calibration(False, 1.0)
            self.aura_overlay.set_alert("critical")
            self._apply_banner_style(
                "Drowsy",
                custom_title="SPOOF / STILLNESS ALERT: NO LIVE MOTION",
                custom_sub="Static image or frozen face detected - blink or move naturally",
            )
        elif self._sensor_critical and behavior not in ("Incapacitation", "No Driver"):
            self.aura_overlay.set_calibration(False, 1.0)
            self.aura_overlay.set_alert("critical")
            self._apply_banner_style("Critical Vitals")
        else:
            self.aura_overlay.set_calibration(False, 1.0)
            if self._sensor_critical or (alert_on and behavior in ("Incapacitation", "No Driver", "Drowsy")):
                self.aura_overlay.set_alert("critical")
            elif alert_on:
                self.aura_overlay.set_alert("warn")
            else:
                self.aura_overlay.set_alert("none")
            self._apply_banner_style(
                behavior,
                custom_title=str(telemetry.get("violation_title") or ""),
                custom_sub=str(telemetry.get("violation_subtitle") or ""),
            )

        liveness_status = str(telemetry.get("liveness_status", "WARMING"))
        if liveness_status == "STILLNESS_ALERT":
            self._set_badge(self.liveness_badge, "STILLNESS ALERT: STATIC IMAGE?", "alert")
        elif liveness_status == "LIVE":
            self._set_badge(self.liveness_badge, "LIVENESS: ACTIVE (LIVE FACE)", "ok")
        else:
            self._set_badge(self.liveness_badge, "LIVENESS: WARMING UP", "warn")

        t = get_theme_tokens(self._theme)
        if ear is None:
            self.ear_val.setText("--")
            self.ear_val.setStyleSheet(f"color: {t['ink_muted']};")
        else:
            self.ear_val.setText(f"{float(ear):.3f}")
            ear_color = t["alert"] if float(ear) < thresh else t["ink"]
            self.ear_val.setStyleSheet(f"color: {ear_color};")

        self.ear_waveform.push_sample(None if ear is None else float(ear), thresh)
        self.pose_compass.set_pose(pose_angles, distracted=(behavior == "Distracted"))

        self.pose_val.setText(pose)
        self.conf_val.setText(f"{int(round(conf * 100))}%")

        # Catered voice warning triggers for each violation
        if not calibrating:
            if stillness_alert:
                self.audio_player.trigger("Stillness")
            elif alert_on:
                if behavior == "Drowsy" and subtle_fatigue:
                    self.audio_player.trigger("SubtleFatigue")
                else:
                    self.audio_player.trigger(behavior, phone_at_ear=phone_at_ear)

        # Record 1 event/sec or immediately on behavior transition
        now = time.monotonic()
        changed = (
            self._last_enqueued_behavior is not None
            and behavior != self._last_enqueued_behavior
        )
        if self._batch_worker is not None and (changed or (now - self._last_enqueued_mono) >= 1.0):
            dur = (
                1.0
                if self._last_enqueued_mono == 0.0
                else min(5.0, max(0.2, round(now - self._last_enqueued_mono, 2)))
            )
            self._last_enqueued_mono = now
            self._last_enqueued_behavior = behavior
            self._batch_worker.enqueue(telemetry, duration_sec=dur)

    def _set_badge(self, label: QLabel, text: str, level: str) -> None:
        name_map = {
            "ok": "StatusBadgeOk",
            "warn": "StatusBadgeWarn",
            "alert": "StatusBadgeAlert",
        }
        target_name = name_map.get(level, "StatusBadgeOk")
        if label.objectName() != target_name:
            label.setObjectName(target_name)
            label.style().unpolish(label)
            label.style().polish(label)
        if label.text() != text:
            label.setText(text)

    def _set_id_badge(self, text: str, level: str) -> None:
        self._set_badge(self.id_badge, text, level)

    def _on_identity_check_result(self, res: dict[str, Any]) -> None:
        status = str(res.get("status", "ERROR"))
        if status == "MATCH":
            cos = float(res.get("cosine_similarity", 0.0))
            self._set_id_badge("MATCH", "ok")
            self.id_sim_val.setText(f"Sim: {cos:.3f}")
            self.id_mismatch_flag.hide()
        elif status == "MISMATCH":
            cos = float(res.get("cosine_similarity", 0.0))
            self._set_id_badge("MISMATCH", "alert")
            self.id_sim_val.setText(f"Sim: {cos:.3f}")
            self.id_mismatch_flag.show()
        elif status == "NO_FACE":
            self._set_id_badge("NO_FACE", "warn")
            self.id_sim_val.setText("Sim: 0.000")
            self.id_mismatch_flag.hide()
        else:
            self._set_id_badge("CHECK ERR", "warn")

    def _on_flush_status(self, uploaded: int, err: str) -> None:
        if err:
            self.upload_status_lbl.setText(f"Synced {uploaded} (retry pending)")
        else:
            self.upload_status_lbl.setText(f"Synced ({uploaded})")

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

        worker = ApiCallWorker(lambda: self.api_client.end_session(session_id), parent=None)
        worker.completed.connect(self._on_end_session_completed)
        self._end_worker = worker
        worker.start()

    def _on_end_session_completed(self, res: dict[str, Any]) -> None:
        self._end_worker = None
        if res.get("ok") and res.get("data"):
            dlg = PostDriveReceiptDialog(res["data"], theme=self._theme, parent=self)
            dlg.exec()
            self._session_id = None
            self.session_ended.emit()
        else:
            self._show_error(res.get("message") or "Could not finalize session.")
            self.end_btn.setEnabled(True)
            self.end_btn.setText("End Driving Session")

    def finalize_active_session(self) -> None:
        """Stop workers and finalize any active session cleanly without shutting down audio player."""
        sid = self._session_id
        self.stop_workers()
        if sid is not None:
            try:
                old_timeout = self.api_client.timeout
                self.api_client.timeout = 2.5
                self.api_client.end_session(sid, notes="Auto-finalized on exit")
                self.api_client.timeout = old_timeout
            except Exception:
                pass
            self._session_id = None

    def cleanup_for_close(self) -> None:
        """Stop workers, finalize any active session, and shut down audio thread on window close."""
        self.finalize_active_session()
        self.audio_player.close()

    def stop_workers(self) -> None:
        self._elapsed_timer.stop()
        self._gps_provider.stop()
        self.pose_compass.stop()
        self.voice_wave.stop()
        self.ecg_waveform.stop()
        self.speed_dial.stop()
        self.aura_overlay.stop()
        if self._id_worker is not None:
            retire_qthread(self._id_worker, 1500)
            self._id_worker = None
        if self._cam_worker is not None:
            retire_qthread(self._cam_worker, 3000)
            self._cam_worker = None
        if self._batch_worker is not None:
            retire_qthread(self._batch_worker, 3500)
            self._batch_worker = None
        if self._end_worker is not None:
            retire_qthread(self._end_worker, 1500)
            self._end_worker = None
