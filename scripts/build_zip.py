#!/usr/bin/env python3
"""Package the CrossPoint Sync Calibre plugin into a distributable ZIP file."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN_DIR = ROOT / "crosspoint_sync"
DIST_DIR = ROOT / "dist"
OUTPUT_ZIP = DIST_DIR / "calibre-crosspoint-sync.zip"

EXCLUDED_DIRS = {"__pycache__", ".pytest_cache"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
EXCLUDED_FILES = {".DS_Store"}


def build_plugin_zip(output_path: Path = OUTPUT_ZIP) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    files_to_pack: list[tuple[Path, str]] = []
    for dirpath, dirnames, filenames in os.walk(PLUGIN_DIR):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        for filename in sorted(filenames):
            if filename in EXCLUDED_FILES:
                continue
            full_path = Path(dirpath) / filename
            if full_path.suffix in EXCLUDED_SUFFIXES:
                continue
            arcname = full_path.relative_to(PLUGIN_DIR).as_posix()
            files_to_pack.append((full_path, arcname))

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for full_path, arcname in files_to_pack:
            zf.write(full_path, arcname)
        zf.write(ROOT / "LICENSE", "LICENSE")

    return output_path


if __name__ == "__main__":
    zip_path = build_plugin_zip()
    print(f"Built {zip_path} ({zip_path.stat().st_size} bytes)")
