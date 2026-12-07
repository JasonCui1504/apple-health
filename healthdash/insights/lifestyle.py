from __future__ import annotations

import pandas as pd

from ..analysis import CONFIDENCE_TEXT, Context, clock, compare, confidence, hm, signed
from . import Result, collecting, insight
from .blood_pressure import _compare_chart


@insight("sleep_consistency", "Sleep schedule",
         "How regular is your bedtime, and how much do you sleep?", "lifestyle", need=14, unit="nights")
def sleep_consistency(ctx: Context) -> Result:
    bed = ctx.recent("bedtime_min", 30)
    sleep = ctx.recent("sleep_min", 30)
    if len(bed) < 14:
        return collecting(len(bed), "Wear the Watch to bed with Sleep tracking on.")
    sd = bed.std()
    regular = sd < 45
    return Result(
        have=len(bed), tone="good" if regular and sleep.mean() >= 420 else "neutral",
        headline=(f"Usually asleep around {clock(bed.median())}, averaging {hm(sleep.mean())} a night. "
                  f"Bedtime is {'fairly regular' if regular else 'quite variable'} (±{sd:.0f} min)."),
        detail=("Last 30 nights. Adults generally do best with 7–9 hours and a consistent schedule; regular sleep "
                "timing has been linked with better blood pressure."),
    )


@insight("exercise_vs_deep_sleep", "Exercise and deep sleep",
         "Do you get more deep sleep on nights after you exercise?", "lifestyle", need=30, unit="nights")
def exercise_vs_deep_sleep(ctx: Context) -> Result:
    d = ctx.daily
    if "deep_min" not in d or "exercise_min" not in d:
        return collecting(0, "Needs sleep stages and exercise data from the Watch.")
    df = pd.DataFrame({"deep": d["deep_min"], "ex_prev": d["exercise_min"].shift(1, freq="D")}).dropna(subset=["deep"])
    df["ex_prev"] = df["ex_prev"].fillna(0)
    if len(df) < 30:
        return collecting(len(df), "Needs 30 nights with sleep stages.")
    active = df[df["ex_prev"] >= 20]["deep"]
    rest = df[df["ex_prev"] < 20]["deep"]
    c = compare(active, rest)
    if not c:
        return collecting(len(df), "Needs both exercise days and rest days to compare.")
    conf = confidence(c["p"], c["n1"] + c["n2"])
    head = ("No clear difference in deep sleep after exercise days." if conf == "unclear" else
            f"About {abs(c['diff']):.0f} more minutes of deep sleep after days with 20+ min of exercise."
            if c["diff"] > 0 else f"About {abs(c['diff']):.0f} fewer minutes of deep sleep after exercise days.")
    return Result(have=len(df), confidence=conf, tone="good" if conf != "unclear" and c["diff"] > 0 else "neutral",
                  headline=head,
                  detail=(f"After exercise days: {hm(c['m1'])} deep ({c['n1']} nights). After rest days: {hm(c['m2'])} "
                          f"({c['n2']}). {CONFIDENCE_TEXT[conf]}."),
                  chart={**_compare_chart([("After exercise", active), ("After rest", rest)], c), "unit": "min"})


@insight("activity_trend", "Activity this month",
         "Are you moving more or less than the month before?", "lifestyle", need=56, unit="days")
def activity_trend(ctx: Context) -> Result:
    now, before = ctx.recent("steps", 28), ctx.recent("steps", 28, end_offset=28)
    have = len(now) + len(before)
    if len(now) < 21 or len(before) < 21:
        return collecting(have, "Compares the last 4 weeks with the 4 weeks before.")
    c = compare(now, before)
    pct = c["diff"] / c["m2"] * 100
    conf = confidence(c["p"], c["n1"] + c["n2"])
    if abs(pct) < 5 or conf == "unclear":
        head, tone = f"About the same as last month: {c['m1']:,.0f} steps a day.", "neutral"
    else:
        head = f"{'Up' if pct > 0 else 'Down'} {abs(pct):.0f}%: {c['m1']:,.0f} steps a day vs {c['m2']:,.0f}."
        tone = "good" if pct > 0 else "watch"
    ex = ctx.recent("exercise_min", 28)
    weekly_ex = ex.sum() / 4 if len(ex) else 0
    return Result(have=have, confidence=conf, tone=tone, headline=head,
                  detail=(f"Exercise averaged {weekly_ex:.0f} min a week over the last 4 weeks "
                          f"(the guideline is 150). {CONFIDENCE_TEXT[conf]}."))


@insight("weekday_weekend", "Weekdays vs weekends",
         "Are weekends more or less active than weekdays?", "lifestyle", need=28, unit="days")
def weekday_weekend(ctx: Context) -> Result:
    s = ctx.recent("steps", 56)
    if len(s) < 28:
        return collecting(len(s), "Needs 4 weeks of step data.")
    we = s[s.index.dayofweek >= 5]
    wd = s[s.index.dayofweek < 5]
    c = compare(we, wd)
    conf = confidence(c["p"], c["n1"] + c["n2"])
    head = ("Weekends and weekdays are about equally active." if conf == "unclear" else
            f"Weekends are {abs(c['diff']):,.0f} steps {'more' if c['diff'] > 0 else 'less'} active than weekdays.")
    return Result(have=len(s), confidence=conf, tone="neutral", headline=head,
                  detail=f"Weekend average {c['m1']:,.0f}, weekday {c['m2']:,.0f} (last 8 weeks). {CONFIDENCE_TEXT[conf]}.",
                  chart={**_compare_chart([("Weekends", we), ("Weekdays", wd)], c), "unit": "steps"})
