"""Entry point for the PySide6 DMS Driver Desktop Client."""

from __future__ import annotations

import os
from pathlib import Path
import sys

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))


def _sanitize_qt_plugin_env() -> None:
    """Prevent OpenCV's bundled Qt plugin dir (if present) from conflicting with PySide6."""
    for var in ("QT_QPA_PLATFORM_PLUGIN_PATH", "QT_PLUGIN_PATH"):
        val = os.environ.get(var, "")
        if "cv2" in val:
            os.environ.pop(var, None)


def main() -> int:
    _sanitize_qt_plugin_env()
    from PySide6.QtWidgets import QApplication

    from app.styles import STARK_LIGHT_QSS
    from app.ui.main_window import MainWindow

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("DMS Driver Client")
    qt_app.setStyleSheet(STARK_LIGHT_QSS)

    window = MainWindow()
    window.show()
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
