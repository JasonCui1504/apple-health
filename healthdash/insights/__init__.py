"""
The list of every insight the dashboard shows.

Each entry says:
    id         a short unique name
    title      the heading on its card
    question   the question it answers, in plain words
    category   which group it appears under (see CATEGORIES)
    need       how much data before it says anything (it shows a progress bar until then)
    unit       what `need` counts ("sittings", "days", ...)
    function   the Python function that does the work; it receives `data`
               (see analysis.py) and returns finding(...) / not_enough_data(...) / needs_setup(...)

To add a new insight: write a function in one of the files in this folder, then add an
entry to INSIGHTS below. To hide one, delete or comment out its entry. The order here
is the order on the dashboard. See docs/CODE_GUIDE.md for a worked example.
"""

import traceback

from healthdash.insights import blood_pressure, heart, lifestyle, links

CATEGORIES = {
    "bp": "Blood pressure",
    "links": "What moves your blood pressure",
    "heart": "Heart & fitness",
    "lifestyle": "Sleep & activity",
}

INSIGHTS = [
    # ---- Blood pressure -----------------------------------------------------------
    {"id": "bp_status", "title": "Where your blood pressure stands",
     "question": "What has your average been over the last 30 days?",
     "category": "bp", "need": 3, "unit": "sittings", "function": blood_pressure.where_bp_stands},
    {"id": "bp_time_of_day", "title": "Morning vs evening",
     "question": "Is your blood pressure different in the morning than in the evening?",
     "category": "bp", "need": 6, "unit": "of each", "function": blood_pressure.morning_vs_evening},
    {"id": "bp_trend", "title": "Long-term direction",
     "question": "Is your blood pressure going up or down over the months?",
     "category": "bp", "need": 20, "unit": "sittings", "function": blood_pressure.long_term_direction},
    {"id": "bp_meds", "title": "Medication timing",
     "question": "Is blood pressure lower in the hours after your dose?",
     "category": "bp", "need": 8, "unit": "of each", "function": blood_pressure.medication_timing},
    {"id": "bp_tags", "title": "Your notes: coffee, stress, and more",
     "question": "Do the things you tag (coffee, stress, alcohol...) go with higher readings?",
     "category": "bp", "need": 5, "unit": "tagged", "function": blood_pressure.your_tags},

    # ---- What moves your blood pressure -----------------------------------------------
    {"id": "sleep_vs_bp", "title": "Sleep and blood pressure",
     "question": "Is your blood pressure higher after a short night?",
     "category": "links", "need": 30, "unit": "sittings", "function": links.sleep_vs_bp},
    {"id": "steps_vs_bp", "title": "Yesterday's activity and blood pressure",
     "question": "Is your blood pressure lower the day after you walk more?",
     "category": "links", "need": 30, "unit": "sittings", "function": links.steps_vs_bp},
    {"id": "hrv_vs_bp", "title": "Stress signal (HRV) and blood pressure",
     "question": "On days your heart-rate variability is low, is blood pressure higher?",
     "category": "links", "need": 30, "unit": "sittings", "function": links.hrv_vs_bp},
    {"id": "weekly_lag", "title": "Active weeks, later blood pressure",
     "question": "Do more active weeks show up as lower blood pressure a week later?",
     "category": "links", "need": 12, "unit": "weeks", "function": links.active_weeks_then_bp},
    {"id": "discovery", "title": "Pattern scan",
     "question": "Across everything the Watch records, what lines up most with your blood pressure?",
     "category": "links", "need": 60, "unit": "sittings", "function": links.pattern_scan},

    # ---- Heart & fitness ---------------------------------------------------------------
    {"id": "rhr_trend", "title": "Resting heart rate trend",
     "question": "Is your resting heart rate going down (a sign of improving fitness)?",
     "category": "heart", "need": heart.TREND_DAYS_NEEDED, "unit": "days", "function": heart.resting_heart_rate_trend},
    {"id": "hrv_trend", "title": "Heart-rate variability trend",
     "question": "Is your HRV, a marker of recovery and stress, changing?",
     "category": "heart", "need": heart.TREND_DAYS_NEEDED, "unit": "days", "function": heart.hrv_trend},
    {"id": "recovery_watch", "title": "Recovery watch",
     "question": "Are resting heart rate or HRV unusually off compared with your own normal?",
     "category": "heart", "need": 28, "unit": "days", "function": heart.recovery_watch},
    {"id": "vo2max", "title": "Cardio fitness (VO₂ max)",
     "question": "Is your cardio fitness estimate improving?",
     "category": "heart", "need": 6, "unit": "estimates", "function": heart.cardio_fitness},

    # ---- Sleep & activity --------------------------------------------------------------
    {"id": "sleep_consistency", "title": "Sleep schedule",
     "question": "How regular is your bedtime, and how much do you sleep?",
     "category": "lifestyle", "need": 14, "unit": "nights", "function": lifestyle.sleep_schedule},
    {"id": "exercise_vs_deep_sleep", "title": "Exercise and deep sleep",
     "question": "Do you get more deep sleep on nights after you exercise?",
     "category": "lifestyle", "need": 30, "unit": "nights", "function": lifestyle.exercise_and_deep_sleep},
    {"id": "activity_trend", "title": "Activity this month",
     "question": "Are you moving more or less than the month before?",
     "category": "lifestyle", "need": 56, "unit": "days", "function": lifestyle.activity_this_month},
    {"id": "weekday_weekend", "title": "Weekdays vs weekends",
     "question": "Are weekends more or less active than weekdays?",
     "category": "lifestyle", "need": 28, "unit": "days", "function": lifestyle.weekdays_vs_weekends},
]


def run_all_insights(data):
    """Run every insight and return a list of results, in the order above."""
    results = []
    for insight in INSIGHTS:
        try:
            result = insight["function"](data)
        except Exception:
            # One broken analysis must never take down the whole dashboard.
            traceback.print_exc()
            result = {"status": "collecting", "have": 0, "headline": "", "detail": "", "confidence": None,
                      "tone": "neutral", "chart": None,
                      "hint": "This analysis hit an error; it will try again after the next import."}
        result["id"] = insight["id"]
        result["title"] = insight["title"]
        result["question"] = insight["question"]
        result["category"] = insight["category"]
        result["category_label"] = CATEGORIES[insight["category"]]
        result["need"] = insight["need"]
        result["unit"] = insight["unit"]
        if result["status"] != "ready":
            result["have"] = min(result["have"], insight["need"])
        results.append(result)
    return results
