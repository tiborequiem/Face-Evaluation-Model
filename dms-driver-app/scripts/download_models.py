"""Download official OpenCV Zoo YuNet and SFace ONNX models into dms-driver-app/models/."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import urllib.request

APP_ROOT = Path(__file__).resolve().parent.parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from app.config import MODELS_DIR, SFACE_MODEL_PATH, SFACE_URL, YUNET_MODEL_PATH, YUNET_URL


def _download_file(url: str, dest: Path, force: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 100_000 and not force:
        print(f"[OK] Already exists: {dest} ({dest.stat().st_size:,} bytes)")
        return dest

    tmp_dest = dest.with_suffix(dest.suffix + ".tmp")
    print(f"[DL] Downloading {url} -> {dest} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "DMS-Driver-Client/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    if len(data) < 100_000:
        raise RuntimeError(f"Downloaded file from {url} looks unexpectedly small ({len(data)} bytes).")
    tmp_dest.write_bytes(data)
    os.replace(tmp_dest, dest)
    print(f"[OK] Saved {dest} ({dest.stat().st_size:,} bytes)")
    return dest


def ensure_models(force: bool = False) -> tuple[Path, Path]:
    """Ensure both YuNet and SFace ONNX models exist locally."""
    yunet = _download_file(YUNET_URL, YUNET_MODEL_PATH, force=force)
    sface = _download_file(SFACE_URL, SFACE_MODEL_PATH, force=force)
    return yunet, sface


def main() -> None:
    parser = argparse.ArgumentParser(description="Download OpenCV Zoo YuNet & SFace ONNX models.")
    parser.add_argument("--force", action="store_true", help="Re-download models even if present.")
    args = parser.parse_args()
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    ensure_models(force=args.force)


if __name__ == "__main__":
    main()
