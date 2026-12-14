"""Deterministic Safety Score, Grade, Risk Tier, and Identity Match % computation."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import math
from typing import Any, Mapping, Optional, Sequence

from app.config import (
    BEHAVIOR_ALIASES,
    BEHAVIOR_LEVELS,
    EPISODE_GAP_SECONDS,
    GRADE_TIERS,
    MIN_BLOCK_10M,
    RISKY_BEHAVIORS,
    VIOLATION_SPECS,
)


def normalize_behavior(behavior: str) -> str:
    """Normalize a behavior label to the canonical DMS vocabulary."""
    cleaned = behavior.strip()
    canonical = BEHAVIOR_ALIASES.get(cleaned.lower())
    if canonical is None:
        allowed = ", ".join(BEHAVIOR_LEVELS)
        raise ValueError(f"Unsupported behavior '{behavior}'. Allowed: {allowed}")
    return canonical


def parse_timestamp(raw: str) -> datetime:
    """Parse an ISO8601 timestamp into an aware UTC datetime."""
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def score_to_grade_and_tier(score: float) -> tuple[str, str]:
    """Map numeric safety score [0, 100] to letter grade and risk tier."""
    for threshold, grade, tier in GRADE_TIERS:
        if score >= threshold:
            return grade, tier
    return "F", "Critical"


def _row_get(row: Mapping[str, Any], key: str, default: Any = None) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def extract_episodes(
    events: Sequence[Mapping[str, Any]],
    target_behaviors: Sequence[str] = RISKY_BEHAVIORS,
    gap_sec: float = EPISODE_GAP_SECONDS,
) -> list[dict[str, Any]]:
    """Group consecutive same-behavior events (per session) separated by <= gap_sec into episodes."""
    target_set = set(target_behaviors)
    filtered: list[dict[str, Any]] = []
    for ev in events:
        beh = str(_row_get(ev, "behavior", ""))
        if beh not in target_set:
            continue
        ts_raw = str(_row_get(ev, "timestamp", ""))
        dur = float(_row_get(ev, "duration_sec", 1.0) or 1.0)
        dur = dur if dur > 0 else 1.0
        filtered.append(
            {
                "session_id": str(_row_get(ev, "session_id", "")),
                "behavior": beh,
                "ts": parse_timestamp(ts_raw),
                "duration_sec": dur,
            }
        )

    if not filtered:
        return []

    filtered.sort(key=lambda item: (item["session_id"], item["ts"]))

    episodes: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None

    for item in filtered:
        if current is None:
            current = {
                "session_id": item["session_id"],
                "behavior": item["behavior"],
                "start_ts": item["ts"],
                "last_ts": item["ts"],
                "duration_sec": item["duration_sec"],
                "event_count": 1,
            }
            continue

        gap = (item["ts"] - current["last_ts"]).total_seconds()
        same_episode = (
            item["session_id"] == current["session_id"]
            and item["behavior"] == current["behavior"]
            and 0.0 <= gap <= gap_sec
        )
        if same_episode:
            current["last_ts"] = item["ts"]
            current["duration_sec"] += item["duration_sec"]
            current["event_count"] += 1
        else:
            episodes.append(current)
            current = {
                "session_id": item["session_id"],
                "behavior": item["behavior"],
                "start_ts": item["ts"],
                "last_ts": item["ts"],
                "duration_sec": item["duration_sec"],
                "event_count": 1,
            }

    if current is not None:
        episodes.append(current)

    return episodes


def compute_safety_metrics(
    events: Sequence[Mapping[str, Any]],
    gap_sec: float = EPISODE_GAP_SECONDS,
) -> dict[str, Any]:
    """Compute deterministic safety score, grade, tier, and violation breakdown."""
    total_events = len(events)
    if total_events == 0:
        return {
            "safety_score": 100.0,
            "grade": "A",
            "risk_tier": "Safe",
            "total_deduction": 0.0,
            "violation_episodes": 0,
            "top_violation": "None",
            "breakdown": [],
            "behavior_counts": {},
            "total_events": 0,
            "driving_events": 0,
            "duration_sec": 0.0,
            "alert_count": 0,
            "risky_events": 0,
            "safe_pct": 100.0,
            "risky_pct": 0.0,
        }

    driving_events = [
        ev for ev in events if str(_row_get(ev, "behavior", "")) != "Calibrating"
    ]
    eval_events = driving_events if driving_events else list(events)

    behavior_counts = Counter(str(_row_get(ev, "behavior", "")) for ev in eval_events)
    total_dur_sec = round(
        sum(
            max(0.0, float(_row_get(ev, "duration_sec", 1.0) or 1.0))
            for ev in eval_events
        ),
        1,
    )
    alert_count = sum(1 for ev in eval_events if bool(_row_get(ev, "alert", False)))
    risky_set = set(RISKY_BEHAVIORS)
    risky_events = sum(
        1 for ev in eval_events if str(_row_get(ev, "behavior", "")) in risky_set
    )

    n_eval = len(eval_events)
    risky_pct = round(100.0 * risky_events / n_eval, 1) if n_eval > 0 else 0.0
    safe_pct = round(100.0 - risky_pct, 1)

    episodes = extract_episodes(eval_events, target_behaviors=RISKY_BEHAVIORS, gap_sec=gap_sec)
    if not episodes:
        return {
            "safety_score": 100.0,
            "grade": "A",
            "risk_tier": "Safe",
            "total_deduction": 0.0,
            "violation_episodes": 0,
            "top_violation": "None",
            "breakdown": [],
            "behavior_counts": dict(behavior_counts),
            "total_events": total_events,
            "driving_events": len(driving_events),
            "duration_sec": total_dur_sec,
            "alert_count": alert_count,
            "risky_events": risky_events,
            "safe_pct": safe_pct,
            "risky_pct": risky_pct,
        }

    ep_counts: dict[str, int] = defaultdict(int)
    ep_durations: dict[str, float] = defaultdict(float)
    for ep in episodes:
        beh = ep["behavior"]
        ep_counts[beh] += 1
        ep_durations[beh] += ep["duration_sec"]

    blocks_10m = max(total_dur_sec / 600.0, MIN_BLOCK_10M)

    breakdown: list[dict[str, Any]] = []
    for beh, count in ep_counts.items():
        spec = VIOLATION_SPECS.get(beh, {})
        ep_pen = float(spec.get("ep_penalty", 0.0))
        sec_pen = float(spec.get("sec_penalty", 0.0))
        dur = round(ep_durations[beh], 1)
        raw_pen = count * ep_pen + dur * sec_pen
        deduction = round(raw_pen / blocks_10m, 1)
        breakdown.append(
            {
                "behavior": beh,
                "violation": str(spec.get("title", beh)),
                "severity": str(spec.get("severity", "Info")),
                "episodes": count,
                "duration_sec": dur,
                "score_deduction": deduction,
            }
        )

    breakdown.sort(
        key=lambda item: (-item["score_deduction"], -item["episodes"], item["behavior"])
    )

    total_deduction = round(sum(item["score_deduction"] for item in breakdown), 1)
    safety_score = round(max(0.0, min(100.0, 100.0 - total_deduction)), 1)
    grade, risk_tier = score_to_grade_and_tier(safety_score)
    top = breakdown[0]
    top_violation = f"{top['behavior']} (-{top['score_deduction']:.1f} pts)"

    return {
        "safety_score": safety_score,
        "grade": grade,
        "risk_tier": risk_tier,
        "total_deduction": total_deduction,
        "violation_episodes": sum(item["episodes"] for item in breakdown),
        "top_violation": top_violation,
        "breakdown": breakdown,
        "behavior_counts": dict(behavior_counts),
        "total_events": total_events,
        "driving_events": len(driving_events),
        "duration_sec": total_dur_sec,
        "alert_count": alert_count,
        "risky_events": risky_events,
        "safe_pct": safe_pct,
        "risky_pct": risky_pct,
    }


def compute_identity_metrics(checks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Compute identity match percentage and summary statistics from identity checks."""
    total = len(checks)
    if total == 0:
        return {
            "total_checks": 0,
            "passed_checks": 0,
            "failed_checks": 0,
            "identity_match_pct": None,
            "mean_cosine_similarity": None,
        }

    passed = sum(1 for c in checks if bool(_row_get(c, "is_match", False)))
    failed = total - passed
    mean_cos = round(
        sum(float(_row_get(c, "cosine_similarity", 0.0)) for c in checks) / total, 4
    )
    match_pct = round(100.0 * passed / total, 1)

    return {
        "total_checks": total,
        "passed_checks": passed,
        "failed_checks": failed,
        "identity_match_pct": match_pct,
        "mean_cosine_similarity": mean_cos,
    }


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def compute_gps_metrics(events: Sequence[Mapping[str, Any]]) -> dict[str, Optional[float]]:
    """Compute total route distance (km), average speed, and max speed from telemetry events."""
    coords: list[tuple[float, float]] = []
    speeds: list[float] = []
    total_dur_sec = 0.0

    for ev in events:
        dur = float(_row_get(ev, "duration_sec", 0.0) or 0.0)
        if dur > 0:
            total_dur_sec += dur
        lat = _row_get(ev, "latitude")
        lon = _row_get(ev, "longitude")
        if lat is not None and lon is not None:
            coords.append((float(lat), float(lon)))
        spd = _row_get(ev, "speed_kmh")
        if spd is not None:
            speeds.append(max(0.0, float(spd)))

    distance_km = 0.0
    for i in range(1, len(coords)):
        step = haversine_km(coords[i - 1][0], coords[i - 1][1], coords[i][0], coords[i][1])
        # Ignore unreasonable single-step teleports (> 5 km in one event)
        if step <= 5.0:
            distance_km += step
    distance_km = round(distance_km, 3)

    if speeds:
        avg_speed = round(sum(speeds) / len(speeds), 1)
        max_speed = round(max(speeds), 1)
    elif distance_km > 0.0 and total_dur_sec > 0.0:
        avg_speed = round(distance_km / (total_dur_sec / 3600.0), 1)
        max_speed = avg_speed
    else:
        avg_speed = None
        max_speed = None

    return {
        "distance_km": distance_km,
        "avg_speed_kmh": avg_speed,
        "max_speed_kmh": max_speed,
    }
