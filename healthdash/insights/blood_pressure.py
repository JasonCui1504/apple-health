from __future__ import annotations

import pandas as pd

from ..analysis import CONFIDENCE_TEXT, Context, bp_category, compare, confidence, signed, trend
from . import Result, collecting, insight


@insight("bp_status", "Where your blood pressure stands",
         "What has your average been over the last 30 days?", "bp", need=3, unit="sittings")
def bp_status(ctx: Context) -> Result:
    s = ctx.sessions
    recent = s[s["day"] > ctx.asof - pd.Timedelta(days=30)]
    if len(recent) < 3:
        return collecting(len(recent), "Take a reading a few times a week; this updates as soon as there are 3 in the last month.")
    sys_, dia = recent["systolic"].mean(), recent["diastolic"].mean()
    label, status = bp_category(sys_, dia)
    cats = recent.apply(lambda r: bp_category(r.systolic, r.diastolic)[0], axis=1).value_counts()
    order = ["Normal", "Elevated", "Stage 1 high", "Stage 2 high", "Severe range"]
    tone = "good" if status == "good" else "neutral" if status == "elevated" else "watch"
    return Result(
        have=len(recent), tone=tone,
        headline=f"Averaging {sys_:.0f}/{dia:.0f} over the last 30 days: {label.lower()}.",
        detail=(f"Based on {len(recent)} sittings. The American Heart Association calls under 120/80 normal and "
                "130/80 or above high. Averages over many readings matter more than any single number."),
        chart={"kind": "segments", "items": [{"label": c, "value": int(cats.get(c, 0)),
                                              "status": bp_category(*{"Normal": (110, 70), "Elevated": (125, 75),
                                                                      "Stage 1 high": (135, 85), "Stage 2 high": (150, 95),
                                                                      "Severe range": (190, 125)}[c])[1]}
                                             for c in order if cats.get(c, 0)]},
    )


@insight("bp_time_of_day", "Morning vs evening",
         "Is your blood pressure different in the morning than in the evening?", "bp", need=6, unit="of each")
def bp_time_of_day(ctx: Context) -> Result:
    s = ctx.sessions
    m, e = s[s["period"] == "morning"], s[s["period"] == "evening"]
    have = min(len(m), len(e))
    if have < 6:
        return collecting(have, f"Have {len(m)} morning and {len(e)} evening sittings. Measuring at both times "
                                "(before meds/breakfast, and before bed) unlocks this.")
    c = compare(m["systolic"], e["systolic"])
    conf = confidence(c["p"], c["n1"] + c["n2"])
    if conf == "unclear":
        head = f"Morning and evening look about the same ({c['m1']:.0f} vs {c['m2']:.0f} top number)."
    else:
        higher = "morning" if c["diff"] > 0 else "evening"
        head = f"Your top number runs about {abs(c['diff']):.0f} mmHg higher in the {higher}."
    return Result(
        have=have, confidence=conf, tone="neutral", headline=head,
        detail=(f"Morning average {c['m1']:.0f}/{m['diastolic'].mean():.0f} ({c['n1']} sittings), evening "
                f"{c['m2']:.0f}/{e['diastolic'].mean():.0f} ({c['n2']}). Likely range of the difference: "
                f"{signed(c['lo'])} to {signed(c['hi'])} mmHg. {CONFIDENCE_TEXT[conf]}. A higher morning number is common "
                "and worth mentioning to the doctor, especially if you take medication once a day."),
        chart=_compare_chart([("Morning", m["systolic"]), ("Evening", e["systolic"])], c),
    )


@insight("bp_trend", "Long-term direction",
         "Is your blood pressure going up or down over the months?", "bp", need=20, unit="sittings")
def bp_trend(ctx: Context) -> Result:
    s = ctx.sessions
    span = (s["day"].max() - s["day"].min()).days if len(s) else 0
    if len(s) < 20 or span < 60:
        return collecting(len(s) if span >= 60 else min(len(s), 19),
                          f"Needs at least 20 sittings spread over 2+ months (currently {span} days of history).")
    t = trend(s["ts"], s["systolic"])
    conf = confidence(t["p"], t["n"])
    if conf == "unclear":
        head = "No clear upward or downward drift yet."
        tone = "neutral"
    else:
        direction = "down" if t["slope"] < 0 else "up"
        head = f"Trending {direction} about {abs(t['slope']):.1f} mmHg per month."
        tone = "good" if t["slope"] < 0 else "watch"
    return Result(have=len(s), confidence=conf, tone=tone, headline=head,
                  detail=(f"Top number, {t['n']} sittings over {span} days. Likely range: {signed(t['lo'], 1)} to "
                          f"{signed(t['hi'], 1)} mmHg per month. {CONFIDENCE_TEXT[conf]}."))


@insight("bp_meds", "Medication timing",
         "Is blood pressure lower in the hours after your dose?", "bp", need=8, unit="of each")
def bp_meds(ctx: Context) -> Result:
    s = ctx.sessions
    if s["hours_since_dose"].isna().all() if len(s) else True:
        if not any(m.get("time") for m in ctx.person.get("medications") or []):
            return Result(status="needs_setup", have=0,
                          hint="Add blood pressure medications and the usual time you take them in Profile.")
    early = s[s["hours_since_dose"] <= 8]
    late = s[s["hours_since_dose"] > 14]
    have = min(len(early), len(late))
    if have < 8:
        return collecting(have, f"{len(early)} readings within 8h of a dose and {len(late)} more than 14h after. "
                                "Readings at different times of day unlock this.")
    c = compare(early["systolic"], late["systolic"])
    conf = confidence(c["p"], c["n1"] + c["n2"])
    head = ("No clear difference between soon-after-dose and late readings." if conf == "unclear" else
            f"About {abs(c['diff']):.0f} mmHg {'lower' if c['diff'] < 0 else 'higher'} within 8 hours of a dose.")
    return Result(have=have, confidence=conf, tone="neutral", headline=head,
                  detail=(f"0–8h after dose: {c['m1']:.0f} ({c['n1']}); 14h+ after: {c['m2']:.0f} ({c['n2']}). "
                          f"{CONFIDENCE_TEXT[conf]}. If it wears off before the next dose, that's useful for the doctor to know."),
                  chart=_compare_chart([("0–8h after dose", early["systolic"]), ("14h+ after", late["systolic"])], c))


@insight("bp_tags", "Your notes: coffee, stress, and more",
         "Do the things you tag (coffee, stress, alcohol...) go with higher readings?", "bp", need=5, unit="tagged")
def bp_tags(ctx: Context) -> Result:
    from ..ingest.bp import TAGS

    s = ctx.sessions
    if not len(s):
        return collecting(0, "Add tags when entering a reading (e.g. 'Coffee', 'Stressed').")
    counts = {t: int(s["tags"].apply(lambda x: t in x).sum()) for t in TAGS}
    best = max(counts.values()) if counts else 0
    if best < 5:
        return collecting(best, "Tag readings with what was going on. Each tag needs 5 tagged sittings to compare.")
    rows, items = [], []
    for tag, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        if n < 5:
            continue
        has = s["tags"].apply(lambda x, t=tag: t in x)
        c = compare(s.loc[has, "systolic"], s.loc[~has, "systolic"])
        if not c:
            continue
        conf = confidence(c["p"], c["n1"] + c["n2"])
        rows.append((tag, c, conf))
        items.append({"label": TAGS[tag], "value": round(c["diff"], 1), "lo": round(c["lo"], 1),
                      "hi": round(c["hi"], 1), "n": n})
    notable = [r for r in rows if r[2] != "unclear"]
    if notable:
        tag, c, _ = max(notable, key=lambda r: abs(r[1]["diff"]))
        head = f"'{TAGS[tag]}' goes with readings {abs(c['diff']):.0f} mmHg {'higher' if c['diff'] > 0 else 'lower'}."
    else:
        head = "None of your tags line up with a clear change yet."
    return Result(have=best, confidence="likely" if notable else "unclear", headline=head,
                  detail="Each bar is the difference in top number when the tag was present vs not, with its likely range.",
                  chart={"kind": "effects", "unit": "mmHg", "items": items})


def _compare_chart(groups, c):
    items = []
    for (label, vals), se in zip(groups, (c.get("se1"), c.get("se2"))):
        mean = float(pd.Series(vals).mean())
        half = 1.96 * (se or 0)
        items.append({"label": label, "value": round(mean, 1), "lo": round(mean - half, 1),
                      "hi": round(mean + half, 1), "n": int(pd.Series(vals).notna().sum())})
    return {"kind": "compare", "unit": "mmHg", "items": items}
