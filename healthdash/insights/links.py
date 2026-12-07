"""
Blood pressure compared with everything the Watch records.
These need the most data, because day-to-day blood pressure is noisy.
"""

from healthdash.analysis import (CONFIDENCE_TEXT, adjust_for_many_tests, compare_groups, confidence_label,
                                 hours_and_minutes, rank_correlation, with_sign)
from healthdash.insights.common import capitalize_first, comparison_chart, finding, not_enough_data


def split_in_half_and_compare(data, column, describe_value, low_label, high_label, what, hint, headline_template):
    """
    The shared recipe for "does X go with higher blood pressure?":
    split the sittings into the lower half and upper half of X (e.g. shorter vs longer
    nights), then compare the average top number of the two halves.
    """
    sittings = data["sittings"]
    if len(sittings):
        sittings = sittings.dropna(subset=[column])
    if len(sittings) < 30:
        return not_enough_data(len(sittings), hint)

    middle = sittings[column].median()
    lower_half = sittings[sittings[column] < middle]
    upper_half = sittings[sittings[column] >= middle]
    result = compare_groups(lower_half["systolic"], upper_half["systolic"])
    if result is None:
        return not_enough_data(len(sittings), hint)

    middle_text = describe_value(middle)
    low_text = capitalize_first(low_label.format(middle_text))
    high_text = capitalize_first(high_label.format(middle_text))
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = "No clear link between {} and blood pressure yet.".format(what)
        tone = "neutral"
    else:
        word = "higher" if result["diff"] > 0 else "lower"
        headline = headline_template.format(cut=middle_text, diff="{:.0f}".format(abs(result["diff"])), word=word)
        tone = "watch"
    detail = ("Split at your middle value ({}). {}: {:.0f} ({} sittings). {}: {:.0f} ({}). Likely range of the "
              "difference: {} to {} mmHg. {}. This shows things that happen together, not proof that one causes "
              "the other.").format(middle_text, low_text, result["mean_a"], result["n_a"], high_text,
                                   result["mean_b"], result["n_b"], with_sign(result["low"]),
                                   with_sign(result["high"]), CONFIDENCE_TEXT[confidence])
    chart = comparison_chart([(low_text, lower_half["systolic"]), (high_text, upper_half["systolic"])], result)
    return finding(have=len(sittings), confidence=confidence, tone=tone, headline=headline, detail=detail, chart=chart)


def describe_steps(value):
    return "{:,.0f} steps".format(round(value, -2))


def describe_ms(value):
    return "{:.0f} ms".format(value)


def sleep_vs_bp(data):
    return split_in_half_and_compare(
        data, "sleep_min", hours_and_minutes, "nights under {}", "nights of {} or more", "sleep",
        "Needs readings on days the Watch recorded the night before. Wear it to bed.",
        "After nights under {cut} of sleep, your top number averaged {diff} mmHg {word}.")


def steps_vs_bp(data):
    return split_in_half_and_compare(
        data, "steps_prev", describe_steps, "after days under {}", "after days of {} or more",
        "yesterday's steps", "Needs readings with step data from the day before.",
        "The day after walking under {cut}, your top number averaged {diff} mmHg {word}.")


def hrv_vs_bp(data):
    return split_in_half_and_compare(
        data, "hrv", describe_ms, "days with HRV under {}", "days with HRV {} or more", "HRV",
        "HRV is measured by the Watch mostly overnight; needs readings on those days.",
        "On days your HRV was under {cut}, your top number averaged {diff} mmHg {word}.")


def active_weeks_then_bp(data):
    """Exercise lowers blood pressure over weeks, so compare each week's steps with the NEXT week's BP."""
    sittings = data["sittings"]
    daily = data["daily"]
    if len(sittings) == 0 or "steps" not in daily:
        return not_enough_data(0, "Needs about 3 months with a few readings every week.")
    steps_per_week = daily["steps"].resample("W").mean()
    bp_per_week = sittings.set_index("ts")["systolic"].resample("W").mean()
    bp_next_week = bp_per_week.shift(-1)
    weeks = steps_per_week.to_frame("steps").join(bp_next_week.rename("bp_next"), how="inner").dropna()
    if len(weeks) < 12:
        return not_enough_data(len(weeks), "Needs 12 weeks that have both step data and readings the following week.")
    result = rank_correlation(weeks["steps"], weeks["bp_next"])
    confidence = confidence_label(result["p"], result["n"])
    if confidence == "unclear":
        headline = "No clear delayed effect of active weeks yet."
        tone = "neutral"
    else:
        word = "lower" if result["rho"] < 0 else "higher"
        headline = "More active weeks tend to be followed by {} blood pressure the next week.".format(word)
        tone = "good" if result["rho"] < 0 else "neutral"
    detail = ("Weekly average steps vs next week's average top number across {} weeks (rank correlation {:+.2f}). "
              "{}. Exercise usually lowers blood pressure over weeks, not overnight, which is why this looks a week "
              "ahead.").format(result["n"], result["rho"], CONFIDENCE_TEXT[confidence])
    return finding(have=len(weeks), confidence=confidence, tone=tone, headline=headline, detail=detail)


# Everything the pattern scan looks at:  column name -> how to describe it
SCAN = {
    "sleep_min": "Sleep last night",
    "deep_min": "Deep sleep last night",
    "rem_min": "REM sleep last night",
    "awake_min": "Time awake last night",
    "hrv": "HRV that day",
    "resting_hr": "Resting heart rate that day",
    "wrist_temp": "Wrist temperature last night",
    "resp_rate": "Breathing rate last night",
    "steps_prev": "Steps the day before",
    "exercise_min_prev": "Exercise minutes the day before",
    "active_kcal_prev": "Active calories the day before",
    "stand_hours_prev": "Stand hours the day before",
}


def pattern_scan(data):
    sittings = data["sittings"]
    if len(sittings) < 60:
        return not_enough_data(len(sittings), "Scans every metric at once, so it needs more data to avoid false alarms.")

    results = []
    for column, label in SCAN.items():
        if column not in sittings:
            continue
        result = rank_correlation(sittings[column], sittings["systolic"])
        if result is not None:
            result["label"] = label
            results.append(result)
    if not results:
        return not_enough_data(len(sittings), "Not enough overlapping Watch data yet.")

    p_values = []
    for result in results:
        p_values.append(result["p"])
    adjusted = adjust_for_many_tests(p_values)
    for result, q in zip(results, adjusted):
        result["q"] = q

    strong = []
    for result in sorted(results, key=adjusted_p_value):
        if result["q"] < 0.1:
            strong.append(result)
    if strong:
        descriptions = []
        for result in strong[:3]:
            direction = "higher" if result["rho"] > 0 else "lower"
            descriptions.append("{} ({} with higher BP)".format(result["label"].lower(), direction))
        headline = "Strongest links: " + ", ".join(descriptions) + "."
        confidence = "likely"
    else:
        headline = "Nothing stands out once we account for testing many things at once."
        confidence = "unclear"

    bars = []
    for result in sorted(results, key=strength, reverse=True)[:8]:
        bars.append({"label": result["label"], "value": round(result["rho"], 2),
                     "significant": result["q"] < 0.1, "n": result["n"]})
    detail = ("Tested {} metrics against your top number, using a false-discovery correction so random noise "
              "doesn't look like a finding. Bars show the rank correlation: right means the metric is higher when "
              "blood pressure is higher. Treat these as leads to discuss, not conclusions.").format(len(results))
    return finding(have=len(sittings), confidence=confidence, headline=headline, detail=detail,
                   chart={"kind": "correlations", "items": bars})


def adjusted_p_value(result):
    return result["q"]


def strength(result):
    return abs(result["rho"])
