"""
Daily goals: "7,000 steps a day", "7 hours of sleep", "blood pressure under 130/80"...
and how often each one was actually hit.

TO CHANGE WHAT'S OFFERED, edit GOAL_TYPES below:
  - change a "default" to change the suggested target for new people
  - add a new entry to offer a new goal (any column of the daily table works; see db.py)
  - DEFAULT_GOALS is which ones are switched on for someone who hasn't chosen yet

Each person's own choices (which goals, what targets) are changed on their Goals page in
the dashboard and saved with their profile, as a list like:
    [{"type": "steps", "target": 7000}, {"type": "bp", "target": 130, "target_bottom": 80}]

How days are counted:
  - "hit" if the day met the goal, "missed" if it didn't
  - "no data" if there's nothing recorded (e.g. the Watch wasn't worn, or no blood
    pressure taken that day). These days are left out of the percentages, and don't
    break a streak. (The Watch doesn't record "0 minutes of exercise", so on a day it
    was worn, nothing recorded for steps/exercise/stand/calories/stairs counts as 0.)
  - The most recent day is often only half over when the export was made, so for
    goals that add up during the day (steps, exercise...) it counts as "in progress"
    unless it's already been hit.
"""

import pandas as pd

from healthdash.analysis import hours_and_minutes
from healthdash.language import both, hours_and_minutes_chinese, month_chinese

GOAL_TYPES = {
    "steps": {
        "label": both("Steps", "步数"),
        "column": "steps",            # which column of the daily table to look at
        "direction": "at least",      # "at least" or "at most"
        "default": 7000,
        "unit": both("steps", "步"),
        "input_step": 500,            # how much the arrows on the edit page change it by
        "adds_up_during_day": True,
    },
    "exercise": {
        "label": both("Exercise", "锻炼"),
        "column": "exercise_min",
        "direction": "at least",
        "default": 30,
        "unit": both("minutes", "分钟"),
        "input_step": 5,
        "adds_up_during_day": True,
    },
    "sleep": {
        "label": both("Sleep", "睡眠"),
        "column": "sleep_min",
        "direction": "at least",
        "default": 7,
        "unit": both("hours", "小时"),
        "divide_by": 60,              # the daily table has minutes; the goal is in hours
        "input_step": 0.25,
        "adds_up_during_day": False,
    },
    "stand": {
        "label": both("Stand hours", "站立小时数"),
        "column": "stand_hours",
        "direction": "at least",
        "default": 10,
        "unit": both("hours", "小时"),
        "input_step": 1,
        "adds_up_during_day": True,
    },
    "active_kcal": {
        "label": both("Active calories", "活动消耗"),
        "column": "active_kcal",
        "direction": "at least",
        "default": 400,
        "unit": both("Cal", "千卡"),
        "input_step": 50,
        "adds_up_during_day": True,
    },
    "flights": {
        "label": both("Flights of stairs", "爬楼层数"),
        "column": "flights",
        "direction": "at least",
        "default": 5,
        "unit": both("flights", "层"),
        "input_step": 1,
        "adds_up_during_day": True,
    },
    "bp": {
        "label": both("Blood pressure", "血压"),
        "column": "bp_sys",           # plus bp_dia: both numbers must be under target
        "direction": "under",
        "default": 130,
        "default_bottom": 80,
        "unit": both("mmHg", "mmHg"),
        "input_step": 1,
        "adds_up_during_day": False,
    },
}

DEFAULT_GOALS = [
    {"type": "steps", "target": 7000},
    {"type": "exercise", "target": 30},
    {"type": "sleep", "target": 7},
    {"type": "bp", "target": 130, "target_bottom": 80},
]

# The time windows you can switch between on the dashboard.
WINDOWS = {"7": 7, "30": 30, "90": 90, "365": 365, "all": None}


def goals_for(person):
    """This person's goals, or the defaults if they haven't chosen any."""
    chosen = person.get("goals")
    if chosen is None:
        return DEFAULT_GOALS
    kept = []
    for goal in chosen:
        if goal.get("type") in GOAL_TYPES:
            kept.append(goal)
    return kept


def describe_goal(goal):
    """{'type': 'steps', 'target': 7000} -> '7,000 steps or more a day' (and the same in Chinese)"""
    kind = GOAL_TYPES[goal["type"]]
    target = format_number(goal["target"])
    unit = kind["unit"]
    if goal["type"] == "bp":
        bottom = format_number(goal.get("target_bottom", kind["default_bottom"]))
        return both("Under {}/{} (daily average)".format(target, bottom),
                    "低于 {}/{}（当天平均）".format(target, bottom))
    if kind["direction"] == "at least":
        return both("{} {} or more a day".format(target, unit["en"]),
                    "每天至少 {} {}".format(target, unit["zh"]))
    return both("{} {} or less a day".format(target, unit["en"]),
                "每天最多 {} {}".format(target, unit["zh"]))


def format_number(number):
    """7000 -> '7,000', 7.5 -> '7.5', 7.0 -> '7'"""
    if float(number).is_integer():
        return "{:,}".format(int(number))
    return "{:,.2f}".format(number).rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------------
# Counting
# ---------------------------------------------------------------------------------
def all_goal_results(data):
    """Everything the dashboard's Goals section needs, one dictionary per goal."""
    results = []
    for goal in goals_for(data["person"]):
        days = day_by_day(data, goal)
        if not days:
            results.append({"type": goal["type"], "label": GOAL_TYPES[goal["type"]]["label"],
                            "goal": describe_goal(goal), "has_data": False})
            continue
        windows = {}
        for name, length in WINDOWS.items():
            if length is None:
                windows[name] = summarize(days, goal)
            else:
                windows[name] = summarize(days[-length:], goal)
        current, best = streaks(days)
        results.append({
            "type": goal["type"],
            "label": GOAL_TYPES[goal["type"]]["label"],
            "goal": describe_goal(goal),
            "has_data": True,
            "windows": windows,
            "current_streak": current,
            "best_streak": best,
            "days": days[-90:],          # day-by-day squares for the 7/30/90-day views
            "months": by_month(days),    # month-by-month bars for the 1-year/all views
        })
    return results


def day_by_day(data, goal):
    """
    One entry per calendar day, from the first day with data to the latest:
        {"day": "2026-12-01", "status": "hit" / "missed" / "none" / "in progress", "text": "8,120 steps"}
    """
    kind = GOAL_TYPES[goal["type"]]
    daily = data["daily"]
    if kind["column"] not in daily or daily[kind["column"]].notna().sum() == 0:
        return []

    values = daily[kind["column"]]
    first = values.first_valid_index()
    # Heart rate is only recorded while the Watch is on the wrist.
    if "hr_mean" in daily:
        watch_worn = daily["hr_mean"].notna()
    else:
        watch_worn = pd.Series(dtype=bool)
    last = data["today"]
    days = []
    for day in pd.date_range(first, last, freq="D"):
        value = values.get(day)
        if (value is None or pd.isna(value)) and kind["adds_up_during_day"] and watch_worn.get(day, False):
            value = 0.0
        entry = {"day": day.strftime("%Y-%m-%d")}
        if value is None or pd.isna(value):
            entry["status"] = "none"
            entry["text"] = both("No data", "没有数据")
        elif goal["type"] == "bp":
            bottom = daily["bp_dia"].get(day)
            met = value < goal["target"] and bottom < goal.get("target_bottom", kind["default_bottom"])
            entry["status"] = "hit" if met else "missed"
            reading = "{:.0f}/{:.0f}".format(value, bottom)
            entry["text"] = both(reading, reading)
            entry["top"] = float(value)
            entry["bottom"] = float(bottom)
        else:
            # Round to whole steps/minutes first, so 6h 59.6m counts as the 7h it displays as.
            amount = round(value) / kind.get("divide_by", 1)
            if kind["direction"] == "at least":
                met = amount >= goal["target"]
            else:
                met = amount <= goal["target"]
            entry["status"] = "hit" if met else "missed"
            entry["text"] = format_amount(goal["type"], value)
            entry["value"] = round(float(amount), 2)
        days.append(entry)

    # Today is probably not over yet: don't call it a miss.
    if days and kind["adds_up_during_day"] and days[-1]["status"] == "missed":
        days[-1]["status"] = "in progress"
    return days


def format_amount(goal_type, value):
    """8120 steps -> "8,120 steps" / "8,120 步";  sleep minutes -> "7h 25m" / "7小时25分" """
    kind = GOAL_TYPES[goal_type]
    if goal_type == "sleep":
        return both(hours_and_minutes(value), hours_and_minutes_chinese(value))
    number = "{:,.0f}".format(value)
    return both(number + " " + kind["unit"]["en"], number + " " + kind["unit"]["zh"])


def summarize(days, goal):
    """How a stretch of days went: hits, misses, percentage and the average amount."""
    hit = 0
    missed = 0
    no_data = 0
    amounts = []
    pressures = []
    for entry in days:
        if entry["status"] == "hit":
            hit = hit + 1
        elif entry["status"] == "missed":
            missed = missed + 1
        elif entry["status"] == "none":
            no_data = no_data + 1
        if "value" in entry and entry["status"] != "in progress":
            amounts.append(entry["value"])
        if "top" in entry:
            pressures.append((entry["top"], entry["bottom"]))
    counted = hit + missed
    summary = {"hit": hit, "counted": counted, "no_data": no_data, "days": len(days),
               "percent": round(100 * hit / counted) if counted else None, "average": None}
    if amounts:
        average = sum(amounts) / len(amounts)
        kind = GOAL_TYPES[goal["type"]]
        summary["average"] = format_amount(goal["type"], average * kind.get("divide_by", 1))
    if pressures:
        top = sum(p[0] for p in pressures) / len(pressures)
        bottom = sum(p[1] for p in pressures) / len(pressures)
        reading = "{:.0f}/{:.0f} mmHg".format(top, bottom)
        summary["average"] = both(reading, reading)
    return summary


def streaks(days):
    """
    (current streak, best streak), counting days in a row the goal was hit.
    Days with no data are skipped over rather than breaking the streak.
    """
    best = 0
    running = 0
    for entry in days:
        if entry["status"] == "hit":
            running = running + 1
            best = max(best, running)
        elif entry["status"] == "missed":
            running = 0
    # The current streak is whatever is still running at the end
    # (an "in progress" day neither adds to it nor breaks it).
    return running, best


def by_month(days):
    """[{"month": "2026-11", "label": both("Nov", "11月"), "hit": 20, "counted": 28, "percent": 71}, ...]"""
    months = {}
    for entry in days:
        month = entry["day"][:7]
        if month not in months:
            first_day = pd.Timestamp(month + "-01")
            months[month] = {"month": month, "label": both(first_day.strftime("%b"), month_chinese(first_day)),
                             "hit": 0, "counted": 0}
        if entry["status"] == "hit":
            months[month]["hit"] += 1
            months[month]["counted"] += 1
        elif entry["status"] == "missed":
            months[month]["counted"] += 1
    result = []
    for month in months.values():
        month["percent"] = round(100 * month["hit"] / month["counted"]) if month["counted"] else None
        result.append(month)
    return result


# ---------------------------------------------------------------------------------
# For the Goals edit page
# ---------------------------------------------------------------------------------
def edit_page_rows(data):
    """
    One row per possible goal for the edit form: is it on, what's the target, and the
    last 90 days of amounts (so the page can show live how often a new target would be hit).
    """
    chosen = {}
    for goal in goals_for(data["person"]):
        chosen[goal["type"]] = goal
    rows = []
    for goal_type, kind in GOAL_TYPES.items():
        goal = chosen.get(goal_type)
        row = {
            "type": goal_type,
            "label": kind["label"],
            "unit": kind["unit"],
            "direction": kind["direction"],
            "step": kind["input_step"],
            "on": goal is not None,
            "target": goal["target"] if goal else kind["default"],
            "target_bottom": (goal or {}).get("target_bottom", kind.get("default_bottom")),
            "recent": recent_amounts(data, goal_type),
        }
        rows.append(row)
    return rows


def recent_amounts(data, goal_type, days=90):
    """The last 90 days of amounts (blood pressure as [top, bottom] pairs), skipping blanks."""
    kind = GOAL_TYPES[goal_type]
    daily = data["daily"]
    if kind["column"] not in daily or len(daily) == 0:
        return []
    start = data["today"] - pd.Timedelta(days=days - 1)
    window = daily[daily.index >= start]
    amounts = []
    for day, row in window.iterrows():
        value = row[kind["column"]]
        if pd.isna(value) and kind["adds_up_during_day"] and not pd.isna(row.get("hr_mean")):
            value = 0.0   # Watch worn, nothing recorded = 0
        if pd.isna(value):
            continue
        if kind["adds_up_during_day"] and day == data["today"]:
            continue   # today isn't finished
        if goal_type == "bp":
            amounts.append([round(float(value), 1), round(float(row["bp_dia"]), 1)])
        else:
            amounts.append(round(float(round(value)) / kind.get("divide_by", 1), 4))
    return amounts


def goals_from_form(form):
    """
    Turn the submitted edit form into the list we save. The form has, for each type,
    a checkbox "on_<type>" and a box "target_<type>" (blood pressure also has "target_bottom_bp").
    """
    goals = []
    for goal_type, kind in GOAL_TYPES.items():
        if not form.get("on_" + goal_type):
            continue
        target = read_number(form.get("target_" + goal_type), kind["default"])
        goal = {"type": goal_type, "target": target}
        if goal_type == "bp":
            goal["target_bottom"] = read_number(form.get("target_bottom_bp"), kind["default_bottom"])
        goals.append(goal)
    return goals


def read_number(text, fallback):
    try:
        number = float(str(text).replace(",", "").strip())
    except ValueError:
        return fallback
    if number <= 0 or number != number:
        return fallback
    if number.is_integer():
        return int(number)
    return number
