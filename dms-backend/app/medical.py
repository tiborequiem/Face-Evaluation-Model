"""Deterministic clinical threshold & fitness-for-duty medical clearance rules."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from typing import Any, Mapping, Optional


def parse_cert_expiry(
    raw_expiry: Optional[str], today: Optional[date] = None
) -> tuple[Optional[str], Optional[int], bool]:
    """Validate YYYY-MM-DD certificate expiry date and return (iso_date, days_remaining, is_expired)."""
    if not raw_expiry or not str(raw_expiry).strip():
        return None, None, False
    cleaned = str(raw_expiry).strip()[:10]
    parsed = date.fromisoformat(cleaned)
    ref_day = today or datetime.now(timezone.utc).date()
    days_remaining = (parsed - ref_day).days
    return parsed.isoformat(), days_remaining, days_remaining < 0


def classify_bp(systolic_bp: Optional[int], diastolic_bp: Optional[int]) -> str:
    """Classify resting blood pressure (mmHg) into fleet safety bands."""
    if systolic_bp is None or diastolic_bp is None:
        return "Unrecorded"
    if systolic_bp >= 180 or diastolic_bp >= 120:
        return "Hypertensive Crisis"
    if systolic_bp < 85 or diastolic_bp < 50:
        return "Hypotension"
    if systolic_bp >= 140 or diastolic_bp >= 90:
        return "Stage 2 Hypertension"
    if systolic_bp >= 130 or diastolic_bp >= 80:
        return "Stage 1 Hypertension"
    if systolic_bp >= 120:
        return "Elevated"
    return "Normal"


def classify_glucose(glucose_mgdl: Optional[float]) -> str:
    """Classify capillary/meter blood glucose (mg/dL) for safe commercial driving."""
    if glucose_mgdl is None:
        return "Not Tested"
    val = float(glucose_mgdl)
    if val < 70.0:
        return "Hypoglycemia"
    if val < 85.0:
        return "Low-Normal"
    if val >= 300.0:
        return "Severe Hyperglycemia"
    if val >= 200.0:
        return "Hyperglycemia"
    if val >= 140.0:
        return "Elevated"
    return "Normal"


def monitored_condition_labels(profile: Optional[Mapping[str, Any]]) -> list[str]:
    """Return human-readable monitored medical condition flags without private notes."""
    if not profile:
        return []
    labels: list[str] = []
    if bool(profile["has_hypertension"]):
        labels.append("Hypertension")
    if bool(profile["has_diabetes"]):
        labels.append("Diabetes")
    if bool(profile["has_sleep_apnea"]):
        labels.append("Sleep Apnea")
    if bool(profile["has_vision_correction"]):
        labels.append("Corrective Lenses")
    if bool(profile["sedating_medication"]):
        labels.append("Sedating Meds")
    return labels


def evaluate_pre_shift_clearance(
    *,
    systolic_bp: int,
    diastolic_bp: int,
    blood_glucose_mgdl: Optional[float],
    hours_slept: float,
    heart_rate_bpm: Optional[int] = None,
    symptom_dizziness: bool = False,
    symptom_vision_blur: bool = False,
    symptom_chest_pain: bool = False,
    medical_cert_expiry: Optional[str] = None,
    has_diabetes: bool = False,
    sedating_medication: bool = False,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Compute deterministic pre-drive medical fitness clearance (FIT | CAUTION | HOLD)."""
    hold_reasons: list[str] = []
    caution_reasons: list[str] = []

    _, cert_days, cert_expired = parse_cert_expiry(medical_cert_expiry, today=today)
    if cert_expired:
        hold_reasons.append("Medical fitness certificate is expired.")
    elif cert_days is not None and cert_days <= 30:
        caution_reasons.append(f"Medical certificate expires in {cert_days} day(s).")

    bp_cat = classify_bp(systolic_bp, diastolic_bp)
    if systolic_bp >= 180 or diastolic_bp >= 120:
        hold_reasons.append(
            f"Hypertensive crisis reading ({systolic_bp}/{diastolic_bp} mmHg >= 180/120)."
        )
    elif systolic_bp < 85 or diastolic_bp < 50:
        hold_reasons.append(
            f"Hypotension risk ({systolic_bp}/{diastolic_bp} mmHg too low for safe driving)."
        )
    elif systolic_bp >= 140 or diastolic_bp >= 90:
        caution_reasons.append(
            f"Elevated blood pressure ({systolic_bp}/{diastolic_bp} mmHg — monitor & rest)."
        )

    glu_cat = classify_glucose(blood_glucose_mgdl)
    if blood_glucose_mgdl is not None:
        gval = float(blood_glucose_mgdl)
        if gval < 70.0:
            hold_reasons.append(
                f"Hypoglycemia risk ({gval:.0f} mg/dL < 70) — eat fast carbs before driving."
            )
        elif gval >= 300.0:
            hold_reasons.append(
                f"Severe hyperglycemia ({gval:.0f} mg/dL >= 300) — clinical evaluation required."
            )
        elif gval < 85.0:
            caution_reasons.append(
                f"Borderline low blood glucose ({gval:.0f} mg/dL) — snack advised before shift."
            )
        elif gval >= 200.0:
            caution_reasons.append(
                f"Elevated blood glucose ({gval:.0f} mg/dL) — stay hydrated and monitor symptoms."
            )
    elif has_diabetes:
        caution_reasons.append("Diabetic profile active — pre-shift glucose reading recommended.")

    if hours_slept < 4.5:
        hold_reasons.append(f"Severe sleep deficit ({hours_slept:.1f}h < 4.5h) — unsafe fatigue risk.")
    elif hours_slept < 6.0:
        caution_reasons.append(f"Short sleep ({hours_slept:.1f}h < 6.0h) — higher fatigue sensitivity.")

    if heart_rate_bpm is not None:
        if heart_rate_bpm < 42 or heart_rate_bpm > 135:
            hold_reasons.append(f"Abnormal resting pulse ({heart_rate_bpm} bpm).")
        elif heart_rate_bpm > 110:
            caution_reasons.append(f"Elevated resting pulse ({heart_rate_bpm} bpm).")

    if symptom_chest_pain:
        hold_reasons.append("Chest pain / cardiovascular discomfort reported.")
    if symptom_dizziness:
        hold_reasons.append("Dizziness or lightheadedness reported.")
    if symptom_vision_blur:
        hold_reasons.append("Blurred vision reported.")
    if sedating_medication:
        caution_reasons.append("Driver flagged drowsiness-risk medication.")

    if hold_reasons:
        status = "HOLD"
        reasons = hold_reasons + caution_reasons
    elif caution_reasons:
        status = "CAUTION"
        reasons = caution_reasons
    else:
        status = "FIT"
        reasons = ["All vitals, sleep, and clearance criteria within safe range."]

    return {
        "clearance_status": status,
        "reasons": reasons,
        "bp_category": bp_cat,
        "glucose_category": glu_cat,
    }


def decode_reasons_json(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def compute_overall_medical_status(
    profile: Optional[Mapping[str, Any]],
    latest_check: Optional[Mapping[str, Any]],
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Summarize driver medical status (FIT | CAUTION | HOLD | EXPIRED | UNRECORDED)."""
    raw_exp = profile["medical_cert_expiry"] if profile else None
    cert_iso, cert_days, cert_expired = parse_cert_expiry(raw_exp, today=today)
    conditions = monitored_condition_labels(profile)

    if cert_expired:
        overall = "EXPIRED"
    elif latest_check is not None:
        overall = str(latest_check["clearance_status"])
        if overall == "FIT" and cert_days is not None and cert_days <= 30:
            overall = "CAUTION"
    elif profile is not None:
        if (profile["resting_systolic"] or 0) >= 180 or (profile["resting_diastolic"] or 0) >= 120:
            overall = "HOLD"
        elif (
            bool(profile["sedating_medication"])
            or (profile["resting_systolic"] or 0) >= 140
            or (profile["resting_diastolic"] or 0) >= 90
            or (cert_days is not None and cert_days <= 30)
        ):
            overall = "CAUTION"
        else:
            overall = "FIT" if conditions or cert_iso else "UNRECORDED"
    else:
        overall = "UNRECORDED"

    return {
        "medical_status": overall,
        "medical_cert_expiry": cert_iso,
        "medical_cert_days_remaining": cert_days,
        "monitored_conditions": conditions,
    }
