"""Blood pressure: manual entry, iHealth/other CSV import, and de-duplicated inserts.

A reading is considered a duplicate if the same person already has one in the same
minute with the same systolic/diastolic values - so a reading that arrives both via
Apple Health and via a CSV (or typed by hand) is only counted once.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from .. import config
from ..db import Store
from .apple_export import ImportErrorUser

TAGS = {
    "meds": "Took BP meds",
    "coffee": "Coffee / caffeine",
    "alcohol": "Alcohol last night",
    "stress": "Stressed",
    "exercise": "Just exercised",
    "poor_sleep": "Slept badly",
    "salty": "Salty meal",
    "unwell": "Feeling unwell",
}


def insert_readings(store: Store, pid: int, rows: list[dict]) -> int:
    """Insert readings, skipping duplicates. Returns number added."""
    if not rows:
        return 0
    df = pd.DataFrame(rows)
    for col in ("pulse", "note"):
        if col not in df:
            df[col] = None
    if "tags" not in df:
        df["tags"] = "[]"
    df["tags"] = df["tags"].apply(lambda t: t if isinstance(t, str) else json.dumps(list(t or [])))
    df["ts"] = pd.to_datetime(df["ts"])
    df["person_id"] = pid
    df = df[["person_id", "ts", "systolic", "diastolic", "pulse", "source", "tags", "note"]]
    with store.conn() as con:
        con.register("bp_df", df)
        n = con.execute("""
            INSERT INTO bp_readings (person_id, ts, systolic, diastolic, pulse, source, tags, note)
            SELECT DISTINCT ON (date_trunc('minute', ts), systolic, diastolic)
                   person_id, ts, systolic, diastolic, pulse, source, tags, note
            FROM bp_df s
            WHERE s.systolic BETWEEN 50 AND 300 AND s.diastolic BETWEEN 30 AND 200
              AND NOT EXISTS (
                SELECT 1 FROM bp_readings t
                WHERE t.person_id = s.person_id
                  AND date_trunc('minute', t.ts) = date_trunc('minute', s.ts)
                  AND t.systolic = s.systolic AND t.diastolic = s.diastolic)
        """).fetchone()
        con.unregister("bp_df")
    return int(n[0]) if n else 0


def add_manual(store: Store, pid: int, ts: datetime, systolic: float, diastolic: float,
               pulse: float | None = None, tags: list[str] | None = None, note: str | None = None) -> int:
    if not (50 <= systolic <= 300 and 30 <= diastolic <= 200):
        raise ImportErrorUser("Those numbers look off. Systolic is the top number (e.g. 128), diastolic the bottom (e.g. 82).")
    if diastolic >= systolic:
        raise ImportErrorUser("The top number (systolic) should be bigger than the bottom number (diastolic).")
    tags = [t for t in (tags or []) if t in TAGS]
    return insert_readings(store, pid, [{"ts": ts, "systolic": systolic, "diastolic": diastolic,
                                         "pulse": pulse, "source": "Manual entry",
                                         "tags": tags, "note": (note or "").strip() or None}])


def update_tags(store: Store, pid: int, reading_id: int, tags: list[str], note: str | None):
    tags = [t for t in tags if t in TAGS]
    with store.conn() as con:
        con.execute("UPDATE bp_readings SET tags = ?, note = ? WHERE id = ? AND person_id = ?",
                    [json.dumps(tags), (note or "").strip() or None, reading_id, pid])


def delete_reading(store: Store, pid: int, reading_id: int):
    with store.conn() as con:
        con.execute("DELETE FROM bp_readings WHERE id = ? AND person_id = ?", [reading_id, pid])


# ---- CSV import ------------------------------------------------------------------

_ALIASES = {
    "datetime": ["date/time", "datetime", "measurement time", "measured at", "time measured", "timestamp"],
    "date": ["date", "measurement date", "day"],
    "time": ["time", "measurement time of day", "hour"],
    "systolic": ["sys", "systolic", "sbp", "upper", "high"],
    "diastolic": ["dia", "diastolic", "dbp", "lower", "low"],
    "pulse": ["pulse", "pr", "heart rate", "hr", "bpm", "pul"],
    "note": ["note", "notes", "comment", "remark", "memo"],
}


def _norm(h: str) -> str:
    return re.sub(r"\(.*?\)|\[.*?\]", "", h).strip().lower()


def _find_columns(headers: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    normed = {h: _norm(h) for h in headers}
    for field, aliases in _ALIASES.items():
        for h, n in normed.items():
            if h in found.values():
                continue
            if n in aliases or any(n.startswith(a) for a in aliases if len(a) > 3):
                found[field] = h
                break
    return found


def import_csv(store: Store, pid: int, path: Path) -> dict:
    path = Path(path)
    if path.stat().st_size > config.MAX_CSV_BYTES:
        raise ImportErrorUser("That CSV is too large to be a blood pressure log.")
    raw = path.read_bytes().decode("utf-8-sig", errors="replace")
    # Some exports have a title line before the header: find the first line mentioning sys.
    lines = raw.splitlines()
    start = next((i for i, l in enumerate(lines[:20]) if re.search(r"sys|systolic", l, re.I)), 0)
    sample = "\n".join(lines[start:start + 5])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])), dialect=dialect)
    cols = _find_columns(reader.fieldnames or [])
    if "systolic" not in cols or "diastolic" not in cols or not ({"datetime", "date"} & cols.keys()):
        raise ImportErrorUser(
            "Couldn't find date, systolic and diastolic columns in that CSV. "
            f"Columns seen: {', '.join(reader.fieldnames or [])}")
    rows, skipped = [], 0
    for r in reader:
        try:
            when = r[cols["datetime"]] if "datetime" in cols else \
                f"{r[cols['date']]} {r.get(cols.get('time', ''), '') or ''}".strip()
            ts = pd.to_datetime(when, dayfirst=False)
            sys_v, dia_v = float(r[cols["systolic"]]), float(r[cols["diastolic"]])
        except (ValueError, TypeError, KeyError):
            skipped += 1
            continue
        pulse = _num(r.get(cols.get("pulse", ""), ""))
        rows.append({"ts": ts, "systolic": sys_v, "diastolic": dia_v, "pulse": pulse,
                     "source": "CSV import", "note": (r.get(cols.get("note", ""), "") or "").strip() or None})
    added = insert_readings(store, pid, rows)
    return {"bp_readings": added, "rows": len(rows), "skipped": skipped}


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None
