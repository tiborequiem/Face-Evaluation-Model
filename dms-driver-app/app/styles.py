"""Stark light-mode Swiss Technical / Braun Functionalist Qt stylesheet (QSS)."""

STARK_LIGHT_QSS = """
* {
    font-family: "IBM Plex Sans", "Inter", "Segoe UI", "DejaVu Sans", sans-serif;
    color: #111111;
}

QMainWindow, QDialog, QWidget#RootCanvas, QWidget#PageContainer {
    background-color: #F5F5F2;
    color: #111111;
}

QFrame#Card, QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #D4D4CE;
    border-radius: 2px;
}

QFrame#TopBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #111111;
}

QFrame#SubtleSurface {
    background-color: #ECECE8;
    border: 1px solid #D4D4CE;
    border-radius: 2px;
}

QLabel#BrandTitle {
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 1px;
    color: #111111;
}

QLabel#SectionHeading {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
    color: #52524E;
}

QLabel#MonoValue {
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 18px;
    font-weight: 700;
    color: #111111;
}

QLabel#MonoSmall {
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 12px;
    color: #52524E;
}

QLabel#FieldLabel {
    font-size: 11px;
    font-weight: 600;
    color: #52524E;
}

QLabel#InlineError {
    background-color: #FEF2F2;
    border: 1px solid #DC2626;
    border-left: 4px solid #DC2626;
    border-radius: 2px;
    color: #991B1B;
    padding: 8px 10px;
    font-size: 12px;
}

QLabel#StatusBadgeOk {
    background-color: #F0FDF4;
    border: 1px solid #15803D;
    border-radius: 2px;
    color: #15803D;
    padding: 6px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}

QLabel#StatusBadgeWarn {
    background-color: #FFFBEB;
    border: 1px solid #D97706;
    border-radius: 2px;
    color: #B45309;
    padding: 6px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}

QLabel#StatusBadgeAlert {
    background-color: #FEF2F2;
    border: 1px solid #DC2626;
    border-radius: 2px;
    color: #DC2626;
    padding: 6px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}

QLabel#CameraPreview {
    background-color: #ECECE8;
    border: 1px solid #D4D4CE;
    border-radius: 2px;
    color: #52524E;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 12px;
}

QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #FFFFFF;
    border: 1px solid #D4D4CE;
    border-radius: 2px;
    padding: 6px 8px;
    font-size: 13px;
    color: #111111;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #111111;
}

QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #D4D4CE;
    border-radius: 2px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 600;
    color: #111111;
}

QPushButton:hover {
    background-color: #ECECE8;
    border-color: #111111;
}

QPushButton:disabled {
    background-color: #ECECE8;
    color: #82827C;
    border-color: #D4D4CE;
}

QPushButton#PrimaryBtn {
    background-color: #111111;
    border: 1px solid #111111;
    color: #FFFFFF;
}

QPushButton#PrimaryBtn:hover {
    background-color: #2B2B29;
}

QPushButton#PrimaryBtn:disabled {
    background-color: #A8A8A2;
    border-color: #A8A8A2;
    color: #FFFFFF;
}

QPushButton#DangerBtn {
    background-color: #DC2626;
    border: 1px solid #DC2626;
    color: #FFFFFF;
}

QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}

QPushButton#SimBtn {
    padding: 4px 8px;
    font-size: 11px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
}

QTabWidget::pane {
    border: 1px solid #D4D4CE;
    border-top: 1px solid #111111;
    background-color: #FFFFFF;
    border-radius: 2px;
}

QTabBar::tab {
    background-color: #ECECE8;
    border: 1px solid #D4D4CE;
    border-bottom: none;
    border-radius: 2px;
    padding: 7px 16px;
    margin-right: 4px;
    font-size: 11px;
    font-weight: 700;
    color: #52524E;
}

QTabBar::tab:selected {
    background-color: #FFFFFF;
    border-color: #111111;
    color: #111111;
}

QCheckBox {
    font-size: 12px;
    color: #111111;
    spacing: 6px;
}
"""
