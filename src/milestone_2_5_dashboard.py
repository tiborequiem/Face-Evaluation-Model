import argparse
import json
from pathlib import Path
from typing import Optional

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


REQUIRED_COLUMNS = [
    "Session_ID",
    "Timestamp",
    "Behavior",
    "EAR",
    "Head_Pose",
    "Confidence",
    "Alert",
]


def load_events(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required CSV columns: {missing}")

    df["Timestamp_dt"] = pd.to_datetime(df["Timestamp"], errors="coerce", utc=True)
    df["EAR_num"] = pd.to_numeric(df["EAR"], errors="coerce")
    df["Confidence_num"] = pd.to_numeric(df["Confidence"], errors="coerce")

    if df["Alert"].dtype == bool:
        df["Alert_bool"] = df["Alert"]
    else:
        df["Alert_bool"] = (
            df["Alert"].astype(str).str.strip().str.lower().isin(["true", "1", "yes"])
        )

    df["Behavior"] = df["Behavior"].astype(str).str.strip()
    df["Session_ID"] = df["Session_ID"].astype(str).str.strip()
    return df


def build_session_report(df: pd.DataFrame) -> dict:
    total_events = int(len(df))
    total_alerts = int(df["Alert_bool"].sum())
    alert_rate_pct = round((total_alerts / total_events * 100.0), 2) if total_events else 0.0

    valid_ts = df["Timestamp_dt"].dropna()
    if len(valid_ts) >= 2:
        duration_sec = round((valid_ts.max() - valid_ts.min()).total_seconds(), 2)
    else:
        duration_sec = 0.0

    ear_series = df["EAR_num"].dropna()
    ear_summary = (
        {
            "mean": round(float(ear_series.mean()), 4),
            "std": round(float(ear_series.std()), 4),
            "min": round(float(ear_series.min()), 4),
            "max": round(float(ear_series.max()), 4),
        }
        if not ear_series.empty
        else {"mean": None, "std": None, "min": None, "max": None}
    )

    conf_series = df["Confidence_num"].dropna()
    conf_mean = round(float(conf_series.mean()), 4) if not conf_series.empty else None

    behavior_counts = df["Behavior"].value_counts().to_dict()

    sessions = []
    for sid, sdf in df.groupby("Session_ID", sort=False):
        s_ts = sdf["Timestamp_dt"].dropna()
        s_dur = round((s_ts.max() - s_ts.min()).total_seconds(), 2) if len(s_ts) >= 2 else 0.0
        sessions.append(
            {
                "session_id": sid,
                "events": int(len(sdf)),
                "alerts": int(sdf["Alert_bool"].sum()),
                "duration_sec": s_dur,
                "top_behaviors": sdf["Behavior"].value_counts().head(3).to_dict(),
            }
        )

    return {
        "total_events": total_events,
        "total_alerts": total_alerts,
        "alert_rate_pct": alert_rate_pct,
        "duration_sec": duration_sec,
        "mean_confidence": conf_mean,
        "ear_summary": ear_summary,
        "behavior_counts": behavior_counts,
        "sessions": sessions,
    }


def plot_behavior_distribution(df: pd.DataFrame, out_path: Path) -> None:
    counts = df["Behavior"].value_counts()
    alert_counts = df[df["Alert_bool"]]["Behavior"].value_counts().reindex(counts.index, fill_value=0)

    x = np.arange(len(counts))
    width = 0.42

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.bar(x - width / 2, counts.values, width, label="Total Events")
    ax.bar(x + width / 2, alert_counts.values, width, label="Alert Events")

    ax.set_title("Behavior Frequency Distribution")
    ax.set_xlabel("Behavior")
    ax.set_ylabel("Event Count")
    ax.set_xticks(x)
    ax.set_xticklabels(counts.index, rotation=20, ha="right")
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_time_patterns(df: pd.DataFrame, out_path: Path, freq: str = "10s") -> None:
    ts_df = df.dropna(subset=["Timestamp_dt"]).sort_values("Timestamp_dt").copy()

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=False)

    if not ts_df.empty:
        ts_df = ts_df.set_index("Timestamp_dt")
        bucketed_total = ts_df["Behavior"].resample(freq).count()
        bucketed_alerts = ts_df["Alert_bool"].resample(freq).sum()

        ax1.plot(bucketed_total.index, bucketed_total.values, marker="o", label=f"Events / {freq}")
        ax1.plot(bucketed_alerts.index, bucketed_alerts.values, marker="x", label=f"Alerts / {freq}")
        ax1.set_title("Time-Based Event & Alert Rate")
        ax1.set_ylabel("Count")
        ax1.legend()
        ax1.grid(True, linestyle="--", alpha=0.4)

        ear_valid = ts_df["EAR_num"].dropna()
        if not ear_valid.empty:
            ax2.plot(ear_valid.index, ear_valid.values, linewidth=1.2, label="EAR")
            ax2.set_title("EAR Over Time")
            ax2.set_ylabel("EAR")
            ax2.set_xlabel("Timestamp (UTC)")
            ax2.legend()
            ax2.grid(True, linestyle="--", alpha=0.4)
        else:
            ax2.text(0.5, 0.5, "No numeric EAR values available", ha="center", va="center")
            ax2.set_axis_off()
    else:
        ax1.text(0.5, 0.5, "No valid timestamps available", ha="center", va="center")
        ax1.set_axis_off()
        ax2.set_axis_off()

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_confusion_matrix(
    df: pd.DataFrame,
    out_path: Path,
    truth_col: Optional[str] = None,
) -> Optional[dict]:
    if not truth_col or truth_col not in df.columns:
        return None

    sub = df.dropna(subset=[truth_col, "Behavior"]).copy()
    if sub.empty:
        return None

    y_true = sub[truth_col].astype(str).str.strip()
    y_pred = sub["Behavior"].astype(str).str.strip()
    labels = sorted(set(y_true.unique()).union(set(y_pred.unique())))

    cm = pd.crosstab(
        pd.Categorical(y_true, categories=labels),
        pd.Categorical(y_pred, categories=labels),
        rownames=["True"],
        colnames=["Predicted"],
        dropna=False,
    ).values

    accuracy = float(np.trace(cm) / np.sum(cm)) if np.sum(cm) > 0 else 0.0

    fig, ax = plt.subplots(figsize=(7, 6))
    im = ax.imshow(cm, cmap="Blues")
    fig.colorbar(im, ax=ax)

    ax.set_xticks(np.arange(len(labels)))
    ax.set_yticks(np.arange(len(labels)))
    ax.set_xticklabels(labels, rotation=25, ha="right")
    ax.set_yticklabels(labels)
    ax.set_xlabel("Predicted Behavior")
    ax.set_ylabel("True Behavior")
    ax.set_title(f"Behavior Confusion Matrix (Acc: {accuracy:.2%})")

    for i in range(len(labels)):
        for j in range(len(labels)):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", color="black")

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)

    return {"accuracy": round(accuracy, 4), "labels": labels, "matrix": cm.tolist()}


def run_dashboard(
    csv_path: Path,
    out_dir: Path,
    truth_col: Optional[str] = None,
    bucket_freq: str = "10s",
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    df = load_events(csv_path)

    report = build_session_report(df)
    plot_behavior_distribution(df, out_dir / "behavior_distribution.png")
    plot_time_patterns(df, out_dir / "time_patterns.png", freq=bucket_freq)

    cm_info = plot_confusion_matrix(df, out_dir / "confusion_matrix.png", truth_col=truth_col)
    if cm_info is not None:
        report["confusion_matrix"] = cm_info

    report_path = out_dir / "session_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    md_lines = [
        "# Face-Evaluation-Model Session Report",
        f"- **Total Events:** {report['total_events']}",
        f"- **Total Alerts:** {report['total_alerts']} ({report['alert_rate_pct']}%)",
        f"- **Duration (sec):** {report['duration_sec']}",
        f"- **Mean Confidence:** {report['mean_confidence']}",
        f"- **EAR Summary:** {report['ear_summary']}",
        "",
        "## Behavior Counts",
    ]
    for k, v in report["behavior_counts"].items():
        md_lines.append(f"- {k}: {v}")

    if cm_info is not None:
        md_lines.extend(["", f"## Confusion Matrix Accuracy: {cm_info['accuracy']:.2%}"])

    (out_dir / "session_report.md").write_text("\n".join(md_lines), encoding="utf-8")
    return report


def resolve_csv_path(
    csv_path: Optional[Path] = None,
    session_id: Optional[str] = None,
    use_latest: bool = False,
    log_dir: Path = Path("logs"),
) -> Path:
    if csv_path is not None:
        return csv_path

    if session_id:
        exact = log_dir / f"events_{session_id}.csv"
        if exact.exists():
            return exact
        matches = sorted(log_dir.glob(f"events_*{session_id}*.csv"))
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"Multiple log files matched '{session_id}': {[m.name for m in matches]}")
        raise FileNotFoundError(f"No CSV log found for session '{session_id}' in {log_dir}")

    if use_latest:
        files = sorted(log_dir.glob("events_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise FileNotFoundError(f"No session CSV files found in {log_dir}")
        return files[0]

    raise ValueError("Provide --csv <path>, --session <id>, or --latest.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Milestone 2.5 Statistical & Visualization Dashboard")
    parser.add_argument("--csv", default=None, type=Path, help="Path to logged events CSV")
    parser.add_argument("--session", default=None, type=str, help="Session ID (full or unique suffix)")
    parser.add_argument("--latest", action="store_true", help="Use the most recent CSV file in logs/")
    parser.add_argument("--log-dir", default=Path("logs"), type=Path, help="Directory holding session CSV logs")
    parser.add_argument("--out", default=Path("reports"), type=Path, help="Output report directory")
    parser.add_argument("--truth-col", default=None, type=str, help="Optional ground-truth column name")
    parser.add_argument("--bucket", default="10s", type=str, help="Time bucket size (e.g., 10s, 1min)")
    args = parser.parse_args()

    target_csv = resolve_csv_path(
        csv_path=args.csv,
        session_id=args.session,
        use_latest=args.latest,
        log_dir=args.log_dir,
    )
    report = run_dashboard(target_csv, args.out, truth_col=args.truth_col, bucket_freq=args.bucket)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

