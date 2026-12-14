"""Main window controller managing Auth -> Check-In -> Active Drive transitions & theme."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMainWindow

from app.api_client import DriverApiClient
from app.styles import build_palette, build_qss
from app.ui.animations import AnimatedStackedWidget
from app.ui.view_auth import AuthView
from app.ui.view_checkin import CheckInView
from app.ui.view_drive import DriveView
from app.workers import wait_for_background_threads


class MainWindow(QMainWindow):
    """Animated stacked window managing camera, audio, theme, and worker lifecycles."""

    def __init__(self, api_client: Optional[DriverApiClient] = None) -> None:
        super().__init__()
        self.api_client = api_client or DriverApiClient()
        self._driver: Optional[dict[str, Any]] = None
        self._theme: str = "light"

        self.setWindowTitle("DMS // Driver Client")
        self.resize(1160, 790)
        self.setMinimumSize(960, 680)

        self.stack = AnimatedStackedWidget()
        self.stack.setObjectName("RootCanvas")
        self.setCentralWidget(self.stack)

        self.auth_view = AuthView(self.api_client, parent=self)
        self.checkin_view = CheckInView(self.api_client, parent=self)
        self.drive_view = DriveView(self.api_client, parent=self)

        self.stack.addWidget(self.auth_view)
        self.stack.addWidget(self.checkin_view)
        self.stack.addWidget(self.drive_view)

        self.auth_view.authenticated.connect(self._on_authenticated)
        self.auth_view.theme_toggle_requested.connect(self.toggle_theme)
        self.checkin_view.session_started.connect(self._on_session_started)
        self.checkin_view.driver_updated.connect(self._on_driver_updated)
        self.checkin_view.signed_out.connect(self._on_signed_out)
        self.checkin_view.theme_toggle_requested.connect(self.toggle_theme)
        self.checkin_view.camera_changed.connect(self._on_camera_changed)
        self.drive_view.session_ended.connect(self._on_session_ended)
        self.drive_view.theme_toggle_requested.connect(self.toggle_theme)

        self.stack.setCurrentWidget(self.auth_view)

    def toggle_theme(self) -> None:
        self._theme = "dark" if self._theme == "light" else "light"
        app = QApplication.instance()
        if app is not None:
            app.setPalette(build_palette(self._theme))
            app.setStyleSheet(build_qss(self._theme))
        self.auth_view.apply_theme(self._theme)
        self.checkin_view.apply_theme(self._theme)
        self.drive_view.apply_theme(self._theme)

    def _on_camera_changed(self, idx: int) -> None:
        self.auth_view.set_camera_index(idx)
        self.drive_view.set_camera_index(idx)

    def _on_authenticated(self, driver: dict[str, Any]) -> None:
        self._driver = driver
        self.checkin_view.set_driver(driver)
        self.stack.setCurrentWidgetAnimated(self.checkin_view)

    def _on_driver_updated(self, driver: dict[str, Any]) -> None:
        self._driver = driver

    def _on_session_started(self, session_data: dict[str, Any]) -> None:
        if self._driver is None:
            return
        self.drive_view.start_session(
            self._driver,
            session_data,
            sensor_mode=self.checkin_view.get_sensor_mode(),
        )
        self.stack.setCurrentWidgetAnimated(self.drive_view)

    def _on_session_ended(self) -> None:
        if self._driver is None:
            self._on_signed_out()
            return
        self.checkin_view.set_driver(self._driver)
        self.stack.setCurrentWidgetAnimated(self.checkin_view)

    def _on_signed_out(self) -> None:
        self._driver = None
        self.checkin_view.stop_workers()
        self.drive_view.finalize_active_session()
        self.auth_view.reset_view()
        self.stack.setCurrentWidgetAnimated(self.auth_view)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.auth_view.stop_workers()
        self.checkin_view.stop_workers()
        self.drive_view.cleanup_for_close()
        wait_for_background_threads(1500)
        super().closeEvent(event)
