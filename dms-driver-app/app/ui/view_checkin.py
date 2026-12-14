"""Screen 2: Pre-Drive Face Check-In, camera selector, and Driver Trip History."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.config import SFACE_COSINE_THRESHOLD
from app.styles import get_theme_tokens
from app.ui.animations import BiometricScanOverlay
from app.ui.avatar_utils import apply_avatar_to_label
from app.ui.icons import make_icon
from app.ui.profile_dialog import ProfileDialog
from app.workers import (
    ApiCallWorker,
    CheckInCameraWorker,
    PreDriveVerifyWorker,
    probe_camera_indices,
    retire_qthread,
)


class RecentSessionsDialog(QDialog):
    """Shows the signed-in employee's completed and active driving sessions."""

    def __init__(
        self,
        api_client: DriverApiClient,
        driver_id: int,
        driver_name: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self.driver_id = driver_id
        self._closed = False
        self._worker: Optional[ApiCallWorker] = None

        self.setWindowTitle("My Recent Driving Sessions")
        self.setMinimumSize(700, 420)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QLabel(f"DRIVE HISTORY // {driver_name.upper()}")
        hdr.setObjectName("BrandTitle")
        root.addWidget(hdr)

        self.status_lbl = QLabel("Loading your driving sessions...")
        self.status_lbl.setObjectName("MonoSmall")
        root.addWidget(self.status_lbl)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Session ID", "Status", "Started", "Duration", "Distance", "Safety Score", "ID Match"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        root.addWidget(self.table, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("PrimaryBtn")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self._load_sessions()

    def _load_sessions(self) -> None:
        if getattr(self, "_closed", False):
            return
        worker = ApiCallWorker(
            lambda: self.api_client.list_driver_sessions(self.driver_id), parent=None
        )
        worker.completed.connect(self._on_loaded)
        self._worker = worker
        worker.start()

    def _on_loaded(self, res: dict[str, Any]) -> None:
        if getattr(self, "_closed", False):
            return
        if not res.get("ok") or not isinstance(res.get("data"), list):
            self.status_lbl.setText(res.get("message") or "Could not load sessions.")
            return
        rows = res["data"]
        self.status_lbl.setText(f"{len(rows)} recorded driving session(s)")
        self.table.setRowCount(len(rows))
        for r_idx, s in enumerate(rows):
            dur_s = int(round(float(s.get("duration_sec") or 0)))
            dur_fmt = f"{dur_s // 60:02d}:{dur_s % 60:02d}"
            dist_fmt = f"{float(s.get('distance_km') or 0.0):.2f} km"
            score = s.get("safety_score")
            grade = s.get("grade") or "--"
            score_fmt = f"{float(score):.1f} ({grade})" if score is not None else "--"
            id_pct = s.get("identity_match_pct")
            id_fmt = f"{float(id_pct):.1f}%" if id_pct is not None else "--"
            started = str(s.get("started_at") or "--")[:16].replace("T", " ")
            vals = [
                str(s.get("session_id") or "--"),
                str(s.get("status") or "--"),
                started,
                dur_fmt,
                dist_fmt,
                score_fmt,
                id_fmt,
            ]
            for c_idx, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r_idx, c_idx, item)

    def stop_workers(self) -> None:
        self._closed = True
        if self._worker is not None:
            retire_qthread(self._worker, 1200)
            self._worker = None

    def done(self, result: int) -> None:
        self.stop_workers()
        super().done(result)

    def closeEvent(self, event: Any) -> None:
        self.stop_workers()
        super().closeEvent(event)


class CheckInView(QWidget):
    """Pre-drive identity check-in screen guarding Screen 3 (Active Drive)."""

    session_started = Signal(dict)
    driver_updated = Signal(dict)
    signed_out = Signal()
    theme_toggle_requested = Signal()
    camera_changed = Signal(int)

    def __init__(self, api_client: DriverApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self._theme = "light"
        self._driver: Optional[dict[str, Any]] = None
        self._cam_worker: Optional[CheckInCameraWorker] = None
        self._verify_worker: Optional[PreDriveVerifyWorker] = None
        self._probe_worker: Optional[ApiCallWorker] = None
        self._med_worker: Optional[ApiCallWorker] = None
        self._camera_index = 0
        self._has_live_frame = False
        self._last_health_check_id: Optional[int] = None
        self._health_clearance_status: str = "PENDING"
        self._health_hold_reason: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top Bar
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(20, 10, 20, 10)
        top_layout.setSpacing(8)

        brand = QLabel("DMS // CHECK-IN")
        brand.setObjectName("BrandTitle")
        top_layout.addWidget(brand)
        top_layout.addStretch(1)

        self.avatar_thumb = QLabel("DR")
        self.avatar_thumb.setObjectName("ProfileAvatar")
        self.avatar_thumb.setFixedSize(34, 34)
        self.avatar_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_layout.addWidget(self.avatar_thumb)

        self.driver_badge = QLabel("--")
        self.driver_badge.setObjectName("MonoSmall")
        top_layout.addWidget(self.driver_badge)

        self.employer_pill = QLabel("OPEN POOL")
        self.employer_pill.setObjectName("EmployerPill")
        top_layout.addWidget(self.employer_pill)

        self.history_btn = QPushButton("History")
        self.history_btn.setToolTip("View your completed driving sessions")
        self.history_btn.clicked.connect(self._open_history_dialog)
        top_layout.addWidget(self.history_btn)

        self.profile_btn = QPushButton("Profile")
        self.profile_btn.setToolTip("Manage profile, portrait & employers")
        self.profile_btn.clicked.connect(self._open_profile_dialog)
        top_layout.addWidget(self.profile_btn)

        self.theme_btn = QPushButton("Night")
        self.theme_btn.setObjectName("ThemeBtn")
        self.theme_btn.setToolTip("Toggle Daylight / Night Cockpit theme")
        self.theme_btn.clicked.connect(self.theme_toggle_requested.emit)
        top_layout.addWidget(self.theme_btn)

        self.signout_btn = QPushButton("Sign Out")
        self.signout_btn.clicked.connect(self._handle_signout)
        top_layout.addWidget(self.signout_btn)
        root.addWidget(topbar)

        # Scrollable centered workspace
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        center_wrap = QWidget()
        center_wrap.setObjectName("PageContainer")
        center_layout = QVBoxLayout(center_wrap)
        center_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center_layout.setContentsMargins(24, 24, 24, 24)

        card = QFrame()
        card.setObjectName("Card")
        card.setMaximumWidth(960)
        card.setMinimumWidth(720)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(14)

        hdr_row = QHBoxLayout()
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(2)
        title = QLabel("Pre-Drive Identity Check-In")
        title.setObjectName("HeroHeading")
        desc = QLabel(
            f"Center your face to verify identity (SFace cosine >= {SFACE_COSINE_THRESHOLD}) and live motion."
        )
        desc.setObjectName("FieldLabel")
        desc.setWordWrap(True)
        hdr_text.addWidget(title)
        hdr_text.addWidget(desc)
        hdr_row.addLayout(hdr_text, stretch=1)

        cam_sel_box = QHBoxLayout()
        cam_sel_box.setSpacing(6)
        cam_lbl = QLabel("CAMERA")
        cam_lbl.setObjectName("SectionHeading")
        self.cam_combo = QComboBox()
        self.cam_combo.addItem("Camera 0 (Default)", 0)
        self.cam_combo.addItem("Camera 1", 1)
        self.cam_combo.addItem("Camera 2", 2)
        self.cam_combo.currentIndexChanged.connect(self._on_camera_combo_changed)
        self.scan_cams_btn = QPushButton("Detect")
        self.scan_cams_btn.setObjectName("SimBtn")
        self.scan_cams_btn.clicked.connect(self._detect_cameras)
        cam_sel_box.addWidget(cam_lbl)
        cam_sel_box.addWidget(self.cam_combo)
        cam_sel_box.addWidget(self.scan_cams_btn)
        hdr_row.addLayout(cam_sel_box)
        card_layout.addLayout(hdr_row)

        self.error_label = QLabel()
        self.error_label.setObjectName("InlineError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)

        cols = QHBoxLayout()
        cols.setSpacing(18)

        # Left: Optical camera viewport with animated reticle overlay
        cam_col = QVBoxLayout()
        cam_col.setSpacing(8)
        preview_host = QWidget()
        preview_host.setFixedSize(440, 320)
        self.preview = QLabel("Initializing camera...", preview_host)
        self.preview.setObjectName("CameraPreview")
        self.preview.setGeometry(0, 0, 440, 320)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.scan_overlay = BiometricScanOverlay(preview_host)
        self.scan_overlay.setGeometry(0, 0, 440, 320)
        cam_col.addWidget(preview_host, alignment=Qt.AlignmentFlag.AlignCenter)

        self.face_status_badge = QLabel("INITIALIZING CAMERA...")
        self.face_status_badge.setObjectName("StatusBadgeWarn")
        self.face_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cam_col.addWidget(self.face_status_badge)
        cam_col.addStretch(1)
        cols.addLayout(cam_col, stretch=6)

        # Right: Readiness checklist + Verify CTA
        info_card = QFrame()
        info_card.setObjectName("SubtleSurface")
        info_layout = QVBoxLayout(info_card)
        info_layout.setContentsMargins(16, 16, 16, 16)
        info_layout.setSpacing(12)

        chk_hdr = QLabel("CHECK-IN READINESS")
        chk_hdr.setObjectName("SectionHeading")
        info_layout.addWidget(chk_hdr)

        self.chk_template_lbl = QLabel("SFace Template: Checking...")
        self.chk_template_lbl.setObjectName("MonoSmall")
        self.chk_liveness_lbl = QLabel("Anti-Spoof Liveness: Active")
        self.chk_liveness_lbl.setObjectName("MonoSmall")
        self.chk_voice_lbl = QLabel("Voice Warnings: Catered Audio Ready")
        self.chk_voice_lbl.setObjectName("MonoSmall")
        self.chk_fleet_lbl = QLabel("Fleet Assignment: Open Pool")
        self.chk_fleet_lbl.setObjectName("MonoSmall")
        self.chk_fleet_lbl.setWordWrap(True)

        for lbl in (
            self.chk_template_lbl,
            self.chk_liveness_lbl,
            self.chk_voice_lbl,
            self.chk_fleet_lbl,
        ):
            info_layout.addWidget(lbl)

        # Pre-Shift Wellness & Vitals Check-In
        med_hdr_row = QHBoxLayout()
        med_hdr = QLabel("PRE-SHIFT VITALS & MEDICAL GATE")
        med_hdr.setObjectName("SectionHeading")
        self.health_status_badge = QLabel("VITALS PENDING")
        self.health_status_badge.setObjectName("StatusBadgeWarn")
        med_hdr_row.addWidget(med_hdr)
        med_hdr_row.addStretch(1)
        med_hdr_row.addWidget(self.health_status_badge)
        info_layout.addLayout(med_hdr_row)

        c_loc = QLocale.c()
        med_grid = QGridLayout()
        med_grid.setHorizontalSpacing(8)
        med_grid.setVerticalSpacing(5)

        lbl_sys = QLabel("BP SYS")
        lbl_sys.setObjectName("FieldLabel")
        self.sys_bp_spin = QSpinBox()
        self.sys_bp_spin.setLocale(c_loc)
        self.sys_bp_spin.setRange(60, 260)
        self.sys_bp_spin.setValue(118)
        self.sys_bp_spin.valueChanged.connect(self._mark_health_dirty)

        lbl_dia = QLabel("BP DIA")
        lbl_dia.setObjectName("FieldLabel")
        self.dia_bp_spin = QSpinBox()
        self.dia_bp_spin.setLocale(c_loc)
        self.dia_bp_spin.setRange(40, 160)
        self.dia_bp_spin.setValue(76)
        self.dia_bp_spin.valueChanged.connect(self._mark_health_dirty)

        lbl_glu = QLabel("GLUCOSE mg/dL")
        lbl_glu.setObjectName("FieldLabel")
        self.glucose_spin = QDoubleSpinBox()
        self.glucose_spin.setLocale(c_loc)
        self.glucose_spin.setRange(0.0, 600.0)
        self.glucose_spin.setDecimals(0)
        self.glucose_spin.setSpecialValueText("Skip")
        self.glucose_spin.setValue(95.0)
        self.glucose_spin.valueChanged.connect(self._mark_health_dirty)

        lbl_slp = QLabel("SLEEP (HRS)")
        lbl_slp.setObjectName("FieldLabel")
        self.sleep_spin = QDoubleSpinBox()
        self.sleep_spin.setLocale(c_loc)
        self.sleep_spin.setRange(0.0, 24.0)
        self.sleep_spin.setDecimals(1)
        self.sleep_spin.setSingleStep(0.5)
        self.sleep_spin.setValue(7.5)
        self.sleep_spin.valueChanged.connect(self._mark_health_dirty)

        lbl_hr = QLabel("PULSE (BPM)")
        lbl_hr.setObjectName("FieldLabel")
        self.hr_spin = QSpinBox()
        self.hr_spin.setLocale(c_loc)
        self.hr_spin.setRange(0, 220)
        self.hr_spin.setSpecialValueText("Skip")
        self.hr_spin.setValue(72)
        self.hr_spin.valueChanged.connect(self._mark_health_dirty)

        med_grid.addWidget(lbl_sys, 0, 0)
        med_grid.addWidget(lbl_dia, 0, 1)
        med_grid.addWidget(lbl_glu, 0, 2)
        med_grid.addWidget(self.sys_bp_spin, 1, 0)
        med_grid.addWidget(self.dia_bp_spin, 1, 1)
        med_grid.addWidget(self.glucose_spin, 1, 2)
        med_grid.addWidget(lbl_slp, 2, 0)
        med_grid.addWidget(lbl_hr, 2, 1)
        med_grid.addWidget(self.sleep_spin, 3, 0)
        med_grid.addWidget(self.hr_spin, 3, 1)
        info_layout.addLayout(med_grid)

        sym_row = QHBoxLayout()
        sym_row.setSpacing(8)
        self.sym_dizzy_chk = QCheckBox("Dizzy")
        self.sym_vision_chk = QCheckBox("Blur Vision")
        self.sym_chest_chk = QCheckBox("Chest Pain")
        for cb in (self.sym_dizzy_chk, self.sym_vision_chk, self.sym_chest_chk):
            cb.toggled.connect(self._mark_health_dirty)
            sym_row.addWidget(cb)
        info_layout.addLayout(sym_row)

        hc_btn_row = QHBoxLayout()
        self.submit_health_btn = QPushButton("Check Vitals Clearance")
        self.submit_health_btn.setObjectName("SimBtn")
        self.submit_health_btn.clicked.connect(self._handle_submit_health_check)
        hc_btn_row.addWidget(self.submit_health_btn, stretch=1)
        info_layout.addLayout(hc_btn_row)

        self.health_feedback_lbl = QLabel("Enter resting BP, glucose & sleep before starting.")
        self.health_feedback_lbl.setObjectName("MonoSmall")
        self.health_feedback_lbl.setWordWrap(True)
        info_layout.addWidget(self.health_feedback_lbl)

        info_layout.addStretch(1)

        self.retry_cam_btn = QPushButton("Restart Camera")
        self.retry_cam_btn.clicked.connect(self.start_camera)
        info_layout.addWidget(self.retry_cam_btn)

        self.verify_btn = QPushButton("Verify Face && Start Drive")
        self.verify_btn.setObjectName("PrimaryBtn")
        self.verify_btn.setMinimumHeight(42)
        self.verify_btn.setEnabled(False)
        self.verify_btn.clicked.connect(self._handle_verify_and_start)
        info_layout.addWidget(self.verify_btn)

        cols.addWidget(info_card, stretch=4)
        card_layout.addLayout(cols)

        center_layout.addWidget(card)
        scroll.setWidget(center_wrap)
        root.addWidget(scroll, stretch=1)

        self.apply_theme("light")

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = get_theme_tokens(theme)
        self.theme_btn.setText("Day" if theme == "dark" else "Night")
        self.theme_btn.setIcon(make_icon("sun" if theme == "dark" else "moon", t["ink"], 14))
        self.history_btn.setIcon(make_icon("history", t["ink"], 14))
        self.profile_btn.setIcon(make_icon("user", t["ink"], 14))
        self.signout_btn.setIcon(make_icon("logout", t["ink"], 14))
        self.verify_btn.setIcon(make_icon("shield", t["primary_btn_ink"], 15))
        self.retry_cam_btn.setIcon(make_icon("refresh", t["ink"], 14))

    def set_driver(self, driver: dict[str, Any]) -> None:
        self._apply_driver_header(driver)
        self._last_health_check_id = None
        self._health_clearance_status = "PENDING"
        self._health_hold_reason = ""
        self._set_health_badge("VITALS PENDING", "warn")
        self._clear_error()
        self._load_driver_medical_defaults()
        self.start_camera()

    def _mark_health_dirty(self) -> None:
        self._last_health_check_id = None
        if self._health_clearance_status != "PENDING":
            self._health_clearance_status = "PENDING"
            self._health_hold_reason = ""
            self._set_health_badge("RE-CHECK NEEDED", "warn")

    def _set_health_badge(self, text: str, level: str) -> None:
        name_map = {
            "ok": "StatusBadgeOk",
            "warn": "StatusBadgeWarn",
            "alert": "StatusBadgeAlert",
        }
        self.health_status_badge.setObjectName(name_map.get(level, "StatusBadgeWarn"))
        self.health_status_badge.style().unpolish(self.health_status_badge)
        self.health_status_badge.style().polish(self.health_status_badge)
        self.health_status_badge.setText(text)

    def _collect_health_payload(self) -> dict[str, Any]:
        glu_val = float(self.glucose_spin.value())
        hr_val = int(self.hr_spin.value())
        return {
            "systolic_bp": int(self.sys_bp_spin.value()),
            "diastolic_bp": int(self.dia_bp_spin.value()),
            "hours_slept": float(self.sleep_spin.value()),
            "blood_glucose_mgdl": glu_val if glu_val >= 20.0 else None,
            "heart_rate_bpm": hr_val if hr_val >= 35 else None,
            "symptom_dizziness": self.sym_dizzy_chk.isChecked(),
            "symptom_vision_blur": self.sym_vision_chk.isChecked(),
            "symptom_chest_pain": self.sym_chest_chk.isChecked(),
        }

    def _load_driver_medical_defaults(self) -> None:
        if self._driver is None:
            return
        uid = int(self._driver["id"])
        retire_qthread(self._med_worker, 400)
        worker = ApiCallWorker(
            lambda: self.api_client.get_medical_profile(uid), parent=None
        )
        worker.completed.connect(self._on_medical_defaults_loaded)
        self._med_worker = worker
        worker.start()

    def _on_medical_defaults_loaded(self, res: dict[str, Any]) -> None:
        if not res.get("ok") or not isinstance(res.get("data"), dict):
            return
        m = res["data"]
        if m.get("resting_systolic"):
            self.sys_bp_spin.blockSignals(True)
            self.sys_bp_spin.setValue(int(m["resting_systolic"]))
            self.sys_bp_spin.blockSignals(False)
        if m.get("resting_diastolic"):
            self.dia_bp_spin.blockSignals(True)
            self.dia_bp_spin.setValue(int(m["resting_diastolic"]))
            self.dia_bp_spin.blockSignals(False)
        if m.get("baseline_glucose_mgdl"):
            self.glucose_spin.blockSignals(True)
            self.glucose_spin.setValue(float(m["baseline_glucose_mgdl"]))
            self.glucose_spin.blockSignals(False)
        conds = m.get("monitored_conditions") or []
        if conds:
            self.health_feedback_lbl.setText(f"Monitored profile: {', '.join(conds)}")

    def _handle_submit_health_check(self) -> None:
        if self._driver is None:
            return
        self._clear_error()
        payload = self._collect_health_payload()
        if payload["diastolic_bp"] >= payload["systolic_bp"]:
            self._show_error("Diastolic BP must be lower than Systolic BP.")
            return
        uid = int(self._driver["id"])
        self.submit_health_btn.setEnabled(False)
        self.submit_health_btn.setText("Evaluating Vitals...")
        retire_qthread(self._med_worker, 400)
        worker = ApiCallWorker(
            lambda: self.api_client.submit_pre_shift_health_check(uid, **payload),
            parent=None,
        )
        worker.completed.connect(self._on_health_check_evaluated)
        self._med_worker = worker
        worker.start()

    def _on_health_check_evaluated(self, res: dict[str, Any]) -> None:
        self.submit_health_btn.setEnabled(True)
        self.submit_health_btn.setText("Check Vitals Clearance")
        if not res.get("ok") or not isinstance(res.get("data"), dict):
            self._show_error(res.get("message") or "Could not evaluate health check.")
            return
        hc = res["data"]
        self._last_health_check_id = int(hc["id"])
        status_str = str(hc.get("clearance_status") or "FIT")
        self._health_clearance_status = status_str
        reasons = hc.get("clearance_reasons") or []
        summary_msg = "; ".join(str(r) for r in reasons)
        self.health_feedback_lbl.setText(summary_msg or f"Clearance: {status_str}")
        if status_str == "HOLD":
            self._health_hold_reason = summary_msg or "Driver vitals outside safe threshold."
            self._set_health_badge("MEDICAL HOLD", "alert")
            self._show_error(f"Medical Hold: {self._health_hold_reason}")
        elif status_str == "CAUTION":
            self._health_hold_reason = ""
            self._set_health_badge("CAUTION // ADVISORY", "warn")
        else:
            self._health_hold_reason = ""
            self._set_health_badge("FIT FOR SHIFT", "ok")

    def _apply_driver_header(self, driver: dict[str, Any]) -> None:
        self._driver = driver
        full_name = str(driver.get("full_name") or "--")
        lic = driver.get("license_number") or "NO-LICENSE"
        self.driver_badge.setText(f"{full_name}  //  {lic}")
        apply_avatar_to_label(self.avatar_thumb, driver.get("profile_image"), full_name)
        employers = driver.get("employers") or []
        if employers:
            names = [
                str(e.get("company_name") or e.get("full_name") or "").strip()
                for e in employers
            ]
            names = [n for n in names if n]
            fleet_label = " | ".join(names) if names else "ASSIGNED"
        elif driver.get("employer_name"):
            fleet_label = str(driver["employer_name"])
        else:
            fleet_label = "OPEN POOL"

        self.employer_pill.setText(fleet_label)
        self.chk_fleet_lbl.setText(f"Fleet: {fleet_label}")
        enrolled = bool(driver.get("has_face_enrolled", True))
        self.chk_template_lbl.setText(
            "SFace 128-D Template: Enrolled" if enrolled else "SFace Template: Missing"
        )

    def _on_camera_combo_changed(self) -> None:
        data = self.cam_combo.currentData()
        if data is None:
            return
        new_idx = int(data)
        if new_idx != self._camera_index:
            self._camera_index = new_idx
            self.camera_changed.emit(new_idx)
            if self._driver is not None:
                self.start_camera()

    def _detect_cameras(self) -> None:
        self.stop_workers()
        self.scan_cams_btn.setEnabled(False)
        self.scan_cams_btn.setText("...")
        worker = ApiCallWorker(lambda: probe_camera_indices(3), parent=None)
        worker.completed.connect(self._on_cameras_probed)
        self._probe_worker = worker
        worker.start()

    def _on_cameras_probed(self, indices: list[int]) -> None:
        self.scan_cams_btn.setEnabled(True)
        self.scan_cams_btn.setText("Detect")
        self.cam_combo.blockSignals(True)
        self.cam_combo.clear()
        for idx in indices:
            self.cam_combo.addItem(f"Camera {idx}" + (" (Default)" if idx == 0 else ""), idx)
        pos = self.cam_combo.findData(self._camera_index)
        if pos >= 0:
            self.cam_combo.setCurrentIndex(pos)
        else:
            self._camera_index = int(self.cam_combo.currentData() or 0)
            self.camera_changed.emit(self._camera_index)
        self.cam_combo.blockSignals(False)
        if self._driver is not None:
            self.start_camera()

    def _open_history_dialog(self) -> None:
        if self._driver is None:
            return
        dlg = RecentSessionsDialog(
            self.api_client,
            driver_id=int(self._driver["id"]),
            driver_name=str(self._driver.get("full_name") or "Driver"),
            parent=self,
        )
        dlg.exec()

    def _open_profile_dialog(self) -> None:
        if self._driver is None:
            return
        self.stop_workers()
        dlg = ProfileDialog(
            self.api_client,
            self._driver,
            camera_index=self._camera_index,
            parent=self,
        )
        dlg.driver_updated.connect(self._on_profile_updated)
        dlg.exec()
        dlg.stop_workers()
        if self._driver is not None:
            self.start_camera()

    def _on_profile_updated(self, updated_driver: dict[str, Any]) -> None:
        self._apply_driver_header(updated_driver)
        self.driver_updated.emit(updated_driver)

    def start_camera(self) -> None:
        self.stop_workers()
        self._clear_error()
        self._has_live_frame = False
        self.verify_btn.setEnabled(False)
        self.preview.clear()
        self.preview.setText("Initializing camera...")
        self._set_face_badge("INITIALIZING CAMERA...", "warn", scanning=True)

        worker = CheckInCameraWorker(camera_index=self._camera_index, parent=None)
        worker.frame_ready.connect(self._on_frame)
        worker.face_status_changed.connect(self._on_face_status)
        worker.error_occurred.connect(self._on_camera_error)
        self._cam_worker = worker
        worker.start()

    def _on_frame(self, img: QImage) -> None:
        if not self._has_live_frame:
            self._has_live_frame = True
            self.verify_btn.setEnabled(True)
        pix = QPixmap.fromImage(img).scaled(
            self.preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview.setPixmap(pix)

    def _on_face_status(self, status: str) -> None:
        if status == "READY":
            self._set_face_badge("FACE ALIGNED - READY TO VERIFY", "ok", scanning=False)
        elif status == "MULTIPLE_FACES":
            self._set_face_badge("MULTIPLE FACES DETECTED - ONE DRIVER ONLY", "alert", scanning=True)
        else:
            self._set_face_badge("CENTER YOUR FACE IN THE FRAME", "warn", scanning=True)

    def _set_face_badge(self, text: str, level: str, *, scanning: bool) -> None:
        name_map = {
            "ok": "StatusBadgeOk",
            "warn": "StatusBadgeWarn",
            "alert": "StatusBadgeAlert",
        }
        self.face_status_badge.setObjectName(name_map.get(level, "StatusBadgeWarn"))
        self.face_status_badge.style().unpolish(self.face_status_badge)
        self.face_status_badge.style().polish(self.face_status_badge)
        self.face_status_badge.setText(text)
        self.scan_overlay.set_state(scanning, level)

    def _on_camera_error(self, msg: str) -> None:
        self._has_live_frame = False
        self.verify_btn.setEnabled(False)
        self._set_face_badge("CAMERA UNAVAILABLE", "alert", scanning=False)
        self._show_error(msg)

    def _show_error(self, msg: str) -> None:
        self.error_label.setText(msg)
        self.error_label.show()

    def _clear_error(self) -> None:
        self.error_label.clear()
        self.error_label.hide()

    def _handle_verify_and_start(self) -> None:
        if self._driver is None:
            return
        self._clear_error()
        if self._health_clearance_status == "HOLD":
            self._show_error(
                f"Medical Hold active: {self._health_hold_reason or 'Resolve vitals before driving.'}"
            )
            return
        health_payload = self._collect_health_payload()
        if health_payload["diastolic_bp"] >= health_payload["systolic_bp"]:
            self._show_error("Diastolic BP must be lower than Systolic BP.")
            return

        frame = self._cam_worker.get_latest_frame() if self._cam_worker is not None else None
        recent_frames = self._cam_worker.get_recent_frames() if self._cam_worker is not None else []
        self.verify_btn.setEnabled(False)
        self.verify_btn.setText("Verifying Identity...")
        self.scan_overlay.set_state(True, "idle")

        retire_qthread(self._verify_worker, 400)
        worker = PreDriveVerifyWorker(
            api_client=self.api_client,
            driver_id=int(self._driver["id"]),
            frame_bgr=frame,
            recent_frames=recent_frames,
            health_check_id=self._last_health_check_id,
            health_payload=None if self._last_health_check_id is not None else health_payload,
            parent=None,
        )
        worker.finished_result.connect(self._on_verify_finished)
        self._verify_worker = worker
        worker.start()

    def _on_verify_finished(self, res: dict[str, Any]) -> None:
        self.verify_btn.setEnabled(self._has_live_frame)
        self.verify_btn.setText("Verify Face && Start Drive")
        if self._verify_worker is not None:
            retire_qthread(self._verify_worker, 500)
            self._verify_worker = None

        if self._driver is None:
            return

        if isinstance(res.get("health_check"), dict):
            self._on_health_check_evaluated({"ok": True, "data": res["health_check"]})

        if not res.get("ok") or not res.get("data"):
            msg = str(res.get("message") or "Pre-drive identity verification failed.")
            self.scan_overlay.set_state(False, "alert")
            self._show_error(msg)
            return

        self.stop_workers()
        self.session_started.emit(res["data"])

    def _handle_signout(self) -> None:
        self.stop_workers()
        self._driver = None
        self.signed_out.emit()

    def stop_workers(self) -> None:
        self.scan_overlay.stop()
        if self._med_worker is not None:
            retire_qthread(self._med_worker, 800)
            self._med_worker = None
        if self._probe_worker is not None:
            retire_qthread(self._probe_worker, 500)
            self._probe_worker = None
        if self._verify_worker is not None:
            retire_qthread(self._verify_worker, 1200)
            self._verify_worker = None
        if self._cam_worker is not None:
            retire_qthread(self._cam_worker, 2500)
            self._cam_worker = None
