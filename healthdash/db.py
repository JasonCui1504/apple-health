"""DuckDB storage. One file, one process: all access goes through `Store`."""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from pathlib import Path

import duckdb

from . import config

SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS people_seq START 1;
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY DEFAULT nextval('people_seq'),
    name VARCHAR NOT NULL,
    birth_year INTEGER,
    sex VARCHAR,
    medications VARCHAR DEFAULT '[]',      -- JSON: [{"name": "...", "time": "08:00"}]
    inbox_dir VARCHAR,                     -- folder watched for new exports
    publish_passphrase VARCHAR,            -- encrypts this person's published dashboard
    created_at TIMESTAMP DEFAULT current_timestamp
);

-- Every numeric sample from Apple Health. Known types are renamed and unit-normalized
-- (see ingest/apple_types.py); unknown quantity types are kept as-is for future analyses.
CREATE TABLE IF NOT EXISTS samples (
    person_id INTEGER, type VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP,
    value DOUBLE, unit VARCHAR, source VARCHAR
);

-- Category records (stand hours, heart events, etc.), except sleep.
CREATE TABLE IF NOT EXISTS events (
    person_id INTEGER, type VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP,
    value VARCHAR, source VARCHAR
);

CREATE TABLE IF NOT EXISTS sleep_segments (
    person_id INTEGER, start_ts TIMESTAMP, end_ts TIMESTAMP, stage VARCHAR, source VARCHAR
);

CREATE TABLE IF NOT EXISTS workouts (
    person_id INTEGER, activity VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP,
    duration_min DOUBLE, energy_kcal DOUBLE, distance_km DOUBLE, source VARCHAR
);

CREATE TABLE IF NOT EXISTS activity_summaries (
    person_id INTEGER, day DATE, move_kcal DOUBLE, move_goal DOUBLE,
    exercise_min DOUBLE, exercise_goal DOUBLE, stand_hours DOUBLE, stand_goal DOUBLE
);

CREATE SEQUENCE IF NOT EXISTS bp_seq START 1;
CREATE TABLE IF NOT EXISTS bp_readings (
    id INTEGER PRIMARY KEY DEFAULT nextval('bp_seq'),
    person_id INTEGER, ts TIMESTAMP, systolic DOUBLE, diastolic DOUBLE, pulse DOUBLE,
    source VARCHAR, tags VARCHAR DEFAULT '[]', note VARCHAR,
    created_at TIMESTAMP DEFAULT current_timestamp
);

CREATE SEQUENCE IF NOT EXISTS uploads_seq START 1;
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY DEFAULT nextval('uploads_seq'),
    person_id INTEGER, filename VARCHAR, kind VARCHAR, sha256 VARCHAR,
    uploaded_at TIMESTAMP DEFAULT current_timestamp,
    status VARCHAR, summary VARCHAR
);

-- One row per person per day; rebuilt from the tables above after every import.
CREATE TABLE IF NOT EXISTS daily (
    person_id INTEGER, day DATE,
    steps DOUBLE, distance_km DOUBLE, flights DOUBLE, active_kcal DOUBLE, basal_kcal DOUBLE,
    exercise_min DOUBLE, stand_hours DOUBLE,
    hr_mean DOUBLE, hr_min DOUBLE, hr_max DOUBLE, resting_hr DOUBLE, walking_hr DOUBLE,
    hrv DOUBLE, resp_rate DOUBLE, spo2 DOUBLE, wrist_temp DOUBLE, vo2max DOUBLE,
    weight_kg DOUBLE,
    sleep_min DOUBLE, deep_min DOUBLE, core_min DOUBLE, rem_min DOUBLE, awake_min DOUBLE,
    bedtime_min DOUBLE, waketime_min DOUBLE,
    workout_min DOUBLE, workouts INTEGER,
    bp_sys DOUBLE, bp_dia DOUBLE, bp_n INTEGER
);
"""

PERSON_TABLES = ["samples", "events", "sleep_segments", "workouts", "activity_summaries",
                 "bp_readings", "uploads", "daily"]


class Store:
    """Thread-safe wrapper around a single DuckDB connection."""

    def __init__(self, path: Path | str | None = None):
        self.path = str(path or config.db_path())
        self._con = duckdb.connect(self.path)
        self._lock = threading.RLock()
        with self._lock:
            self._con.execute(SCHEMA)

    @contextmanager
    def conn(self):
        with self._lock:
            yield self._con

    def close(self):
        with self._lock:
            self._con.close()

    # ---- people ---------------------------------------------------------------
    def people(self) -> list[dict]:
        with self.conn() as con:
            rows = con.execute("SELECT * FROM people ORDER BY id").fetchdf()
        return [_person(r) for r in rows.to_dict("records")]

    def person(self, person_id: int) -> dict | None:
        with self.conn() as con:
            df = con.execute("SELECT * FROM people WHERE id = ?", [person_id]).fetchdf()
        return _person(df.iloc[0].to_dict()) if len(df) else None

    def person_by_name(self, name: str) -> dict | None:
        with self.conn() as con:
            df = con.execute("SELECT * FROM people WHERE lower(name) = lower(?)", [name]).fetchdf()
        return _person(df.iloc[0].to_dict()) if len(df) else None

    def add_person(self, name: str, **fields) -> int:
        with self.conn() as con:
            pid = con.execute("INSERT INTO people (name) VALUES (?) RETURNING id", [name.strip()]).fetchone()[0]
        if fields:
            self.update_person(pid, **fields)
        return pid

    def update_person(self, person_id: int, **fields):
        allowed = {"name", "birth_year", "sex", "medications", "inbox_dir", "publish_passphrase"}
        sets, vals = [], []
        for key, val in fields.items():
            if key not in allowed:
                raise ValueError(f"unknown field {key}")
            if key == "medications" and not isinstance(val, str):
                val = json.dumps(val)
            sets.append(f"{key} = ?")
            vals.append(val)
        if sets:
            with self.conn() as con:
                con.execute(f"UPDATE people SET {', '.join(sets)} WHERE id = ?", [*vals, person_id])

    def delete_person(self, person_id: int):
        with self.conn() as con:
            for table in PERSON_TABLES:
                con.execute(f"DELETE FROM {table} WHERE person_id = ?", [person_id])
            con.execute("DELETE FROM people WHERE id = ?", [person_id])


def _person(row: dict) -> dict:
    row = {k: (None if _isnan(v) else v) for k, v in row.items()}
    try:
        row["medications"] = json.loads(row.get("medications") or "[]")
    except json.JSONDecodeError:
        row["medications"] = []
    if row.get("birth_year") is not None:
        row["birth_year"] = int(row["birth_year"])
    return row


def _isnan(v) -> bool:
    try:
        return v != v  # NaN / NaT
    except Exception:
        return False
