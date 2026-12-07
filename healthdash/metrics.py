"""Rebuild the `daily` table: one tidy row per person per day.

Notes on the choices made here:
* Cumulative metrics (steps, distance, ...) are recorded by both iPhone and Watch.
  Summing everything double-counts, so per hour we take the largest single source,
  then add up the hours. This tracks Apple's own de-duplication closely.
* A night of sleep belongs to the day you wake up: segments are dated by start + 6h
  (23:30 -> next day, 02:00 -> same day). Per night we keep the one source with the most
  detail (Watch stages beat an iPhone 'in bed' estimate).
* Blood pressure is averaged per day here; analyses use individual sessions instead.
"""

from __future__ import annotations

import pandas as pd

from .db import Store

SUM_TYPES = ["steps", "distance_km", "flights", "active_kcal", "basal_kcal", "exercise_min"]
MEAN_TYPES = ["resting_hr", "walking_hr", "hrv", "resp_rate", "spo2", "vo2max", "weight_kg"]


def rebuild_daily(store: Store, pid: int) -> int:
    with store.conn() as con:
        q = lambda sql: con.execute(sql, [pid]).fetchdf()
        sums = q(f"""
            WITH h AS (SELECT type, date_trunc('hour', start_ts) hr, source, sum(value) v
                       FROM samples WHERE person_id = ? AND type IN ({_in(SUM_TYPES)}) GROUP BY ALL),
                 m AS (SELECT type, hr, max(v) v FROM h GROUP BY ALL)
            SELECT CAST(hr AS DATE) AS day, type, sum(v) AS v FROM m GROUP BY ALL""")
        means = q(f"""
            SELECT CAST(start_ts AS DATE) AS day, type, avg(value) AS v FROM samples
            WHERE person_id = ? AND type IN ({_in(MEAN_TYPES)}) GROUP BY ALL""")
        hr = q("""
            SELECT CAST(start_ts AS DATE) AS day, avg(value) hr_mean, min(value) hr_min, max(value) hr_max
            FROM samples WHERE person_id = ? AND type = 'heart_rate' GROUP BY ALL""")
        temp = q("""
            SELECT CAST(end_ts AS DATE) AS day, avg(value) wrist_temp FROM samples
            WHERE person_id = ? AND type = 'wrist_temp' GROUP BY ALL""")
        stand = q("""
            SELECT CAST(start_ts AS DATE) AS day, count(DISTINCT date_trunc('hour', start_ts)) stand_hours_ev
            FROM events WHERE person_id = ? AND type = 'AppleStandHour'
              AND value = 'HKCategoryValueAppleStandHourStood' GROUP BY ALL""")
        summ = q("""SELECT day, stand_hours AS stand_hours_sum FROM activity_summaries WHERE person_id = ?""")
        sleep = q("""
            SELECT CAST(start_ts + INTERVAL 6 HOUR AS DATE) AS day, source, stage,
                   sum(epoch(end_ts - start_ts)) / 60.0 AS minutes,
                   min(start_ts) AS first_start, max(end_ts) AS last_end
            FROM sleep_segments WHERE person_id = ? AND end_ts > start_ts GROUP BY ALL""")
        work = q("""
            SELECT CAST(start_ts AS DATE) AS day, sum(duration_min) workout_min, count(*) workouts
            FROM workouts WHERE person_id = ? GROUP BY ALL""")
        bp = q("""
            SELECT CAST(ts AS DATE) AS day, avg(systolic) bp_sys, avg(diastolic) bp_dia, count(*) bp_n
            FROM bp_readings WHERE person_id = ? GROUP BY ALL""")

    frames = []
    for df in (sums, means):
        if len(df):
            frames.append(df.pivot_table(index="day", columns="type", values="v", aggfunc="first"))
    for df in (hr, temp, work, bp, _sleep_nights(sleep), _stand(stand, summ)):
        if len(df):
            frames.append(df.set_index("day"))
    if not frames:
        daily = pd.DataFrame()
    else:
        daily = pd.concat(frames, axis=1, sort=True).sort_index()
        daily.index = pd.to_datetime(daily.index)
        daily = daily.groupby(level=0).first()

    with store.conn() as con:
        cols = [c[0] for c in con.execute("DESCRIBE daily").fetchall()]
        con.execute("DELETE FROM daily WHERE person_id = ?", [pid])
        if len(daily):
            out = daily.reset_index().rename(columns={"index": "day"})
            out["person_id"] = pid
            for c in cols:
                if c not in out:
                    out[c] = None
            out = out[cols]
            con.register("daily_df", out)
            con.execute(f"INSERT INTO daily SELECT {', '.join(cols)} FROM daily_df")
            con.unregister("daily_df")
    return len(daily)


def _in(names):
    return ", ".join(f"'{n}'" for n in names)


def _stand(ev: pd.DataFrame, summ: pd.DataFrame) -> pd.DataFrame:
    if not len(ev) and not len(summ):
        return pd.DataFrame()
    df = pd.merge(ev, summ, on="day", how="outer") if len(ev) and len(summ) else (ev if len(ev) else summ)
    a = df["stand_hours_sum"] if "stand_hours_sum" in df else pd.Series(index=df.index, dtype=float)
    b = df["stand_hours_ev"] if "stand_hours_ev" in df else pd.Series(index=df.index, dtype=float)
    return pd.DataFrame({"day": df["day"], "stand_hours": a.fillna(b)})


def _sleep_nights(seg: pd.DataFrame) -> pd.DataFrame:
    if not len(seg):
        return pd.DataFrame()
    asleep_stages = {"core", "deep", "rem", "asleep"}
    seg = seg.copy()
    seg["asleep"] = seg["stage"].isin(asleep_stages) * seg["minutes"]
    seg["staged"] = seg["stage"].isin({"core", "deep", "rem"})
    by_src = seg.groupby(["day", "source"]).agg(asleep=("asleep", "sum"), staged=("staged", "any"),
                                               inbed=("minutes", "sum")).reset_index()
    by_src = by_src.sort_values(["day", "staged", "asleep"], ascending=[True, False, False])
    best = by_src.drop_duplicates("day")[["day", "source"]]
    chosen = seg.merge(best, on=["day", "source"])
    out = []
    for day, g in chosen.groupby("day"):
        mins = g.groupby("stage")["minutes"].sum()
        asleep_g = g[g["stage"].isin(asleep_stages)]
        sleep_min = float(asleep_g["minutes"].sum())
        if sleep_min < 60:  # naps / fragments aren't a night
            continue
        bed = asleep_g["first_start"].min()
        wake = asleep_g["last_end"].max()
        out.append({
            "day": day, "sleep_min": sleep_min,
            "deep_min": mins.get("deep"), "core_min": mins.get("core"), "rem_min": mins.get("rem"),
            "awake_min": mins.get("awake", 0.0),
            # minutes relative to midnight: 23:30 -> -30, 00:45 -> 45
            "bedtime_min": _rel_midnight(bed), "waketime_min": wake.hour * 60 + wake.minute,
        })
    return pd.DataFrame(out)


def _rel_midnight(ts) -> float:
    m = ts.hour * 60 + ts.minute
    return m - 1440 if m >= 12 * 60 else m


def load_daily(store: Store, pid: int) -> pd.DataFrame:
    with store.conn() as con:
        df = con.execute("SELECT * FROM daily WHERE person_id = ? ORDER BY day", [pid]).fetchdf()
    df["day"] = pd.to_datetime(df["day"])
    return df.set_index("day").drop(columns=["person_id"])


def load_bp(store: Store, pid: int) -> pd.DataFrame:
    with store.conn() as con:
        df = con.execute("SELECT * FROM bp_readings WHERE person_id = ? ORDER BY ts", [pid]).fetchdf()
    df["ts"] = pd.to_datetime(df["ts"])
    return df
