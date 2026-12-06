"""DMS evaluation engine facade delegating directly to existing src/ pipeline."""

from __future__ import annotations

from app.dms_adapter import (
    ExistingDMSEvaluator,
    calculate_ear,
    classify_head_pose_label,
)

DMSEngine = ExistingDMSEvaluator

__all__ = ["DMSEngine", "ExistingDMSEvaluator", "calculate_ear", "classify_head_pose_label"]
