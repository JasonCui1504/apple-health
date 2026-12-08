"""Sleep and activity insights (from the Watch alone)."""

from healthdash.analysis import (CONFIDENCE_TEXT, clock_time, compare_groups, confidence_label,
                                 hours_and_minutes, recent)
from healthdash.insights.common import comparison_chart, finding, not_enough_data
from healthdash.language import both, clock_time_chinese, hours_and_minutes_chinese


def sleep_schedule(data):
    bedtimes = recent(data, "bedtime_min", 30)
    sleep = recent(data, "sleep_min", 30)
    if len(bedtimes) < 14:
        return not_enough_data(len(bedtimes), both("Wear the Watch to bed with Sleep tracking on.",
                                                   "睡觉时戴上手表，并打开睡眠追踪。"))
    spread = bedtimes.std()   # how much bedtime varies, in minutes
    regular = spread < 45
    if regular and sleep.mean() >= 420:
        tone = "good"
    else:
        tone = "neutral"
    if regular:
        regularity = both("fairly regular", "比较规律")
    else:
        regularity = both("quite variable", "变化较大")
    headline = both(
        "Usually asleep around {}, averaging {} a night. Bedtime is {} (±{:.0f} min).".format(
            clock_time(bedtimes.median()), hours_and_minutes(sleep.mean()), regularity["en"], spread),
        "通常 {} 左右入睡，平均每晚睡 {}。入睡时间{}（前后相差约{:.0f}分钟）。".format(
            clock_time_chinese(bedtimes.median()), hours_and_minutes_chinese(sleep.mean()), regularity["zh"], spread))
    detail = both("Last 30 nights. Adults generally do best with 7–9 hours and a consistent schedule; regular sleep "
                  "timing has been linked with better blood pressure.",
                  "最近30晚。成年人一般睡7到9小时、作息规律最好；规律的睡眠时间和更好的血压有关。")
    return finding(have=len(bedtimes), tone=tone, headline=headline, detail=detail)


def exercise_and_deep_sleep(data):
    daily = data["daily"]
    if "deep_min" not in daily or "exercise_min" not in daily:
        return not_enough_data(0, both("Needs sleep stages and exercise data from the Watch.",
                                       "需要手表的睡眠阶段和锻炼数据。"))
    # For each night, how much exercise was done the day before (0 if none recorded).
    exercise_day_before = daily["exercise_min"].shift(1, freq="D").fillna(0)
    nights = daily[["deep_min"]].join(exercise_day_before.rename("exercise_before"), how="left")
    nights = nights.dropna(subset=["deep_min"])
    nights["exercise_before"] = nights["exercise_before"].fillna(0)
    if len(nights) < 30:
        return not_enough_data(len(nights), both("Needs 30 nights with sleep stages.", "需要30晚有睡眠阶段的数据。"))
    after_exercise = nights[nights["exercise_before"] >= 20]["deep_min"]
    after_rest = nights[nights["exercise_before"] < 20]["deep_min"]
    result = compare_groups(after_exercise, after_rest)
    if result is None:
        return not_enough_data(len(nights), both("Needs both exercise days and rest days to compare.",
                                                 "需要既有运动日也有休息日才能比较。"))
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = both("No clear difference in deep sleep after exercise days.", "运动日之后的深度睡眠没有明显差别。")
        tone = "neutral"
    elif result["diff"] > 0:
        headline = both(
            "About {:.0f} more minutes of deep sleep after days with 20+ min of exercise.".format(result["diff"]),
            "运动20分钟以上的日子之后，深度睡眠多约 {:.0f} 分钟。".format(result["diff"]))
        tone = "good"
    else:
        headline = both("About {:.0f} fewer minutes of deep sleep after exercise days.".format(abs(result["diff"])),
                        "运动日之后，深度睡眠少约 {:.0f} 分钟。".format(abs(result["diff"])))
        tone = "neutral"
    detail = both(
        "After exercise days: {} deep ({} nights). After rest days: {} ({}). {}.".format(
            hours_and_minutes(result["mean_a"]), result["n_a"], hours_and_minutes(result["mean_b"]), result["n_b"],
            CONFIDENCE_TEXT[confidence]["en"]),
        "运动日之后：深度睡眠 {}（{}晚）。休息日之后：{}（{}晚）。{}。".format(
            hours_and_minutes_chinese(result["mean_a"]), result["n_a"], hours_and_minutes_chinese(result["mean_b"]),
            result["n_b"], CONFIDENCE_TEXT[confidence]["zh"]))
    chart = comparison_chart([(both("After exercise", "运动日之后"), after_exercise),
                              (both("After rest", "休息日之后"), after_rest)], result, unit="min")
    return finding(have=len(nights), confidence=confidence, tone=tone, headline=headline, detail=detail, chart=chart)


def activity_this_month(data):
    this_month = recent(data, "steps", 28)
    month_before = recent(data, "steps", 28, skip_days=28)
    have = len(this_month) + len(month_before)
    if len(this_month) < 21 or len(month_before) < 21:
        return not_enough_data(have, both("Compares the last 4 weeks with the 4 weeks before.",
                                          "把最近4周和之前4周相比。"))
    result = compare_groups(this_month, month_before)
    percent = result["diff"] / result["mean_b"] * 100
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if abs(percent) < 5 or confidence == "unclear":
        headline = both("About the same as last month: {:,.0f} steps a day.".format(result["mean_a"]),
                        "和上个月差不多：每天 {:,.0f} 步。".format(result["mean_a"]))
        tone = "neutral"
    elif percent > 0:
        headline = both("Up {:.0f}%: {:,.0f} steps a day vs {:,.0f}.".format(percent, result["mean_a"],
                                                                           result["mean_b"]),
                        "增加了 {:.0f}%：每天 {:,.0f} 步，之前是 {:,.0f} 步。".format(percent, result["mean_a"],
                                                                          result["mean_b"]))
        tone = "good"
    else:
        headline = both("Down {:.0f}%: {:,.0f} steps a day vs {:,.0f}.".format(abs(percent), result["mean_a"],
                                                                             result["mean_b"]),
                        "减少了 {:.0f}%：每天 {:,.0f} 步，之前是 {:,.0f} 步。".format(abs(percent), result["mean_a"],
                                                                          result["mean_b"]))
        tone = "watch"
    exercise = recent(data, "exercise_min", 28)
    if len(exercise):
        per_week = exercise.sum() / 4
    else:
        per_week = 0
    detail = both(
        "Exercise averaged {:.0f} min a week over the last 4 weeks (the guideline is 150). {}.".format(
            per_week, CONFIDENCE_TEXT[confidence]["en"]),
        "最近4周平均每周锻炼 {:.0f} 分钟（建议每周150分钟）。{}。".format(per_week, CONFIDENCE_TEXT[confidence]["zh"]))
    return finding(have=have, confidence=confidence, tone=tone, headline=headline, detail=detail)


def weekdays_vs_weekends(data):
    steps = recent(data, "steps", 56)
    if len(steps) < 28:
        return not_enough_data(len(steps), both("Needs 4 weeks of step data.", "需要4周的步数数据。"))
    # dayofweek: Monday = 0 ... Sunday = 6
    weekends = steps[steps.index.dayofweek >= 5]
    weekdays = steps[steps.index.dayofweek < 5]
    result = compare_groups(weekends, weekdays)
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = both("Weekends and weekdays are about equally active.", "周末和工作日的活动量差不多。")
    elif result["diff"] > 0:
        headline = both("Weekends are {:,.0f} steps more active than weekdays.".format(result["diff"]),
                        "周末比工作日多走 {:,.0f} 步。".format(result["diff"]))
    else:
        headline = both("Weekends are {:,.0f} steps less active than weekdays.".format(abs(result["diff"])),
                        "周末比工作日少走 {:,.0f} 步。".format(abs(result["diff"])))
    detail = both(
        "Weekend average {:,.0f}, weekday {:,.0f} (last 8 weeks). {}.".format(
            result["mean_a"], result["mean_b"], CONFIDENCE_TEXT[confidence]["en"]),
        "周末平均 {:,.0f} 步，工作日 {:,.0f} 步（最近8周）。{}。".format(
            result["mean_a"], result["mean_b"], CONFIDENCE_TEXT[confidence]["zh"]))
    chart = comparison_chart([(both("Weekends", "周末"), weekends), (both("Weekdays", "工作日"), weekdays)],
                             result, unit="steps")
    return finding(have=len(steps), confidence=confidence, headline=headline, detail=detail, chart=chart)
