"""Heart and fitness insights (from the Watch alone; no blood pressure needed)."""

import pandas as pd

from healthdash.analysis import CONFIDENCE_TEXT, confidence_label, recent, trend_per_month, with_sign
from healthdash.insights.common import finding, not_enough_data

TREND_DAYS_NEEDED = 42   # 6 weeks; less than that and "per month" numbers are too jumpy
TREND_WINDOW = 90        # look at the last 90 days


def measurement_trend(data, column, name, unit, lower_is_better):
    values = recent(data, column, TREND_WINDOW)
    if len(values) < TREND_DAYS_NEEDED:
        return not_enough_data(len(values), "Needs {} days with {} from the Watch in the last {} days.".format(
            TREND_DAYS_NEEDED, name, TREND_WINDOW))
    trend = trend_per_month(values.index, values.values)
    confidence = confidence_label(trend["p"], trend["n"])
    recent_average = values.tail(14).mean()
    if confidence == "unclear" or abs(trend["slope"]) < 0.3:
        confidence = "unclear"
        headline = "Steady at about {:.0f} {}.".format(recent_average, unit)
        tone = "neutral"
    else:
        going_down = trend["slope"] < 0
        improving = going_down == lower_is_better
        if improving:
            headline = "Improving: {} {} per month.".format(with_sign(trend["slope"], 1), unit)
            tone = "good"
        else:
            headline = "Drifting the wrong way: {} {} per month.".format(with_sign(trend["slope"], 1), unit)
            tone = "watch"
    detail = ("Last {} days ({} days measured). Recent 2-week average {:.0f} {}. Likely range of the monthly change: "
              "{} to {}. {}.").format(TREND_WINDOW, trend["n"], recent_average, unit, with_sign(trend["low"], 1),
                                      with_sign(trend["high"], 1), CONFIDENCE_TEXT[confidence])
    return finding(have=len(values), confidence=confidence, tone=tone, headline=headline, detail=detail)


def resting_heart_rate_trend(data):
    result = measurement_trend(data, "resting_hr", "resting heart rate", "bpm", lower_is_better=True)
    if result["status"] == "ready":
        result["detail"] += " Lower is generally better; regular walking typically brings it down over months."
    return result


def hrv_trend(data):
    result = measurement_trend(data, "hrv", "HRV", "ms", lower_is_better=False)
    if result["status"] == "ready":
        result["detail"] += (" Higher HRV usually means better recovery. It naturally varies a lot day to day, so "
                             "trends matter more than single days.")
    return result


# What recovery watch checks:  (column, name, unit, is a HIGH value the bad direction?)
RECOVERY_SIGNALS = [
    ("resting_hr", "Resting heart rate", "bpm", True),
    ("hrv", "HRV", "ms", False),
    ("resp_rate", "Breathing rate", "/min", True),
    ("wrist_temp", "Wrist temperature", "°C", True),
]


def recovery_watch(data):
    """Compare the last 3 days with this person's own previous 2 months."""
    daily = data["daily"]
    days_with_data = 0
    if "resting_hr" in daily:
        days_with_data = int(daily["resting_hr"].notna().sum())
    if days_with_data < 28:
        return not_enough_data(days_with_data, "Needs 4 weeks to learn your personal normal range.")

    today = data["today"]
    last_3_days = daily[daily.index > today - pd.Timedelta(days=3)]
    normal_period = daily[(daily.index <= today - pd.Timedelta(days=3)) & (daily.index > today - pd.Timedelta(days=60))]

    unusual = []
    bars = []
    for column, name, unit, high_is_bad in RECOVERY_SIGNALS:
        if column not in daily:
            continue
        if normal_period[column].notna().sum() < 14 or last_3_days[column].notna().sum() == 0:
            continue
        usual = normal_period[column].mean()
        spread = normal_period[column].std()
        if not spread or spread != spread:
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
        verb = "is" if len(unusual) == 1 else "are"
        headline = "{} {} outside your normal range the last 3 days.".format(" and ".join(unusual), verb)
        detail = ("This often shows up with a cold, poor sleep, stress, alcohol, or a hard workout. Usually it passes "
                  "in a few days; if it doesn't, or you feel unwell, check in with the doctor.")
        tone = "watch"
    else:
        headline = "Everything is within your normal range."
        detail = "Compares the last 3 days with your own previous 2 months, not with population averages."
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
        have = len(estimates) if span_days >= 45 else min(len(estimates), 5)
        return not_enough_data(have, "The Watch estimates this during outdoor walks; needs 6 estimates over 6+ weeks.")
    trend = trend_per_month(estimates.index, estimates.values)
    confidence = confidence_label(trend["p"], trend["n"])
    latest = estimates.tail(3).mean()
    if confidence == "unclear":
        headline = "Holding steady around {:.1f}.".format(latest)
        tone = "neutral"
    elif trend["slope"] > 0:
        headline = "Improving: {} per month, now about {:.1f}.".format(with_sign(trend["slope"], 2), latest)
        tone = "good"
    else:
        headline = "Slipping: {} per month, now about {:.1f}.".format(with_sign(trend["slope"], 2), latest)
        tone = "watch"
    detail = ("{} estimates over {} days (mL/kg/min). Higher is better; it's one of the strongest predictors of "
              "long-term health. {}.").format(len(estimates), span_days, CONFIDENCE_TEXT[confidence])
    return finding(have=len(estimates), confidence=confidence, tone=tone, headline=headline, detail=detail)
