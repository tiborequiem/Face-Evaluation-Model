"""Simulated driving-cabin medical sensor suite (steering grip PPG/BP, CGM patch, wearable sleep/SpO2)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import threading
import time
from typing import Any, Optional


@dataclass(frozen=True)
class CabinSensorReading:
    systolic_bp: int
    diastolic_bp: int
    blood_glucose_mgdl: float
    heart_rate_bpm: int
    hours_slept: float
    spo2_pct: float
    source: str  # CABIN_AUTO | SIM_CAUTION | SIM_BP_CRISIS | SIM_HYPOGLYCEMIA
    critical: bool = False
    caution: bool = False

    def to_health_payload(self) -> dict[str, Any]:
        return {
            "systolic_bp": int(self.systolic_bp),
            "diastolic_bp": int(self.diastolic_bp),
            "blood_glucose_mgdl": float(self.blood_glucose_mgdl),
            "heart_rate_bpm": int(self.heart_rate_bpm),
            "hours_slept": float(self.hours_slept),
            "symptom_dizziness": False,
            "symptom_vision_blur": False,
            "symptom_chest_pain": False,
        }


class CabinMedicalSensorProvider:
    """Thread-safe cabin biometric sensor simulator replacing manual driver vitals entry."""

    VALID_MODES = ("normal", "caution", "hold_bp", "hold_hypo", "off")

    def __init__(self, mode: str = "normal") -> None:
        self._lock = threading.Lock()
        self._mode = mode if mode in self.VALID_MODES else "normal"
        self._start_mono = time.monotonic()
        self._has_hypertension = False
        self._has_diabetes = False

    def set_mode(self, mode: str) -> None:
        with self._lock:
            self._mode = mode if mode in self.VALID_MODES else "normal"

    def get_mode(self) -> str:
        with self._lock:
            return self._mode

    def set_driver_conditions(
        self,
        *,
        has_hypertension: bool = False,
        has_diabetes: bool = False,
    ) -> None:
        with self._lock:
            self._has_hypertension = bool(has_hypertension)
            self._has_diabetes = bool(has_diabetes)

    def read_snapshot(self, now: Optional[float] = None) -> Optional[CabinSensorReading]:
        """Return a realistic current sensor reading from cabin wearables/steering-wheel sensors."""
        with self._lock:
            mode = self._mode
            hyp = self._has_hypertension
            diab = self._has_diabetes
            t = (now if now is not None else time.monotonic()) - self._start_mono

        if mode == "off":
            return None

        wave_fast = math.sin(t * 1.1)
        wave_slow = math.cos(t * 0.45)

        if mode == "hold_bp":
            sys_bp = int(round(186 + 4.0 * wave_fast))
            dia_bp = int(round(122 + 3.0 * wave_slow))
            glu = round(118.0 + 4.0 * wave_slow, 1)
            hr = int(round(108 + 5.0 * wave_fast))
            sleep_h = 6.4
            spo2 = round(95.8 + 0.4 * wave_slow, 1)
            src = "SIM_BP_CRISIS"
            crit, caut = True, True
        elif mode == "hold_hypo":
            sys_bp = int(round(104 + 3.0 * wave_fast))
            dia_bp = int(round(68 + 2.0 * wave_slow))
            glu = round(59.0 + 2.5 * wave_slow, 1)
            hr = int(round(112 + 4.0 * wave_fast))
            sleep_h = 6.8
            spo2 = round(97.2 + 0.3 * wave_slow, 1)
            src = "SIM_HYPOGLYCEMIA"
            crit, caut = True, True
        elif mode == "caution":
            sys_bp = int(round(146 + 3.0 * wave_fast))
            dia_bp = int(round(92 + 2.0 * wave_slow))
            glu = round((192.0 if diab else 132.0) + 5.0 * wave_slow, 1)
            hr = int(round(88 + 4.0 * wave_fast))
            sleep_h = 5.4
            spo2 = round(97.0 + 0.4 * wave_slow, 1)
            src = "SIM_CAUTION"
            crit, caut = False, True
        else:
            base_sys = 128 if hyp else 116
            base_dia = 82 if hyp else 75
            base_glu = 124.0 if diab else 96.0
            sys_bp = int(round(base_sys + 2.5 * wave_fast))
            dia_bp = int(round(base_dia + 1.8 * wave_slow))
            glu = round(base_glu + 2.5 * wave_slow, 1)
            hr = int(round(72 + 3.0 * wave_fast))
            sleep_h = 7.6
            spo2 = round(98.5 + 0.3 * wave_slow, 1)
            src = "CABIN_AUTO"
            crit, caut = False, False

        return CabinSensorReading(
            systolic_bp=sys_bp,
            diastolic_bp=min(sys_bp - 15, dia_bp),
            blood_glucose_mgdl=glu,
            heart_rate_bpm=hr,
            hours_slept=sleep_h,
            spo2_pct=spo2,
            source=src,
            critical=crit,
            caution=caut,
        )
