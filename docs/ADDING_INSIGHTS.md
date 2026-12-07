# Adding a new insight

Every analysis lives in `healthdash/insights/` and is one decorated function. The
dashboard, the "Unlocking as data comes in" list, and the doctor report pick it up
automatically.

```python
# healthdash/insights/lifestyle.py
from ..analysis import Context, compare, confidence, CONFIDENCE_TEXT
from . import Result, collecting, insight

@insight("stand_vs_bp",                      # unique id
         "Standing and blood pressure",       # card title
         "Is blood pressure lower after days you stand more?",   # the question, in plain words
         category="links",                    # bp | links | heart | lifestyle
         need=30, unit="sittings")            # how much data before it says anything
def stand_vs_bp(ctx: Context) -> Result:
    s = ctx.sessions.dropna(subset=["stand_hours_prev"])
    if len(s) < 30:
        return collecting(len(s), "Needs readings with stand data from the day before.")
    c = compare(s[s.stand_hours_prev >= 10].systolic, s[s.stand_hours_prev < 10].systolic)
    conf = confidence(c["p"], c["n1"] + c["n2"])
    return Result(have=len(s), confidence=conf,
                  headline=f"{c['diff']:+.0f} mmHg after 10+ stand-hour days.",
                  detail=f"{CONFIDENCE_TEXT[conf]}.")
```

What you get in `ctx`:

| Field | What it is |
|---|---|
| `ctx.daily` | One row per day: steps, distance_km, active_kcal, exercise_min, stand_hours, resting_hr, hrv, hr_mean/min/max, walking_hr, resp_rate, spo2, wrist_temp, vo2max, weight_kg, sleep_min, deep/core/rem/awake_min, bedtime_min, waketime_min, workouts, bp_sys/bp_dia/bp_n |
| `ctx.sessions` | Blood pressure *sittings* (readings within 10 min averaged), each with the night's sleep, that day's HRV/resting HR, the previous day's activity (`*_prev`), tags, period of day, hours since dose |
| `ctx.readings` | Raw blood pressure readings |
| `ctx.recent(col, days)` | Last N days of a daily column, ending at the latest data |
| `ctx.person` | Profile: name, birth_year, sex, medications |

Rules of thumb (they keep the tool honest):

* Always return `collecting(...)` until there's enough data. Say what's needed in the hint.
* Use `compare` / `trend` / `spearman` from `analysis.py`; they return confidence ranges.
* Report effect sizes in real units ("6 mmHg"), not p-values, and use `confidence()` for the label.
* When testing many things at once, adjust with `bh_adjust` (see `discovery` in links.py).
* Phrase findings as "goes with", never "causes".

Anything Apple Health records that isn't mapped yet is still stored in `samples` under its
HealthKit name (e.g. `EnvironmentalAudioExposure`), so new analyses can use it without re-importing.
Add it to `MEAN_TYPES`/`SUM_TYPES` in `metrics.py` to get it into `ctx.daily`.
