"""Blood pressure vs. everything the Watch records. These need the most data."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..analysis import CONFIDENCE_TEXT, Context, bh_adjust, compare, confidence, hm, signed, spearman
from . import Result, collecting, insight
from .blood_pressure import _compare_chart


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _split_compare(ctx: Context, feature: str, need: int, fmt, low_label: str, high_label: str,
                   what: str, hint: str, head_tpl: str) -> Result:
    s = ctx.sessions.dropna(subset=[feature]) if len(ctx.sessions) else ctx.sessions
    if len(s) < need:
        return collecting(len(s), hint)
    cut = s[feature].median()
    lo, hi = s[s[feature] < cut], s[s[feature] >= cut]
    c = compare(lo["systolic"], hi["systolic"])
    if not c:
        return collecting(len(s), hint)
    conf = confidence(c["p"], c["n1"] + c["n2"])
    if conf == "unclear":
        head = f"No clear link between {what} and blood pressure yet."
    else:
        word = "higher" if c["diff"] > 0 else "lower"
        head = head_tpl.format(cut=fmt(cut), diff=f"{abs(c['diff']):.0f}", word=word)
    return Result(
        have=len(s), confidence=conf, tone="watch" if conf != "unclear" else "neutral", headline=head,
        detail=(f"Split at your middle value ({fmt(cut)}). {_cap(low_label.format(fmt(cut)))}: "
                f"{c['m1']:.0f} ({c['n1']} sittings). {_cap(high_label.format(fmt(cut)))}: {c['m2']:.0f} "
                f"({c['n2']}). Likely range of the difference: {signed(c['lo'])} to {signed(c['hi'])} mmHg. "
                f"{CONFIDENCE_TEXT[conf]}. This shows things that happen together, not proof that one causes the other."),
        chart=_compare_chart([(_cap(low_label.format(fmt(cut))), lo["systolic"]),
                              (_cap(high_label.format(fmt(cut))), hi["systolic"])], c),
    )


@insight("sleep_vs_bp", "Sleep and blood pressure",
         "Is your blood pressure higher after a short night?", "links", need=30, unit="sittings")
def sleep_vs_bp(ctx: Context) -> Result:
    return _split_compare(ctx, "sleep_min", 30, hm, "nights under {}", "nights of {} or more",
                          "sleep", "Needs readings on days the Watch recorded the night before. Wear it to bed.",
                          "After nights under {cut} of sleep, your top number averaged {diff} mmHg {word}.")


@insight("steps_vs_bp", "Yesterday's activity and blood pressure",
         "Is your blood pressure lower the day after you walk more?", "links", need=30, unit="sittings")
def steps_vs_bp(ctx: Context) -> Result:
    return _split_compare(ctx, "steps_prev", 30, lambda v: f"{round(v, -2):,.0f} steps",
                          "after days under {}", "after days of {} or more", "yesterday's steps",
                          "Needs readings with step data from the day before.",
                          "The day after walking under {cut}, your top number averaged {diff} mmHg {word}.")


@insight("hrv_vs_bp", "Stress signal (HRV) and blood pressure",
         "On days your heart-rate variability is low, is blood pressure higher?", "links", need=30, unit="sittings")
def hrv_vs_bp(ctx: Context) -> Result:
    return _split_compare(ctx, "hrv", 30, lambda v: f"{v:.0f} ms", "days with HRV under {}",
                          "days with HRV {} or more", "HRV",
                          "HRV is measured by the Watch mostly overnight; needs readings on those days.",
                          "On days your HRV was under {cut}, your top number averaged {diff} mmHg {word}.")


@insight("weekly_lag", "Active weeks, later blood pressure",
         "Do more active weeks show up as lower blood pressure a week later?", "links", need=12, unit="weeks",
         advanced=True)
def weekly_lag(ctx: Context) -> Result:
    if not len(ctx.sessions) or "steps" not in ctx.daily:
        return collecting(0, "Needs about 3 months with a few readings every week.")
    steps_w = ctx.daily["steps"].resample("W").mean()
    bp_w = ctx.sessions.set_index("ts")["systolic"].resample("W").mean()
    df = pd.DataFrame({"steps": steps_w, "bp_next": bp_w.shift(-1)}).dropna()
    if len(df) < 12:
        return collecting(len(df), "Needs 12 weeks that have both step data and readings the following week.")
    r = spearman(df["steps"], df["bp_next"])
    conf = confidence(r["p"], r["n"])
    if conf == "unclear":
        head = "No clear delayed effect of active weeks yet."
    else:
        head = (f"More active weeks tend to be followed by {'lower' if r['rho'] < 0 else 'higher'} blood pressure "
                "the next week.")
    return Result(have=len(df), confidence=conf, tone="good" if conf != "unclear" and r["rho"] < 0 else "neutral",
                  headline=head,
                  detail=(f"Weekly average steps vs next week's average top number across {r['n']} weeks "
                          f"(rank correlation {r['rho']:+.2f}). {CONFIDENCE_TEXT[conf]}. Exercise usually lowers blood "
                          "pressure over weeks, not overnight, which is why this looks a week ahead."))


DISCOVERY = {
    "sleep_min": "Sleep last night", "deep_min": "Deep sleep last night", "rem_min": "REM sleep last night",
    "awake_min": "Time awake last night", "hrv": "HRV that day", "resting_hr": "Resting heart rate that day",
    "wrist_temp": "Wrist temperature last night", "resp_rate": "Breathing rate last night",
    "steps_prev": "Steps the day before", "exercise_min_prev": "Exercise minutes the day before",
    "active_kcal_prev": "Active calories the day before", "stand_hours_prev": "Stand hours the day before",
}


@insight("discovery", "Pattern scan",
         "Across everything the Watch records, what lines up most with your blood pressure?", "links",
         need=60, unit="sittings", advanced=True)
def discovery(ctx: Context) -> Result:
    s = ctx.sessions
    if len(s) < 60:
        return collecting(len(s), "Scans every metric at once, so it needs more data to avoid false alarms.")
    rows = []
    for col, label in DISCOVERY.items():
        if col in s:
            r = spearman(s[col], s["systolic"])
            if r:
                rows.append({"label": label, **r})
    if not rows:
        return collecting(len(s), "Not enough overlapping Watch data yet.")
    for row, q in zip(rows, bh_adjust([r["p"] for r in rows])):
        row["q"] = q
    rows.sort(key=lambda r: r["q"])
    hits = [r for r in rows if r["q"] < 0.1]
    if hits:
        names = ", ".join(f"{h['label'].lower()} ({'higher' if h['rho'] > 0 else 'lower'} with higher BP)"
                          for h in hits[:3])
        head = f"Strongest links: {names}."
    else:
        head = "Nothing stands out once we account for testing many things at once."
    items = sorted(rows, key=lambda r: -abs(r["rho"]))[:8]
    return Result(
        have=len(s), confidence="likely" if hits else "unclear", headline=head,
        detail=(f"Tested {len(rows)} metrics against your top number, using a false-discovery correction so random "
                "noise doesn't look like a finding. Bars show the rank correlation: right means the metric is higher "
                "when blood pressure is higher. Treat these as leads to discuss, not conclusions."),
        chart={"kind": "correlations", "items": [{"label": r["label"], "value": round(r["rho"], 2),
                                                  "significant": r["q"] < 0.1, "n": r["n"]} for r in items]},
    )
