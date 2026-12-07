"""Insight registry.

Every insight is a small function registered with @insight. It declares how much data
it needs; until it has that much it reports progress ("12 of 30 readings") instead of a
result. To add a new analysis later, write one more function in a module here and import
it below - nothing else needs to change. See docs/ADDING_INSIGHTS.md.
"""

from __future__ import annotations

import traceback
from dataclasses import asdict, dataclass, field
from typing import Callable

from ..analysis import Context

CATEGORIES = {
    "bp": "Blood pressure",
    "links": "What moves your blood pressure",
    "heart": "Heart & fitness",
    "lifestyle": "Sleep & activity",
}


@dataclass
class Result:
    status: str = "ready"            # ready | collecting | needs_setup
    have: int = 0
    headline: str = ""
    detail: str = ""
    confidence: str | None = None    # clear | likely | unclear
    tone: str = "neutral"            # good | neutral | watch
    chart: dict | None = None
    hint: str | None = None          # what to do to unlock / improve


@dataclass
class InsightSpec:
    id: str
    title: str
    question: str
    category: str
    need: int
    unit: str
    fn: Callable[[Context], Result] = field(repr=False)
    advanced: bool = False


REGISTRY: list[InsightSpec] = []


def insight(id, title, question, category, need, unit, advanced=False):
    def deco(fn):
        REGISTRY.append(InsightSpec(id, title, question, category, need, unit, fn, advanced))
        return fn
    return deco


def collecting(have: int, hint: str | None = None) -> Result:
    return Result(status="collecting", have=int(have), hint=hint)


def run_all(ctx: Context) -> list[dict]:
    out = []
    for spec in REGISTRY:
        try:
            res = spec.fn(ctx)
        except Exception:  # one broken analysis must never take down the dashboard
            traceback.print_exc()
            res = Result(status="collecting", have=0, hint="This analysis hit an error; it will retry next import.")
        d = asdict(res)
        d.update(id=spec.id, title=spec.title, question=spec.question, category=spec.category,
                 category_label=CATEGORIES[spec.category], need=spec.need, unit=spec.unit,
                 advanced=spec.advanced)
        d["have"] = min(d["have"], spec.need) if d["status"] != "ready" else d["have"]
        out.append(d)
    return out


# Register insight modules (import order = display order within a category).
from . import blood_pressure, heart, lifestyle, links  # noqa: E402,F401
