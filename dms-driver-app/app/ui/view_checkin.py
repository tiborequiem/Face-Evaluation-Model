"""Screen 2: Pre-Drive Face Check-In verifying the driver before starting a session."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.api_client import DriverApiClient
from app.config import SFACE_COSINE_THRESHOLD
from app.workers import CheckInCameraWorker, PreDriveVerifyWorker


class CheckInView(QWidget):
    """Pre-drive identity check-in screen guarding Screen 3 (Active Drive)."""

    session_started = Signal(dict)
    signed_out = Signal()

    def __init__(self, api_client: DriverApiClient, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.api_client = api_client
        self._driver: Optional[dict[str, Any]] = None
        self._cam_worker: Optional[CheckInCameraWorker] = None
        self._verify_worker: Optional[PreDriveVerifyWorker] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top Bar
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(20, 12, 20, 12)

        brand = QLabel("DMS // DRIVER CHECK-IN")
        brand.setObjectName("BrandTitle")
        top_layout.addWidget(brand)
        top_layout.addStretch(1)

        self.driver_badge = QLabel("--")
        self.driver_badge.setObjectName("MonoSmall")
        top_layout.addWidget(self.driver_badge)
        top_layout.addSpacing(12)

        signout_btn = QPushButton("Sign Out")
        signout_btn.clicked.connect(self._handle_signout)
        top_layout.addWidget(signout_btn)
        root.addWidget(topbar)

        # Center Check-In Card
        center_wrap = QWidget()
        center_wrap.setObjectName("PageContainer")
        center_layout = QVBoxLayout(center_wrap)
        center_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        center_layout.setContentsMargins(24, 24, 24, 24)

        card = QFrame()
        card.setObjectName("Card")
        card.setFixedWidth(520)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(14)

        title = QLabel("PRE-DRIVE IDENTITY CHECK-IN")
        title.setObjectName("BrandTitle")
        card_layout.addWidget(title)

        desc = QLabel(
            f"Align your face in the frame to verify identity (SFace cosine >= {SFACE_COSINE_THRESHOLD}) before starting telemetry."
        )
        desc.setObjectName("FieldLabel")
        desc.setWordWrap(True)
        card_layout.addWidget(desc)

        self.error_label = QLabel()
        self.error_label.setObjectName("InlineError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        card_layout.addWidget(self.error_label)

        self.preview = QLabel("Initializing camera...")
        self.preview.setObjectName("CameraPreview")
        self.preview.setFixedSize(440, 310)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.preview, alignment=Qt.AlignmentFlag.AlignCenter)

        self.verify_btn = QPushButton("Verify Face & Start Drive")
        self.verify_btn.setObjectName("PrimaryBtn")
        self.verify_btn.clicked.connect(self._handle_verify_and_start)
        card_layout.addWidget(self.verify_btn)

        center_layout.addWidget(card)
        root.addWidget(center_wrap, stretch=1)

    def set_driver(self, driver: dict[str, Any]) -> None:
        self._driver = driver
        lic = driver.get("license_number") or "NO-LICENSE"
        self.driver_badge.setText(f"{driver.get('full_name', '--')}  //  {lic}")
        self._clear_error()
        self.start_camera()

    def start_camera(self) -> None:
        self.stop_workers()
        worker = CheckInCameraWorker(camera_index=0, parent=self)
        worker.frame_ready.connect(self._on_frame)
        worker.error_occurred.connect(self._show_error)
        self._cam_worker = worker
        worker.start()

    def _on_frame(self, img: QImage) -> None:
        pix = QPixmap.fromImage(img).scaled(
            self.preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview.setPixmap(pix)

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
        frame = self._cam_worker.get_latest_frame() if self._cam_worker is not None else None
        self.verify_btn.setEnabled(False)
        self.verify_btn.setText("Verifying Identity...")

        worker = PreDriveVerifyWorker(
            api_client=self.api_client,
            driver_id=int(self._driver["id"]),
            frame_bgr=frame,
            parent=self,
        )
        worker.finished_result.connect(self._on_verify_finished)
        self._verify_worker = worker
        worker.start()

    def _on_verify_finished(self, res: dict[str, Any]) -> None:
        self.verify_btn.setEnabled(True)
        self.verify_btn.setText("Verify Face & Start Drive")
        if self._verify_worker is not None:
            self._verify_worker.wait(1000)
            self._verify_worker = None

        if not res.get("ok") or not res.get("data"):
            msg = res.get("message") or "Pre-drive identity verification failed."
            if "failed" in msg.lower() and "threshold" not in msg.lower():
                msg = f"Identity mismatch - similarity below {SFACE_COSINE_THRESHOLD} threshold. Cannot start session."
            self._show_error(msg)
            return

        self.stop_workers()
        self.session_started.emit(res["data"])

    def _handle_signout(self) -> None:
        self.stop_workers()
        self._driver = None
        self.signed_out.emit()

    def stop_workers(self) -> None:
        if self._verify_worker is not None:
            self._verify_worker.wait(2000)
            self._verify_worker = None
        if self._cam_worker is not None:
            self._cam_worker.stop()
            self._cam_worker.wait(2500)
            self._cam_worker = None
