"""Main window controller managing Auth -> Check-In -> Active Drive transitions."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMainWindow, QStackedWidget

from app.api_client import DriverApiClient
from app.ui.view_auth import AuthView
from app.ui.view_checkin import CheckInView
from app.ui.view_drive import DriveView


class MainWindow(QMainWindow):
    """QStackedWidget window cleanly managing camera & worker lifecycles across screens."""

    def __init__(self, api_client: Optional[DriverApiClient] = None) -> None:
        super().__init__()
        self.api_client = api_client or DriverApiClient()
        self._driver: Optional[dict[str, Any]] = None

        self.setWindowTitle("DMS // Driver Client")
        self.resize(1120, 760)
        self.setMinimumSize(960, 680)

        self.stack = QStackedWidget()
        self.stack.setObjectName("RootCanvas")
        self.setCentralWidget(self.stack)

        self.auth_view = AuthView(self.api_client, parent=self)
        self.checkin_view = CheckInView(self.api_client, parent=self)
        self.drive_view = DriveView(self.api_client, parent=self)

        self.stack.addWidget(self.auth_view)
        self.stack.addWidget(self.checkin_view)
        self.stack.addWidget(self.drive_view)

        self.auth_view.authenticated.connect(self._on_authenticated)
        self.checkin_view.session_started.connect(self._on_session_started)
        self.checkin_view.signed_out.connect(self._on_signed_out)
        self.drive_view.session_ended.connect(self._on_session_ended)

        self.stack.setCurrentWidget(self.auth_view)

    def _on_authenticated(self, driver: dict[str, Any]) -> None:
        self._driver = driver
        self.checkin_view.set_driver(driver)
        self.stack.setCurrentWidget(self.checkin_view)

    def _on_session_started(self, session_data: dict[str, Any]) -> None:
        if self._driver is None:
            return
        self.drive_view.start_session(self._driver, session_data)
        self.stack.setCurrentWidget(self.drive_view)

    def _on_session_ended(self) -> None:
        if self._driver is None:
            self._on_signed_out()
            return
        self.checkin_view.set_driver(self._driver)
        self.stack.setCurrentWidget(self.checkin_view)

    def _on_signed_out(self) -> None:
        self._driver = None
        self.auth_view.stop_workers()
        self.checkin_view.stop_workers()
        self.drive_view.stop_workers()
        self.stack.setCurrentWidget(self.auth_view)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.auth_view.stop_workers()
        self.checkin_view.stop_workers()
        self.drive_view.stop_workers()
        super().closeEvent(event)
