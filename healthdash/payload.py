"""
Everything the dashboard shows for one person, gathered into one dictionary
(which the browser receives as JSON).

The local dashboard and the published website both draw from this same dictionary,
so they always agree. The database stores metric units; we convert to US units here.
"""

import base64
import math
from datetime import datetime

import numpy as np
import pandas as pd

from healthdash import db
from healthdash.analysis import bp_category, hours_and_minutes, load_person_data, recent, sittings_in_last
from healthdash.goals import all_goal_results
from healthdash.insights import CATEGORIES, run_all_insights
from healthdash.report import build_report, make_pdf

KM_TO_MILES = 0.621371
KG_TO_LB = 2.20462

# Daily columns sent to the charts, and how many decimal places to keep.
CHART_COLUMNS = {
    "resting_hr": 1, "hrv": 1, "sleep_min": 0, "deep_min": 0, "core_min": 0, "rem_min": 0, "awake_min": 0,
    "steps": 0, "exercise_min": 0, "active_kcal": 0, "distance_mi": 2, "weight_lb": 1, "vo2max": 1,
    "spo2": 1, "resp_rate": 1, "walking_hr": 0, "stand_hours": 0, "bp_sys": 0, "bp_dia": 0,
}


def build_payload(person_id, include_pdf=False):
    data = load_person_data(person_id)
    insights = run_all_insights(data)
    report = build_report(data, insights)

    payload = {
        "version": 2,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "person": {"id": person_id, "name": data["person"]["name"], "birth_year": data["person"].get("birth_year"),
                   "sex": data["person"].get("sex"), "medications": data["person"].get("medications") or []},
        "asof": data["today"].strftime("%Y-%m-%d"),
        "first_day": first_day(data),
        "last_upload": last_upload(person_id),
        "has_data": bool(len(data["daily"]) or len(data["readings"])),
        "cards": make_cards(data),
        "goals": all_goal_results(data),
        "series": chart_series(data["daily"]),
        "bp_sessions": sittings_for_chart(data["sittings"]),
        "insights": insights,
        "categories": CATEGORIES,
        "report": report,
    }
    if include_pdf:
        # The published site can't make PDFs, so it gets a ready-made one.
        payload["report_pdf"] = base64.b64encode(make_pdf(report)).decode()
    return make_json_safe(payload)


def first_day(data):
    if len(data["daily"]) == 0:
        if len(data["readings"]):
            return data["readings"]["ts"].min().strftime("%Y-%m-%d")
        return None
    return data["daily"].index.min().strftime("%Y-%m-%d")


def last_upload(person_id):
    when = db.query_value("SELECT max(uploaded_at) FROM uploads WHERE person_id = ? AND status = 'done'", [person_id])
    if when is None or pd.isna(when):
        return None
    return when.strftime("%Y-%m-%d")


def chart_series(daily):
    """Columns of numbers for the trend charts: {"day": [...], "steps": [...], ...}."""
    daily = daily.copy()
    if "distance_km" in daily:
        daily["distance_mi"] = daily["distance_km"] * KM_TO_MILES
    if "weight_kg" in daily:
        daily["weight_lb"] = daily["weight_kg"] * KG_TO_LB
    series = {"day": []}
    for day in daily.index:
        series["day"].append(day.strftime("%Y-%m-%d"))
    for column, decimals in CHART_COLUMNS.items():
        values = []
        if column in daily:
            for value in daily[column]:
                values.append(rounded(value, decimals))
        else:
            values = [None] * len(daily)
        series[column] = values
    return series


def sittings_for_chart(sittings):
    rows = []
    for sitting in sittings.to_dict("records"):
        rows.append({"ts": sitting["ts"].strftime("%Y-%m-%dT%H:%M"), "sys": round(sitting["systolic"]),
                     "dia": round(sitting["diastolic"]), "pulse": rounded(sitting["pulse"], 0),
                     "n": int(sitting["readings"]), "tags": list(sitting["tags"]), "period": sitting["period"]})
    return rows


# ---------------------------------------------------------------------------------
# The six "At a glance" cards
# ---------------------------------------------------------------------------------
def make_cards(data):
    return [
        blood_pressure_card(data),
        measurement_card(data, "rhr", "Resting heart rate", "resting_hr", "bpm", "7-day average",
                         better="lower", same_within=1),
        measurement_card(data, "hrv", "Heart-rate variability", "hrv", "ms",
                         "7-day average · higher means better recovery", better="higher", same_within=2),
        sleep_card(data),
        measurement_card(data, "steps", "Steps", "steps", "steps", "7-day daily average", better="higher",
                         same_within=300),
        exercise_card(data),
    ]


def blood_pressure_card(data):
    this_month = sittings_in_last(data, 30)
    month_before = sittings_in_last(data, 30, skip_days=30)
    all_systolic = []
    if len(data["sittings"]):
        for value in data["sittings"]["systolic"].tail(20):
            all_systolic.append(round(value))
    if len(this_month) == 0:
        if len(data["sittings"]):
            message = "No readings in the last 30 days"
        else:
            message = "No readings yet. Add one under Data."
        return {"id": "bp", "label": "Blood pressure", "value": "–", "unit": "", "sub": message,
                "status": None, "delta": None, "spark": all_systolic}

    systolic = this_month["systolic"].mean()
    diastolic = this_month["diastolic"].mean()
    label, level = bp_category(systolic, diastolic)
    delta = None
    if len(month_before) >= 2:
        change = systolic - month_before["systolic"].mean()
        if abs(change) < 2:
            delta = {"text": "Same as the month before", "good": None}
        else:
            sign = "+" if change > 0 else "−"
            delta = {"text": "{}{:.0f} vs the month before".format(sign, abs(change)), "good": change < 0}
    plural = "" if len(this_month) == 1 else "s"
    return {"id": "bp", "label": "Blood pressure", "value": "{:.0f}/{:.0f}".format(systolic, diastolic),
            "unit": "mmHg", "sub": "30-day average of {} sitting{}".format(len(this_month), plural),
            "status": {"label": label, "level": level}, "delta": delta, "spark": all_systolic}


def measurement_card(data, card_id, label, column, unit, subtitle, better, same_within):
    """A card comparing the last 7 days with the 4 weeks before ("your usual")."""
    last_week = recent(data, column, 7)
    usual = recent(data, column, 28, skip_days=7)
    spark = []
    for value in recent(data, column, 30).values:
        spark.append(rounded(value, 1))
    if len(last_week) == 0:
        return {"id": card_id, "label": label, "value": "–", "unit": "", "sub": "No recent data from the Watch",
                "status": None, "delta": None, "spark": spark}
    now = last_week.mean()
    if unit == "steps":
        value_text = "{:,.0f}".format(now)
    else:
        value_text = "{:.0f}".format(now)
    delta = None
    if len(usual):
        change = now - usual.mean()
        if abs(change) <= same_within:
            delta = {"text": "Same as usual", "good": None}
        else:
            sign = "+" if change > 0 else "−"
            amount = "{:,.0f}".format(abs(change))
            if unit != "steps":
                amount = amount + " " + unit
            good = (change < 0) if better == "lower" else (change > 0)
            delta = {"text": "{}{} vs your usual".format(sign, amount), "good": good}
    return {"id": card_id, "label": label, "value": value_text, "unit": unit, "sub": subtitle,
            "status": None, "delta": delta, "spark": spark}


def sleep_card(data):
    last_week = recent(data, "sleep_min", 7)
    usual = recent(data, "sleep_min", 28, skip_days=7)
    spark = []
    for value in recent(data, "sleep_min", 30).values:
        spark.append(rounded(value, 0))
    if len(last_week) == 0:
        return {"id": "sleep", "label": "Sleep", "value": "–", "unit": "", "sub": "No recent data from the Watch",
                "status": None, "delta": None, "spark": spark}
    delta = None
    if len(usual):
        change = last_week.mean() - usual.mean()
        if abs(change) <= 10:
            delta = {"text": "Same as usual", "good": None}
        else:
            sign = "+" if change > 0 else "−"
            delta = {"text": "{}{:.0f} min vs your usual".format(sign, abs(change)), "good": None}
    return {"id": "sleep", "label": "Sleep", "value": hours_and_minutes(last_week.mean()), "unit": "",
            "sub": "7-night average", "status": None, "delta": delta, "spark": spark}


def exercise_card(data):
    last_week = recent(data, "exercise_min", 7)
    spark = []
    for value in recent(data, "exercise_min", 30).values:
        spark.append(rounded(value, 0))
    if len(last_week) == 0:
        return {"id": "exercise", "label": "Exercise this week", "value": "–", "unit": "",
                "sub": "No recent data from the Watch", "status": None, "delta": None, "spark": spark}
    total = float(last_week.sum())
    return {"id": "exercise", "label": "Exercise this week", "value": "{:.0f}".format(total), "unit": "min",
            "sub": "Guideline: 150 min a week", "status": None, "delta": None, "goal": 150, "progress": total,
            "spark": spark}


# ---------------------------------------------------------------------------------
# Tidying numbers for JSON
# ---------------------------------------------------------------------------------
def rounded(value, decimals):
    if value is None or pd.isna(value):
        return None
    if decimals == 0:
        return int(round(float(value)))
    return round(float(value), decimals)


def make_json_safe(value):
    """Turn numpy numbers (and 'not a number') into plain values JSON understands."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            result[str(key)] = make_json_safe(item)
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value:
            result.append(make_json_safe(item))
        return result
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (float, np.floating)):
        if math.isnan(value) or math.isinf(value):
            return None
        return float(value)
    return value
