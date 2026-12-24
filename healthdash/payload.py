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
from healthdash.explanations import EXPLANATIONS
from healthdash.goals import all_goal_results
from healthdash.insights import CATEGORIES, run_all_insights
from healthdash.language import both, bp_category_both, hours_and_minutes_chinese
from healthdash.report import make_pdf
from healthdash.visit import full_report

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
    report = full_report(data, insights)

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
        "explanations": EXPLANATIONS,
        "report": report,
    }
    if include_pdf:
        # The published site can't make PDFs, so it gets ready-made ones.
        payload["report_pdf"] = base64.b64encode(make_pdf(report)).decode()
        payload["summary_pdf"] = base64.b64encode(make_pdf(report, only_summary=True)).decode()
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
#
# Each card is a dictionary. Every piece of text on it is in both languages.
# (The explanation behind each card's "?" is in explanations.py, under "card_" + its id.)
# ---------------------------------------------------------------------------------
NO_WATCH_DATA = both("No recent data from the Watch", "手表最近没有数据")


def make_cards(data):
    resting_heart_rate = measurement_card(
        data, card_id="rhr", label=both("Resting heart rate", "静息心率"), column="resting_hr",
        unit=both("bpm", "次/分"), subtitle=both("7-day average", "7天平均"),
        better="lower", same_within=1)
    heart_rate_variability = measurement_card(
        data, card_id="hrv", label=both("Heart-rate variability", "心率变异性"), column="hrv",
        unit=both("ms", "毫秒"), subtitle=both("7-day average · higher means better recovery", "7天平均 · 越高说明恢复越好"),
        better="higher", same_within=2)
    steps = measurement_card(
        data, card_id="steps", label=both("Steps", "步数"), column="steps",
        unit=both("steps", "步"), subtitle=both("7-day daily average", "最近7天的日平均"),
        better="higher", same_within=300)
    return [blood_pressure_card(data), resting_heart_rate, heart_rate_variability, sleep_card(data), steps,
            exercise_card(data)]


def empty_card(card_id, label, message, spark):
    """A card with no number yet, just a message."""
    return {"id": card_id, "label": label, "value": "–", "unit": "", "sub": message,
            "status": None, "delta": None, "spark": spark}


def blood_pressure_card(data):
    label = both("Blood pressure", "血压")
    this_month = sittings_in_last(data, 30)
    month_before = sittings_in_last(data, 30, skip_days=30)
    last_20 = []   # the little line on the card: the last 20 top numbers
    if len(data["sittings"]):
        for value in data["sittings"]["systolic"].tail(20):
            last_20.append(round(value))
    if len(this_month) == 0:
        if len(data["sittings"]):
            message = both("No readings in the last 30 days", "最近30天没有测量")
        else:
            message = both("No readings yet. Add one under Data.", "还没有读数。")
        return empty_card("bp", label, message, last_20)

    systolic = this_month["systolic"].mean()
    diastolic = this_month["diastolic"].mean()
    category, level = bp_category(systolic, diastolic)

    delta = None
    if len(month_before) >= 2:
        change = systolic - month_before["systolic"].mean()
        if abs(change) < 2:
            delta = {"text": both("Same as the month before", "和上个月一样"), "good": None}
        else:
            amount = "{}{:.0f}".format(sign_of(change), abs(change))
            delta = {"text": both(amount + " vs the month before", "比上个月 " + amount), "good": change < 0}

    count = len(this_month)
    if count == 1:
        subtitle = both("30-day average of 1 sitting", "30天平均（1次测量）")
    else:
        subtitle = both("30-day average of {} sittings".format(count), "30天平均（{}次测量）".format(count))
    return {"id": "bp", "label": label, "value": "{:.0f}/{:.0f}".format(systolic, diastolic),
            "unit": both("mmHg", "mmHg"), "sub": subtitle,
            "status": {"label": bp_category_both(category), "level": level}, "delta": delta, "spark": last_20}


def measurement_card(data, card_id, label, column, unit, subtitle, better, same_within):
    """A card comparing the last 7 days with the 4 weeks before ("your usual")."""
    last_week = recent(data, column, 7)
    usual = recent(data, column, 28, skip_days=7)
    spark = []
    for value in recent(data, column, 30).values:
        spark.append(rounded(value, 1))
    if len(last_week) == 0:
        return empty_card(card_id, label, NO_WATCH_DATA, spark)

    now = last_week.mean()
    if card_id == "steps":
        value_text = "{:,.0f}".format(now)   # 8172 -> "8,172"
    else:
        value_text = "{:.0f}".format(now)

    delta = None
    if len(usual):
        change = now - usual.mean()
        if abs(change) <= same_within:
            delta = {"text": both("Same as usual", "和平时一样"), "good": None}
        else:
            amount = "{}{:,.0f}".format(sign_of(change), abs(change))
            if better == "lower":
                good = change < 0
            else:
                good = change > 0
            delta = {"text": both(amount + " " + unit["en"] + " vs your usual", "比平时 " + amount + " " + unit["zh"]),
                     "good": good}
    return {"id": card_id, "label": label, "value": value_text, "unit": unit, "sub": subtitle,
            "status": None, "delta": delta, "spark": spark}


def sleep_card(data):
    label = both("Sleep", "睡眠")
    last_week = recent(data, "sleep_min", 7)
    usual = recent(data, "sleep_min", 28, skip_days=7)
    spark = []
    for value in recent(data, "sleep_min", 30).values:
        spark.append(rounded(value, 0))
    if len(last_week) == 0:
        return empty_card("sleep", label, NO_WATCH_DATA, spark)

    delta = None
    if len(usual):
        change = last_week.mean() - usual.mean()
        if abs(change) <= 10:
            delta = {"text": both("Same as usual", "和平时一样"), "good": None}
        else:
            amount = "{}{:.0f}".format(sign_of(change), abs(change))
            delta = {"text": both(amount + " min vs your usual", "比平时 " + amount + " 分钟"), "good": None}
    average = last_week.mean()
    value = both(hours_and_minutes(average), hours_and_minutes_chinese(average))
    return {"id": "sleep", "label": label, "value": value, "unit": "", "sub": both("7-night average", "最近7晚平均"),
            "status": None, "delta": delta, "spark": spark}


def exercise_card(data):
    label = both("Exercise this week", "本周锻炼")
    last_week = recent(data, "exercise_min", 7)
    spark = []
    for value in recent(data, "exercise_min", 30).values:
        spark.append(rounded(value, 0))
    if len(last_week) == 0:
        return empty_card("exercise", label, NO_WATCH_DATA, spark)
    total = float(last_week.sum())
    return {"id": "exercise", "label": label, "value": "{:.0f}".format(total), "unit": both("min", "分钟"),
            "sub": both("Guideline: 150 min a week", "建议：每周150分钟"), "status": None, "delta": None,
            "goal": 150, "progress": total, "spark": spark}


def sign_of(number):
    """'+' for a rise, '−' for a fall."""
    if number > 0:
        return "+"
    return "−"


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
