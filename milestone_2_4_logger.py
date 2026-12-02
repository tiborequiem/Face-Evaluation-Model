# === START UPDATED SECTION: milestone_2_4_logger.py (CSV Schema, Formatting & Thread-Safe Writer) ===
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Optional, Union
import uuid


CSV_COLUMNS = [
    "Session_ID",
    "Timestamp",
    "Behavior",
    "EAR",
    "Head_Pose",
    "Confidence",
    "Alert",
]


@dataclass
class EventRecord:
    session_id: str
    timestamp: str
    behavior: str
    ear: Optional[float]
    head_pose: str
    confidence: Optional[float]
    alert: bool

    def to_row(self) -> list[Union[str, float, bool]]:
        return [
            self.session_id,
            self.timestamp,
            self.behavior,
            "" if self.ear is None else round(float(self.ear), 4),
            self.head_pose,
            "" if self.confidence is None else round(float(self.confidence), 4),
            bool(self.alert),
        ]


class CsvEventLogger:
    """Thread-safe streaming CSV event logger for driver monitoring sessions."""

    def __init__(
        self,
        log_dir: Union[str, Path] = "logs",
        session_id: Optional[str] = None,
        flush_every: int = 10,
    ) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.session_id = session_id or f"sess_{stamp}_{uuid.uuid4().hex[:6]}"
        self.flush_every = max(1, flush_every)

        self.file_path = self.log_dir / f"events_{self.session_id}.csv"
        self._lock = threading.Lock()
        self._row_count = 0

        write_header = not self.file_path.exists() or self.file_path.stat().st_size == 0
        self._file = self.file_path.open("a", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)

        if write_header:
            self._writer.writerow(CSV_COLUMNS)
            self._file.flush()

    @staticmethod
    def format_head_pose(
        head_pose: Union[str, tuple[float, float, float], dict[str, float], None]
    ) -> str:
        if head_pose is None:
            return ""
        if isinstance(head_pose, str):
            return head_pose
        if isinstance(head_pose, dict):
            p = head_pose.get("pitch", 0.0)
            y = head_pose.get("yaw", 0.0)
            r = head_pose.get("roll", 0.0)
            return f"P:{float(p):.1f}|Y:{float(y):.1f}|R:{float(r):.1f}"
        if isinstance(head_pose, (tuple, list)) and len(head_pose) >= 2:
            pitch = float(head_pose[0])
            yaw = float(head_pose[1])
            roll = float(head_pose[2]) if len(head_pose) > 2 else 0.0
            return f"P:{pitch:.1f}|Y:{yaw:.1f}|R:{roll:.1f}"
        return str(head_pose)

    def log_event(
        self,
        behavior: str,
        ear: Optional[float] = None,
        head_pose: Union[str, tuple[float, float, float], dict[str, float], None] = None,
        confidence: Optional[float] = None,
        alert: bool = False,
        timestamp: Optional[str] = None,
    ) -> EventRecord:
        ts = timestamp or datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        pose_str = self.format_head_pose(head_pose)

        record = EventRecord(
            session_id=self.session_id,
            timestamp=ts,
            behavior=str(behavior),
            ear=ear,
            head_pose=pose_str,
            confidence=confidence,
            alert=bool(alert),
        )

        with self._lock:
            self._writer.writerow(record.to_row())
            self._row_count += 1
            if self._row_count % self.flush_every == 0:
                self._file.flush()

        return record

    def close(self) -> None:
        with self._lock:
            if not self._file.closed:
                self._file.flush()
                self._file.close()

    def __enter__(self) -> "CsvEventLogger":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
# === END UPDATED SECTION: milestone_2_4_logger.py ===