"""Insights about blood pressure on its own."""

import pandas as pd

from healthdash.analysis import (CONFIDENCE_TEXT, bp_category, compare_groups, confidence_label,
                                 sittings_in_last, trend_per_month, with_sign)
from healthdash.insights.common import comparison_chart, finding, needs_setup, not_enough_data

CATEGORY_ORDER = ["Normal", "Elevated", "Stage 1 high", "Stage 2 high", "Severe range"]
CATEGORY_LEVEL = {"Normal": "good", "Elevated": "elevated", "Stage 1 high": "warning",
                  "Stage 2 high": "serious", "Severe range": "critical"}


def where_bp_stands(data):
    last_month = sittings_in_last(data, 30)
    if len(last_month) < 3:
        return not_enough_data(len(last_month), "Take a reading a few times a week; this updates as soon "
                                                "as there are 3 in the last month.")
    systolic = last_month["systolic"].mean()
    diastolic = last_month["diastolic"].mean()
    label, level = bp_category(systolic, diastolic)

    # How many sittings fell in each category (for the colored bar).
    counts = {}
    for row in last_month.to_dict("records"):
        category = bp_category(row["systolic"], row["diastolic"])[0]
        counts[category] = counts.get(category, 0) + 1
    items = []
    for category in CATEGORY_ORDER:
        if counts.get(category):
            items.append({"label": category, "value": counts[category], "status": CATEGORY_LEVEL[category]})

    if level == "good":
        tone = "good"
    elif level == "elevated":
        tone = "neutral"
    else:
        tone = "watch"
    return finding(
        have=len(last_month), tone=tone,
        headline="Averaging {:.0f}/{:.0f} over the last 30 days: {}.".format(systolic, diastolic, label.lower()),
        detail=("Based on {} sittings. The American Heart Association calls under 120/80 normal and 130/80 or "
                "above high. Averages over many readings matter more than any single number.").format(len(last_month)),
        chart={"kind": "segments", "items": items},
    )


def morning_vs_evening(data):
    sittings = data["sittings"]
    morning = sittings[sittings["period"] == "morning"]
    evening = sittings[sittings["period"] == "evening"]
    have = min(len(morning), len(evening))
    if have < 6:
        return not_enough_data(have, "Have {} morning and {} evening sittings. Measuring at both times (before "
                                     "meds/breakfast, and before bed) unlocks this.".format(len(morning), len(evening)))
    result = compare_groups(morning["systolic"], evening["systolic"])
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = "Morning and evening look about the same ({:.0f} vs {:.0f} top number).".format(
            result["mean_a"], result["mean_b"])
    else:
        higher = "morning" if result["diff"] > 0 else "evening"
        headline = "Your top number runs about {:.0f} mmHg higher in the {}.".format(abs(result["diff"]), higher)
    detail = ("Morning average {:.0f}/{:.0f} ({} sittings), evening {:.0f}/{:.0f} ({}). Likely range of the "
              "difference: {} to {} mmHg. {}. A higher morning number is common and worth mentioning to the "
              "doctor, especially if you take medication once a day.").format(
        result["mean_a"], morning["diastolic"].mean(), result["n_a"], result["mean_b"], evening["diastolic"].mean(),
        result["n_b"], with_sign(result["low"]), with_sign(result["high"]), CONFIDENCE_TEXT[confidence])
    return finding(have=have, confidence=confidence, headline=headline, detail=detail,
                   chart=comparison_chart([("Morning", morning["systolic"]), ("Evening", evening["systolic"])], result))


def long_term_direction(data):
    sittings = data["sittings"]
    span_days = 0
    if len(sittings):
        span_days = (sittings["day"].max() - sittings["day"].min()).days
    if len(sittings) < 20 or span_days < 60:
        have = len(sittings) if span_days >= 60 else min(len(sittings), 19)
        return not_enough_data(have, "Needs at least 20 sittings spread over 2+ months "
                                     "(currently {} days of history).".format(span_days))
    trend = trend_per_month(sittings["ts"], sittings["systolic"])
    confidence = confidence_label(trend["p"], trend["n"])
    if confidence == "unclear":
        headline = "No clear upward or downward drift yet."
        tone = "neutral"
    else:
        direction = "down" if trend["slope"] < 0 else "up"
        headline = "Trending {} about {:.1f} mmHg per month.".format(direction, abs(trend["slope"]))
        tone = "good" if trend["slope"] < 0 else "watch"
    detail = "Top number, {} sittings over {} days. Likely range: {} to {} mmHg per month. {}.".format(
        trend["n"], span_days, with_sign(trend["low"], 1), with_sign(trend["high"], 1), CONFIDENCE_TEXT[confidence])
    return finding(have=len(sittings), confidence=confidence, tone=tone, headline=headline, detail=detail)


def medication_timing(data):
    medications = data["person"].get("medications") or []
    has_dose_time = False
    for medication in medications:
        if medication.get("time"):
            has_dose_time = True
    if not has_dose_time:
        return needs_setup("Add blood pressure medications and the usual time you take them in Profile.")

    sittings = data["sittings"]
    soon_after = sittings[sittings["hours_since_dose"] <= 8]
    long_after = sittings[sittings["hours_since_dose"] > 14]
    have = min(len(soon_after), len(long_after))
    if have < 8:
        return not_enough_data(have, "{} readings within 8h of a dose and {} more than 14h after. Readings at "
                                     "different times of day unlock this.".format(len(soon_after), len(long_after)))
    result = compare_groups(soon_after["systolic"], long_after["systolic"])
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = "No clear difference between soon-after-dose and late readings."
    else:
        word = "lower" if result["diff"] < 0 else "higher"
        headline = "About {:.0f} mmHg {} within 8 hours of a dose.".format(abs(result["diff"]), word)
    detail = ("0–8h after dose: {:.0f} ({} sittings); 14h+ after: {:.0f} ({}). {}. If it wears off before the next "
              "dose, that's useful for the doctor to know.").format(
        result["mean_a"], result["n_a"], result["mean_b"], result["n_b"], CONFIDENCE_TEXT[confidence])
    return finding(have=have, confidence=confidence, headline=headline, detail=detail,
                   chart=comparison_chart([("0–8h after dose", soon_after["systolic"]),
                                           ("14h+ after", long_after["systolic"])], result))


def your_tags(data):
    from healthdash.ingest.blood_pressure import TAGS

    sittings = data["sittings"]
    if len(sittings) == 0:
        return not_enough_data(0, "Add tags when entering a reading (e.g. 'Coffee', 'Stressed').")

    # How many sittings carry each tag.
    tag_counts = {}
    for tag in TAGS:
        count = 0
        for tags in sittings["tags"]:
            if tag in tags:
                count = count + 1
        tag_counts[tag] = count
    most_used = max(tag_counts.values())
    if most_used < 5:
        return not_enough_data(most_used, "Tag readings with what was going on. Each tag needs 5 tagged "
                                          "sittings to compare.")

    bars = []
    strongest = None
    for tag in sorted(tag_counts, key=tag_counts.get, reverse=True):
        if tag_counts[tag] < 5:
            continue
        has_tag = []
        for tags in sittings["tags"]:
            has_tag.append(tag in tags)
        has_tag = pd.Series(has_tag, index=sittings.index)
        result = compare_groups(sittings.loc[has_tag, "systolic"], sittings.loc[~has_tag, "systolic"])
        if result is None:
            continue
        bars.append({"label": TAGS[tag], "value": round(result["diff"], 1), "lo": round(result["low"], 1),
                     "hi": round(result["high"], 1), "n": tag_counts[tag]})
        confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
        if confidence != "unclear":
            if strongest is None or abs(result["diff"]) > abs(strongest[1]["diff"]):
                strongest = (tag, result)

    if strongest is None:
        headline = "None of your tags line up with a clear change yet."
        confidence = "unclear"
    else:
        tag, result = strongest
        word = "higher" if result["diff"] > 0 else "lower"
        headline = "'{}' goes with readings {:.0f} mmHg {}.".format(TAGS[tag], abs(result["diff"]), word)
        confidence = "likely"
    return finding(have=most_used, confidence=confidence, headline=headline,
                   detail="Each bar is the difference in top number when the tag was present vs not, with its likely range.",
                   chart={"kind": "effects", "unit": "mmHg", "items": bars})
