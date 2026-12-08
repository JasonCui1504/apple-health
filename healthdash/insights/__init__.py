"""
The list of every insight the dashboard shows.

Each entry says:
    id         a short unique name
    title      the heading on its card       (in English and Chinese: both("...", "..."))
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
from healthdash.language import both

CATEGORIES = {
    "bp": both("Blood pressure", "血压"),
    "links": both("What moves your blood pressure", "什么会影响您的血压"),
    "heart": both("Heart & fitness", "心脏与体能"),
    "lifestyle": both("Sleep & activity", "睡眠与活动"),
}

# What "need" counts, in both languages.
SITTINGS = both("sittings", "次测量")
OF_EACH = both("of each", "（每组）")
DAYS = both("days", "天")
NIGHTS = both("nights", "晚")
WEEKS = both("weeks", "周")

INSIGHTS = [
    # ---- Blood pressure -----------------------------------------------------------
    {"id": "bp_status",
     "title": both("Where your blood pressure stands", "您的血压现在处于什么水平"),
     "question": both("What has your average been over the last 30 days?", "最近30天的平均血压是多少？"),
     "category": "bp", "need": 3, "unit": SITTINGS, "function": blood_pressure.where_bp_stands},
    {"id": "bp_time_of_day",
     "title": both("Morning vs evening", "早上和晚上"),
     "question": both("Is your blood pressure different in the morning than in the evening?",
                      "早上和晚上的血压有区别吗？"),
     "category": "bp", "need": 6, "unit": OF_EACH, "function": blood_pressure.morning_vs_evening},
    {"id": "bp_trend",
     "title": both("Long-term direction", "长期趋势"),
     "question": both("Is your blood pressure going up or down over the months?", "这几个月血压是在上升还是下降？"),
     "category": "bp", "need": 20, "unit": SITTINGS, "function": blood_pressure.long_term_direction},
    {"id": "bp_meds",
     "title": both("Medication timing", "服药时间"),
     "question": both("Is blood pressure lower in the hours after your dose?", "吃药后的几个小时里血压会更低吗？"),
     "category": "bp", "need": 8, "unit": OF_EACH, "function": blood_pressure.medication_timing},
    {"id": "bp_tags",
     "title": both("Your notes: coffee, stress, and more", "您的标签：咖啡、压力等"),
     "question": both("Do the things you tag (coffee, stress, alcohol...) go with higher readings?",
                      "您标记的情况（咖啡、压力、喝酒等）会让读数偏高吗？"),
     "category": "bp", "need": 5, "unit": both("tagged", "次带标签"), "function": blood_pressure.your_tags},

    # ---- What moves your blood pressure -----------------------------------------------
    {"id": "sleep_vs_bp",
     "title": both("Sleep and blood pressure", "睡眠与血压"),
     "question": both("Is your blood pressure higher after a short night?", "睡得少的第二天血压会更高吗？"),
     "category": "links", "need": 30, "unit": SITTINGS, "function": links.sleep_vs_bp},
    {"id": "steps_vs_bp",
     "title": both("Yesterday's activity and blood pressure", "前一天的活动与血压"),
     "question": both("Is your blood pressure lower the day after you walk more?", "走得多的第二天血压会更低吗？"),
     "category": "links", "need": 30, "unit": SITTINGS, "function": links.steps_vs_bp},
    {"id": "hrv_vs_bp",
     "title": both("Stress signal (HRV) and blood pressure", "压力信号（HRV）与血压"),
     "question": both("On days your heart-rate variability is low, is blood pressure higher?",
                      "心率变异性低的日子，血压会更高吗？"),
     "category": "links", "need": 30, "unit": SITTINGS, "function": links.hrv_vs_bp},
    {"id": "weekly_lag",
     "title": both("Active weeks, later blood pressure", "活动多的一周与之后的血压"),
     "question": both("Do more active weeks show up as lower blood pressure a week later?",
                      "活动多的一周之后，下一周的血压会更低吗？"),
     "category": "links", "need": 12, "unit": WEEKS, "function": links.active_weeks_then_bp},
    {"id": "discovery",
     "title": both("Pattern scan", "规律扫描"),
     "question": both("Across everything the Watch records, what lines up most with your blood pressure?",
                      "在手表记录的所有指标中，哪些和您的血压关系最大？"),
     "category": "links", "need": 60, "unit": SITTINGS, "function": links.pattern_scan},

    # ---- Heart & fitness ---------------------------------------------------------------
    {"id": "rhr_trend",
     "title": both("Resting heart rate trend", "静息心率趋势"),
     "question": both("Is your resting heart rate going down (a sign of improving fitness)?",
                      "静息心率在下降吗（体能变好的迹象）？"),
     "category": "heart", "need": heart.TREND_DAYS_NEEDED, "unit": DAYS, "function": heart.resting_heart_rate_trend},
    {"id": "hrv_trend",
     "title": both("Heart-rate variability trend", "心率变异性趋势"),
     "question": both("Is your HRV, a marker of recovery and stress, changing?",
                      "反映恢复和压力的心率变异性（HRV）有变化吗？"),
     "category": "heart", "need": heart.TREND_DAYS_NEEDED, "unit": DAYS, "function": heart.hrv_trend},
    {"id": "recovery_watch",
     "title": both("Recovery watch", "恢复状况"),
     "question": both("Are resting heart rate or HRV unusually off compared with your own normal?",
                      "静息心率或HRV和您平时相比有异常吗？"),
     "category": "heart", "need": 28, "unit": DAYS, "function": heart.recovery_watch},
    {"id": "vo2max",
     "title": both("Cardio fitness (VO₂ max)", "心肺适能（最大摄氧量）"),
     "question": both("Is your cardio fitness estimate improving?", "心肺适能的估算值在提高吗？"),
     "category": "heart", "need": 6, "unit": both("estimates", "次估算"), "function": heart.cardio_fitness},

    # ---- Sleep & activity --------------------------------------------------------------
    {"id": "sleep_consistency",
     "title": both("Sleep schedule", "作息时间"),
     "question": both("How regular is your bedtime, and how much do you sleep?", "入睡时间规律吗？每晚睡多久？"),
     "category": "lifestyle", "need": 14, "unit": NIGHTS, "function": lifestyle.sleep_schedule},
    {"id": "exercise_vs_deep_sleep",
     "title": both("Exercise and deep sleep", "运动与深度睡眠"),
     "question": both("Do you get more deep sleep on nights after you exercise?", "运动之后的晚上深度睡眠会更多吗？"),
     "category": "lifestyle", "need": 30, "unit": NIGHTS, "function": lifestyle.exercise_and_deep_sleep},
    {"id": "activity_trend",
     "title": both("Activity this month", "本月活动量"),
     "question": both("Are you moving more or less than the month before?", "和上个月相比，活动量是多了还是少了？"),
     "category": "lifestyle", "need": 56, "unit": DAYS, "function": lifestyle.activity_this_month},
    {"id": "weekday_weekend",
     "title": both("Weekdays vs weekends", "工作日和周末"),
     "question": both("Are weekends more or less active than weekdays?", "周末比工作日活动得多还是少？"),
     "category": "lifestyle", "need": 28, "unit": DAYS, "function": lifestyle.weekdays_vs_weekends},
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
                      "hint": both("This analysis hit an error; it will try again after the next import.",
                                   "这项分析出了错误，下次导入数据后会再试一次。")}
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
