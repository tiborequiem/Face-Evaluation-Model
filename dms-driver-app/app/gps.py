"""Hybrid GPS location provider (OS/QtPositioning with smooth simulated route fallback)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import threading
import time
from typing import Optional

try:
    from PySide6.QtPositioning import QGeoPositionInfoSource  # type: ignore
except Exception:
    QGeoPositionInfoSource = None  # type: ignore[assignment]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


@dataclass(frozen=True)
class GPSFix:
    latitude: float
    longitude: float
    speed_kmh: float
    source: str  # DEVICE | SIM_CITY | SIM_HIGHWAY


class GPSProvider:
    """Thread-safe GPS tracker supporting OS positioning and realistic simulated routes."""

    def __init__(
        self,
        mode: str = "auto",
        start_lat: float = 31.2001,
        start_lon: float = 29.9187,
    ) -> None:
        self._lock = threading.Lock()
        self._mode = mode
        self._start_lat = float(start_lat)
        self._start_lon = float(start_lon)
        self._lat = float(start_lat)
        self._lon = float(start_lon)
        self._heading_rad = 0.72
        self._total_distance_km = 0.0
        self._start_mono = time.monotonic()
        self._last_mono = self._start_mono
        self._device_fix: Optional[GPSFix] = None
        self._qt_source: Optional[object] = None

    def start(self) -> None:
        with self._lock:
            self._lat = self._start_lat
            self._lon = self._start_lon
            self._total_distance_km = 0.0
            self._start_mono = time.monotonic()
            self._last_mono = self._start_mono
            self._device_fix = None

        if QGeoPositionInfoSource is not None:
            try:
                src = QGeoPositionInfoSource.createDefaultSource(None)
                if src is not None:
                    src.positionUpdated.connect(self._on_qt_position)
                    src.setUpdateInterval(1000)
                    src.startUpdates()
                    self._qt_source = src
            except Exception:
                self._qt_source = None

    def stop(self) -> None:
        if self._qt_source is not None:
            try:
                self._qt_source.stopUpdates()  # type: ignore[attr-defined]
            except Exception:
                pass
            self._qt_source = None

    def _on_qt_position(self, info: object) -> None:
        try:
            coord = info.coordinate()  # type: ignore[attr-defined]
            if not coord.isValid():
                return
            lat = float(coord.latitude())
            lon = float(coord.longitude())
            speed_mps = 0.0
            if hasattr(info, "attribute"):
                from PySide6.QtPositioning import QGeoPositionInfo  # type: ignore

                if info.hasAttribute(QGeoPositionInfo.Attribute.GroundSpeed):  # type: ignore[attr-defined]
                    speed_mps = max(0.0, float(info.attribute(QGeoPositionInfo.Attribute.GroundSpeed)))  # type: ignore[attr-defined]
            fix = GPSFix(
                latitude=round(lat, 6),
                longitude=round(lon, 6),
                speed_kmh=round(speed_mps * 3.6, 1),
                source="DEVICE",
            )
            with self._lock:
                if self._device_fix is not None:
                    self._total_distance_km += haversine_km(
                        self._device_fix.latitude,
                        self._device_fix.longitude,
                        fix.latitude,
                        fix.longitude,
                    )
                self._device_fix = fix
        except Exception:
            pass

    def set_mode(self, mode: str) -> None:
        with self._lock:
            self._mode = mode
            self._last_mono = time.monotonic()

    def get_snapshot(self, now_mono: Optional[float] = None) -> tuple[Optional[GPSFix], float]:
        """Advance simulated route (if active) and return (GPSFix or None, total_distance_km)."""
        now = time.monotonic() if now_mono is None else float(now_mono)
        with self._lock:
            mode = self._mode
            if mode == "off":
                self._last_mono = now
                return None, round(self._total_distance_km, 3)

            if mode == "auto" and self._device_fix is not None:
                self._last_mono = now
                return self._device_fix, round(self._total_distance_km, 3)

            dt = max(0.0, min(5.0, now - self._last_mono))
            self._last_mono = now
            elapsed = max(0.0, now - self._start_mono)

            is_highway = mode == "sim_highway"
            if is_highway:
                speed_kmh = 92.0 + 10.0 * math.sin(elapsed * 0.14)
                source_lbl = "SIM_HIGHWAY"
            else:
                # Realistic city speed wave with occasional brief slowdowns
                speed_kmh = max(12.0, 44.0 + 14.0 * math.sin(elapsed * 0.21) + 6.0 * math.cos(elapsed * 0.09))
                source_lbl = "SIM_CITY"

            if dt > 0.0:
                step_km = speed_kmh * (dt / 3600.0)
                self._heading_rad += 0.035 * math.sin(elapsed * 0.11) * dt
                d_lat = (step_km * math.cos(self._heading_rad)) / 111.0
                cos_lat = max(0.2, math.cos(math.radians(self._lat)))
                d_lon = (step_km * math.sin(self._heading_rad)) / (111.0 * cos_lat)
                new_lat = self._lat + d_lat
                new_lon = self._lon + d_lon
                self._total_distance_km += haversine_km(self._lat, self._lon, new_lat, new_lon)
                self._lat = new_lat
                self._lon = new_lon

            fix = GPSFix(
                latitude=round(self._lat, 6),
                longitude=round(self._lon, 6),
                speed_kmh=round(speed_kmh, 1),
                source=source_lbl,
            )
            return fix, round(self._total_distance_km, 3)
