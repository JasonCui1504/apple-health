"""Everything the dashboard shows for one person, as one JSON-able dict.

The same payload drives the local dashboard and the published (encrypted) site, so
they can never disagree. Database units are metric; conversion to US units happens here.
"""

from __future__ import annotations

import json
import math
from datetime import datetime

import numpy as np
import pandas as pd

from .analysis import Context, bp_category, hm
from .db import Store
from .insights import CATEGORIES, run_all
from .metrics import load_bp, load_daily

KM_TO_MI = 0.621371
KG_TO_LB = 2.20462

DAILY_FIELDS = {
    "resting_hr": 1, "hrv": 1, "sleep_min": 0, "deep_min": 0, "core_min": 0, "rem_min": 0, "awake_min": 0,
    "steps": 0, "exercise_min": 0, "active_kcal": 0, "distance_mi": 2, "weight_lb": 1, "vo2max": 1,
    "spo2": 1, "resp_rate": 1, "walking_hr": 0, "stand_hours": 0, "bp_sys": 0, "bp_dia": 0,
}


def build(store: Store, pid: int) -> dict:
    person = store.person(pid)
    daily = load_daily(store, pid)
    readings = load_bp(store, pid)
    ctx = Context(person, daily, readings)
    insights = run_all(ctx)
    with store.conn() as con:
        last_upload = con.execute("SELECT max(uploaded_at) FROM uploads WHERE person_id = ? AND status = 'done'",
                                  [pid]).fetchone()[0]

    d = daily.copy()
    if len(d):
        if "distance_km" in d:
            d["distance_mi"] = d["distance_km"] * KM_TO_MI
        if "weight_kg" in d:
            d["weight_lb"] = d["weight_kg"] * KG_TO_LB
    series = {"day": [x.strftime("%Y-%m-%d") for x in d.index]}
    for col, digits in DAILY_FIELDS.items():
        series[col] = [_r(v, digits) for v in d[col]] if col in d else [None] * len(d)

    sessions = [{"ts": r.ts.strftime("%Y-%m-%dT%H:%M"), "sys": round(r.systolic), "dia": round(r.diastolic),
                 "pulse": _r(r.pulse, 0), "n": int(r.n), "tags": list(r.tags), "period": r.period}
                for r in ctx.sessions.itertuples()]

    return _plain({
        "version": 1,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "person": {"id": pid, "name": person["name"], "birth_year": person.get("birth_year"),
                   "sex": person.get("sex"), "medications": person.get("medications") or []},
        "asof": ctx.asof.strftime("%Y-%m-%d"),
        "first_day": series["day"][0] if series["day"] else None,
        "last_upload": last_upload.strftime("%Y-%m-%d") if last_upload is not None and not pd.isna(last_upload) else None,
        "cards": cards(ctx),
        "series": series,
        "bp_sessions": sessions,
        "insights": insights,
        "categories": CATEGORIES,
        "report": report(ctx, readings, insights),
        "has_data": bool(len(daily) or len(readings)),
    })


def _plain(o):
    """Convert numpy/pandas scalars (and NaN) into plain JSON-safe Python values."""
    if isinstance(o, dict):
        return {str(k): _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return None if math.isnan(o) or math.isinf(o) else float(o)
    return o


def _r(v, digits):
    if v is None or (isinstance(v, float) and math.isnan(v)) or pd.isna(v):
        return None
    return round(float(v), digits) if digits else int(round(float(v)))


def _mean(s: pd.Series):
    return float(s.mean()) if len(s) else None


def _delta(now, before, good_when, fmt, unit="", threshold=0.0):
    if now is None or before is None:
        return None
    diff = now - before
    if abs(diff) <= threshold:
        return {"text": f"Same as usual", "good": None}
    sign = "+" if diff > 0 else "−"
    good = None if good_when is None else ((diff < 0) == (good_when == "down"))
    return {"text": f"{sign}{fmt(abs(diff))}{unit} vs your usual", "good": good}


def cards(ctx: Context) -> list[dict]:
    out = []
    s = ctx.sessions
    recent = s[s["day"] > ctx.asof - pd.Timedelta(days=30)] if len(s) else s
    prior = s[(s["day"] <= ctx.asof - pd.Timedelta(days=30)) & (s["day"] > ctx.asof - pd.Timedelta(days=60))] if len(s) else s
    if len(recent):
        sys_, dia = recent["systolic"].mean(), recent["diastolic"].mean()
        label, level = bp_category(sys_, dia)
        delta = None
        if len(prior) >= 2:
            diff = sys_ - prior["systolic"].mean()
            delta = {"text": "Same as the month before" if abs(diff) < 2 else
                     f"{'+' if diff > 0 else '−'}{abs(diff):.0f} vs the month before", "good": None if abs(diff) < 2 else diff < 0}
        out.append({"id": "bp", "label": "Blood pressure", "value": f"{sys_:.0f}/{dia:.0f}", "unit": "mmHg",
                    "sub": f"30-day average of {len(recent)} sitting{'s' if len(recent) != 1 else ''}",
                    "status": {"label": label, "level": level}, "delta": delta,
                    "spark": [round(x) for x in s["systolic"].tail(20)]})
    else:
        last = s.iloc[-1] if len(s) else None
        out.append({"id": "bp", "label": "Blood pressure", "value": "–", "unit": "",
                    "sub": ("No readings in the last 30 days" if last is not None else "No readings yet. Add one under Data."),
                    "status": None, "delta": None, "spark": []})

    def metric_card(cid, label, col, unit, good_when, fmt, sub_tpl, threshold=0.0, window=7, delta_fmt=None):
        now = _mean(ctx.recent(col, window))
        base = _mean(ctx.recent(col, 28, end_offset=window))
        spark = [_r(v, 1) for v in ctx.recent(col, 30).values]
        if now is None:
            return {"id": cid, "label": label, "value": "–", "unit": "", "sub": "No recent data from the Watch",
                    "status": None, "delta": None, "spark": spark}
        return {"id": cid, "label": label, "value": fmt(now), "unit": unit, "sub": sub_tpl,
                "status": None, "delta": _delta(now, base, good_when, delta_fmt or fmt,
                                                "" if unit in ("", "steps") or delta_fmt else f" {unit}",
                                                threshold), "spark": spark}

    out.append(metric_card("rhr", "Resting heart rate", "resting_hr", "bpm", "down", lambda v: f"{v:.0f}",
                           "7-day average", threshold=1))
    out.append(metric_card("hrv", "Heart-rate variability", "hrv", "ms", "up", lambda v: f"{v:.0f}",
                           "7-day average · higher means better recovery", threshold=2))
    sleep = metric_card("sleep", "Sleep", "sleep_min", "", None, hm, "7-night average", threshold=10,
                        delta_fmt=lambda v: f"{v:.0f} min")
    out.append(sleep)
    out.append(metric_card("steps", "Steps", "steps", "steps", "up", lambda v: f"{v:,.0f}", "7-day daily average",
                           threshold=300))
    ex = ctx.recent("exercise_min", 7)
    total = float(ex.sum()) if len(ex) else None
    out.append({"id": "exercise", "label": "Exercise this week", "value": f"{total:.0f}" if total is not None else "–",
                "unit": "min" if total is not None else "",
                "sub": "Guideline: 150 min a week" if total is not None else "No recent data from the Watch",
                "status": None, "delta": None, "goal": 150 if total is not None else None, "progress": total,
                "spark": [_r(v, 0) for v in ctx.recent("exercise_min", 30).values]})
    return out


def report(ctx: Context, readings: pd.DataFrame, insights: list[dict]) -> dict:
    s = ctx.sessions

    def window(days):
        w = s[s["day"] > ctx.asof - pd.Timedelta(days=days)] if len(s) else s
        if not len(w):
            return None
        cats = w.apply(lambda r: bp_category(r.systolic, r.diastolic)[0], axis=1).value_counts().to_dict()
        m, e = w[w["period"] == "morning"], w[w["period"] == "evening"]
        return {"days": days, "n": int(len(w)), "readings": int(w["n"].sum()),
                "sys": round(w["systolic"].mean()), "dia": round(w["diastolic"].mean()),
                "sys_min": round(w["systolic"].min()), "sys_max": round(w["systolic"].max()),
                "dia_min": round(w["diastolic"].min()), "dia_max": round(w["diastolic"].max()),
                "pulse": _r(w["pulse"].mean(), 0),
                "morning": f"{m['systolic'].mean():.0f}/{m['diastolic'].mean():.0f} ({len(m)})" if len(m) else None,
                "evening": f"{e['systolic'].mean():.0f}/{e['diastolic'].mean():.0f} ({len(e)})" if len(e) else None,
                "category": bp_category(w["systolic"].mean(), w["diastolic"].mean())[0],
                "categories": {k: int(v) for k, v in cats.items()}}

    def avg(col, days=30, conv=1.0, digits=0):
        v = _mean(ctx.recent(col, days))
        return None if v is None else round(v * conv, digits) if digits else round(v * conv)

    ex = ctx.recent("exercise_min", 28)
    vitals = [
        ("Resting heart rate", avg("resting_hr"), "bpm"),
        ("Heart-rate variability", avg("hrv"), "ms"),
        ("Sleep per night", hm(_mean(ctx.recent("sleep_min", 30))) if len(ctx.recent("sleep_min", 30)) else None, ""),
        ("Steps per day", f"{avg('steps'):,}" if avg("steps") is not None else None, ""),
        ("Exercise per week", round(ex.sum() / 4) if len(ex) else None, "min"),
        ("Weight", avg("weight_kg", 60, KG_TO_LB, 1), "lb"),
        ("VO₂ max", avg("vo2max", 90, 1, 1), "mL/kg/min"),
        ("Blood oxygen (overnight)", avg("spo2"), "%"),
    ]
    cutoff = ctx.asof - pd.Timedelta(days=30)
    rows = readings[readings["ts"] >= cutoff].sort_values("ts", ascending=False) if len(readings) else readings
    table = [{"ts": r.ts.strftime("%a %b %-d, %-I:%M %p"), "sys": round(r.systolic), "dia": round(r.diastolic),
              "pulse": _r(r.pulse, 0), "tags": json.loads(r.tags or "[]"), "note": r.note or "",
              "source": r.source or ""} for r in rows.itertuples()]
    notable = [{"title": i["title"], "headline": i["headline"], "confidence": i["confidence"]}
               for i in insights if i["status"] == "ready" and i["confidence"] in ("clear", "likely")]
    return {"bp30": window(30), "bp90": window(90),
            "vitals": [{"label": l, "value": v, "unit": u} for l, v, u in vitals if v is not None],
            "readings": table, "notable": notable}
