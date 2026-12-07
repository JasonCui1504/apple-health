"""
Small helpers every insight uses to say what it found.

An insight function always returns one of three things:

    not_enough_data(have=12, hint="...")      still collecting (shows a progress bar)
    needs_setup(hint="...")                   needs something filled in (e.g. medication time)
    finding(headline="...", detail="...", ...) a result to show
"""

import pandas as pd


def finding(have, headline, detail, confidence=None, tone="neutral", chart=None):
    """
    have:       how much data this was based on (e.g. 34 sittings)
    headline:   one plain-English sentence, the main takeaway
    detail:     the numbers behind it (shown under "How this was worked out")
    confidence: "clear", "likely", "unclear", or None if it's a simple summary
    tone:       "good" (green edge), "watch" (yellow edge) or "neutral"
    chart:      optional small chart (see comparison_chart below)
    """
    return {"status": "ready", "have": int(have), "headline": headline, "detail": detail,
            "confidence": confidence, "tone": tone, "chart": chart, "hint": None}


def not_enough_data(have, hint=None):
    return {"status": "collecting", "have": int(have), "headline": "", "detail": "",
            "confidence": None, "tone": "neutral", "chart": None, "hint": hint}


def needs_setup(hint):
    return {"status": "needs_setup", "have": 0, "headline": "", "detail": "",
            "confidence": None, "tone": "neutral", "chart": None, "hint": hint}


def comparison_chart(groups, result, unit="mmHg"):
    """
    A small chart comparing two group averages, each with its likely range.
    groups: [("Morning", values), ("Evening", values)]
    result: the dictionary from analysis.compare_groups
    """
    items = []
    uncertainties = [result.get("se_a") or 0, result.get("se_b") or 0]
    for (label, values), uncertainty in zip(groups, uncertainties):
        values = pd.Series(values)
        average = float(values.mean())
        half_range = 1.96 * uncertainty
        items.append({"label": label, "value": round(average, 1), "lo": round(average - half_range, 1),
                      "hi": round(average + half_range, 1), "n": int(values.notna().sum())})
    return {"kind": "compare", "unit": unit, "items": items}


def capitalize_first(text):
    return text[:1].upper() + text[1:]
