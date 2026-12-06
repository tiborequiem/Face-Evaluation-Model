"""Screen 1: Driver Sign-In & Register Driver with mandatory live 5-frame SFace enrollment."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.config import API_BASE_URL
from app.workers import EnrollmentScanWorker


class AuthView(QWidget):
    """Centered stark-light authentication & face enrollment card."""

    authenticated = Signal(dict)

    def __init__(self, api_client: DriverApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self._enrolled_embedding: Optional[list[float]] = None
        self._scan_worker: Optional[EnrollmentScanWorker] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMaximumWidth(560)
        scroll.setMinimumWidth(460)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 20)
        card_layout.setSpacing(14)

        brand = QLabel("DMS // DRIVER CLIENT")
        brand.setObjectName("BrandTitle")
        card_layout.addWidget(brand)

        sub = QLabel("Biometric Driver Authentication & Verified Telemetry Client")
        sub.setObjectName("FieldLabel")
        card_layout.addWidget(sub)

        self.error_label = QLabel()
        self.error_label.setObjectName("InlineError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_signin_tab(), "Sign In")
        self.tabs.addTab(self._build_register_tab(), "Register Driver")
        self.tabs.currentChanged.connect(lambda _: self._clear_error())
        card_layout.addWidget(self.tabs)

        footer = QLabel(f"API Endpoint: {API_BASE_URL}")
        footer.setObjectName("MonoSmall")
        card_layout.addWidget(footer)

        scroll.setWidget(card)
        outer.addWidget(scroll)

    def _build_signin_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(10)

        lbl_email = QLabel("DRIVER EMAIL")
        lbl_email.setObjectName("FieldLabel")
        self.login_email = QLineEdit()
        self.login_email.setPlaceholderText("marcus.vance@fleetguard.io")

        lbl_pw = QLabel("PASSWORD")
        lbl_pw.setObjectName("FieldLabel")
        self.login_password = QLineEdit()
        self.login_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_password.setPlaceholderText("Enter password")
        self.login_password.returnPressed.connect(self._handle_login)

        self.login_btn = QPushButton("Sign In to Driver Client")
        self.login_btn.setObjectName("PrimaryBtn")
        self.login_btn.clicked.connect(self._handle_login)

        self.demo_fill_btn = QPushButton("Fill Demo Driver (Marcus Vance)")
        self.demo_fill_btn.clicked.connect(self._fill_demo_driver)

        layout.addWidget(lbl_email)
        layout.addWidget(self.login_email)
        layout.addWidget(lbl_pw)
        layout.addWidget(self.login_password)
        layout.addSpacing(6)
        layout.addWidget(self.login_btn)
        layout.addWidget(self.demo_fill_btn)
        layout.addStretch(1)
        return tab

    def _build_register_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        self.reg_name = QLineEdit()
        self.reg_name.setPlaceholderText("Jordan Hayes")
        self.reg_email = QLineEdit()
        self.reg_email.setPlaceholderText("jordan.hayes@fleet.io")
        self.reg_password = QLineEdit()
        self.reg_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.reg_password.setPlaceholderText("Min 6 characters")

        self.reg_age = QSpinBox()
        self.reg_age.setRange(18, 90)
        self.reg_age.setValue(28)

        self.reg_license = QLineEdit()
        self.reg_license.setPlaceholderText("CDL-A-90412")

        self.reg_exp = QSpinBox()
        self.reg_exp.setRange(0, 60)
        self.reg_exp.setValue(3)

        fields = [
            ("FULL NAME", self.reg_name, 0, 0, 1, 2),
            ("EMAIL", self.reg_email, 1, 0, 1, 1),
            ("PASSWORD", self.reg_password, 1, 1, 1, 1),
            ("LICENSE ID", self.reg_license, 2, 0, 1, 1),
            ("AGE (18-90)", self.reg_age, 2, 1, 1, 1),
            ("EXPERIENCE (YRS)", self.reg_exp, 3, 0, 1, 2),
        ]
        for text, widget, row, col, rs, cs in fields:
            box = QVBoxLayout()
            box.setSpacing(3)
            lbl = QLabel(text)
            lbl.setObjectName("FieldLabel")
            box.addWidget(lbl)
            box.addWidget(widget)
            grid.addLayout(box, row, col, rs, cs)

        layout.addLayout(grid)

        # Embedded Live Face Enrollment Box
        enroll_box = QFrame()
        enroll_box.setObjectName("SubtleSurface")
        enroll_layout = QVBoxLayout(enroll_box)
        enroll_layout.setContentsMargins(12, 10, 12, 10)
        enroll_layout.setSpacing(8)

        enroll_title = QLabel("LIVE FACE ENROLLMENT (MANDATORY 128-D SFACE TEMPLATE)")
        enroll_title.setObjectName("SectionHeading")
        enroll_layout.addWidget(enroll_title)

        self.enroll_preview = QLabel("Camera inactive - click Open Camera & Scan Face")
        self.enroll_preview.setObjectName("CameraPreview")
        self.enroll_preview.setFixedSize(320, 240)
        self.enroll_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enroll_layout.addWidget(self.enroll_preview, alignment=Qt.AlignmentFlag.AlignCenter)

        self.enroll_status = QLabel("FACE NOT ENROLLED (0 / 5 FRAMES)")
        self.enroll_status.setObjectName("StatusBadgeWarn")
        self.enroll_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enroll_layout.addWidget(self.enroll_status)

        cam_btn_row = QHBoxLayout()
        self.scan_btn = QPushButton("Open Camera & Scan Face")
        self.scan_btn.setObjectName("PrimaryBtn")
        self.scan_btn.clicked.connect(self._start_face_scan)

        self.rescan_btn = QPushButton("Rescan Face")
        self.rescan_btn.setEnabled(False)
        self.rescan_btn.clicked.connect(self._start_face_scan)

        cam_btn_row.addWidget(self.scan_btn)
        cam_btn_row.addWidget(self.rescan_btn)
        enroll_layout.addLayout(cam_btn_row)
        layout.addWidget(enroll_box)

        self.create_btn = QPushButton("Create Driver Account")
        self.create_btn.setObjectName("PrimaryBtn")
        self.create_btn.setEnabled(False)
        self.create_btn.clicked.connect(self._handle_signup)
        layout.addWidget(self.create_btn)

        return tab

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
        res = self.api_client.login(email, password)
        self.login_btn.setEnabled(True)

        if not res.get("ok") or not res.get("data"):
            self._show_error(res.get("message") or "Authentication failed.")
            return

        user = res["data"]
        if str(user.get("role", "")).upper() != "DRIVER":
            self._show_error("Driver account required. Use the Employer Portal.")
            return

        self.stop_workers()
        self.authenticated.emit(user)

    def _start_face_scan(self) -> None:
        self._clear_error()
        self.stop_workers()
        self._enrolled_embedding = None
        self.create_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self._set_enroll_badge("Opening camera & loading YuNet/SFace...", "warn")

        worker = EnrollmentScanWorker(camera_index=0, parent=self)
        worker.frame_ready.connect(self._on_scan_frame)
        worker.progress_update.connect(self._set_enroll_badge)
        worker.enrollment_complete.connect(self._on_enrollment_complete)
        worker.error_occurred.connect(self._on_scan_error)
        self._scan_worker = worker
        worker.start()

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

    def _on_enrollment_complete(self, embedding: list[float]) -> None:
        self._enrolled_embedding = embedding
        self._set_enroll_badge("FACE ENROLLED (128-D TEMPLATE READY)", "ok")
        self.create_btn.setEnabled(True)
        self.scan_btn.setEnabled(False)
        self.rescan_btn.setEnabled(True)
        self.stop_workers()

    def _on_scan_error(self, msg: str) -> None:
        self._show_error(msg)
        self._set_enroll_badge("SCAN FAILED - RETRY", "alert")
        self.scan_btn.setEnabled(True)
        self.rescan_btn.setEnabled(True)
        self.stop_workers()

    def _handle_signup(self) -> None:
        self._clear_error()
        name = self.reg_name.text().strip()
        email = self.reg_email.text().strip()
        password = self.reg_password.text()
        license_num = self.reg_license.text().strip()
        years_exp = int(self.reg_exp.value())

        if not name or not email or len(password) < 6:
            self._show_error("Full Name, Email, and Password (min 6 chars) are required.")
            return
        if self._enrolled_embedding is None:
            self._show_error("Please complete the 5-frame live face scan first.")
            return

        self.create_btn.setEnabled(False)
        res = self.api_client.signup_driver(
            email=email,
            password=password,
            full_name=name,
            license_number=license_num or None,
            years_experience=years_exp,
            face_embedding=self._enrolled_embedding,
        )
        self.create_btn.setEnabled(True)

        if not res.get("ok") or not res.get("data"):
            self._show_error(res.get("message") or "Driver registration failed.")
            return

        user = res["data"]
        user["age"] = int(self.reg_age.value())
        self.stop_workers()
        self.authenticated.emit(user)

    def stop_workers(self) -> None:
        if self._scan_worker is not None:
            self._scan_worker.stop()
            self._scan_worker.wait(2500)
            self._scan_worker = None
