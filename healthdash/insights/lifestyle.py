"""Sleep and activity insights (from the Watch alone)."""

import pandas as pd

from healthdash.analysis import (CONFIDENCE_TEXT, clock_time, compare_groups, confidence_label,
                                 hours_and_minutes, recent)
from healthdash.insights.common import comparison_chart, finding, not_enough_data


def sleep_schedule(data):
    bedtimes = recent(data, "bedtime_min", 30)
    sleep = recent(data, "sleep_min", 30)
    if len(bedtimes) < 14:
        return not_enough_data(len(bedtimes), "Wear the Watch to bed with Sleep tracking on.")
    spread = bedtimes.std()
    regular = spread < 45
    regularity = "fairly regular" if regular else "quite variable"
    tone = "good" if regular and sleep.mean() >= 420 else "neutral"
    headline = "Usually asleep around {}, averaging {} a night. Bedtime is {} (±{:.0f} min).".format(
        clock_time(bedtimes.median()), hours_and_minutes(sleep.mean()), regularity, spread)
    detail = ("Last 30 nights. Adults generally do best with 7–9 hours and a consistent schedule; regular sleep "
              "timing has been linked with better blood pressure.")
    return finding(have=len(bedtimes), tone=tone, headline=headline, detail=detail)


def exercise_and_deep_sleep(data):
    daily = data["daily"]
    if "deep_min" not in daily or "exercise_min" not in daily:
        return not_enough_data(0, "Needs sleep stages and exercise data from the Watch.")
    exercise_day_before = daily["exercise_min"].shift(1, freq="D").fillna(0)
    nights = daily[["deep_min"]].join(exercise_day_before.rename("exercise_before"), how="left").dropna(subset=["deep_min"])
    nights["exercise_before"] = nights["exercise_before"].fillna(0)
    if len(nights) < 30:
        return not_enough_data(len(nights), "Needs 30 nights with sleep stages.")
    after_exercise = nights[nights["exercise_before"] >= 20]["deep_min"]
    after_rest = nights[nights["exercise_before"] < 20]["deep_min"]
    result = compare_groups(after_exercise, after_rest)
    if result is None:
        return not_enough_data(len(nights), "Needs both exercise days and rest days to compare.")
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = "No clear difference in deep sleep after exercise days."
        tone = "neutral"
    elif result["diff"] > 0:
        headline = "About {:.0f} more minutes of deep sleep after days with 20+ min of exercise.".format(result["diff"])
        tone = "good"
    else:
        headline = "About {:.0f} fewer minutes of deep sleep after exercise days.".format(abs(result["diff"]))
        tone = "neutral"
    detail = "After exercise days: {} deep ({} nights). After rest days: {} ({}). {}.".format(
        hours_and_minutes(result["mean_a"]), result["n_a"], hours_and_minutes(result["mean_b"]), result["n_b"],
        CONFIDENCE_TEXT[confidence])
    chart = comparison_chart([("After exercise", after_exercise), ("After rest", after_rest)], result, unit="min")
    return finding(have=len(nights), confidence=confidence, tone=tone, headline=headline, detail=detail, chart=chart)


def activity_this_month(data):
    this_month = recent(data, "steps", 28)
    month_before = recent(data, "steps", 28, skip_days=28)
    have = len(this_month) + len(month_before)
    if len(this_month) < 21 or len(month_before) < 21:
        return not_enough_data(have, "Compares the last 4 weeks with the 4 weeks before.")
    result = compare_groups(this_month, month_before)
    percent = result["diff"] / result["mean_b"] * 100
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if abs(percent) < 5 or confidence == "unclear":
        headline = "About the same as last month: {:,.0f} steps a day.".format(result["mean_a"])
        tone = "neutral"
    else:
        direction = "Up" if percent > 0 else "Down"
        headline = "{} {:.0f}%: {:,.0f} steps a day vs {:,.0f}.".format(direction, abs(percent), result["mean_a"],
                                                                        result["mean_b"])
        tone = "good" if percent > 0 else "watch"
    exercise = recent(data, "exercise_min", 28)
    per_week = exercise.sum() / 4 if len(exercise) else 0
    detail = "Exercise averaged {:.0f} min a week over the last 4 weeks (the guideline is 150). {}.".format(
        per_week, CONFIDENCE_TEXT[confidence])
    return finding(have=have, confidence=confidence, tone=tone, headline=headline, detail=detail)


def weekdays_vs_weekends(data):
    steps = recent(data, "steps", 56)
    if len(steps) < 28:
        return not_enough_data(len(steps), "Needs 4 weeks of step data.")
    weekends = steps[steps.index.dayofweek >= 5]
    weekdays = steps[steps.index.dayofweek < 5]
    result = compare_groups(weekends, weekdays)
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = "Weekends and weekdays are about equally active."
    else:
        word = "more" if result["diff"] > 0 else "less"
        headline = "Weekends are {:,.0f} steps {} active than weekdays.".format(abs(result["diff"]), word)
    detail = "Weekend average {:,.0f}, weekday {:,.0f} (last 8 weeks). {}.".format(
        result["mean_a"], result["mean_b"], CONFIDENCE_TEXT[confidence])
    chart = comparison_chart([("Weekends", weekends), ("Weekdays", weekdays)], result, unit="steps")
    return finding(have=len(steps), confidence=confidence, headline=headline, detail=detail, chart=chart)
