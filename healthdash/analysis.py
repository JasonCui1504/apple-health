"""
Shared tools for the insights: loading one person's data, and honest statistics.

Everything an insight needs comes in one dictionary called `data`, made by
load_person_data(person_id):

    data["person"]    the profile (name, birth_year, sex, medications)
    data["daily"]     one row per day (steps, sleep_min, resting_hr, hrv, ...)
    data["readings"]  every blood pressure reading
    data["sittings"]  readings taken within 10 minutes of each other, averaged
                      together, plus what was going on (last night's sleep, yesterday's
                      steps, ...). Most blood pressure analyses use these.
    data["labs"]      numbers typed in from blood and urine tests (often empty; see labs.py)
    data["checks"]    standing-up checks (often empty; see standing.py)
    data["alerts"]    health alerts from the Watch (often empty; see watch_alerts.py)
    data["today"]     the most recent day with data (so "last 30 days" means the last
                      30 days of data, even if the latest export is a week old)
"""

import json

import numpy as np
import pandas as pd
from scipy import stats

from healthdash import db
from healthdash.language import CONFIDENCE_TEXT   # "Clear pattern" etc., in both languages
from healthdash.labs import load_labs
from healthdash.metrics import load_daily, load_readings
from healthdash.standing import load_checks
from healthdash.watch_alerts import load_alerts
from healthdash.weather import load_weather

# Readings closer together than this are one sitting. (Doctors suggest taking two
# readings a minute apart; counting them as two separate data points would make the
# analysis look more certain than it is.)
SITTING_GAP_MINUTES = 10


def load_person_data(person_id):
    person = db.get_person(person_id)
    daily = load_daily(person_id)
    readings = load_readings(person_id)
    return make_data(person, daily, readings, load_labs(person_id), load_weather(person_id),
                     load_checks(person_id), load_alerts(person_id))


def make_data(person, daily, readings, labs=None, weather=None, checks=None, alerts=None):
    """Build the `data` dictionary from already-loaded tables (tests use this directly)."""
    latest = []
    if len(daily):
        latest.append(daily.index.max())
    if len(readings):
        latest.append(readings["ts"].max().normalize())
    if latest:
        today = max(latest)
    else:
        today = pd.Timestamp.today().normalize()
    return {
        "person": person,
        "daily": daily,
        "readings": readings,
        "sittings": group_into_sittings(readings, daily, person, weather),
        "labs": labs,
        "checks": checks or [],
        "alerts": alerts or [],
        "today": today,
    }


def recent(data, column, days, skip_days=0):
    """
    The last `days` days of one daily column, ending `skip_days` before today.
    e.g. recent(data, "steps", 7) = last week's steps;
         recent(data, "steps", 28, skip_days=7) = the 4 weeks before that.
    Days with no value are left out.
    """
    daily = data["daily"]
    if column not in daily:
        return pd.Series(dtype=float)
    end = data["today"] - pd.Timedelta(days=skip_days)
    start = end - pd.Timedelta(days=days - 1)
    in_range = (daily.index >= start) & (daily.index <= end)
    return daily.loc[in_range, column].dropna()


def sittings_in_last(data, days, skip_days=0):
    """Blood pressure sittings from the last `days` days (optionally skipping the most recent ones)."""
    sittings = data["sittings"]
    if len(sittings) == 0:
        return sittings
    end = data["today"] - pd.Timedelta(days=skip_days)
    start = end - pd.Timedelta(days=days)
    return sittings[(sittings["day"] > start) & (sittings["day"] <= end)]


# ---------------------------------------------------------------------------------
# Sittings
# ---------------------------------------------------------------------------------
def group_into_sittings(readings, daily, person, weather=None):
    empty_columns = ["ts", "systolic", "diastolic", "pulse", "readings", "tags", "day", "hour", "period"]
    if len(readings) == 0:
        return pd.DataFrame(columns=empty_columns)

    readings = readings.sort_values("ts")
    sittings = []
    current = None
    for reading in readings.to_dict("records"):
        tags = json.loads(reading["tags"] or "[]")
        starts_new_sitting = (current is None or
                              (reading["ts"] - current["last_ts"]).total_seconds() > SITTING_GAP_MINUTES * 60)
        if starts_new_sitting:
            current = {"ts": reading["ts"], "last_ts": reading["ts"], "sys": [], "dia": [], "pulse": [], "tags": set()}
            sittings.append(current)
        current["last_ts"] = reading["ts"]
        current["sys"].append(reading["systolic"])
        current["dia"].append(reading["diastolic"])
        if reading["pulse"] is not None and reading["pulse"] == reading["pulse"]:
            current["pulse"].append(reading["pulse"])
        for tag in tags:
            current["tags"].add(tag)

    rows = []
    for sitting in sittings:
        hour = sitting["ts"].hour + sitting["ts"].minute / 60
        rows.append({
            "ts": sitting["ts"],
            "systolic": float(np.mean(sitting["sys"])),
            "diastolic": float(np.mean(sitting["dia"])),
            "pulse": float(np.mean(sitting["pulse"])) if sitting["pulse"] else np.nan,
            "readings": len(sitting["sys"]),
            "tags": sorted(sitting["tags"]),
            "day": sitting["ts"].normalize(),
            "hour": hour,
            "period": time_of_day(hour),
        })
    table = pd.DataFrame(rows)

    # What was going on around each sitting.
    # Same day: last night's sleep, that morning's HRV / resting heart rate.
    for column in ["sleep_min", "deep_min", "rem_min", "awake_min", "hrv", "resting_hr", "wrist_temp", "resp_rate"]:
        table[column] = value_on_day(daily, column, table["day"], days_before=0)
    # Previous day: activity (today's isn't finished yet when you take a morning reading).
    for column in ["steps", "exercise_min", "active_kcal", "stand_hours", "workout_min"]:
        table[column + "_prev"] = value_on_day(daily, column, table["day"], days_before=1)
    table["outdoor_temp"] = value_on_day(weather if weather is not None else [], "outdoor_temp", table["day"],
                                         days_before=0)
    table["hours_since_dose"] = [hours_since_dose(ts, person.get("medications") or []) for ts in table["ts"]]
    return table


def time_of_day(hour):
    if hour < 12:
        return "morning"
    if hour >= 17:
        return "evening"
    return "afternoon"


def value_on_day(daily, column, days, days_before):
    if column not in daily:
        return np.nan
    shifted = days - pd.Timedelta(days=days_before)
    return shifted.map(daily[column])


def taking_on(medication, day):
    """Was this medication being taken on this day? (Without dates we assume it was.)"""
    day = day.strftime("%Y-%m-%d")   # dates written like this can be compared as text
    if medication.get("start") and day < medication["start"]:
        return False
    if medication.get("end") and day >= medication["end"]:   # the end date is the first day without it
        return False
    return True


def hours_since_dose(timestamp, medications):
    """How many hours since the most recent usual dose time (None if no times are set)."""
    dose_hours = []
    for medication in medications:
        time_text = (medication or {}).get("time")
        if not time_text or not taking_on(medication, timestamp):
            continue
        try:
            hours, minutes = time_text.split(":")[:2]
            dose_hours.append(int(hours) + int(minutes) / 60)
        except ValueError:
            continue
    if not dose_hours:
        return np.nan
    now = timestamp.hour + timestamp.minute / 60
    gaps = []
    for dose in dose_hours:
        gaps.append((now - dose) % 24)
    return min(gaps)


# ---------------------------------------------------------------------------------
# Statistics. Each returns a plain dictionary, or None if there isn't enough data.
# ---------------------------------------------------------------------------------
def compare_groups(group_a, group_b):
    """
    Is group A different from group B on average?
    Returns {"diff": A minus B, "low"/"high": the likely range of that difference (95%),
             "p": chance of a difference this big by luck alone, "n_a"/"n_b": group sizes,
             "mean_a"/"mean_b": the two averages, "se_a"/"se_b": their uncertainty}.
    (This is Welch's t-test, the standard way to compare two averages.)
    """
    a = without_blanks(group_a)
    b = without_blanks(group_b)
    if len(a) < 3 or len(b) < 3:
        return None
    se_a = np.sqrt(a.var(ddof=1) / len(a))
    se_b = np.sqrt(b.var(ddof=1) / len(b))
    diff = a.mean() - b.mean()
    se = np.sqrt(se_a ** 2 + se_b ** 2)
    result = {"diff": diff, "n_a": len(a), "n_b": len(b), "mean_a": a.mean(), "mean_b": b.mean(),
              "se_a": se_a, "se_b": se_b}
    if se == 0:
        result.update(low=diff, high=diff, p=0.0 if diff else 1.0)
        return result
    degrees = (se_a ** 2 + se_b ** 2) ** 2 / (se_a ** 4 / (len(a) - 1) + se_b ** 4 / (len(b) - 1))
    t_value = stats.t.ppf(0.975, degrees)
    result.update(low=diff - t_value * se, high=diff + t_value * se,
                  p=2 * stats.t.sf(abs(diff / se), degrees))
    return result


def trend_per_month(dates, values):
    """
    Straight-line trend through the values. Returns {"slope": change per 30 days,
    "low"/"high": its likely range, "p", "n", "span_days"}.
    """
    days = (pd.to_datetime(pd.Series(dates)) - pd.Timestamp("2000-01-01")).dt.total_seconds().to_numpy() / 86400
    values = np.asarray(values, dtype=float)
    keep = ~np.isnan(values)
    days = days[keep]
    values = values[keep]
    if len(values) < 5 or days.max() == days.min():
        return None
    line = stats.linregress(days, values)
    t_value = stats.t.ppf(0.975, len(values) - 2)
    return {"slope": line.slope * 30, "low": (line.slope - t_value * line.stderr) * 30,
            "high": (line.slope + t_value * line.stderr) * 30, "p": line.pvalue, "n": len(values),
            "span_days": float(days.max() - days.min())}


def rank_correlation(x, y):
    """
    Do x and y tend to go up together? Returns {"rho": -1 to +1, "p", "n"}.
    (Spearman correlation: only cares about order, so one odd reading can't dominate.)
    """
    table = pd.DataFrame({"x": np.asarray(x, dtype=float), "y": np.asarray(y, dtype=float)}).dropna()
    if len(table) < 8 or table["x"].nunique() < 3:
        return None
    rho, p = stats.spearmanr(table["x"], table["y"])
    return {"rho": float(rho), "p": float(p), "n": len(table)}


def adjust_for_many_tests(p_values):
    """
    When you test many things at once, some look significant by luck. This raises the
    p-values to account for that (the Benjamini-Hochberg method).
    """
    p = np.asarray(p_values, dtype=float)
    count = len(p)
    if count == 0:
        return []
    order = np.argsort(p)
    adjusted = p[order] * count / (np.arange(count) + 1)
    adjusted = np.minimum.accumulate(adjusted[::-1])[::-1]
    result = np.empty(count)
    result[order] = np.minimum(adjusted, 1)
    return result.tolist()


def confidence_label(p, n):
    """
    Turn the statistics into one of three plain labels. Deliberately strict:
      "clear"   very unlikely to be luck, with plenty of data
      "likely"  probably real, but keep watching
      "unclear" could easily be chance
    """
    if p is None:
        return "unclear"
    if p < 0.01 and n >= 40:
        return "clear"
    if p < 0.05:
        return "likely"
    return "unclear"




def without_blanks(values):
    numbers = np.asarray(values, dtype=float)
    return numbers[~np.isnan(numbers)]


# ---------------------------------------------------------------------------------
# Blood pressure categories (American Heart Association)
# ---------------------------------------------------------------------------------
def bp_category(systolic, diastolic):
    """Returns (label, level). The level picks the color/icon on screen."""
    if systolic > 180 or diastolic > 120:
        return "Severe range", "critical"
    if systolic >= 140 or diastolic >= 90:
        return "Stage 2 high", "serious"
    if systolic >= 130 or diastolic >= 80:
        return "Stage 1 high", "warning"
    if systolic >= 120:
        return "Elevated", "elevated"
    return "Normal", "good"


# ---------------------------------------------------------------------------------
# Making numbers readable
# ---------------------------------------------------------------------------------
def hours_and_minutes(minutes):
    """445 -> '7h 25m'"""
    if minutes is None or minutes != minutes:
        return "–"
    minutes = int(round(minutes))
    return "{}h {:02d}m".format(minutes // 60, minutes % 60)


def clock_time(minutes_from_midnight):
    """-30 -> '11:30 pm'"""
    minutes = int(round(minutes_from_midnight)) % 1440
    hour = minutes // 60
    minute = minutes % 60
    suffix = "am" if hour < 12 else "pm"
    hour_12 = hour % 12
    if hour_12 == 0:
        hour_12 = 12
    return "{}:{:02d} {}".format(hour_12, minute, suffix)


def with_sign(number, decimals=0):
    """5 -> '+5', -2.5 -> '−2.5'"""
    text = ("{:+." + str(decimals) + "f}").format(number)
    return text.replace("-", "−")
