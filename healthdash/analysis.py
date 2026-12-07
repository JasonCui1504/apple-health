"""Shared building blocks for insights: the analysis context and honest statistics."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats

SESSION_GAP_MIN = 10  # readings within 10 minutes are one sitting (AHA: 2 readings, 1 min apart)


@dataclass
class Context:
    person: dict
    daily: pd.DataFrame          # index: day (Timestamp), columns: see db.daily
    readings: pd.DataFrame       # raw blood pressure readings
    sessions: pd.DataFrame = field(default=None)  # readings grouped into sittings, plus features
    asof: pd.Timestamp = field(default=None)       # the "today" of the data

    def __post_init__(self):
        last = []
        if len(self.daily):
            last.append(self.daily.index.max())
        if len(self.readings):
            last.append(self.readings["ts"].max().normalize())
        self.asof = max(last) if last else pd.Timestamp.today().normalize()
        self.sessions = build_sessions(self.readings, self.daily, self.person)

    def recent(self, col: str, days: int, end_offset: int = 0) -> pd.Series:
        end = self.asof - pd.Timedelta(days=end_offset)
        start = end - pd.Timedelta(days=days - 1)
        if col not in self.daily:
            return pd.Series(dtype=float)
        return self.daily.loc[(self.daily.index >= start) & (self.daily.index <= end), col].dropna()


def build_sessions(readings: pd.DataFrame, daily: pd.DataFrame, person: dict) -> pd.DataFrame:
    cols = ["ts", "systolic", "diastolic", "pulse", "n", "tags", "day", "hour", "period"]
    if not len(readings):
        return pd.DataFrame(columns=cols)
    r = readings.sort_values("ts").copy()
    r["tag_list"] = r["tags"].apply(lambda t: set(json.loads(t or "[]")))
    new = r["ts"].diff().dt.total_seconds().fillna(1e9) > SESSION_GAP_MIN * 60
    r["sid"] = new.cumsum()
    s = r.groupby("sid").agg(ts=("ts", "first"), systolic=("systolic", "mean"), diastolic=("diastolic", "mean"),
                             pulse=("pulse", "mean"), n=("ts", "size"),
                             tags=("tag_list", lambda x: sorted(set().union(*x)))).reset_index(drop=True)
    s["day"] = s["ts"].dt.normalize()
    s["hour"] = s["ts"].dt.hour + s["ts"].dt.minute / 60
    s["period"] = np.select([s["hour"] < 12, s["hour"] >= 17], ["morning", "evening"], "afternoon")

    def feat(col, lag=0):
        if col not in daily:
            return np.nan
        return s["day"].sub(pd.Timedelta(days=lag)).map(daily[col])

    # Same-day features describe the night just before / the morning of the reading.
    for col in ("sleep_min", "deep_min", "rem_min", "awake_min", "hrv", "resting_hr", "wrist_temp", "resp_rate"):
        s[col] = feat(col)
    # Activity is taken from the previous full day (today's isn't finished at reading time).
    for col in ("steps", "exercise_min", "active_kcal", "stand_hours", "workout_min"):
        s[f"{col}_prev"] = feat(col, 1)
    s["hours_since_dose"] = _hours_since_dose(s["ts"], person.get("medications") or [])
    return s


def _hours_since_dose(ts: pd.Series, meds: list[dict]) -> pd.Series:
    times = []
    for m in meds:
        t = (m or {}).get("time")
        if t:
            try:
                hh, mm = [int(x) for x in t.split(":")[:2]]
                times.append(hh + mm / 60)
            except ValueError:
                pass
    if not times:
        return pd.Series(np.nan, index=ts.index)
    hour = ts.dt.hour + ts.dt.minute / 60
    return hour.apply(lambda h: min(((h - t) % 24) for t in times))


# ---- statistics --------------------------------------------------------------------

def compare(a, b) -> dict | None:
    """Difference in means (a - b) with a Welch 95% confidence interval."""
    a, b = _clean(a), _clean(b)
    if len(a) < 3 or len(b) < 3:
        return None
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    diff = a.mean() - b.mean()
    se = np.sqrt(va + vb)
    if se == 0:
        return {"diff": diff, "lo": diff, "hi": diff, "p": 0.0 if diff else 1.0,
                "n1": len(a), "n2": len(b), "m1": a.mean(), "m2": b.mean()}
    dof = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
    t = stats.t.ppf(0.975, dof)
    p = 2 * stats.t.sf(abs(diff / se), dof)
    return {"diff": diff, "lo": diff - t * se, "hi": diff + t * se, "p": p, "n1": len(a), "n2": len(b),
            "m1": a.mean(), "m2": b.mean(), "se1": np.sqrt(va), "se2": np.sqrt(vb)}


def trend(dates: pd.Series | pd.Index, values, per_days: float = 30) -> dict | None:
    """Linear trend, expressed as change per `per_days`, with a 95% CI."""
    x = (pd.to_datetime(pd.Series(dates)) - pd.Timestamp("2000-01-01")).dt.total_seconds().to_numpy() / 86400
    y = np.asarray(values, dtype=float)
    ok = ~np.isnan(y)
    x, y = x[ok], y[ok]
    if len(y) < 5 or np.ptp(x) == 0:
        return None
    r = stats.linregress(x, y)
    t = stats.t.ppf(0.975, len(y) - 2)
    return {"slope": r.slope * per_days, "lo": (r.slope - t * r.stderr) * per_days,
            "hi": (r.slope + t * r.stderr) * per_days, "p": r.pvalue, "n": len(y),
            "span_days": float(np.ptp(x))}


def spearman(x, y) -> dict | None:
    df = pd.DataFrame({"x": np.asarray(x, dtype=float), "y": np.asarray(y, dtype=float)}).dropna()
    if len(df) < 8 or df["x"].nunique() < 3:
        return None
    rho, p = stats.spearmanr(df["x"], df["y"])
    return {"rho": float(rho), "p": float(p), "n": len(df)}


def bh_adjust(pvals: list[float]) -> list[float]:
    """Benjamini-Hochberg false discovery rate adjustment."""
    p = np.asarray(pvals, dtype=float)
    n = len(p)
    if n == 0:
        return []
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(ranked, 1)
    return out.tolist()


def confidence(p: float | None, n: int) -> str:
    """Plain-English evidence label. Deliberately conservative."""
    if p is None:
        return "unclear"
    if p < 0.01 and n >= 40:
        return "clear"
    if p < 0.05:
        return "likely"
    return "unclear"


CONFIDENCE_TEXT = {
    "clear": "Clear pattern",
    "likely": "Likely pattern, worth watching",
    "unclear": "No clear pattern yet",
}


def _clean(x) -> np.ndarray:
    arr = np.asarray(x, dtype=float)
    return arr[~np.isnan(arr)]


# ---- formatting ---------------------------------------------------------------------

def hm(minutes: float) -> str:
    if minutes is None or np.isnan(minutes):
        return "–"
    minutes = int(round(minutes))
    return f"{minutes // 60}h {minutes % 60:02d}m"


def clock(rel_min: float) -> str:
    m = int(round(rel_min)) % 1440
    h, mm = divmod(m, 60)
    suffix = "am" if h < 12 else "pm"
    return f"{(h % 12) or 12}:{mm:02d} {suffix}"


def signed(x: float, digits: int = 0) -> str:
    return f"{x:+.{digits}f}".replace("-", "−")


def bp_category(sys_: float, dia: float) -> tuple[str, str]:
    """American Heart Association categories -> (label, status)."""
    if sys_ > 180 or dia > 120:
        return "Severe range", "critical"
    if sys_ >= 140 or dia >= 90:
        return "Stage 2 high", "serious"
    if sys_ >= 130 or dia >= 80:
        return "Stage 1 high", "warning"
    if sys_ >= 120:
        return "Elevated", "elevated"
    return "Normal", "good"
