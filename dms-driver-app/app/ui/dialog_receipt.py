"""Post-Drive Receipt modal displayed after finalizing a driving session."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt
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


def _format_duration(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    hrs = secs // 3600
    mins = (secs % 3600) // 60
    rem = secs % 60
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{rem:02d}"
    return f"{mins:02d}:{rem:02d}"


class PostDriveReceiptDialog(QDialog):
    """Stark-light Post-Drive Receipt modal summarizing the completed session."""

    def __init__(self, summary: dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("DMS // POST-DRIVE RECEIPT")
        self.setModal(True)
        self.setMinimumWidth(460)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        header = QLabel("SESSION COMPLETED // POST-DRIVE RECEIPT")
        header.setObjectName("BrandTitle")
        root.addWidget(header)

        sub = QLabel(
            "Telemetry and verification records have been finalized and published to the Employer Portal."
        )
        sub.setObjectName("FieldLabel")
        sub.setWordWrap(True)
        root.addWidget(sub)

        card = QFrame()
        card.setObjectName("Card")
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)

        score = summary.get("safety_score")
        grade = summary.get("grade") or "--"
        tier = summary.get("risk_tier") or "--"
        score_str = f"{float(score):.1f} / 100 (Grade {grade} - {tier})" if score is not None else "--"

        id_pct = summary.get("identity_match_pct")
        id_str = f"{float(id_pct):.1f}%" if id_pct is not None else "--"

        rows = [
            ("SESSION ID", str(summary.get("session_id", "--"))),
            ("TOTAL DURATION", _format_duration(float(summary.get("duration_sec", 0.0) or 0.0))),
            ("FINAL SAFETY SCORE", score_str),
            ("TOTAL ALERTS", str(summary.get("alert_count", 0))),
            ("TOP VIOLATION", str(summary.get("top_violation") or "None")),
            ("IDENTITY MATCH %", id_str),
        ]

        for r_idx, (label_txt, val_txt) in enumerate(rows):
            lbl = QLabel(label_txt)
            lbl.setObjectName("SectionHeading")
            val = QLabel(val_txt)
            val.setObjectName("MonoSmall")
            val.setStyleSheet("color: #111111; font-weight: 700; font-size: 13px;")
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(lbl, r_idx, 0)
            grid.addWidget(val, r_idx, 1)

        root.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        ok_btn = QPushButton("Return to Check-In")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)
