"""Screen 1: Driver Sign-In & Register Driver with live 5-frame SFace enrollment."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.config import API_BASE_URL
from app.styles import get_theme_tokens
from app.ui.animations import BiometricScanOverlay
from app.ui.avatar_utils import apply_avatar_to_label
from app.ui.icons import make_icon
from app.workers import ApiCallWorker, EnrollmentScanWorker, retire_qthread


class AuthView(QWidget):
    """Dual-mode precision authentication & live 5-frame biometric enrollment view."""

    authenticated = Signal(dict)
    theme_toggle_requested = Signal()

    def __init__(self, api_client: DriverApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self._theme = "light"
        self._enrolled_embedding: Optional[list[float]] = None
        self._profile_image: Optional[str] = None
        self._scan_worker: Optional[EnrollmentScanWorker] = None
        self._api_worker: Optional[ApiCallWorker] = None
        self._employers_worker: Optional[ApiCallWorker] = None
        self._camera_index = 0
        self._pw_visible_login = False
        self._pw_visible_reg = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top utility bar
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(20, 10, 20, 10)

        brand = QLabel("DMS // DRIVER CLIENT")
        brand.setObjectName("BrandTitle")
        top_layout.addWidget(brand)
        top_layout.addStretch(1)

        self.backend_badge = QLabel("API: CHECKING...")
        self.backend_badge.setObjectName("StatusBadgeWarn")
        top_layout.addWidget(self.backend_badge)
        top_layout.addSpacing(8)

        self.theme_btn = QPushButton("Night Mode")
        self.theme_btn.setObjectName("ThemeBtn")
        self.theme_btn.clicked.connect(self.theme_toggle_requested.emit)
        top_layout.addWidget(self.theme_btn)
        root.addWidget(topbar)

        # Scrollable centered workspace
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        center_host = QWidget()
        center_host.setObjectName("PageContainer")
        center_layout = QVBoxLayout(center_host)
        center_layout.setContentsMargins(24, 24, 24, 24)
        center_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.card = QFrame()
        self.card.setObjectName("Card")
        self.card.setMaximumWidth(880)
        self.card.setMinimumWidth(460)
        self.card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(26, 22, 26, 22)
        card_layout.setSpacing(14)

        # Header + segmented mode pills
        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(10)

        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(3)
        title = QLabel("Driver Biometric Access")
        title.setObjectName("HeroHeading")
        sub = QLabel("Authenticate or enroll a live 128-D SFace template to start monitoring.")
        sub.setObjectName("FieldLabel")
        sub.setWordWrap(True)
        hdr_text.addWidget(title)
        hdr_text.addWidget(sub)
        hdr_col.addLayout(hdr_text)

        mode_bar = QHBoxLayout()
        mode_bar.setSpacing(8)
        self.mode_signin_btn = QPushButton("Sign In")
        self.mode_signin_btn.setCheckable(True)
        self.mode_signin_btn.setChecked(True)
        self.mode_signin_btn.clicked.connect(lambda: self._switch_mode(0))

        self.mode_register_btn = QPushButton("Register Driver")
        self.mode_register_btn.setCheckable(True)
        self.mode_register_btn.clicked.connect(lambda: self._switch_mode(1))

        mode_bar.addWidget(self.mode_signin_btn, stretch=1)
        mode_bar.addWidget(self.mode_register_btn, stretch=1)
        hdr_col.addLayout(mode_bar)
        card_layout.addLayout(hdr_col)

        # Sticky error banner (always visible regardless of scroll)
        self.error_label = QLabel()
        self.error_label.setObjectName("InlineError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)

        self.mode_stack = QStackedWidget()
        self.signin_page = self._build_signin_tab()
        self.register_page = self._build_register_tab()
        self.mode_stack.addWidget(self.signin_page)
        self.mode_stack.addWidget(self.register_page)
        card_layout.addWidget(self.mode_stack)

        footer_row = QHBoxLayout()
        footer = QLabel(f"Endpoint: {API_BASE_URL}")
        footer.setObjectName("MonoSmall")
        self.retry_api_btn = QPushButton("Retry API")
        self.retry_api_btn.setObjectName("SimBtn")
        self.retry_api_btn.clicked.connect(self.refresh_employers)
        footer_row.addWidget(footer)
        footer_row.addStretch(1)
        footer_row.addWidget(self.retry_api_btn)
        card_layout.addLayout(footer_row)

        center_layout.addWidget(self.card)
        scroll.setWidget(center_host)
        root.addWidget(scroll, stretch=1)

        self._switch_mode(0)
        self.apply_theme("light")

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = get_theme_tokens(theme)
        self.theme_btn.setText("Daylight Mode" if theme == "dark" else "Night Mode")
        self.theme_btn.setIcon(make_icon("sun" if theme == "dark" else "moon", t["ink"], 14))
        self.login_btn.setIcon(make_icon("shield", t["primary_btn_ink"], 14))
        self.scan_btn.setIcon(make_icon("camera", t["primary_btn_ink"], 14))
        self.refresh_employers_btn.setIcon(make_icon("refresh", t["ink"], 13))
        self._refresh_pw_icons()

    def _refresh_pw_icons(self) -> None:
        t = get_theme_tokens(self._theme)
        self.login_pw_toggle.setIcon(
            make_icon("eye_off" if self._pw_visible_login else "eye", t["ink_sec"], 14)
        )
        self.reg_pw_toggle.setIcon(
            make_icon("eye_off" if self._pw_visible_reg else "eye", t["ink_sec"], 14)
        )

    def _build_signin_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 4)
        layout.setSpacing(12)

        lbl_email = QLabel("DRIVER EMAIL")
        lbl_email.setObjectName("FieldLabel")
        self.login_email = QLineEdit()
        self.login_email.setPlaceholderText("marcus.vance@fleetguard.io")

        lbl_pw = QLabel("PASSWORD")
        lbl_pw.setObjectName("FieldLabel")
        pw_row = QHBoxLayout()
        pw_row.setSpacing(6)
        self.login_password = QLineEdit()
        self.login_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_password.setPlaceholderText("Enter password")
        self.login_password.returnPressed.connect(self._handle_login)
        self.login_email.returnPressed.connect(self.login_password.setFocus)

        self.login_pw_toggle = QPushButton()
        self.login_pw_toggle.setFixedWidth(36)
        self.login_pw_toggle.setToolTip("Show or hide password")
        self.login_pw_toggle.clicked.connect(self._toggle_login_pw)
        pw_row.addWidget(self.login_password, stretch=1)
        pw_row.addWidget(self.login_pw_toggle)

        self.login_btn = QPushButton("Sign In to Driver Client")
        self.login_btn.setObjectName("PrimaryBtn")
        self.login_btn.setMinimumHeight(38)
        self.login_btn.clicked.connect(self._handle_login)

        self.demo_fill_btn = QPushButton("Fill Demo Driver (Marcus Vance)")
        self.demo_fill_btn.clicked.connect(self._fill_demo_driver)

        demo_hint = QLabel(
            "Tip: Demo drivers use synthetic embeddings. Use Register Driver to enroll your live webcam face."
        )
        demo_hint.setObjectName("MonoSmall")
        demo_hint.setWordWrap(True)

        layout.addWidget(lbl_email)
        layout.addWidget(self.login_email)
        layout.addWidget(lbl_pw)
        layout.addLayout(pw_row)
        layout.addSpacing(4)
        layout.addWidget(self.login_btn)
        layout.addWidget(self.demo_fill_btn)
        layout.addWidget(demo_hint)
        return page

    def _build_register_tab(self) -> QWidget:
        page = QWidget()
        cols = QHBoxLayout(page)
        cols.setContentsMargins(0, 6, 0, 4)
        cols.setSpacing(18)

        # Left column: Driver details
        left = QVBoxLayout()
        left.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        c_locale = QLocale.c()

        self.reg_name = QLineEdit()
        self.reg_name.setPlaceholderText("Jordan Hayes")
        self.reg_email = QLineEdit()
        self.reg_email.setPlaceholderText("jordan.hayes@fleet.io")

        pw_wrap = QWidget()
        pw_wrap_l = QHBoxLayout(pw_wrap)
        pw_wrap_l.setContentsMargins(0, 0, 0, 0)
        pw_wrap_l.setSpacing(4)
        self.reg_password = QLineEdit()
        self.reg_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.reg_password.setPlaceholderText("Min 6 characters")
        self.reg_pw_toggle = QPushButton()
        self.reg_pw_toggle.setFixedWidth(34)
        self.reg_pw_toggle.clicked.connect(self._toggle_reg_pw)
        pw_wrap_l.addWidget(self.reg_password, stretch=1)
        pw_wrap_l.addWidget(self.reg_pw_toggle)

        self.reg_age = QSpinBox()
        self.reg_age.setLocale(c_locale)
        self.reg_age.setRange(18, 90)
        self.reg_age.setValue(28)

        self.reg_license = QLineEdit()
        self.reg_license.setPlaceholderText("CDL-A-90412")

        self.reg_exp = QSpinBox()
        self.reg_exp.setLocale(c_locale)
        self.reg_exp.setRange(0, 60)
        self.reg_exp.setValue(3)

        self.reg_employer = QComboBox()
        self.reg_employer.addItem("Open Pool (No Specific Employer)", None)
        self.refresh_employers_btn = QPushButton("Refresh")
        self.refresh_employers_btn.setFixedWidth(92)
        self.refresh_employers_btn.clicked.connect(self.refresh_employers)

        fields = [
            ("FULL NAME", self.reg_name, 0, 0, 1, 2),
            ("EMAIL", self.reg_email, 1, 0, 1, 1),
            ("PASSWORD", pw_wrap, 1, 1, 1, 1),
            ("LICENSE ID", self.reg_license, 2, 0, 1, 2),
            ("AGE (18-90)", self.reg_age, 3, 0, 1, 1),
            ("EXPERIENCE (YRS)", self.reg_exp, 3, 1, 1, 1),
        ]
        for text, widget, row, col, rs, cs in fields:
            box = QVBoxLayout()
            box.setSpacing(3)
            lbl = QLabel(text)
            lbl.setObjectName("FieldLabel")
            box.addWidget(lbl)
            box.addWidget(widget)
            grid.addLayout(box, row, col, rs, cs)

        emp_box = QVBoxLayout()
        emp_box.setSpacing(3)
        emp_lbl = QLabel("EMPLOYER / FLEET")
        emp_lbl.setObjectName("FieldLabel")
        emp_row = QHBoxLayout()
        emp_row.setSpacing(6)
        emp_row.addWidget(self.reg_employer, stretch=1)
        emp_row.addWidget(self.refresh_employers_btn)
        emp_box.addWidget(emp_lbl)
        emp_box.addLayout(emp_row)
        grid.addLayout(emp_box, 4, 0, 1, 2)

        left.addLayout(grid)
        left.addStretch(1)

        self.create_btn = QPushButton("Create Driver Account")
        self.create_btn.setObjectName("PrimaryBtn")
        self.create_btn.setMinimumHeight(38)
        self.create_btn.setEnabled(False)
        self.create_btn.clicked.connect(self._handle_signup)
        left.addWidget(self.create_btn)

        # Right column: Live Biometric Enrollment Stage
        enroll_box = QFrame()
        enroll_box.setObjectName("SubtleSurface")
        enroll_layout = QVBoxLayout(enroll_box)
        enroll_layout.setContentsMargins(14, 12, 14, 12)
        enroll_layout.setSpacing(10)

        enroll_hdr = QHBoxLayout()
        enroll_title = QLabel("LIVE FACE ENROLLMENT (5-FRAME SFACE)")
        enroll_title.setObjectName("SectionHeading")
        self.profile_thumb = QLabel("--")
        self.profile_thumb.setObjectName("ProfileAvatar")
        self.profile_thumb.setFixedSize(44, 44)
        self.profile_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enroll_hdr.addWidget(enroll_title)
        enroll_hdr.addStretch(1)
        enroll_hdr.addWidget(self.profile_thumb)
        enroll_layout.addLayout(enroll_hdr)

        preview_container = QWidget()
        preview_container.setFixedSize(336, 232)
        self.enroll_preview = QLabel("Camera inactive\nClick 'Open Camera & Scan Face'", preview_container)
        self.enroll_preview.setObjectName("CameraPreview")
        self.enroll_preview.setWordWrap(True)
        self.enroll_preview.setGeometry(0, 0, 336, 232)
        self.enroll_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.scan_overlay = BiometricScanOverlay(preview_container)
        self.scan_overlay.setGeometry(0, 0, 336, 232)
        enroll_layout.addWidget(preview_container, alignment=Qt.AlignmentFlag.AlignCenter)

        self.enroll_status = QLabel("FACE NOT ENROLLED (0 / 5 FRAMES)")
        self.enroll_status.setObjectName("StatusBadgeWarn")
        self.enroll_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enroll_layout.addWidget(self.enroll_status)

        cam_btn_row = QHBoxLayout()
        cam_btn_row.setSpacing(6)
        self.scan_btn = QPushButton("Open Camera && Scan Face")
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.clicked.connect(self._start_face_scan)

        self.cancel_scan_btn = QPushButton("Stop")
        self.cancel_scan_btn.setEnabled(False)
        self.cancel_scan_btn.clicked.connect(self._cancel_face_scan)

        self.rescan_btn = QPushButton("Rescan")
        self.rescan_btn.setEnabled(False)
        self.rescan_btn.clicked.connect(self._start_face_scan)

        cam_btn_row.addWidget(self.scan_btn, stretch=1)
        cam_btn_row.addWidget(self.cancel_scan_btn)
        cam_btn_row.addWidget(self.rescan_btn)
        enroll_layout.addLayout(cam_btn_row)

        cols.addLayout(left, stretch=5)
        cols.addWidget(enroll_box, stretch=5)
        return page

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self.refresh_employers()

    def set_camera_index(self, index: int) -> None:
        self._camera_index = int(index)

    def _toggle_login_pw(self) -> None:
        self._pw_visible_login = not self._pw_visible_login
        self.login_password.setEchoMode(
            QLineEdit.EchoMode.Normal if self._pw_visible_login else QLineEdit.EchoMode.Password
        )
        self._refresh_pw_icons()

    def _toggle_reg_pw(self) -> None:
        self._pw_visible_reg = not self._pw_visible_reg
        self.reg_password.setEchoMode(
            QLineEdit.EchoMode.Normal if self._pw_visible_reg else QLineEdit.EchoMode.Password
        )
        self._refresh_pw_icons()

    def _switch_mode(self, idx: int) -> None:
        self._clear_error()
        if idx != 1:
            self._stop_scan_worker()
            self.scan_overlay.set_state(False, "idle")
        self.mode_signin_btn.setChecked(idx == 0)
        self.mode_register_btn.setChecked(idx == 1)
        self.mode_signin_btn.setObjectName("PrimaryBtn" if idx == 0 else "")
        self.mode_register_btn.setObjectName("PrimaryBtn" if idx == 1 else "")
        for btn in (self.mode_signin_btn, self.mode_register_btn):
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        self.card.setMaximumWidth(500 if idx == 0 else 880)
        self.mode_stack.setCurrentIndex(idx)
        # Shrink/fit stack cleanly to active page
        for i in range(self.mode_stack.count()):
            p = self.mode_stack.widget(i)
            p.setSizePolicy(
                QSizePolicy.Policy.Preferred,
                QSizePolicy.Policy.Preferred if i == idx else QSizePolicy.Policy.Ignored,
            )
        self.mode_stack.adjustSize()
        self.card.adjustSize()
        if idx == 1:
            self.refresh_employers()

    def _show_error(self, msg: str) -> None:
        self.error_label.setText(msg)
        self.error_label.show()

    def _clear_error(self) -> None:
        self.error_label.clear()
        self.error_label.hide()

    def _fill_demo_driver(self) -> None:
        self._clear_error()
        self.login_email.setText("marcus.vance@fleetguard.io")
        self.login_password.setText("DriverPass123!")

    def _handle_login(self) -> None:
        self._clear_error()
        email = self.login_email.text().strip()
        password = self.login_password.text()
        if not email or not password:
            self._show_error("Please enter both email and password.")
            return

        self.login_btn.setEnabled(False)
        self.login_btn.setText("Signing In...")
        retire_qthread(self._api_worker, 300)
        worker = ApiCallWorker(lambda: self.api_client.login(email, password), parent=None)
        worker.completed.connect(self._on_login_completed)
        self._api_worker = worker
        worker.start()

    def _on_login_completed(self, res: dict[str, Any]) -> None:
        self.login_btn.setEnabled(True)
        self.login_btn.setText("Sign In to Driver Client")
        if not res.get("ok") or not res.get("data"):
            self._show_error(res.get("message") or "Authentication failed.")
            return

        user = res["data"]
        if str(user.get("role", "")).upper() != "DRIVER":
            self._show_error("Driver account required. Use the Employer Portal.")
            return

        self.stop_workers()
        self.authenticated.emit(user)

    def refresh_employers(self) -> None:
        if self._employers_worker is not None and self._employers_worker.isRunning():
            return
        worker = ApiCallWorker(self.api_client.list_employers, parent=None)
        worker.completed.connect(self._on_employers_loaded)
        self._employers_worker = worker
        worker.start()

    def _on_employers_loaded(self, res: dict[str, Any]) -> None:
        current_val = self.reg_employer.currentData()
        self.reg_employer.blockSignals(True)
        self.reg_employer.clear()
        self.reg_employer.addItem("Open Pool (No Specific Employer)", None)
        if res.get("ok") and isinstance(res.get("data"), list):
            self._set_backend_badge("API: CONNECTED", "ok")
            for emp in res["data"]:
                company = (emp.get("company_name") or "").strip()
                name = (emp.get("full_name") or "").strip()
                email = emp.get("email") or ""
                label = f"{company or name} ({email})"
                if company and name and company.lower() != name.lower():
                    label = f"{company} - {name}"
                self.reg_employer.addItem(label, int(emp["id"]))
        else:
            self._set_backend_badge("API: OFFLINE", "alert")
        if current_val is not None:
            idx = self.reg_employer.findData(current_val)
            if idx >= 0:
                self.reg_employer.setCurrentIndex(idx)
        self.reg_employer.blockSignals(False)

    def _set_backend_badge(self, text: str, level: str) -> None:
        name_map = {
            "ok": "StatusBadgeOk",
            "warn": "StatusBadgeWarn",
            "alert": "StatusBadgeAlert",
        }
        self.backend_badge.setObjectName(name_map.get(level, "StatusBadgeWarn"))
        self.backend_badge.style().unpolish(self.backend_badge)
        self.backend_badge.style().polish(self.backend_badge)
        self.backend_badge.setText(text)

    def _start_face_scan(self) -> None:
        self._clear_error()
        self._stop_scan_worker()
        self._enrolled_embedding = None
        self._profile_image = None
        apply_avatar_to_label(self.profile_thumb, None, self.reg_name.text())
        self.create_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self.cancel_scan_btn.setEnabled(True)
        self.enroll_preview.clear()
        self.enroll_preview.setText("Opening camera & loading biometric models...")
        self.scan_overlay.set_state(True, "idle")
        self._set_enroll_badge("Opening camera & loading YuNet/SFace...", "warn")

        worker = EnrollmentScanWorker(camera_index=self._camera_index, parent=self)
        worker.frame_ready.connect(self._on_scan_frame)
        worker.progress_update.connect(self._set_enroll_badge)
        worker.profile_image_ready.connect(self._on_profile_image_ready)
        worker.enrollment_complete.connect(self._on_enrollment_complete)
        worker.error_occurred.connect(self._on_scan_error)
        self._scan_worker = worker
        worker.start()

    def _cancel_face_scan(self) -> None:
        self._stop_scan_worker()
        self.scan_overlay.set_state(False, "idle")
        self.enroll_preview.clear()
        self.enroll_preview.setText("Scan cancelled\nClick 'Open Camera & Scan Face' to try again")
        self.scan_btn.setEnabled(True)
        self.cancel_scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(self._enrolled_embedding is not None)
        self._set_enroll_badge("SCAN CANCELLED (0 / 5 FRAMES)", "warn")

    def _on_profile_image_ready(self, data_uri: str) -> None:
        self._profile_image = data_uri
        apply_avatar_to_label(self.profile_thumb, data_uri, self.reg_name.text())

    def _on_scan_frame(self, img: QImage) -> None:
        pix = QPixmap.fromImage(img).scaled(
            self.enroll_preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.enroll_preview.setPixmap(pix)

    def _set_enroll_badge(self, text: str, level: str) -> None:
        name_map = {
            "ok": "StatusBadgeOk",
            "warn": "StatusBadgeWarn",
            "alert": "StatusBadgeAlert",
        }
        self.enroll_status.setObjectName(name_map.get(level, "StatusBadgeWarn"))
        self.enroll_status.style().unpolish(self.enroll_status)
        self.enroll_status.style().polish(self.enroll_status)
        self.enroll_status.setText(text)
        self.scan_overlay.set_state(True, level)

    def _on_enrollment_complete(self, embedding: list[float]) -> None:
        self._enrolled_embedding = embedding
        self.scan_overlay.set_state(False, "ok")
        self._set_enroll_badge("FACE ENROLLED (128-D TEMPLATE READY)", "ok")
        self.create_btn.setEnabled(True)
        self.scan_btn.setEnabled(False)
        self.cancel_scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(True)
        self._stop_scan_worker()

    def _on_scan_error(self, msg: str) -> None:
        self._show_error(msg)
        self.scan_overlay.set_state(False, "alert")
        self._set_enroll_badge("SCAN FAILED - RETRY", "alert")
        self.scan_btn.setEnabled(True)
        self.cancel_scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(True)
        self._stop_scan_worker()

    def _handle_signup(self) -> None:
        self._clear_error()
        name = self.reg_name.text().strip()
        email = self.reg_email.text().strip()
        password = self.reg_password.text()
        license_num = self.reg_license.text().strip()
        years_exp = int(self.reg_exp.value())
        employer_id = self.reg_employer.currentData()

        if not name or not email or len(password) < 6:
            self._show_error("Full Name, Email, and Password (min 6 chars) are required.")
            return
        if self._enrolled_embedding is None:
            self._show_error("Please complete the 5-frame live face scan first.")
            return

        emb = list(self._enrolled_embedding)
        prof_img = self._profile_image
        self.create_btn.setEnabled(False)
        self.create_btn.setText("Creating Account...")
        retire_qthread(self._api_worker, 300)
        worker = ApiCallWorker(
            lambda: self.api_client.signup_driver(
                email=email,
                password=password,
                full_name=name,
                license_number=license_num or None,
                years_experience=years_exp,
                face_embedding=emb,
                employer_id=int(employer_id) if employer_id is not None else None,
                profile_image=prof_img,
            ),
            parent=None,
        )
        worker.completed.connect(self._on_signup_completed)
        self._api_worker = worker
        worker.start()

    def _on_signup_completed(self, res: dict[str, Any]) -> None:
        self.create_btn.setEnabled(True)
        self.create_btn.setText("Create Driver Account")
        if not res.get("ok") or not res.get("data"):
            self._show_error(res.get("message") or "Driver registration failed.")
            return

        user = res["data"]
        user["age"] = int(self.reg_age.value())
        self.stop_workers()
        self.authenticated.emit(user)

    def reset_view(self) -> None:
        self.stop_workers()
        self._clear_error()
        self.login_password.clear()
        self.reg_password.clear()
        self._enrolled_embedding = None
        self._profile_image = None
        apply_avatar_to_label(self.profile_thumb, None, "")
        self.scan_overlay.set_state(False, "idle")
        self.enroll_preview.clear()
        self.enroll_preview.setText("Camera inactive\nClick 'Open Camera & Scan Face'")
        self._set_enroll_badge("FACE NOT ENROLLED (0 / 5 FRAMES)", "warn")
        self.scan_overlay.set_state(False, "idle")
        self.create_btn.setEnabled(False)
        self.scan_btn.setEnabled(True)
        self.cancel_scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self._switch_mode(0)

    def _stop_scan_worker(self) -> None:
        if self._scan_worker is not None:
            retire_qthread(self._scan_worker, 2500)
            self._scan_worker = None

    def stop_workers(self) -> None:
        self.scan_overlay.stop()
        self._stop_scan_worker()
        if self._api_worker is not None:
            retire_qthread(self._api_worker, 1200)
            self._api_worker = None
        if self._employers_worker is not None:
            retire_qthread(self._employers_worker, 1200)
            self._employers_worker = None
