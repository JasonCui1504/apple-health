"""Insights about blood pressure on its own."""

import pandas as pd

from healthdash.analysis import (CONFIDENCE_TEXT, bp_category, compare_groups, confidence_label,
                                 sittings_in_last, trend_per_month, with_sign)
from healthdash.insights.common import comparison_chart, finding, needs_setup, not_enough_data
from healthdash.language import both, bp_category_both

CATEGORY_ORDER = ["Normal", "Elevated", "Stage 1 high", "Stage 2 high", "Severe range"]
CATEGORY_LEVEL = {"Normal": "good", "Elevated": "elevated", "Stage 1 high": "warning",
                  "Stage 2 high": "serious", "Severe range": "critical"}


def where_bp_stands(data):
    last_month = sittings_in_last(data, 30)
    if len(last_month) < 3:
        return not_enough_data(len(last_month), both(
            "Take a reading a few times a week; this updates as soon as there are 3 in the last month.",
            "每周量几次血压；最近一个月有3次测量后就会显示。"))
    systolic = last_month["systolic"].mean()
    diastolic = last_month["diastolic"].mean()
    label, level = bp_category(systolic, diastolic)
    label_both = bp_category_both(label)

    # How many sittings fell in each category (for the colored bar).
    counts = {}
    for row in last_month.to_dict("records"):
        category = bp_category(row["systolic"], row["diastolic"])[0]
        counts[category] = counts.get(category, 0) + 1
    items = []
    for category in CATEGORY_ORDER:
        if counts.get(category):
            items.append({"label": bp_category_both(category), "value": counts[category],
                          "status": CATEGORY_LEVEL[category]})

    if level == "good":
        tone = "good"
    elif level == "elevated":
        tone = "neutral"
    else:
        tone = "watch"
    headline = both(
        "Averaging {:.0f}/{:.0f} over the last 30 days: {}.".format(systolic, diastolic, label.lower()),
        "最近30天平均 {:.0f}/{:.0f}：{}。".format(systolic, diastolic, label_both["zh"]))
    detail = both(
        "Based on {} sittings. The American Heart Association calls under 120/80 normal and 130/80 or above "
        "high. Averages over many readings matter more than any single number.".format(len(last_month)),
        "根据{}次测量。美国心脏协会将低于120/80定为正常，130/80或以上为高血压。"
        "多次测量的平均值比任何单次读数都更重要。".format(len(last_month)))
    return finding(have=len(last_month), tone=tone, headline=headline, detail=detail,
                   chart={"kind": "segments", "items": items})


def morning_vs_evening(data):
    sittings = data["sittings"]
    morning = sittings[sittings["period"] == "morning"]
    evening = sittings[sittings["period"] == "evening"]
    have = min(len(morning), len(evening))
    if have < 6:
        return not_enough_data(have, both(
            "Have {} morning and {} evening sittings. Measuring at both times (before meds/breakfast, and "
            "before bed) unlocks this.".format(len(morning), len(evening)),
            "目前有{}次早上、{}次晚上的测量。早晚都量（早上吃药和早饭前、晚上睡前）就能解锁这项分析。".format(
                len(morning), len(evening))))
    result = compare_groups(morning["systolic"], evening["systolic"])
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = both(
            "Morning and evening look about the same ({:.0f} vs {:.0f} top number).".format(
                result["mean_a"], result["mean_b"]),
            "早上和晚上差不多（高压 {:.0f} 对 {:.0f}）。".format(result["mean_a"], result["mean_b"]))
    elif result["diff"] > 0:
        headline = both(
            "Your top number runs about {:.0f} mmHg higher in the morning.".format(result["diff"]),
            "早上的高压比晚上高约 {:.0f} mmHg。".format(result["diff"]))
    else:
        headline = both(
            "Your top number runs about {:.0f} mmHg higher in the evening.".format(abs(result["diff"])),
            "晚上的高压比早上高约 {:.0f} mmHg。".format(abs(result["diff"])))
    detail = both(
        "Morning average {:.0f}/{:.0f} ({} sittings), evening {:.0f}/{:.0f} ({}). Likely range of the difference: "
        "{} to {} mmHg. {}. A higher morning number is common and worth mentioning to the doctor, especially if "
        "you take medication once a day.".format(
            result["mean_a"], morning["diastolic"].mean(), result["n_a"], result["mean_b"],
            evening["diastolic"].mean(), result["n_b"], with_sign(result["low"]), with_sign(result["high"]),
            CONFIDENCE_TEXT[confidence]["en"]),
        "早上平均 {:.0f}/{:.0f}（{}次测量），晚上 {:.0f}/{:.0f}（{}次）。差异的可能范围：{} 到 {} mmHg。{}。"
        "早上血压偏高很常见，值得告诉医生，尤其是每天只吃一次药的情况。".format(
            result["mean_a"], morning["diastolic"].mean(), result["n_a"], result["mean_b"],
            evening["diastolic"].mean(), result["n_b"], with_sign(result["low"]), with_sign(result["high"]),
            CONFIDENCE_TEXT[confidence]["zh"]))
    chart = comparison_chart([(both("Morning", "早上"), morning["systolic"]),
                              (both("Evening", "晚上"), evening["systolic"])], result)
    return finding(have=have, confidence=confidence, headline=headline, detail=detail, chart=chart)


def long_term_direction(data):
    sittings = data["sittings"]
    span_days = 0
    if len(sittings):
        span_days = (sittings["day"].max() - sittings["day"].min()).days
    if len(sittings) < 20 or span_days < 60:
        if span_days >= 60:
            have = len(sittings)
        else:
            have = min(len(sittings), 19)
        return not_enough_data(have, both(
            "Needs at least 20 sittings spread over 2+ months (currently {} days of history).".format(span_days),
            "需要至少20次测量、跨度两个月以上（目前有{}天的记录）。".format(span_days)))
    trend = trend_per_month(sittings["ts"], sittings["systolic"])
    confidence = confidence_label(trend["p"], trend["n"])
    if confidence == "unclear":
        headline = both("No clear upward or downward drift yet.", "目前没有明显的上升或下降趋势。")
        tone = "neutral"
    elif trend["slope"] < 0:
        headline = both("Trending down about {:.1f} mmHg per month.".format(abs(trend["slope"])),
                        "每月下降约 {:.1f} mmHg。".format(abs(trend["slope"])))
        tone = "good"
    else:
        headline = both("Trending up about {:.1f} mmHg per month.".format(trend["slope"]),
                        "每月上升约 {:.1f} mmHg。".format(trend["slope"]))
        tone = "watch"
    detail = both(
        "Top number, {} sittings over {} days. Likely range: {} to {} mmHg per month. {}.".format(
            trend["n"], span_days, with_sign(trend["low"], 1), with_sign(trend["high"], 1),
            CONFIDENCE_TEXT[confidence]["en"]),
        "高压，{}天内共{}次测量。可能范围：每月 {} 到 {} mmHg。{}。".format(
            span_days, trend["n"], with_sign(trend["low"], 1), with_sign(trend["high"], 1),
            CONFIDENCE_TEXT[confidence]["zh"]))
    return finding(have=len(sittings), confidence=confidence, tone=tone, headline=headline, detail=detail)


def medication_timing(data):
    medications = data["person"].get("medications") or []
    has_dose_time = False
    for medication in medications:
        if medication.get("time"):
            has_dose_time = True
    if not has_dose_time:
        return needs_setup(both("Add blood pressure medications and the usual time you take them in Profile.",
                                "在个人资料里填写降压药和平时吃药的时间。"))

    sittings = data["sittings"]
    soon_after = sittings[sittings["hours_since_dose"] <= 8]
    long_after = sittings[sittings["hours_since_dose"] > 14]
    have = min(len(soon_after), len(long_after))
    if have < 8:
        return not_enough_data(have, both(
            "{} readings within 8h of a dose and {} more than 14h after. Readings at different times of day "
            "unlock this.".format(len(soon_after), len(long_after)),
            "服药后8小时内有{}次测量，14小时以后有{}次。在一天中不同时间测量就能解锁这项分析。".format(
                len(soon_after), len(long_after))))
    result = compare_groups(soon_after["systolic"], long_after["systolic"])
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    if confidence == "unclear":
        headline = both("No clear difference between soon-after-dose and late readings.",
                        "服药后不久和很久以后的读数没有明显差别。")
    elif result["diff"] < 0:
        headline = both("About {:.0f} mmHg lower within 8 hours of a dose.".format(abs(result["diff"])),
                        "服药后8小时内低约 {:.0f} mmHg。".format(abs(result["diff"])))
    else:
        headline = both("About {:.0f} mmHg higher within 8 hours of a dose.".format(result["diff"]),
                        "服药后8小时内高约 {:.0f} mmHg。".format(result["diff"]))
    detail = both(
        "0–8h after dose: {:.0f} ({} sittings); 14h+ after: {:.0f} ({}). {}. If it wears off before the next dose, "
        "that's useful for the doctor to know.".format(
            result["mean_a"], result["n_a"], result["mean_b"], result["n_b"], CONFIDENCE_TEXT[confidence]["en"]),
        "服药后0–8小时：{:.0f}（{}次测量）；14小时以后：{:.0f}（{}次）。{}。"
        "如果药效在下次服药前就减弱了，这一点值得告诉医生。".format(
            result["mean_a"], result["n_a"], result["mean_b"], result["n_b"], CONFIDENCE_TEXT[confidence]["zh"]))
    chart = comparison_chart([(both("0–8h after dose", "服药后0–8小时"), soon_after["systolic"]),
                              (both("14h+ after", "14小时以后"), long_after["systolic"])], result)
    return finding(have=have, confidence=confidence, headline=headline, detail=detail, chart=chart)


# The tags in Chinese (the English ones live in ingest/blood_pressure.py).
TAGS_CHINESE = {
    "meds": "吃了降压药",
    "coffee": "咖啡/含咖啡因饮料",
    "alcohol": "前一晚喝酒",
    "stress": "有压力",
    "exercise": "刚运动完",
    "poor_sleep": "没睡好",
    "salty": "吃得咸",
    "unwell": "身体不适",
}


def your_tags(data):
    from healthdash.ingest.blood_pressure import TAGS

    sittings = data["sittings"]
    if len(sittings) == 0:
        return not_enough_data(0, both("Add tags when entering a reading (e.g. 'Coffee', 'Stressed').",
                                       "输入读数时加上标签（比如“咖啡”、“有压力”）。"))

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
        return not_enough_data(most_used, both(
            "Tag readings with what was going on. Each tag needs 5 tagged sittings to compare.",
            "给读数加上当时情况的标签。每个标签需要5次带标签的测量才能比较。"))

    # Most-used tags first.
    tags_in_order = sorted(tag_counts, key=tag_counts.get, reverse=True)

    bars = []
    strongest_tag = None
    strongest_result = None
    for tag in tags_in_order:
        if tag_counts[tag] < 5:
            continue
        # True for sittings that have this tag, False for the rest.
        has_tag = []
        for tags in sittings["tags"]:
            has_tag.append(tag in tags)
        has_tag = pd.Series(has_tag, index=sittings.index)
        result = compare_groups(sittings.loc[has_tag, "systolic"], sittings.loc[~has_tag, "systolic"])
        if result is None:
            continue
        bars.append({"label": both(TAGS[tag], TAGS_CHINESE.get(tag, TAGS[tag])),
                     "value": round(result["diff"], 1), "lo": round(result["low"], 1),
                     "hi": round(result["high"], 1), "n": tag_counts[tag]})
        confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
        if confidence != "unclear":
            if strongest_result is None or abs(result["diff"]) > abs(strongest_result["diff"]):
                strongest_tag = tag
                strongest_result = result

    if strongest_tag is None:
        headline = both("None of your tags line up with a clear change yet.", "目前还没有哪个标签和血压的明显变化有关。")
        confidence = "unclear"
    else:
        english_tag = TAGS[strongest_tag]
        chinese_tag = TAGS_CHINESE.get(strongest_tag, english_tag)
        amount = abs(strongest_result["diff"])
        if strongest_result["diff"] > 0:
            headline = both("'{}' goes with readings {:.0f} mmHg higher.".format(english_tag, amount),
                            "“{}”时，读数高约 {:.0f} mmHg。".format(chinese_tag, amount))
        else:
            headline = both("'{}' goes with readings {:.0f} mmHg lower.".format(english_tag, amount),
                            "“{}”时，读数低约 {:.0f} mmHg。".format(chinese_tag, amount))
        confidence = "likely"
    detail = both("Each bar is the difference in top number when the tag was present vs not, with its likely range.",
                  "每个条形表示有这个标签和没有时高压的差别，以及差别的可能范围。")
    return finding(have=most_used, confidence=confidence, headline=headline, detail=detail,
                   chart={"kind": "effects", "unit": "mmHg", "items": bars})
