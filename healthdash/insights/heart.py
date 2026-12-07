from __future__ import annotations

import numpy as np
import pandas as pd

from ..analysis import CONFIDENCE_TEXT, Context, confidence, signed, trend
from . import Result, collecting, insight


def _metric_trend(ctx, col, name, unit, good_down, need=42, window=90):
    s = ctx.recent(col, window)
    if len(s) < need:
        return collecting(len(s), f"Needs {need} days with {name} from the Watch in the last {window} days.")
    t = trend(s.index, s.values)
    conf = confidence(t["p"], t["n"])
    if conf == "unclear" or abs(t["slope"]) < 0.3:
        head, tone = f"Steady at about {s.tail(14).mean():.0f} {unit}.", "neutral"
        conf = "unclear" if abs(t["slope"]) < 0.3 else conf
    else:
        improving = (t["slope"] < 0) == good_down
        head = f"{'Improving' if improving else 'Drifting the wrong way'}: {signed(t['slope'], 1)} {unit} per month."
        tone = "good" if improving else "watch"
    return Result(have=len(s), confidence=conf, tone=tone, headline=head,
                  detail=(f"Last {window} days ({t['n']} days measured). Recent 2-week average {s.tail(14).mean():.0f} "
                          f"{unit}. Likely range of the monthly change: {signed(t['lo'], 1)} to {signed(t['hi'], 1)}. "
                          f"{CONFIDENCE_TEXT[conf]}."))


@insight("rhr_trend", "Resting heart rate trend",
         "Is your resting heart rate going down (a sign of improving fitness)?", "heart", need=42, unit="days")
def rhr_trend(ctx: Context) -> Result:
    r = _metric_trend(ctx, "resting_hr", "resting heart rate", "bpm", good_down=True)
    if r.status == "ready":
        r.detail += " Lower is generally better; regular walking typically brings it down over months."
    return r


@insight("hrv_trend", "Heart-rate variability trend",
         "Is your HRV, a marker of recovery and stress, changing?", "heart", need=42, unit="days")
def hrv_trend(ctx: Context) -> Result:
    r = _metric_trend(ctx, "hrv", "HRV", "ms", good_down=False)
    if r.status == "ready":
        r.detail += " Higher HRV usually means better recovery. It naturally varies a lot day to day, so trends matter more than single days."
    return r


@insight("recovery_watch", "Recovery watch",
         "Are resting heart rate or HRV unusually off compared with your own normal?", "heart", need=28, unit="days")
def recovery_watch(ctx: Context) -> Result:
    d = ctx.daily
    if "resting_hr" not in d or d["resting_hr"].notna().sum() < 28:
        return collecting(int(d["resting_hr"].notna().sum()) if "resting_hr" in d else 0,
                          "Needs 4 weeks to learn your personal normal range.")
    recent_days = 3
    end = ctx.asof
    base = d.loc[(d.index <= end - pd.Timedelta(days=recent_days)) & (d.index > end - pd.Timedelta(days=60))]
    last = d.loc[d.index > end - pd.Timedelta(days=recent_days)]
    flags, chart_items = [], []
    for col, name, unit, bad_high in (("resting_hr", "Resting heart rate", "bpm", True), ("hrv", "HRV", "ms", False),
                                      ("resp_rate", "Breathing rate", "/min", True), ("wrist_temp", "Wrist temperature", "°C", True)):
        if col not in d or base[col].notna().sum() < 14 or last[col].notna().sum() == 0:
            continue
        mu, sd = base[col].mean(), base[col].std()
        if not sd or np.isnan(sd):
            continue
        z = (last[col].mean() - mu) / sd
        off = z > 1.5 if bad_high else z < -1.5
        if off:
            flags.append(name)
        chart_items.append({"label": name, "value": round(float(z), 2), "flag": bool(off)})
    if flags:
        head = f"{' and '.join(flags)} {'is' if len(flags) == 1 else 'are'} outside your normal range the last 3 days."
        detail = ("This often shows up with a cold, poor sleep, stress, alcohol, or a hard workout. Usually it passes in a "
                  "few days; if it doesn't, or you feel unwell, check in with the doctor.")
        tone = "watch"
    else:
        head = "Everything is within your normal range."
        detail = "Compares the last 3 days with your own previous 2 months, not with population averages."
        tone = "good"
    return Result(have=int(d["resting_hr"].notna().sum()), headline=head, detail=detail, tone=tone,
                  chart={"kind": "zscores", "items": chart_items})


@insight("vo2max", "Cardio fitness (VO₂ max)",
         "Is your cardio fitness estimate improving?", "heart", need=6, unit="estimates")
def vo2max(ctx: Context) -> Result:
    s = ctx.daily["vo2max"].dropna() if "vo2max" in ctx.daily else pd.Series(dtype=float)
    span = (s.index.max() - s.index.min()).days if len(s) else 0
    if len(s) < 6 or span < 45:
        return collecting(len(s) if span >= 45 else min(len(s), 5),
                          "The Watch estimates this during outdoor walks; needs 6 estimates over 6+ weeks.")
    t = trend(s.index, s.values)
    conf = confidence(t["p"], t["n"])
    latest = s.tail(3).mean()
    if conf == "unclear":
        head, tone = f"Holding steady around {latest:.1f}.", "neutral"
    else:
        head = f"{'Improving' if t['slope'] > 0 else 'Slipping'}: {signed(t['slope'], 2)} per month, now about {latest:.1f}."
        tone = "good" if t["slope"] > 0 else "watch"
    return Result(have=len(s), confidence=conf, tone=tone, headline=head,
                  detail=(f"{len(s)} estimates over {span} days (mL/kg/min). Higher is better; it's one of the strongest "
                          f"predictors of long-term health. {CONFIDENCE_TEXT[conf]}."))
