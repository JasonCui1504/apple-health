"""Where things live on disk. Everything defaults to ~/HealthDash, outside the repo."""

from __future__ import annotations

import os
from pathlib import Path


def home() -> Path:
    path = Path(os.environ.get("HEALTHDASH_HOME", Path.home() / "HealthDash")).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return home() / "health.duckdb"


def site_dir() -> Path:
    return home() / "site"


def uploads_dir() -> Path:
    path = home() / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


# Safety limits for files we read (see SECURITY notes in README).
MAX_UNCOMPRESSED_BYTES = 12 * 1024**3  # 12 GB export.xml is far beyond any real export
MAX_COMPRESSION_RATIO = 200  # real exports compress ~10-20x; zip bombs are 1000x+
MAX_CSV_BYTES = 50 * 1024**2
