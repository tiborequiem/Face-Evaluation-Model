"""Shared helpers for decoding base64 profile portraits and rendering QLabel avatars."""

from __future__ import annotations

import base64
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel


def pixmap_from_data_uri(data_uri: Optional[str]) -> Optional[QPixmap]:
    """Decode a data:image/*;base64,... string into a QPixmap, or return None."""
    if not data_uri:
        return None
    raw = data_uri.strip()
    if raw.startswith("data:"):
        _, sep, body = raw.partition(",")
        if not sep:
            return None
        raw = body
    try:
        img_bytes = base64.b64decode(raw, validate=True)
    except Exception:
        return None
    pix = QPixmap()
    if not pix.loadFromData(img_bytes):
        return None
    return pix


def initials_for_name(full_name: str) -> str:
    parts = [p for p in (full_name or "").strip().split() if p]
    if not parts:
        return "DR"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def apply_avatar_to_label(
    label: QLabel,
    profile_image: Optional[str],
    full_name: str = "",
) -> None:
    """Render either the driver's registered face portrait or crisp initials on a QLabel."""
    pix = pixmap_from_data_uri(profile_image)
    if pix is not None and not pix.isNull():
        scaled = pix.scaled(
            label.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        label.setPixmap(scaled)
        label.setText("")
    else:
        label.setPixmap(QPixmap())
        label.setText(initials_for_name(full_name))
