"""
The daily summary: one row per person per day (the `daily` table).

After every import we rebuild it from the raw records. Most of the dashboard and the
analyses read from this table rather than the millions of raw records.

Three choices worth knowing about:

1. Steps (and distance, calories, ...) are counted by BOTH the iPhone and the Watch.
   Adding them up would double-count. So for each hour we take whichever device
   counted more, then add up the hours. This closely matches what the Health app shows.

2. A night of sleep belongs to the day you wake up. We date each piece of sleep by its
   start time plus 6 hours: 11:30 pm -> next day, 2:00 am -> same day.
   If both the Watch and the iPhone recorded the night, we keep the Watch (it has stages).

3. Blood pressure is averaged per day here; the analyses use individual sittings.
"""

import pandas as pd

from healthdash import db
from healthdash.standing import NOT_STANDING

# Measurements that are added up over the day (and recorded by several devices).
ADD_UP = ["steps", "distance_km", "flights", "active_kcal", "basal_kcal", "exercise_min"]
# Measurements that are averaged over the day.
AVERAGE = ["resting_hr", "walking_hr", "hrv", "resp_rate", "spo2", "vo2max", "weight_kg"]


def rebuild_daily(person_id):
    """Recalculate the daily table for one person. Returns the number of days."""
    pieces = [
        added_up_per_day(person_id),
        averaged_per_day(person_id),
        heart_rate_per_day(person_id),
        wrist_temperature_per_day(person_id),
        stand_hours_per_day(person_id),
        sleep_per_night(person_id),
        workouts_per_day(person_id),
        blood_pressure_per_day(person_id),
    ]
    non_empty = []
    for piece in pieces:
        if len(piece) > 0:
            non_empty.append(piece)

    columns = db.table_columns("daily")
    if not non_empty:
        db.replace_rows_for_person("daily", person_id, pd.DataFrame(columns=columns))
        return 0

    # Put the pieces side by side, matched up by day.
    daily = pd.concat(non_empty, axis=1, sort=True)
    daily.index = pd.to_datetime(daily.index)
    daily = daily.groupby(level=0).first().sort_index()
    daily.index.name = "day"
    daily = daily.reset_index()
    daily["person_id"] = person_id
    for column in columns:
        if column not in daily:
            daily[column] = None
    db.replace_rows_for_person("daily", person_id, daily[columns])
    return len(daily)


def added_up_per_day(person_id):
    type_list = "'" + "', '".join(ADD_UP) + "'"
    table = db.query("""
        WITH per_hour_per_device AS (
            SELECT type, date_trunc('hour', start_ts) AS hour, source, sum(value) AS total
            FROM samples WHERE person_id = ? AND type IN (""" + type_list + """)
            GROUP BY type, hour, source),
        best_device_per_hour AS (
            SELECT type, hour, max(total) AS total FROM per_hour_per_device GROUP BY type, hour)
        SELECT CAST(hour AS DATE) AS day, type, sum(total) AS value
        FROM best_device_per_hour GROUP BY day, type""", [person_id])
    return one_column_per_type(table)


def averaged_per_day(person_id):
    type_list = "'" + "', '".join(AVERAGE) + "'"
    table = db.query("""
        SELECT CAST(start_ts AS DATE) AS day, type, avg(value) AS value FROM samples
        WHERE person_id = ? AND type IN (""" + type_list + """) GROUP BY day, type""", [person_id])
    return one_column_per_type(table)


def one_column_per_type(table):
    """Turn rows like (day, 'steps', 8000) into a table with a 'steps' column."""
    if len(table) == 0:
        return pd.DataFrame()
    return table.pivot_table(index="day", columns="type", values="value", aggfunc="first")


def heart_rate_per_day(person_id):
    table = db.query("""
        SELECT CAST(start_ts AS DATE) AS day, avg(value) AS hr_mean, min(value) AS hr_min, max(value) AS hr_max
        FROM samples WHERE person_id = ? AND type = 'heart_rate' GROUP BY day""", [person_id])
    return table.set_index("day")


def wrist_temperature_per_day(person_id):
    # Measured overnight; dated by the morning it ends.
    table = db.query("""
        SELECT CAST(end_ts AS DATE) AS day, avg(value) AS wrist_temp FROM samples
        WHERE person_id = ? AND type = 'wrist_temp' GROUP BY day""", [person_id])
    return table.set_index("day")


def stand_hours_per_day(person_id):
    # Prefer the Activity ring number; fall back to counting "stood this hour" records.
    rings = db.query("SELECT day, stand_hours FROM activity_summaries WHERE person_id = ?", [person_id])
    counted = db.query("""
        SELECT CAST(start_ts AS DATE) AS day, count(DISTINCT date_trunc('hour', start_ts)) AS counted
        FROM events WHERE person_id = ? AND type = 'AppleStandHour'
          AND value = 'HKCategoryValueAppleStandHourStood' GROUP BY day""", [person_id])
    if len(rings) == 0 and len(counted) == 0:
        return pd.DataFrame()
    both = pd.merge(rings, counted, on="day", how="outer")
    both["stand_hours"] = both["stand_hours"].fillna(both["counted"])
    return both[["day", "stand_hours"]].set_index("day")


def workouts_per_day(person_id):
    table = db.query("""
        SELECT CAST(start_ts AS DATE) AS day, sum(duration_min) AS workout_min, count(*) AS workouts
        FROM workouts WHERE person_id = ? GROUP BY day""", [person_id])
    return table.set_index("day")


def blood_pressure_per_day(person_id):
    table = db.query("""
        SELECT CAST(ts AS DATE) AS day, avg(systolic) AS bp_sys, avg(diastolic) AS bp_dia, count(*) AS bp_n
        FROM bp_readings WHERE person_id = ? AND """ + NOT_STANDING + " GROUP BY day", [person_id])
    return table.set_index("day")


def sleep_per_night(person_id):
    # Total minutes in each stage, per night and per device.
    pieces = db.query("""
        SELECT CAST(start_ts + INTERVAL 6 HOUR AS DATE) AS day, source, stage,
               sum(epoch(end_ts - start_ts)) / 60.0 AS minutes,
               min(start_ts) AS first_start, max(end_ts) AS last_end
        FROM sleep_segments WHERE person_id = ? AND end_ts > start_ts
        GROUP BY day, source, stage""", [person_id])
    if len(pieces) == 0:
        return pd.DataFrame()

    asleep_stages = ["core", "deep", "rem", "asleep"]
    nights = []
    for day, night in pieces.groupby("day"):
        source = best_sleep_source(night)
        night = night[night["source"] == source]
        asleep = night[night["stage"].isin(asleep_stages)]
        asleep_minutes = float(asleep["minutes"].sum())
        if asleep_minutes < 60:
            continue  # a nap or a fragment, not a night
        bed_time = asleep["first_start"].min()
        wake_time = asleep["last_end"].max()
        nights.append({
            "day": day,
            "sleep_min": asleep_minutes,
            "deep_min": minutes_in(night, "deep"),
            "core_min": minutes_in(night, "core"),
            "rem_min": minutes_in(night, "rem"),
            "awake_min": minutes_in(night, "awake") or 0.0,
            "bedtime_min": minutes_from_midnight(bed_time),
            "waketime_min": wake_time.hour * 60 + wake_time.minute,
        })
    if not nights:
        return pd.DataFrame()
    return pd.DataFrame(nights).set_index("day")


def best_sleep_source(night):
    """Pick the device with the most detail: one with sleep stages, then the most sleep."""
    best_source = None
    best_score = None
    for source, rows in night.groupby("source"):
        has_stages = rows["stage"].isin(["core", "deep", "rem"]).any()
        asleep = rows[rows["stage"].isin(["core", "deep", "rem", "asleep"])]["minutes"].sum()
        score = (has_stages, asleep)
        if best_score is None or score > best_score:
            best_source, best_score = source, score
    return best_source


def minutes_in(night, stage):
    rows = night[night["stage"] == stage]
    if len(rows) == 0:
        return None
    return float(rows["minutes"].sum())


def minutes_from_midnight(timestamp):
    """11:30 pm -> -30, 12:45 am -> 45. Makes bedtimes around midnight easy to average."""
    minutes = timestamp.hour * 60 + timestamp.minute
    if minutes >= 12 * 60:
        return minutes - 24 * 60
    return minutes


# ---------------------------------------------------------------------------------
# Loading for analysis
# ---------------------------------------------------------------------------------
def load_daily(person_id):
    """The daily table for one person, with the day as the row label."""
    table = db.query("SELECT * FROM daily WHERE person_id = ? ORDER BY day", [person_id])
    table["day"] = pd.to_datetime(table["day"])
    return table.set_index("day").drop(columns=["person_id"])


def load_readings(person_id):
    """All blood pressure readings for one person, oldest first (not the standing ones: see standing.py)."""
    table = db.query("SELECT * FROM bp_readings WHERE person_id = ? AND " + NOT_STANDING + " ORDER BY ts", [person_id])
    table["ts"] = pd.to_datetime(table["ts"])
    return table
