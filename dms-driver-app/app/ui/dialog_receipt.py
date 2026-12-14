"""Post-Drive Receipt modal with animated Safety Score ring gauge."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.animations import SafetyScoreRingWidget


def _format_duration(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    hrs = secs // 3600
    mins = (secs % 3600) // 60
    rem = secs % 60
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


class PostDriveReceiptDialog(QDialog):
    """Post-Drive Receipt modal with animated score ring and finalized session telemetry."""

    def __init__(
        self,
        summary: dict[str, Any],
        theme: str = "light",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("DMS // POST-DRIVE RECEIPT")
        self.setModal(True)
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(14)

        header = QLabel("Session Completed")
        header.setObjectName("HeroHeading")
        root.addWidget(header)

        sub = QLabel(
            "Telemetry and biometric verification records have been finalized and published to the Employer Portal."
        )
        sub.setObjectName("FieldLabel")
        sub.setWordWrap(True)
        root.addWidget(sub)

        score = summary.get("safety_score")
        grade = str(summary.get("grade") or "--")
        tier = str(summary.get("risk_tier") or "--")

        card = QFrame()
        card.setObjectName("Card")
        card_row = QHBoxLayout(card)
        card_row.setContentsMargins(18, 18, 18, 18)
        card_row.setSpacing(18)

        ring_col = QVBoxLayout()
        ring_col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ring_col.setSpacing(8)
        self.score_ring = SafetyScoreRingWidget(
            None if score is None else float(score),
            grade=grade,
            theme=theme,
        )
        tier_badge = QLabel(f"RISK TIER: {tier.upper()}")
        tier_badge.setObjectName(
            "StatusBadgeOk"
            if score is not None and float(score) >= 80
            else ("StatusBadgeWarn" if score is not None and float(score) >= 60 else "StatusBadgeAlert")
        )
        tier_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ring_col.addWidget(self.score_ring, alignment=Qt.AlignmentFlag.AlignCenter)
        ring_col.addWidget(tier_badge)
        card_row.addLayout(ring_col)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        id_pct = summary.get("identity_match_pct")
        id_str = f"{float(id_pct):.1f}%" if id_pct is not None else "--"

        dist_km = float(summary.get("distance_km") or 0.0)
        avg_spd = summary.get("avg_speed_kmh")
        max_spd = summary.get("max_speed_kmh")
        speed_str = (
            f"{float(avg_spd):.1f} / {float(max_spd):.1f} km/h"
            if avg_spd is not None and max_spd is not None
            else "--"
        )

        rows = [
            ("SESSION ID", str(summary.get("session_id", "--"))),
            ("TOTAL DURATION", _format_duration(float(summary.get("duration_sec", 0.0) or 0.0))),
            ("DISTANCE TRAVELED", f"{dist_km:.2f} km"),
            ("AVG / MAX SPEED", speed_str),
            ("TOTAL ALERTS", str(summary.get("alert_count", 0))),
            ("TOP VIOLATION", str(summary.get("top_violation") or "None")),
            ("IDENTITY MATCH %", id_str),
        ]

        for r_idx, (label_txt, val_txt) in enumerate(rows):
            lbl = QLabel(label_txt)
            lbl.setObjectName("SectionHeading")
            val = QLabel(val_txt)
            val.setObjectName("DriveStatMono")
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(lbl, r_idx, 0)
            grid.addWidget(val, r_idx, 1)

        card_row.addLayout(grid, stretch=1)
        root.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        ok_btn = QPushButton("Return to Check-In")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)

        QTimer.singleShot(80, self.score_ring.start_animation)
