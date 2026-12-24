# Adding a new insight

An insight is **one function** plus **one entry in a list**. The dashboard, the
"unlocking as data comes in" progress bars, and (for blood pressure, links and heart
insights rated *clear* or *likely*) the "Patterns to discuss" section of the doctor
report all pick it up automatically.

## Step 1: write the function

Put it in whichever file in `healthdash/insights/` fits best. This example asks whether
blood pressure is lower after days with more standing:

```python
# healthdash/insights/links.py   (these imports are already at the top of the file)
from healthdash.analysis import CONFIDENCE_TEXT, compare_groups, confidence_label, with_sign
from healthdash.insights.common import comparison_chart, finding, not_enough_data


def standing_vs_bp(data):
    # Sittings that have a stand-hours number from the day before.
    sittings = data["sittings"].dropna(subset=["stand_hours_prev"])
    if len(sittings) < 30:
        return not_enough_data(len(sittings), "Needs readings with stand data from the day before.")

    after_standing = sittings[sittings["stand_hours_prev"] >= 10]["systolic"]
    after_sitting = sittings[sittings["stand_hours_prev"] < 10]["systolic"]
    result = compare_groups(after_standing, after_sitting)
    if result is None:
        return not_enough_data(len(sittings), "Needs both kinds of day to compare.")

    confidence = confidence_label(result["p"], result["n_a"] + result["n_b"])
    chart = comparison_chart([("After 10+ stand hours", after_standing),
                              ("After fewer", after_sitting)], result)
    return finding(
        have=len(sittings),
        confidence=confidence,
        headline="Top number {} mmHg after days with 10+ stand hours.".format(with_sign(result["diff"])),
        detail=CONFIDENCE_TEXT[confidence] + ".",
        chart=chart,
    )
```

Every insight function:

* takes `data` (see below) and
* returns one of `finding(...)`, `not_enough_data(have, hint)` or `needs_setup(hint)`
  (all in `insights/common.py`).

## Step 2: add it to the list

In `healthdash/insights/__init__.py`, add an entry to `INSIGHTS`, wherever you want it
to appear:

```python
    {"id": "standing_vs_bp", "title": "Standing and blood pressure",
     "question": "Is blood pressure lower after days you stand more?",
     "category": "links", "need": 30, "unit": "sittings", "function": links.standing_vs_bp},
```

`category` is one of `bp`, `links`, `heart`, `lifestyle`, or `records` for extras that depend on something
typed in (test results, medication dates). An extra returns `None` when there's nothing typed in for it, and is
then left off the dashboard. `need` is how many `unit`s
are needed before it says anything. Until then it shows a progress bar.

Then run `make test` (one test runs every insight on empty data, so a crash shows up
straight away) and `make demo-run` to see it.

## What's in `data`

| | What it is |
|---|---|
| `data["daily"]` | One row per day: `steps`, `exercise_min`, `active_kcal`, `stand_hours`, `resting_hr`, `hrv`, `walking_hr`, `resp_rate`, `spo2`, `vo2max`, `wrist_temp`, `weight_kg`, `sleep_min`, `deep_min`, `rem_min`, `core_min`, `awake_min`, `bedtime_min`, `waketime_min`, `workout_min`, `bp_sys`, `bp_dia`, ... |
| `data["sittings"]` | One row per blood pressure sitting: `ts`, `systolic`, `diastolic`, `pulse`, `tags`, `period` (morning/afternoon/evening), plus last night's sleep and that morning's HRV (`sleep_min`, `hrv`, ...), the day before's activity (`steps_prev`, `exercise_min_prev`, `stand_hours_prev`, ...) `outdoor_temp` (°C) and `hours_since_dose`. |
| `data["readings"]` | Every individual reading. |
| `data["person"]` | `name`, `birth_year`, `sex`, `medications`. |
| `data["labs"]` | Numbers typed in from test reports. Use `labs.results_for(data, "ldl")` or `labs.latest(data, "ldl")`. |
| `data["checks"]` | Standing-up checks, oldest first (see `load_checks` in `standing.py`). |
| `data["alerts"]` | The Watch's health alerts, oldest first: `{"type", "ts"}`. |
| `data["today"]` | The most recent day with data. |

Helpers in `analysis.py`:

* `recent(data, "steps", 30)`: the last 30 days of a column
* `sittings_in_last(data, 30)`: sittings from the last 30 days
* `compare_groups(a, b)`: difference between two averages, with a likely range and a p-value
* `trend_per_month(dates, values)`: the change per month
* `rank_correlation(x, y)`: whether two things go up together
* `confidence_label(p, n)`: turns those into "clear", "likely" or "unclear"

Please keep the bar high: say "No clear pattern yet" rather than over-claim, and give
differences in real units (mmHg, minutes) instead of jargon.
