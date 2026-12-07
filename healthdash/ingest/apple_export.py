"""Streaming parser for the Apple Health 'Export All Health Data' zip.

* Reads export.xml straight out of the zip (never extracted to disk, so no zip-slip).
* Uses lxml iterparse and clears elements as it goes: memory stays flat on 1 GB+ files.
* Entity resolution, DTD loading and network access are disabled.
* Rows are written in batches to staging tables, then merged into the main tables with
  an anti-join, so importing the same (cumulative) export twice adds nothing.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Callable

import pandas as pd
from lxml import etree

from .. import config
from ..db import Store
from . import apple_types as T

BATCH = 100_000
ProgressFn = Callable[[float, str], None]


class ImportErrorUser(Exception):
    """An error whose message is safe and useful to show the user."""


def open_export(path: Path) -> tuple[io.BufferedIOBase, int]:
    """Return a readable stream of export.xml and its uncompressed size."""
    path = Path(path)
    if path.suffix.lower() == ".xml":
        return open(path, "rb"), path.stat().st_size
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ImportErrorUser("That file isn't a valid zip. Upload the export.zip from the Health app.") from exc
    # The main file is export.xml (name is localized in some languages); skip the CDA copy.
    candidates = [i for i in zf.infolist()
                  if i.filename.lower().endswith(".xml") and "cda" not in i.filename.lower()
                  and not i.is_dir()]
    if not candidates:
        raise ImportErrorUser("No export.xml found in that zip. Is it an Apple Health export?")
    info = max(candidates, key=lambda i: i.file_size)
    if info.file_size > config.MAX_UNCOMPRESSED_BYTES:
        raise ImportErrorUser("export.xml is unreasonably large; refusing to read it.")
    if info.compress_size and info.file_size / info.compress_size > config.MAX_COMPRESSION_RATIO:
        raise ImportErrorUser("That zip expands suspiciously much; refusing to read it.")
    return zf.open(info), info.file_size


class _Counter(io.RawIOBase):
    """Wrap a stream to count bytes read (for progress) and enforce the size cap."""

    def __init__(self, raw, total: int):
        self.raw, self.total, self.read_bytes = raw, max(total, 1), 0

    def readable(self):
        return True

    def readinto(self, b):
        data = self.raw.read(len(b))
        n = len(data)
        b[:n] = data
        self.read_bytes += n
        if self.read_bytes > config.MAX_UNCOMPRESSED_BYTES:
            raise ImportErrorUser("export.xml is larger than its header claimed; stopping.")
        return n


def _ts(s: str | None) -> str | None:
    # "2024-03-01 07:12:44 -0800" -> local wall-clock "2024-03-01 07:12:44"
    return s[:19] if s else None


def parse_export(store: Store, person_id: int, path: Path, progress: ProgressFn | None = None) -> dict:
    stream, total = open_export(path)
    counter = _Counter(stream, total)
    reader = io.BufferedReader(counter, buffer_size=1 << 20)

    buf = {"samples": [], "events": [], "sleep": [], "workouts": [], "activity": []}
    bp: dict[tuple, dict] = {}
    me: dict = {}
    added = {k: 0 for k in ("samples", "events", "sleep_segments", "workouts", "activity_summaries")}
    seen = 0

    def flush(final=False):
        for key, table in (("samples", "samples"), ("events", "events"), ("sleep", "sleep_segments"),
                           ("workouts", "workouts"), ("activity", "activity_summaries")):
            if buf[key] and (final or len(buf[key]) >= BATCH):
                _stage(store, table, buf[key])
                buf[key] = []

    with store.conn() as con:
        for table in added:
            con.execute(f"CREATE OR REPLACE TEMP TABLE stage_{table} AS SELECT * FROM {table} LIMIT 0")

    context = etree.iterparse(reader, events=("end",), resolve_entities=False, no_network=True,
                              load_dtd=False, huge_tree=False, recover=False)
    try:
        for _, el in context:
            tag = el.tag
            if tag == "Record":
                _record(el, person_id, buf, bp)
            elif tag == "Workout":
                _workout(el, person_id, buf)
            elif tag == "ActivitySummary":
                _activity(el, person_id, buf)
            elif tag == "Me":
                me = dict(el.attrib)
            seen += 1
            parent = el.getparent()
            if parent is not None and parent.tag == "HealthData":
                el.clear()
                while el.getprevious() is not None:
                    del parent[0]
            if seen % BATCH == 0:
                flush()
                if progress:
                    progress(min(counter.read_bytes / counter.total, 0.99), f"Read {seen:,} records")
    except etree.XMLSyntaxError as exc:
        raise ImportErrorUser(f"The export file looks damaged ({exc.msg}). Try exporting again.") from exc
    finally:
        stream.close()
    flush(final=True)

    if progress:
        progress(0.99, "Merging with existing data")
    keys = {
        "samples": "person_id, type, start_ts, end_ts, value, source",
        "events": "person_id, type, start_ts, end_ts, value, source",
        "sleep_segments": "person_id, start_ts, end_ts, stage, source",
        "workouts": "person_id, activity, start_ts, source",
        "activity_summaries": "person_id, day",
    }
    with store.conn() as con:
        for table, key in keys.items():
            added[table] = _merge(con, table, key)
    added["bp_readings"] = _merge_bp(store, person_id, bp)
    _apply_me(store, person_id, me)
    added["records_read"] = seen
    return added


def _record(el, pid, buf, bp):
    t = el.get("type", "")
    start, end, src = _ts(el.get("startDate")), _ts(el.get("endDate")), el.get("sourceName")
    if t.startswith(T.QTY):
        try:
            value = float(el.get("value"))
        except (TypeError, ValueError):
            return
        if t in (T.BP_SYSTOLIC, T.BP_DIASTOLIC):
            entry = bp.setdefault((start, src), {"ts": start, "source": src})
            entry["sys" if t == T.BP_SYSTOLIC else "dia"] = value
            return
        suffix = t[len(T.QTY):]
        unit = el.get("unit") or ""
        if suffix in T.QUANTITY_TYPES:
            v = T.normalize(suffix, value, unit)
            if v is None:
                return
            name, unit = T.QUANTITY_TYPES[suffix]
        else:
            name, v = suffix, value  # unknown type: keep raw for future use
        buf["samples"].append((pid, name, start, end, v, unit, src))
    elif t == T.SLEEP:
        stage = T.SLEEP_STAGES.get(el.get("value"))
        if stage:
            buf["sleep"].append((pid, start, end, stage, src))
    elif t.startswith(T.CAT):
        buf["events"].append((pid, t[len(T.CAT):], start, end, el.get("value"), src))


def _workout(el, pid, buf):
    kind = (el.get("workoutActivityType") or "").replace("HKWorkoutActivityType", "")
    dur = _f(el.get("duration"))
    if dur is not None and el.get("durationUnit") in ("s", "sec"):
        dur /= 60
    elif dur is not None and el.get("durationUnit") in ("hr", "h"):
        dur *= 60
    energy = distance = None
    for st in el.iter("WorkoutStatistics"):
        stype, total, unit = st.get("type", ""), _f(st.get("sum")), st.get("unit") or ""
        if total is None:
            continue
        if stype.endswith("ActiveEnergyBurned"):
            energy = T.normalize("ActiveEnergyBurned", total, unit)
        elif stype.startswith(T.QTY + "Distance"):
            distance = T.normalize("DistanceWalkingRunning", total, unit)
    # Older exports put totals on the Workout element itself.
    if energy is None and el.get("totalEnergyBurned"):
        energy = T.normalize("ActiveEnergyBurned", _f(el.get("totalEnergyBurned")) or 0,
                             el.get("totalEnergyBurnedUnit") or "kcal")
    if distance is None and el.get("totalDistance"):
        distance = T.normalize("DistanceWalkingRunning", _f(el.get("totalDistance")) or 0,
                               el.get("totalDistanceUnit") or "km")
    buf["workouts"].append((pid, kind, _ts(el.get("startDate")), _ts(el.get("endDate")),
                            dur, energy, distance, el.get("sourceName")))


def _activity(el, pid, buf):
    day = el.get("dateComponents")
    if not day:
        return
    buf["activity"].append((pid, day, _f(el.get("activeEnergyBurned")), _f(el.get("activeEnergyBurnedGoal")),
                            _f(el.get("appleExerciseTime")), _f(el.get("appleExerciseTimeGoal")),
                            _f(el.get("appleStandHours")), _f(el.get("appleStandHoursGoal"))))


def _f(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


_COLUMNS = {
    "samples": ["person_id", "type", "start_ts", "end_ts", "value", "unit", "source"],
    "events": ["person_id", "type", "start_ts", "end_ts", "value", "source"],
    "sleep_segments": ["person_id", "start_ts", "end_ts", "stage", "source"],
    "workouts": ["person_id", "activity", "start_ts", "end_ts", "duration_min", "energy_kcal",
                 "distance_km", "source"],
    "activity_summaries": ["person_id", "day", "move_kcal", "move_goal", "exercise_min",
                           "exercise_goal", "stand_hours", "stand_goal"],
}


def _stage(store: Store, table: str, rows: list[tuple]):
    df = pd.DataFrame(rows, columns=_COLUMNS[table])
    cols = ", ".join(_COLUMNS[table])
    with store.conn() as con:
        con.register("batch_df", df)
        con.execute(f"INSERT INTO stage_{table} ({cols}) SELECT {cols} FROM batch_df")
        con.unregister("batch_df")


def _merge(con, table: str, key: str) -> int:
    cols = ", ".join(_COLUMNS[table])
    cond = " AND ".join(f"t.{k.strip()} IS NOT DISTINCT FROM s.{k.strip()}" for k in key.split(","))
    n = con.execute(f"""
        INSERT INTO {table} ({cols})
        SELECT {cols} FROM (SELECT DISTINCT ON ({key}) * FROM stage_{table}) s
        WHERE NOT EXISTS (SELECT 1 FROM {table} t WHERE {cond})
    """).fetchone()
    con.execute(f"DROP TABLE stage_{table}")
    return int(n[0]) if n else 0


def _merge_bp(store: Store, pid: int, bp: dict) -> int:
    from .bp import insert_readings

    rows = [{"ts": v["ts"], "systolic": v["sys"], "diastolic": v["dia"], "pulse": None,
             "source": v.get("source") or "Apple Health"}
            for v in bp.values() if "sys" in v and "dia" in v]
    added = insert_readings(store, pid, rows)
    # iHealth (and most cuffs) write the pulse as a separate HeartRate sample at the same instant.
    with store.conn() as con:
        con.execute("""
            UPDATE bp_readings b SET pulse = s.value FROM samples s
            WHERE b.person_id = ? AND b.pulse IS NULL AND s.person_id = b.person_id
              AND s.type = 'heart_rate' AND s.source = b.source AND s.start_ts = b.ts""", [pid])
    return added


def _apply_me(store: Store, pid: int, me: dict):
    person = store.person(pid)
    if not person:
        return
    updates = {}
    dob = me.get("HKCharacteristicTypeIdentifierDateOfBirth")
    if dob and not person.get("birth_year"):
        try:
            updates["birth_year"] = int(dob[:4])
        except ValueError:
            pass
    sex = me.get("HKCharacteristicTypeIdentifierBiologicalSex", "")
    if sex and not person.get("sex"):
        mapped = {"HKBiologicalSexMale": "male", "HKBiologicalSexFemale": "female"}.get(sex)
        if mapped:
            updates["sex"] = mapped
    if updates:
        store.update_person(pid, **updates)
