"""
The database: one file (~/HealthDash/health.duckdb) that holds everything.

How to use it from other files:

    from healthdash import db
    db.open_database()                                   # once, at startup
    people = db.query("SELECT * FROM people")            # read  -> a pandas table
    db.execute("DELETE FROM bp_readings WHERE id = ?", [5])   # change something

The "?" marks are filled in, in order, from the list you pass. Always use them
instead of pasting values into the SQL text: it keeps odd characters (like an
apostrophe in a name) from breaking the query.

Only one program can have the database open at a time. If the dashboard is running,
command-line imports will say the database is busy: stop the dashboard first.
"""

import json
import threading

import duckdb

from healthdash import config

# The single open connection, shared by the whole program.
_connection = None
# The web app answers several requests at once; this lock makes them take turns
# using the database so they never trip over each other.
_lock = threading.RLock()


# ---------------------------------------------------------------------------------
# The tables. Each "CREATE TABLE IF NOT EXISTS" runs every time the app starts
# but only does anything the very first time.
# ---------------------------------------------------------------------------------
SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS people_seq START 1;
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY DEFAULT nextval('people_seq'),
    name VARCHAR NOT NULL,
    birth_year INTEGER,
    sex VARCHAR,
    medications VARCHAR DEFAULT '[]',   -- a list like [{"name": "Amlodipine 5 mg", "time": "08:00"}]
                                        -- (also "start" and "end" dates, if filled in)
    inbox_dir VARCHAR,                  -- folder to watch for new exports
    publish_passphrase VARCHAR,         -- the key for this person's page on the website
    created_at TIMESTAMP DEFAULT current_timestamp
);
-- Added later; this line adds it to databases made before it existed.
-- A list like [{"type": "steps", "target": 7000}]. Empty = use the suggested goals (goals.py).
ALTER TABLE people ADD COLUMN IF NOT EXISTS goals VARCHAR;
-- Random secret behind this person's phone app (see phone.py).
ALTER TABLE people ADD COLUMN IF NOT EXISTS phone_secret VARCHAR;
-- Answers for the heart-risk estimate, like {"diabetes": false, "smoker": false} (see labs.py).
ALTER TABLE people ADD COLUMN IF NOT EXISTS health_facts VARCHAR;
-- Where the outdoor temperature is looked up (see weather.py). A city, never an address.
ALTER TABLE people ADD COLUMN IF NOT EXISTS city VARCHAR;
ALTER TABLE people ADD COLUMN IF NOT EXISTS latitude DOUBLE;
ALTER TABLE people ADD COLUMN IF NOT EXISTS longitude DOUBLE;
-- For the doctor's visit: dates, questions, missed doses (see visit.py).
ALTER TABLE people ADD COLUMN IF NOT EXISTS visit VARCHAR;
-- Whose dashboards this person's passphrase also opens on the website: a list of ids like [2, 3].
ALTER TABLE people ADD COLUMN IF NOT EXISTS linked VARCHAR;

-- Every number Apple Health recorded: heart rate, steps, HRV, ...
-- "type" is our short name (see ingest/apple_types.py). Types we don't use yet
-- are still saved under their Apple name, so future analyses can use old imports.
CREATE TABLE IF NOT EXISTS samples (
    person_id INTEGER, type VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP,
    value DOUBLE, unit VARCHAR, source VARCHAR
);

-- Yes/no style records (stood this hour, high heart rate alert, ...). Not sleep.
CREATE TABLE IF NOT EXISTS events (
    person_id INTEGER, type VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP,
    value VARCHAR, source VARCHAR
);

-- Sleep in pieces: "core 23:10-23:55", "deep 23:55-00:20", ...
CREATE TABLE IF NOT EXISTS sleep_segments (
    person_id INTEGER, start_ts TIMESTAMP, end_ts TIMESTAMP, stage VARCHAR, source VARCHAR
);

CREATE TABLE IF NOT EXISTS workouts (
    person_id INTEGER, activity VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP,
    duration_min DOUBLE, energy_kcal DOUBLE, distance_km DOUBLE, source VARCHAR
);

-- The Activity rings, one row per day.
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
-- The phone app's own id for a reading, so it can be deleted from the phone and never added twice.
ALTER TABLE bp_readings ADD COLUMN IF NOT EXISTS phone_id VARCHAR;

-- Standing-up checks: sitting, then 1 and 3 minutes after standing (see standing.py).
CREATE SEQUENCE IF NOT EXISTS standing_seq START 1;
CREATE TABLE IF NOT EXISTS standing_checks (
    id INTEGER PRIMARY KEY DEFAULT nextval('standing_seq'),
    person_id INTEGER, ts TIMESTAMP,
    sit_sys DOUBLE, sit_dia DOUBLE, sit_pulse DOUBLE,
    one_sys DOUBLE, one_dia DOUBLE, one_pulse DOUBLE,
    three_sys DOUBLE, three_dia DOUBLE, three_pulse DOUBLE,
    dizzy BOOLEAN, phone_id VARCHAR
);

-- Numbers from blood and urine test reports, typed in on the Labs page (see labs.py).
-- "value" is in our standard unit; typed_value and typed_unit are what's on the paper.
CREATE SEQUENCE IF NOT EXISTS labs_seq START 1;
CREATE TABLE IF NOT EXISTS lab_results (
    id INTEGER PRIMARY KEY DEFAULT nextval('labs_seq'),
    person_id INTEGER, day DATE, test VARCHAR, value DOUBLE,
    typed_value DOUBLE, typed_unit VARCHAR,
    created_at TIMESTAMP DEFAULT current_timestamp
);

-- The average outdoor temperature each day, in the person's city.
CREATE TABLE IF NOT EXISTS weather (person_id INTEGER, day DATE, temp_c DOUBLE);

-- A history of every file imported.
CREATE SEQUENCE IF NOT EXISTS uploads_seq START 1;
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY DEFAULT nextval('uploads_seq'),
    person_id INTEGER, filename VARCHAR, kind VARCHAR, sha256 VARCHAR,
    uploaded_at TIMESTAMP DEFAULT current_timestamp,
    status VARCHAR, summary VARCHAR
);

-- One tidy row per person per day, rebuilt after every import (see metrics.py).
-- This is what most analyses read.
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

# Tables that hold a person's data (used when deleting a person).
PERSON_TABLES = ["samples", "events", "sleep_segments", "workouts", "activity_summaries",
                 "bp_readings", "uploads", "daily", "lab_results", "weather", "standing_checks"]


# ---------------------------------------------------------------------------------
# Opening, closing, reading and writing
# ---------------------------------------------------------------------------------
def open_database(path=None):
    """Open the database file (creating it and its tables if needed)."""
    global _connection
    with _lock:
        if _connection is not None:
            _connection.close()
        _connection = duckdb.connect(str(path or config.db_path()))
        _connection.execute(SCHEMA)


def close_database():
    global _connection
    with _lock:
        if _connection is not None:
            _connection.close()
            _connection = None


def query(sql, params=None):
    """Run a SELECT and get the result back as a pandas table (DataFrame)."""
    with _lock:
        return _connection.execute(sql, params or []).fetchdf()


def query_value(sql, params=None):
    """Run a SELECT that returns a single value (like a count) and get that value."""
    with _lock:
        row = _connection.execute(sql, params or []).fetchone()
    if row is None:
        return None
    return row[0]


def execute(sql, params=None):
    """Run an INSERT / UPDATE / DELETE."""
    with _lock:
        _connection.execute(sql, params or [])


def insert_new_rows(table, dataframe, columns, match_on):
    """
    Add rows from a pandas table to a database table, skipping any row that is
    already there. `match_on` lists the columns that decide "same row".
    Returns how many rows were actually added.

    This is what makes re-importing the same Apple export harmless.
    """
    if len(dataframe) == 0:
        return 0
    column_list = ", ".join(columns)
    match_list = ", ".join(match_on)
    same_row = " AND ".join("old." + c + " IS NOT DISTINCT FROM new." + c for c in match_on)
    sql = (
        "INSERT INTO " + table + " (" + column_list + ") "
        "SELECT " + column_list + " FROM "
        "(SELECT DISTINCT ON (" + match_list + ") * FROM incoming) AS new "
        "WHERE NOT EXISTS (SELECT 1 FROM " + table + " AS old WHERE " + same_row + ")"
    )
    with _lock:
        _connection.register("incoming", dataframe[columns])
        try:
            result = _connection.execute(sql).fetchone()
        finally:
            _connection.unregister("incoming")
    if result is None:
        return 0
    return int(result[0])


def replace_rows_for_person(table, person_id, dataframe):
    """Delete a person's rows from a table and put new ones in (used for `daily`)."""
    with _lock:
        _connection.execute("DELETE FROM " + table + " WHERE person_id = ?", [person_id])
        if len(dataframe):
            _connection.register("incoming", dataframe)
            try:
                _connection.execute("INSERT INTO " + table + " SELECT * FROM incoming")
            finally:
                _connection.unregister("incoming")


def table_columns(table):
    """The column names of a table, in order."""
    with _lock:
        rows = _connection.execute("DESCRIBE " + table).fetchall()
    return [row[0] for row in rows]


# ---------------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------------
def get_people():
    """All people, as a list of dictionaries."""
    table = query("SELECT * FROM people ORDER BY id")
    people = []
    for row in table.to_dict("records"):
        people.append(_clean_person(row))
    return people


def get_person(person_id):
    """One person as a dictionary, or None if there's no such person."""
    table = query("SELECT * FROM people WHERE id = ?", [person_id])
    if len(table) == 0:
        return None
    return _clean_person(table.to_dict("records")[0])


def get_person_by_name(name):
    table = query("SELECT * FROM people WHERE lower(name) = lower(?)", [name])
    if len(table) == 0:
        return None
    return _clean_person(table.to_dict("records")[0])


def add_person(name, birth_year=None, sex=None, medications=None, inbox_dir=None,
               publish_passphrase=None):
    """Create a person and return their new id number."""
    with _lock:
        new_id = _connection.execute("INSERT INTO people (name) VALUES (?) RETURNING id",
                                     [name.strip()]).fetchone()[0]
    update_person(new_id, birth_year=birth_year, sex=sex, medications=medications or [],
                  inbox_dir=inbox_dir, publish_passphrase=publish_passphrase)
    return new_id


def update_person(person_id, **changes):
    """
    Change some of a person's details, e.g. update_person(1, birth_year=1961).
    Only the details you name are changed.
    """
    allowed = ["name", "birth_year", "sex", "medications", "inbox_dir", "publish_passphrase", "goals",
               "phone_secret", "health_facts", "city", "latitude", "longitude", "visit", "linked"]
    for field_name, value in changes.items():
        if field_name not in allowed:
            raise ValueError("Unknown person field: " + field_name)
        if field_name == "medications":
            value = json.dumps(value or [])
        if field_name in ["goals", "health_facts", "visit", "linked"] and value is not None:
            value = json.dumps(value)
        # Safe to put field_name in the SQL: it was checked against the allowed list.
        execute("UPDATE people SET " + field_name + " = ? WHERE id = ?", [value, person_id])


def delete_person(person_id):
    """Remove a person and every piece of their data."""
    for table in PERSON_TABLES:
        execute("DELETE FROM " + table + " WHERE person_id = ?", [person_id])
    execute("DELETE FROM people WHERE id = ?", [person_id])


def _clean_person(row):
    """Tidy a row from the people table into a plain dictionary."""
    person = {}
    for key, value in row.items():
        if _is_missing(value):
            value = None
        person[key] = value
    try:
        person["medications"] = json.loads(person.get("medications") or "[]")
    except json.JSONDecodeError:
        person["medications"] = []
    if person.get("goals") is not None:
        try:
            person["goals"] = json.loads(person["goals"])
        except json.JSONDecodeError:
            person["goals"] = None
    person["linked"] = json.loads(person.get("linked") or "[]")
    for field_name in ["health_facts", "visit"]:
        try:
            person[field_name] = json.loads(person.get(field_name) or "{}")
        except json.JSONDecodeError:
            person[field_name] = {}
    if person.get("birth_year") is not None:
        person["birth_year"] = int(person["birth_year"])
    return person


def _is_missing(value):
    # Empty values from the database come back as NaN ("not a number"), which is the
    # only value that isn't equal to itself.
    try:
        return value != value
    except Exception:
        return False
