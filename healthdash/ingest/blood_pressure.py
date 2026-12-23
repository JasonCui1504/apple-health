"""
Blood pressure readings: typed in by hand, imported from a CSV file (e.g. from the
iHealth app), or found inside the Apple Health export.

Duplicates: if a reading with the same top and bottom number already exists in the
same minute, it isn't added again. So a reading that arrives both through Apple
Health and through a CSV is only counted once.
"""

import csv
import io
import json
import re

import pandas as pd

from healthdash import config, db
from healthdash.ingest.apple_export import ImportProblem

# The tags you can tick when entering a reading.  short name -> label on screen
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


def save_readings(person_id, readings):
    """
    Save a list of readings. Each reading is a dictionary like:
        {"ts": "2026-03-01 07:30", "systolic": 131, "diastolic": 84,
         "pulse": 70, "source": "Manual entry", "tags": ["coffee"], "note": "left arm"}
    (pulse, tags and note are optional). Returns how many were new.
    """
    if not readings:
        return 0
    table = pd.DataFrame(readings)
    for column in ["pulse", "note", "phone_id"]:
        if column not in table:
            table[column] = None
    if "tags" not in table:
        table["tags"] = None
    table["tags"] = [tags_to_text(tags) for tags in table["tags"]]
    table["ts"] = pd.to_datetime(table["ts"])
    table["person_id"] = person_id
    table = table[["person_id", "ts", "systolic", "diastolic", "pulse", "source", "tags", "note", "phone_id"]]

    # Throw away impossible numbers (typos, or a cuff error code).
    sensible = table["systolic"].between(50, 300) & table["diastolic"].between(30, 200)
    table = table[sensible].copy()
    table["minute"] = table["ts"].dt.floor("min")

    # Count before and after, so we can say how many were new.
    before = db.query_value("SELECT count(*) FROM bp_readings WHERE person_id = ?", [person_id])
    _insert_skipping_same_minute(table)
    after = db.query_value("SELECT count(*) FROM bp_readings WHERE person_id = ?", [person_id])
    return int(after - before)


def _insert_skipping_same_minute(table):
    """Insert readings unless the same numbers already exist in the same minute."""
    for row in table.to_dict("records"):
        exists = db.query_value("""
            SELECT count(*) FROM bp_readings
            WHERE person_id = ? AND date_trunc('minute', ts) = ? AND systolic = ? AND diastolic = ?""",
            [row["person_id"], row["minute"], row["systolic"], row["diastolic"]])
        if exists:
            continue
        db.execute("""
            INSERT INTO bp_readings (person_id, ts, systolic, diastolic, pulse, source, tags, note, phone_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [row["person_id"], row["ts"], row["systolic"], row["diastolic"], _none_if_missing(row["pulse"]),
             row["source"], row["tags"], _none_if_missing(row["note"]),
             _none_if_missing(row["phone_id"])])


def add_reading_by_hand(person_id, when, systolic, diastolic, pulse=None, tags=None, note=None):
    """The 'Add a blood pressure reading' form. Returns 1 if saved, 0 if it was a duplicate."""
    if not (50 <= systolic <= 300 and 30 <= diastolic <= 200):
        raise ImportProblem("Those numbers look off. Systolic is the top number (e.g. 128), "
                            "diastolic the bottom (e.g. 82).")
    if diastolic >= systolic:
        raise ImportProblem("The top number (systolic) should be bigger than the bottom number (diastolic).")
    known_tags = []
    for tag in tags or []:
        if tag in TAGS:
            known_tags.append(tag)
    note = (note or "").strip() or None
    return save_readings(person_id, [{"ts": when, "systolic": systolic, "diastolic": diastolic,
                                      "pulse": pulse, "source": "Manual entry",
                                      "tags": known_tags, "note": note}])


def save_phone_reading(person_id, phone_id, when, systolic, diastolic, pulse=None):
    """A reading from the phone app (see phone.py). Returns True if it was new."""
    already_here = db.query_value("SELECT count(*) FROM bp_readings WHERE person_id = ? AND phone_id = ?",
                                  [person_id, phone_id])
    if already_here:
        return False
    if diastolic >= systolic:
        raise ValueError("top number isn't bigger than the bottom number")
    return save_readings(person_id, [{"ts": when, "systolic": systolic, "diastolic": diastolic, "pulse": pulse,
                                      "source": "Phone app", "phone_id": phone_id}]) > 0


def delete_phone_reading(person_id, phone_id):
    """The phone app's "delete" button. Returns True if the reading was here."""
    found = db.query_value("SELECT count(*) FROM bp_readings WHERE person_id = ? AND phone_id = ?",
                           [person_id, phone_id])
    db.execute("DELETE FROM bp_readings WHERE person_id = ? AND phone_id = ?", [person_id, phone_id])
    return found > 0


def change_tags(person_id, reading_id, tags, note=None):
    """Change the tags and note on a reading that's already saved."""
    known_tags = []
    for tag in tags or []:
        if tag in TAGS:
            known_tags.append(tag)
    note = (note or "").strip() or None
    db.execute("UPDATE bp_readings SET tags = ?, note = ? WHERE id = ? AND person_id = ?",
               [json.dumps(known_tags), note, reading_id, person_id])


def delete_reading(person_id, reading_id):
    db.execute("DELETE FROM bp_readings WHERE id = ? AND person_id = ?", [reading_id, person_id])


def tags_to_text(tags):
    """Tags are stored as text like '["coffee", "stress"]'."""
    if isinstance(tags, str):
        return tags
    return json.dumps(list(tags or []))


def _none_if_missing(value):
    if value is None:
        return None
    try:
        if value != value:  # NaN
            return None
    except Exception:
        pass
    return value


# ---------------------------------------------------------------------------------
# CSV files
# ---------------------------------------------------------------------------------
# Different apps name their columns differently. For each thing we need, these are the
# column names we recognise (compared in lower case, ignoring anything in brackets,
# so "SYS(mmHg)" counts as "sys"). Add more here if an app uses different names.
COLUMN_NAMES = {
    "datetime": ["date/time", "datetime", "measurement time", "measured at", "time measured", "timestamp"],
    "date": ["date", "measurement date", "day"],
    "time": ["time", "hour"],
    "systolic": ["sys", "systolic", "sbp", "upper", "high"],
    "diastolic": ["dia", "diastolic", "dbp", "lower", "low"],
    "pulse": ["pulse", "pr", "heart rate", "hr", "bpm", "pul"],
    "note": ["note", "notes", "comment", "remark", "memo"],
}


def simplify_header(header):
    """'SYS(mmHg)' -> 'sys'"""
    without_brackets = re.sub(r"\(.*?\)|\[.*?\]", "", header)
    return without_brackets.strip().lower()


def find_columns(headers):
    """Work out which CSV column is which. Returns e.g. {"systolic": "SYS(mmHg)", ...}."""
    found = {}
    for wanted, names in COLUMN_NAMES.items():
        for header in headers:
            if header in found.values():
                continue
            simple = simplify_header(header)
            if simple in names:
                found[wanted] = header
                break
    return found


def import_blood_pressure_csv(person_id, path):
    """Import a blood pressure CSV. Returns {"bp_readings": new, "rows": read, "skipped": bad rows}."""
    if path.stat().st_size > config.MAX_CSV_BYTES:
        raise ImportProblem("That CSV is too large to be a blood pressure log.")
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    lines = text.splitlines()

    # Some apps put a title line above the header: start at the first line mentioning "sys".
    header_line = 0
    for number, line in enumerate(lines[:20]):
        if re.search(r"sys|systolic", line, re.IGNORECASE):
            header_line = number
            break
    lines = lines[header_line:]

    # Work out whether the file uses commas, semicolons or tabs.
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:5]), delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = csv.DictReader(io.StringIO("\n".join(lines)), dialect=dialect)
    columns = find_columns(rows.fieldnames or [])

    has_date = "datetime" in columns or "date" in columns
    if "systolic" not in columns or "diastolic" not in columns or not has_date:
        raise ImportProblem("Couldn't find date, systolic and diastolic columns in that CSV. "
                            "Columns seen: " + ", ".join(rows.fieldnames or []))

    readings = []
    skipped = 0
    for row in rows:
        try:
            if "datetime" in columns:
                when_text = row[columns["datetime"]]
            else:
                when_text = row[columns["date"]] + " " + (row.get(columns.get("time", ""), "") or "")
            when = pd.to_datetime(when_text.strip(), dayfirst=False)  # US dates: month first
            systolic = float(row[columns["systolic"]])
            diastolic = float(row[columns["diastolic"]])
        except (ValueError, TypeError, KeyError):
            skipped = skipped + 1
            continue
        pulse = None
        if "pulse" in columns:
            try:
                pulse = float(row[columns["pulse"]])
            except (ValueError, TypeError):
                pulse = None
        note = None
        if "note" in columns:
            note = (row.get(columns["note"]) or "").strip() or None
        readings.append({"ts": when, "systolic": systolic, "diastolic": diastolic, "pulse": pulse,
                         "source": "CSV import", "note": note})

    added = save_readings(person_id, readings)
    return {"bp_readings": added, "rows": len(readings), "skipped": skipped}
