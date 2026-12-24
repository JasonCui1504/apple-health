"""
Small helpers every insight uses to say what it found.

An insight function returns one of these:

    not_enough_data(have=12, hint="...")      still collecting (shows a progress bar)
    needs_setup(hint="...")                   needs something filled in (e.g. medication time)
    finding(headline="...", detail="...", ...) a result to show

An optional insight (see insights/records.py) can also return None: "there's nothing typed in
for this, so don't show it at all".
"""

import pandas as pd


def finding(have, headline, detail, confidence=None, tone="neutral", chart=None):
    """
    have:       how much data this was based on (e.g. 34 sittings)
    headline:   one sentence, the main takeaway, in both languages: both("...", "...")
    detail:     the numbers behind it (shown under "How this was worked out"), in both languages
    confidence: "clear", "likely", "unclear", or None if it's a simple summary
    tone:       "good" (green edge), "watch" (yellow edge) or "neutral"
    chart:      optional small chart (see comparison_chart below)
    """
    return {"status": "ready", "have": int(have), "headline": headline, "detail": detail,
            "confidence": confidence, "tone": tone, "chart": chart, "hint": None}


def not_enough_data(have, hint=None):
    """Still collecting. hint (in both languages) says what's needed."""
    return {"status": "collecting", "have": int(have), "headline": "", "detail": "",
            "confidence": None, "tone": "neutral", "chart": None, "hint": hint}


def needs_setup(hint, page="profile"):
    """Needs something filled in first. hint (in both languages) says what; page is where ("profile" or "labs")."""
    return {"status": "needs_setup", "have": 0, "headline": "", "detail": "",
            "confidence": None, "tone": "neutral", "chart": None, "hint": hint, "setup_page": page}


def comparison_chart(groups, result, unit="mmHg"):
    """
    A small chart comparing two group averages, each with its likely range.
    groups: [(both("Morning", "早上"), values), (both("Evening", "晚上"), values)]
    result: the dictionary from analysis.compare_groups
    """
    items = []
    uncertainties = [result.get("se_a") or 0, result.get("se_b") or 0]
    for index in range(len(groups)):
        label = groups[index][0]
        values = pd.Series(groups[index][1])
        uncertainty = uncertainties[index]
        average = float(values.mean())
        half_range = 1.96 * uncertainty
        items.append({"label": label, "value": round(average, 1), "lo": round(average - half_range, 1),
                      "hi": round(average + half_range, 1), "n": int(values.notna().sum())})
    return {"kind": "compare", "unit": unit, "items": items}

