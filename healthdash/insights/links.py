"""
Blood pressure compared with everything the Watch records.
These need the most data, because day-to-day blood pressure is noisy.
"""

from healthdash.analysis import (CONFIDENCE_TEXT, adjust_for_many_tests, compare_groups, confidence_label,
                                 hours_and_minutes, rank_correlation, with_sign)
from healthdash.insights.common import comparison_chart, finding, needs_setup, not_enough_data
from healthdash.language import both, hours_and_minutes_chinese


def split_in_half_and_compare(data, column, describe_value, words):
    """
    The shared recipe for "does X go with higher blood pressure?":
    split the sittings into the lower half and upper half of X (e.g. shorter vs longer
    nights), then compare the average top number of the two halves.

    describe_value: a function that turns a number into text in both languages
                    (e.g. 468 minutes -> "7h 48m" / "7小时48分")
    words:          the sentences to use, each in both languages (see sleep_vs_bp below)
    """
    sittings = data["sittings"]
    if len(sittings):
        sittings = sittings.dropna(subset=[column])   # only sittings where X was recorded
    if len(sittings) < 30:
        return not_enough_data(len(sittings), words["hint"])

    middle = sittings[column].median()
    lower_half = sittings[sittings[column] < middle]
    upper_half = sittings[sittings[column] >= middle]
    result = compare_groups(lower_half["systolic"], upper_half["systolic"])
    if result is None:
        return not_enough_data(len(sittings), words["hint"])

    cut = describe_value(middle)   # the dividing line, in both languages
    low_label = both(words["low"]["en"].format(cut["en"]), words["low"]["zh"].format(cut["zh"]))
    high_label = both(words["high"]["en"].format(cut["en"]), words["high"]["zh"].format(cut["zh"]))
    difference = "{:.0f}".format(abs(result["diff"]))
    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])

    if confidence == "unclear":
        headline = both("No clear link between {} and blood pressure yet.".format(words["what"]["en"]),
                        "目前看不出{}和血压之间有明显关系。".format(words["what"]["zh"]))
        tone = "neutral"
    else:
        if result["diff"] > 0:
            word = both("higher", "高")
        else:
            word = both("lower", "低")
        headline = both(words["headline"]["en"].format(cut=cut["en"], diff=difference, word=word["en"]),
                        words["headline"]["zh"].format(cut=cut["zh"], diff=difference, word=word["zh"]))
        tone = "watch"

    detail = both(
        "Split at your middle value ({}). {}: {:.0f} ({} sittings). {}: {:.0f} ({}). Likely range of the "
        "difference: {} to {} mmHg. {}. This shows things that happen together, not proof that one causes "
        "the other.".format(cut["en"], low_label["en"], result["mean_a"], result["n_a"], high_label["en"],
                            result["mean_b"], result["n_b"], with_sign(result["low"]), with_sign(result["high"]),
                            CONFIDENCE_TEXT[confidence]["en"]),
        "以您的中间值（{}）为界分成两组。{}：{:.0f}（{}次测量）。{}：{:.0f}（{}次）。差异的可能范围：{} 到 {} mmHg。{}。"
        "这只说明两件事常常同时出现，不能证明一个导致另一个。".format(
            cut["zh"], low_label["zh"], result["mean_a"], result["n_a"], high_label["zh"], result["mean_b"],
            result["n_b"], with_sign(result["low"]), with_sign(result["high"]), CONFIDENCE_TEXT[confidence]["zh"]))
    chart = comparison_chart([(low_label, lower_half["systolic"]), (high_label, upper_half["systolic"])], result)
    return finding(have=len(sittings), confidence=confidence, tone=tone, headline=headline, detail=detail, chart=chart)


def describe_sleep(minutes):
    return both(hours_and_minutes(minutes), hours_and_minutes_chinese(minutes))


def describe_steps(steps):
    rounded = round(steps, -2)   # to the nearest hundred
    return both("{:,.0f} steps".format(rounded), "{:,.0f}步".format(rounded))


def describe_ms(value):
    return both("{:.0f} ms".format(value), "{:.0f}毫秒".format(value))


def sleep_vs_bp(data):
    words = {
        "low": both("Nights under {}", "睡眠少于{}的夜晚"),
        "high": both("Nights of {} or more", "睡眠{}或以上的夜晚"),
        "what": both("sleep", "睡眠"),
        "hint": both("Needs readings on days the Watch recorded the night before. Wear it to bed.",
                     "需要在手表记录了前一晚睡眠的日子量血压。睡觉时请戴着手表。"),
        "headline": both("After nights under {cut} of sleep, your top number averaged {diff} mmHg {word}.",
                         "睡眠少于{cut}的第二天，高压平均{word} {diff} mmHg。"),
    }
    return split_in_half_and_compare(data, "sleep_min", describe_sleep, words)


def steps_vs_bp(data):
    words = {
        "low": both("After days under {}", "前一天少于{}"),
        "high": both("After days of {} or more", "前一天{}或以上"),
        "what": both("yesterday's steps", "前一天的步数"),
        "hint": both("Needs readings with step data from the day before.", "需要有前一天步数记录的血压读数。"),
        "headline": both("The day after walking under {cut}, your top number averaged {diff} mmHg {word}.",
                         "走路少于{cut}的第二天，高压平均{word} {diff} mmHg。"),
    }
    return split_in_half_and_compare(data, "steps_prev", describe_steps, words)


def hrv_vs_bp(data):
    words = {
        "low": both("Days with HRV under {}", "HRV低于{}的日子"),
        "high": both("Days with HRV {} or more", "HRV{}或以上的日子"),
        "what": both("HRV", "心率变异性（HRV）"),
        "hint": both("HRV is measured by the Watch mostly overnight; needs readings on those days.",
                     "手表大多在夜间测量HRV；需要在这些日子量血压。"),
        "headline": both("On days your HRV was under {cut}, your top number averaged {diff} mmHg {word}.",
                         "HRV低于{cut}的日子，高压平均{word} {diff} mmHg。"),
    }
    return split_in_half_and_compare(data, "hrv", describe_ms, words)


def describe_temperature(celsius):
    return both("{:.0f}°F".format(celsius * 9 / 5 + 32), "{:.0f}°C".format(celsius))


def weather_vs_bp(data):
    sittings = data["sittings"]
    if not data["person"].get("city") and (len(sittings) == 0 or sittings["outdoor_temp"].notna().sum() == 0):
        return needs_setup(both("Add the city in Profile, so the outdoor temperature can be looked up.",
                                "在个人资料里填写所在城市，才能查询当地气温。"))
    hint = both("Needs readings on days with a known outdoor temperature. Weather arrives a few days late.",
                "需要在有气温记录的日子量血压。天气数据会晚几天到。")
    if len(sittings) == 0:
        return not_enough_data(0, hint)
    temperatures = sittings["outdoor_temp"].dropna()
    if len(temperatures) >= 30 and temperatures.quantile(0.95) - temperatures.quantile(0.05) < 8:
        return not_enough_data(29, both("The weather has been too even so far. This needs both colder and warmer days.",
                                        "目前气温变化太小。需要既有较冷也有较暖的日子。"))
    words = {
        "low": both("Days under {}", "低于{}的日子"),
        "high": both("Days of {} or warmer", "{}或更暖的日子"),
        "what": both("the outdoor temperature", "室外气温"),
        "hint": hint,
        "headline": both("On days colder than {cut}, your top number averaged {diff} mmHg {word}.",
                         "气温低于{cut}的日子，高压平均{word} {diff} mmHg。"),
    }
    result = split_in_half_and_compare(data, "outdoor_temp", describe_temperature, words)
    if result["status"] == "ready":
        result["detail"] = both(
            result["detail"]["en"] + " Uses the day's average temperature in the city. Across many studies the top number "
            "rises about 1.4 mmHg for every 10°F colder. Anything else that changed with the seasons, such as a new "
            "medication, can look like weather. Weather data by Open-Meteo.com.",
            result["detail"]["zh"] + "使用所在城市当天的平均气温。综合多项研究，气温每下降10°C，高压约升高2.6 mmHg。"
            "其他随季节变化的因素（比如换药）也可能看起来像是天气的影响。天气数据来自 Open-Meteo.com。")
    return result


def active_weeks_then_bp(data):
    """Exercise lowers blood pressure over weeks, so compare each week's steps with the NEXT week's BP."""
    sittings = data["sittings"]
    daily = data["daily"]
    if len(sittings) == 0 or "steps" not in daily:
        return not_enough_data(0, both("Needs about 3 months with a few readings every week.",
                                       "需要大约3个月、每周都有几次血压测量。"))
    # Average steps per week, and average top number per week (pandas "resample" groups by week).
    steps_per_week = daily["steps"].resample("W").mean()
    bp_per_week = sittings.set_index("ts")["systolic"].resample("W").mean()
    bp_next_week = bp_per_week.shift(-1)   # line up each week with the FOLLOWING week's blood pressure
    weeks = steps_per_week.to_frame("steps").join(bp_next_week.rename("bp_next"), how="inner").dropna()
    if len(weeks) < 12:
        return not_enough_data(len(weeks), both(
            "Needs 12 weeks that have both step data and readings the following week.",
            "需要12周的数据：每周有步数记录，并且下一周有血压读数。"))
    result = rank_correlation(weeks["steps"], weeks["bp_next"])
    confidence = confidence_label(result["p"], result["n"])
    if confidence == "unclear":
        headline = both("No clear delayed effect of active weeks yet.", "目前看不出活动多的一周对之后血压的明显影响。")
        tone = "neutral"
    elif result["rho"] < 0:
        headline = both("More active weeks tend to be followed by lower blood pressure the next week.",
                        "活动多的一周之后，下一周的血压往往更低。")
        tone = "good"
    else:
        headline = both("More active weeks tend to be followed by higher blood pressure the next week.",
                        "活动多的一周之后，下一周的血压往往更高。")
        tone = "neutral"
    detail = both(
        "Weekly average steps vs next week's average top number across {} weeks (rank correlation {:+.2f}). {}. "
        "Exercise usually lowers blood pressure over weeks, not overnight, which is why this looks a week "
        "ahead.".format(result["n"], result["rho"], CONFIDENCE_TEXT[confidence]["en"]),
        "比较了{}周里每周的平均步数和下一周的平均高压（秩相关系数 {:+.2f}）。{}。"
        "运动降血压通常需要几周，不是一夜之间，所以这里看的是下一周。".format(
            result["n"], result["rho"], CONFIDENCE_TEXT[confidence]["zh"]))
    return finding(have=len(weeks), confidence=confidence, tone=tone, headline=headline, detail=detail)


# Everything the pattern scan looks at:  column name -> how to describe it
SCAN = {
    "sleep_min": both("Sleep last night", "昨晚睡眠"),
    "deep_min": both("Deep sleep last night", "昨晚深度睡眠"),
    "rem_min": both("REM sleep last night", "昨晚快速眼动睡眠"),
    "awake_min": both("Time awake last night", "昨晚清醒时间"),
    "hrv": both("HRV that day", "当天HRV"),
    "resting_hr": both("Resting heart rate that day", "当天静息心率"),
    "wrist_temp": both("Wrist temperature last night", "昨晚手腕温度"),
    "resp_rate": both("Breathing rate last night", "昨晚呼吸频率"),
    "steps_prev": both("Steps the day before", "前一天步数"),
    "exercise_min_prev": both("Exercise minutes the day before", "前一天锻炼分钟数"),
    "active_kcal_prev": both("Active calories the day before", "前一天活动消耗"),
    "stand_hours_prev": both("Stand hours the day before", "前一天站立小时数"),
    "outdoor_temp": both("Outdoor temperature that day", "当天室外气温"),
}


def pattern_scan(data):
    sittings = data["sittings"]
    if len(sittings) < 60:
        return not_enough_data(len(sittings), both(
            "Scans every metric at once, so it needs more data to avoid false alarms.",
            "这项分析会同时检查所有指标，所以需要更多数据，避免误报。"))

    results = []
    for column, label in SCAN.items():
        if column not in sittings:
            continue
        result = rank_correlation(sittings[column], sittings["systolic"])
        if result is not None:
            result["label"] = label
            results.append(result)
    if not results:
        return not_enough_data(len(sittings), both("Not enough overlapping Watch data yet.",
                                                    "和血压同时期的手表数据还不够。"))

    # Testing many things at once makes some look important by luck; adjust for that.
    p_values = []
    for result in results:
        p_values.append(result["p"])
    adjusted = adjust_for_many_tests(p_values)
    for index in range(len(results)):
        results[index]["q"] = adjusted[index]

    strong = []
    for result in sorted(results, key=adjusted_p_value):
        if result["q"] < 0.1:
            strong.append(result)

    if strong:
        english_parts = []
        chinese_parts = []
        for result in strong[:3]:
            if result["rho"] > 0:
                english_parts.append("{} (higher with higher BP)".format(result["label"]["en"].lower()))
                chinese_parts.append("{}（血压高时偏高）".format(result["label"]["zh"]))
            else:
                english_parts.append("{} (lower with higher BP)".format(result["label"]["en"].lower()))
                chinese_parts.append("{}（血压高时偏低）".format(result["label"]["zh"]))
        headline = both("Strongest links: " + ", ".join(english_parts) + ".",
                        "关联最强的：" + "、".join(chinese_parts) + "。")
        confidence = "likely"
    else:
        headline = both("Nothing stands out once we account for testing many things at once.",
                        "考虑到同时检查了很多项指标，目前没有特别突出的关联。")
        confidence = "unclear"

    bars = []
    for result in sorted(results, key=strength, reverse=True)[:8]:
        bars.append({"label": result["label"], "value": round(result["rho"], 2),
                     "significant": result["q"] < 0.1, "n": result["n"]})
    detail = both(
        "Tested {} metrics against your top number, using a false-discovery correction so random noise doesn't "
        "look like a finding. Bars show the rank correlation: right means the metric is higher when blood "
        "pressure is higher. Treat these as leads to discuss, not conclusions.".format(len(results)),
        "检查了{}项指标和高压的关系，并做了多重比较校正，避免把随机波动当成发现。"
        "条形表示秩相关：往右表示血压高时这项指标也偏高。请把这些当作值得讨论的线索，而不是结论。".format(len(results)))
    return finding(have=len(sittings), confidence=confidence, headline=headline, detail=detail,
                   chart={"kind": "correlations", "items": bars})


def adjusted_p_value(result):
    """Used for sorting: smallest adjusted p-value (strongest evidence) first."""
    return result["q"]


def strength(result):
    """Used for sorting: strongest link (in either direction) first."""
    return abs(result["rho"])
