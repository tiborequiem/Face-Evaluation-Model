"""Dual-mode Precision Cockpit Qt stylesheets (Daylight Light & Night Cockpit Dark)."""

from __future__ import annotations

from typing import Dict

from PySide6.QtGui import QColor, QPalette

from app.config import ASSETS_DIR

THEME_TOKENS: Dict[str, Dict[str, str]] = {
    "light": {
        "name": "light",
        "bg_canvas": "#F2F4F8",
        "bg_surface": "#FFFFFF",
        "bg_subtle": "#EAEEF4",
        "bg_hover": "#E2E8F0",
        "bg_viewport": "#0B111A",
        "border": "#D5DCE6",
        "border_strong": "#1E293B",
        "ink": "#0F172A",
        "ink_sec": "#475569",
        "ink_muted": "#64748B",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "accent_ink": "#FFFFFF",
        "accent_soft": "#EFF6FF",
        "primary_btn": "#0F172A",
        "primary_btn_hover": "#1E293B",
        "primary_btn_ink": "#FFFFFF",
        "ok": "#15803D",
        "ok_bg": "#F0FDF4",
        "ok_border": "#86EFAC",
        "warn": "#B45309",
        "warn_bg": "#FFFBEB",
        "warn_border": "#FCD34D",
        "alert": "#DC2626",
        "alert_hover": "#B91C1C",
        "alert_bg": "#FEF2F2",
        "alert_border": "#FCA5A5",
        "scrollbar_track": "#EAEEF4",
        "scrollbar_thumb": "#C2CCD9",
    },
    "dark": {
        "name": "dark",
        "bg_canvas": "#0B1017",
        "bg_surface": "#121923",
        "bg_subtle": "#1A2332",
        "bg_hover": "#233044",
        "bg_viewport": "#06090E",
        "border": "#243144",
        "border_strong": "#94A3B8",
        "ink": "#F1F5F9",
        "ink_sec": "#CBD5E1",
        "ink_muted": "#94A3B8",
        "accent": "#3B82F6",
        "accent_hover": "#60A5FA",
        "accent_ink": "#FFFFFF",
        "accent_soft": "#172554",
        "primary_btn": "#2563EB",
        "primary_btn_hover": "#3B82F6",
        "primary_btn_ink": "#FFFFFF",
        "ok": "#4ADE80",
        "ok_bg": "#0B291A",
        "ok_border": "#166534",
        "warn": "#FBBF24",
        "warn_bg": "#2B1F09",
        "warn_border": "#92400E",
        "alert": "#F87171",
        "alert_hover": "#DC2626",
        "alert_bg": "#2E1014",
        "alert_border": "#991B1B",
        "scrollbar_track": "#121923",
        "scrollbar_thumb": "#334155",
    },
}


def get_theme_tokens(theme: str = "light") -> Dict[str, str]:
    return THEME_TOKENS["dark" if theme == "dark" else "light"]


def build_palette(theme: str = "light") -> QPalette:
    """Build a matching QPalette so native Qt arrows/spinbox glyphs stay crisp in both modes."""
    t = get_theme_tokens(theme)
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(t["bg_canvas"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(t["ink"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(t["bg_surface"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(t["bg_subtle"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(t["ink"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(t["bg_surface"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(t["ink"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(t["accent"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(t["accent_ink"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["ink_muted"]))
    return pal


def build_qss(theme: str = "light") -> str:
    t = get_theme_tokens(theme)
    suffix = "dark" if theme == "dark" else "light"
    icons_dir = ASSETS_DIR / "icons"
    up_svg = (icons_dir / f"chevron_up_{suffix}.svg").as_posix()
    down_svg = (icons_dir / f"chevron_down_{suffix}.svg").as_posix()
    return f"""
* {{
    font-family: "IBM Plex Sans", "Inter", "Segoe UI", "DejaVu Sans", sans-serif;
    color: {t["ink"]};
}}

QMainWindow, QDialog, QWidget#RootCanvas, QWidget#PageContainer, QScrollArea, QWidget#ScrollContent {{
    background-color: {t["bg_canvas"]};
    color: {t["ink"]};
}}

QScrollArea {{
    border: none;
}}

QFrame#Card, QGroupBox {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}

QFrame#TopBar {{
    background-color: {t["bg_surface"]};
    border-bottom: 1px solid {t["border"]};
}}

QFrame#SubtleSurface {{
    background-color: {t["bg_subtle"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
}}

QFrame#ViewportFrame {{
    background-color: {t["bg_viewport"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
}}

QLabel {{
    background-color: transparent;
}}

QLabel#BrandTitle {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.8px;
    color: {t["ink"]};
}}

QLabel#HeroHeading {{
    font-size: 19px;
    font-weight: 700;
    color: {t["ink"]};
}}

QLabel#SectionHeading {{
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.9px;
    color: {t["ink_sec"]};
}}

QLabel#MonoValue {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 18px;
    font-weight: 700;
    color: {t["ink"]};
}}

QLabel#DriveStatValue {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 22px;
    font-weight: 700;
    color: {t["ink"]};
}}

QLabel#DrivePoseValue {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 15px;
    font-weight: 700;
    color: {t["ink"]};
}}

QLabel#DriveStatMono {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 12px;
    font-weight: 600;
    color: {t["ink"]};
}}

QLabel#MonoSmall {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    color: {t["ink_sec"]};
}}

QLabel#FieldLabel {{
    font-size: 11px;
    font-weight: 600;
    color: {t["ink_sec"]};
}}

QLabel#InlineError {{
    background-color: {t["alert_bg"]};
    border: 1px solid {t["alert_border"]};
    border-radius: 8px;
    color: {t["alert"]};
    padding: 9px 12px;
    font-size: 12px;
    font-weight: 600;
}}

QLabel#InlineInfo {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent"]};
    border-radius: 8px;
    color: {t["accent"]};
    padding: 9px 12px;
    font-size: 12px;
    font-weight: 600;
}}

QLabel#StatusBadgeOk {{
    background-color: {t["ok_bg"]};
    border: 1px solid {t["ok_border"]};
    border-radius: 6px;
    color: {t["ok"]};
    padding: 4px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#StatusBadgeWarn {{
    background-color: {t["warn_bg"]};
    border: 1px solid {t["warn_border"]};
    border-radius: 6px;
    color: {t["warn"]};
    padding: 4px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#StatusBadgeAlert {{
    background-color: {t["alert_bg"]};
    border: 1px solid {t["alert_border"]};
    border-radius: 6px;
    color: {t["alert"]};
    padding: 4px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#CameraPreview {{
    background-color: {t["bg_viewport"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    color: #CBD5E1;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 12px;
    padding: 8px;
}}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    border-radius: 7px;
    padding: 6px 10px;
    min-height: 22px;
    font-size: 13px;
    color: {t["ink"]};
}}

QDoubleSpinBox#DriveEarSpin {{
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 14px;
    font-weight: 700;
    min-height: 28px;
    padding: 4px 8px;
}}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1.5px solid {t["accent"]};
}}

QLineEdit::placeholder {{
    color: {t["ink_muted"]};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    width: 24px;
}}

QComboBox::down-arrow {{
    image: url("{down_svg}");
    width: 12px;
    height: 12px;
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 20px;
    border-left: 1px solid {t["border"]};
    border-bottom: 1px solid {t["border"]};
    border-top-right-radius: 7px;
    background-color: {t["bg_subtle"]};
}}

QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 20px;
    border-left: 1px solid {t["border"]};
    border-bottom-right-radius: 7px;
    background-color: {t["bg_subtle"]};
}}

QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background-color: {t["bg_hover"]};
}}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{up_svg}");
    width: 10px;
    height: 10px;
}}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{down_svg}");
    width: 10px;
    height: 10px;
}}

QComboBox QAbstractItemView {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    selection-background-color: {t["bg_subtle"]};
    selection-color: {t["ink"]};
}}

QLabel#ProfileAvatar {{
    background-color: {t["bg_subtle"]};
    border: 1.5px solid {t["border_strong"]};
    border-radius: 8px;
    color: {t["ink"]};
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-weight: 700;
}}

QLabel#EmployerPill {{
    background-color: {t["bg_subtle"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 4px 10px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 600;
    color: {t["ink"]};
}}

QPushButton {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    border-radius: 7px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 600;
    color: {t["ink"]};
}}

QPushButton:hover {{
    background-color: {t["bg_subtle"]};
    border-color: {t["border_strong"]};
}}

QPushButton:pressed {{
    background-color: {t["bg_hover"]};
}}

QPushButton:disabled {{
    background-color: {t["bg_subtle"]};
    color: {t["ink_muted"]};
    border-color: {t["border"]};
}}

QPushButton#PrimaryBtn {{
    background-color: {t["primary_btn"]};
    border: 1px solid {t["primary_btn"]};
    color: {t["primary_btn_ink"]};
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {t["primary_btn_hover"]};
}}

QPushButton#PrimaryBtn:disabled {{
    background-color: {t["bg_subtle"]};
    border-color: {t["border"]};
    color: {t["ink_muted"]};
}}

QPushButton#AccentBtn {{
    background-color: {t["accent"]};
    border: 1px solid {t["accent"]};
    color: {t["accent_ink"]};
}}

QPushButton#AccentBtn:hover {{
    background-color: {t["accent_hover"]};
}}

QPushButton#DangerBtn {{
    background-color: #DC2626;
    border: 1px solid #DC2626;
    color: #FFFFFF;
}}

QPushButton#DangerBtn:hover {{
    background-color: #B91C1C;
}}

QPushButton#SimBtn {{
    padding: 5px 9px;
    font-size: 11px;
    font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace;
}}

QPushButton#SimBtn:checked {{
    background-color: {t["accent_soft"]};
    border: 1px solid {t["accent"]};
    color: {t["accent"]};
}}

QPushButton#ThemeBtn {{
    padding: 5px 10px;
    font-size: 11px;
}}

QTabWidget::pane {{
    border: 1px solid {t["border"]};
    background-color: {t["bg_surface"]};
    border-radius: 8px;
}}

QTabBar::tab {{
    background-color: {t["bg_subtle"]};
    border: 1px solid {t["border"]};
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    padding: 8px 16px;
    margin-right: 4px;
    font-size: 12px;
    font-weight: 600;
    color: {t["ink_sec"]};
}}

QTabBar::tab:selected {{
    background-color: {t["bg_surface"]};
    border-color: {t["border"]};
    color: {t["ink"]};
}}

QCheckBox {{
    font-size: 12px;
    color: {t["ink"]};
    spacing: 6px;
}}

QTableWidget {{
    background-color: {t["bg_surface"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    gridline-color: {t["border"]};
    font-size: 12px;
}}

QHeaderView::section {{
    background-color: {t["bg_subtle"]};
    color: {t["ink_sec"]};
    border: none;
    border-bottom: 1px solid {t["border"]};
    padding: 6px 8px;
    font-size: 10px;
    font-weight: 700;
}}

QScrollBar:vertical {{
    background: {t["scrollbar_track"]};
    width: 8px;
    margin: 2px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical {{
    background: {t["scrollbar_thumb"]};
    min-height: 24px;
    border-radius: 4px;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


STARK_LIGHT_QSS = build_qss("light")
