"""
Where things live on disk. Everything is kept in ~/HealthDash, outside the code folder,
so the code can be shared without any health data in it.
(Set HEALTHDASH_HOME, or pass --home, to use a different folder.)
"""

import os
from pathlib import Path


def home():
    folder = os.environ.get("HEALTHDASH_HOME") or str(Path.home() / "HealthDash")
    path = Path(folder).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path():
    return home() / "health.duckdb"


def site_dir():
    return home() / "site"


def uploads_dir():
    path = home() / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


# Safety limits for files we read.
MAX_UNCOMPRESSED_BYTES = 12 * 1024 ** 3   # 12 GB: far bigger than any real export
MAX_COMPRESSION_RATIO = 200               # real exports shrink ~10-20x when zipped; "zip bombs" 1000x+
MAX_CSV_BYTES = 50 * 1024 ** 2            # 50 MB
