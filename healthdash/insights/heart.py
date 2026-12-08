"""Heart and fitness insights (from the Watch alone; no blood pressure needed)."""

import pandas as pd

from healthdash.analysis import CONFIDENCE_TEXT, confidence_label, recent, trend_per_month, with_sign
from healthdash.insights.common import finding, not_enough_data
from healthdash.language import both

TREND_DAYS_NEEDED = 42   # 6 weeks; less than that and "per month" numbers are too jumpy
TREND_WINDOW = 90        # look at the last 90 days


def measurement_trend(data, column, name, unit, lower_is_better):
    """
    Is a daily measurement going up or down over the last 90 days?
    name and unit are in both languages, e.g. both("resting heart rate", "静息心率"), both("bpm", "次/分").
    """
    values = recent(data, column, TREND_WINDOW)
    if len(values) < TREND_DAYS_NEEDED:
        return not_enough_data(len(values), both(
            "Needs {} days with {} from the Watch in the last {} days.".format(TREND_DAYS_NEEDED, name["en"],
                                                                                TREND_WINDOW),
            "最近{}天里需要有{}天的手表{}数据。".format(TREND_WINDOW, TREND_DAYS_NEEDED, name["zh"])))
    trend = trend_per_month(values.index, values.values)
    confidence = confidence_label(trend["p"], trend["n"])
    recent_average = values.tail(14).mean()
    change = with_sign(trend["slope"], 1)

    if confidence == "unclear" or abs(trend["slope"]) < 0.3:
        confidence = "unclear"
        headline = both("Steady at about {:.0f} {}.".format(recent_average, unit["en"]),
                        "基本稳定，大约 {:.0f} {}。".format(recent_average, unit["zh"]))
        tone = "neutral"
    else:
        going_down = trend["slope"] < 0
        improving = (going_down == lower_is_better)
        if improving:
            headline = both("Improving: {} {} per month.".format(change, unit["en"]),
                            "在改善：每月 {} {}。".format(change, unit["zh"]))
            tone = "good"
        else:
            headline = both("Drifting the wrong way: {} {} per month.".format(change, unit["en"]),
                            "往不好的方向变化：每月 {} {}。".format(change, unit["zh"]))
            tone = "watch"
    detail = both(
        "Last {} days ({} days measured). Recent 2-week average {:.0f} {}. Likely range of the monthly change: "
        "{} to {}. {}.".format(TREND_WINDOW, trend["n"], recent_average, unit["en"], with_sign(trend["low"], 1),
                               with_sign(trend["high"], 1), CONFIDENCE_TEXT[confidence]["en"]),
        "最近{}天（有{}天的测量）。最近两周平均 {:.0f} {}。每月变化的可能范围：{} 到 {}。{}。".format(
            TREND_WINDOW, trend["n"], recent_average, unit["zh"], with_sign(trend["low"], 1),
            with_sign(trend["high"], 1), CONFIDENCE_TEXT[confidence]["zh"]))
    return finding(have=len(values), confidence=confidence, tone=tone, headline=headline, detail=detail)


def add_to_detail(result, english, chinese):
    """Add one more sentence to the end of an insight's detail text (in both languages)."""
    if result["status"] == "ready":
        result["detail"] = both(result["detail"]["en"] + " " + english, result["detail"]["zh"] + chinese)
    return result


def resting_heart_rate_trend(data):
    result = measurement_trend(data, "resting_hr", both("resting heart rate", "静息心率"), both("bpm", "次/分"),
                               lower_is_better=True)
    return add_to_detail(result, "Lower is generally better; regular walking typically brings it down over months.",
                         "一般越低越好；坚持走路通常能在几个月内让它降下来。")


def hrv_trend(data):
    result = measurement_trend(data, "hrv", both("HRV", "心率变异性"), both("ms", "毫秒"), lower_is_better=False)
    return add_to_detail(result, "Higher HRV usually means better recovery. It naturally varies a lot day to day, "
                                 "so trends matter more than single days.",
                         "HRV越高通常说明恢复得越好。它每天自然波动很大，所以长期趋势比单天数值更重要。")


# What recovery watch checks:  (column, name, is a HIGH value the bad direction?)
RECOVERY_SIGNALS = [
    ("resting_hr", both("Resting heart rate", "静息心率"), True),
    ("hrv", both("HRV", "心率变异性"), False),
    ("resp_rate", both("Breathing rate", "呼吸频率"), True),
    ("wrist_temp", both("Wrist temperature", "手腕温度"), True),
]


def recovery_watch(data):
    """Compare the last 3 days with this person's own previous 2 months."""
    daily = data["daily"]
    days_with_data = 0
    if "resting_hr" in daily:
        days_with_data = int(daily["resting_hr"].notna().sum())
    if days_with_data < 28:
        return not_enough_data(days_with_data, both("Needs 4 weeks to learn your personal normal range.",
                                                    "需要4周的数据来了解您自己的正常范围。"))

    today = data["today"]
    three_days_ago = today - pd.Timedelta(days=3)
    two_months_ago = today - pd.Timedelta(days=60)
    last_3_days = daily[daily.index > three_days_ago]
    normal_period = daily[(daily.index <= three_days_ago) & (daily.index > two_months_ago)]

    unusual = []
    bars = []
    for column, name, high_is_bad in RECOVERY_SIGNALS:
        if column not in daily:
            continue
        if normal_period[column].notna().sum() < 14 or last_3_days[column].notna().sum() == 0:
            continue
        usual = normal_period[column].mean()
        spread = normal_period[column].std()
        if not spread or spread != spread:   # no spread, or missing
            continue
        # How many "spreads" away from usual (a z-score). Beyond 1.5 is unusual.
        distance = (last_3_days[column].mean() - usual) / spread
        if high_is_bad:
            is_unusual = distance > 1.5
        else:
            is_unusual = distance < -1.5
        if is_unusual:
            unusual.append(name)
        bars.append({"label": name, "value": round(float(distance), 2), "flag": bool(is_unusual)})

    if unusual:
        english_names = []
        chinese_names = []
        for name in unusual:
            english_names.append(name["en"])
            chinese_names.append(name["zh"])
        verb = "is" if len(unusual) == 1 else "are"
        headline = both("{} {} outside your normal range the last 3 days.".format(" and ".join(english_names), verb),
                        "最近3天{}超出了您平时的范围。".format("和".join(chinese_names)))
        detail = both("This often shows up with a cold, poor sleep, stress, alcohol, or a hard workout. Usually it "
                      "passes in a few days; if it doesn't, or you feel unwell, check in with the doctor.",
                      "感冒、没睡好、压力大、喝酒或剧烈运动后常会这样。通常几天就会恢复；"
                      "如果没有恢复，或者感觉不舒服，请咨询医生。")
        tone = "watch"
    else:
        headline = both("Everything is within your normal range.", "各项都在您平时的正常范围内。")
        detail = both("Compares the last 3 days with your own previous 2 months, not with population averages.",
                      "把最近3天和您自己之前两个月相比，而不是和一般人群的平均值比。")
        tone = "good"
    return finding(have=days_with_data, tone=tone, headline=headline, detail=detail,
                   chart={"kind": "zscores", "items": bars})


def cardio_fitness(data):
    daily = data["daily"]
    if "vo2max" in daily:
        estimates = daily["vo2max"].dropna()
    else:
        estimates = pd.Series(dtype=float)
    span_days = 0
    if len(estimates):
        span_days = (estimates.index.max() - estimates.index.min()).days
    if len(estimates) < 6 or span_days < 45:
        if span_days >= 45:
            have = len(estimates)
        else:
            have = min(len(estimates), 5)
        return not_enough_data(have, both(
            "The Watch estimates this during outdoor walks; needs 6 estimates over 6+ weeks.",
            "手表在户外步行时估算这个数值；需要6周以上、共6次估算。"))
    trend = trend_per_month(estimates.index, estimates.values)
    confidence = confidence_label(trend["p"], trend["n"])
    latest = estimates.tail(3).mean()
    change = with_sign(trend["slope"], 2)
    if confidence == "unclear":
        headline = both("Holding steady around {:.1f}.".format(latest), "保持稳定，大约 {:.1f}。".format(latest))
        tone = "neutral"
    elif trend["slope"] > 0:
        headline = both("Improving: {} per month, now about {:.1f}.".format(change, latest),
                        "在改善：每月 {}，目前约 {:.1f}。".format(change, latest))
        tone = "good"
    else:
        headline = both("Slipping: {} per month, now about {:.1f}.".format(change, latest),
                        "在下降：每月 {}，目前约 {:.1f}。".format(change, latest))
        tone = "watch"
    detail = both(
        "{} estimates over {} days (mL/kg/min). Higher is better; it's one of the strongest predictors of "
        "long-term health. {}.".format(len(estimates), span_days, CONFIDENCE_TEXT[confidence]["en"]),
        "{}天内共{}次估算（毫升/公斤/分钟）。越高越好；这是预测长期健康最有力的指标之一。{}。".format(
            span_days, len(estimates), CONFIDENCE_TEXT[confidence]["zh"]))
    return finding(have=len(estimates), confidence=confidence, tone=tone, headline=headline, detail=detail)
