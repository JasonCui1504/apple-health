"""
Reading the Apple Health export.

On the iPhone: Health app -> profile picture -> "Export All Health Data" makes a zip.
Inside is export.xml: a (very long) list of records like this one:

    <Record type="HKQuantityTypeIdentifierHeartRate" sourceName="Dad's Apple Watch"
            unit="count/min" startDate="2026-03-01 07:12:44 -0800" value="62"/>

The file can be over a gigabyte, so we read it one record at a time instead of all at
once, and save records to the database in batches of 100,000.

Safety: the zip is read in place (never unpacked onto the disk), suspicious zips are
refused, and the XML reader is set up so a booby-trapped file can't make it fetch other
files or web pages.
"""

import io
import zipfile
from pathlib import Path

import pandas as pd
from lxml import etree

from healthdash import config, db
from healthdash.ingest import apple_types as types

BATCH_SIZE = 100_000


class ImportProblem(Exception):
    """
    An error with a message meant for the person using the app
    (e.g. "That file isn't a valid zip"). Raise it with: raise ImportProblem("...")
    """


# Columns of each table, in the order we collect them.
COLUMNS = {
    "samples": ["person_id", "type", "start_ts", "end_ts", "value", "unit", "source"],
    "events": ["person_id", "type", "start_ts", "end_ts", "value", "source"],
    "sleep_segments": ["person_id", "start_ts", "end_ts", "stage", "source"],
    "workouts": ["person_id", "activity", "start_ts", "end_ts", "duration_min", "energy_kcal",
                 "distance_km", "source"],
    "activity_summaries": ["person_id", "day", "move_kcal", "move_goal", "exercise_min",
                           "exercise_goal", "stand_hours", "stand_goal"],
}

# Which columns decide that two rows are "the same record" (for skipping duplicates).
SAME_RECORD = {
    "samples": ["person_id", "type", "start_ts", "end_ts", "value", "source"],
    "events": ["person_id", "type", "start_ts", "end_ts", "value", "source"],
    "sleep_segments": ["person_id", "start_ts", "end_ts", "stage", "source"],
    "workouts": ["person_id", "activity", "start_ts", "source"],
    "activity_summaries": ["person_id", "day"],
}


def import_apple_export(person_id, path, progress=None):
    """
    Read an export.zip (or a bare export.xml) into the database for one person.

    `progress` is optional: a function that gets called now and then with
    (fraction done between 0 and 1, a short message), used for the progress bar.

    Returns a summary like {"samples": 51234, "bp_readings": 40, ...} saying how many
    NEW rows were added to each table.
    """
    xml_file, total_bytes = open_export_xml(path)

    # Records waiting to be saved, one list per table.
    waiting = {"samples": [], "events": [], "sleep_segments": [], "workouts": [], "activity_summaries": []}
    added = {"samples": 0, "events": 0, "sleep_segments": 0, "workouts": 0, "activity_summaries": 0}
    blood_pressure = {}   # (time, source) -> {"sys": .., "dia": ..}; Apple stores the two halves separately
    about_me = {}         # birth date and sex, from the <Me> record
    records_read = 0

    reader = etree.iterparse(xml_file, events=("end",), resolve_entities=False, no_network=True,
                             load_dtd=False, huge_tree=False)
    try:
        for _event, element in reader:
            tag = element.tag
            if tag == "Record":
                read_record(element, person_id, waiting, blood_pressure)
            elif tag == "Workout":
                waiting["workouts"].append(read_workout(element, person_id))
            elif tag == "ActivitySummary":
                row = read_activity_summary(element, person_id)
                if row is not None:
                    waiting["activity_summaries"].append(row)
            elif tag == "Me":
                about_me = dict(element.attrib)

            records_read = records_read + 1
            forget_finished_element(element)

            if records_read % BATCH_SIZE == 0:
                save_waiting_rows(waiting, added)
                if progress is not None:
                    progress(fraction_read(xml_file, total_bytes), "Read {:,} records".format(records_read))
    except etree.XMLSyntaxError as error:
        raise ImportProblem("The export file looks damaged (" + str(error.msg) + "). Try exporting again.")
    finally:
        xml_file.close()

    if progress is not None:
        progress(0.99, "Saving")
    save_waiting_rows(waiting, added)
    added["bp_readings"] = save_blood_pressure(person_id, blood_pressure)
    fill_in_profile(person_id, about_me)
    added["records_read"] = records_read
    return added


# ---------------------------------------------------------------------------------
# Opening the file
# ---------------------------------------------------------------------------------
def open_export_xml(path):
    """Find export.xml (inside the zip, or the file itself) and open it for reading."""
    path = Path(path)
    if path.suffix.lower() == ".xml":
        return open(path, "rb"), path.stat().st_size

    try:
        zip_file = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ImportProblem("That file isn't a valid zip. Upload the export.zip from the Health app.")

    # The zip holds export.xml (its name is translated on some phones) plus a second,
    # medical-records copy called export_cda.xml, which we skip. Pick the biggest .xml.
    best = None
    for item in zip_file.infolist():
        name = item.filename.lower()
        if name.endswith(".xml") and "cda" not in name and not item.is_dir():
            if best is None or item.file_size > best.file_size:
                best = item
    if best is None:
        raise ImportProblem("No export.xml found in that zip. Is it an Apple Health export?")

    # Zip bombs: tiny files that unpack into enormous ones.
    if best.file_size > config.MAX_UNCOMPRESSED_BYTES:
        raise ImportProblem("export.xml is unreasonably large; refusing to read it.")
    if best.compress_size and best.file_size / best.compress_size > config.MAX_COMPRESSION_RATIO:
        raise ImportProblem("That zip expands suspiciously much; refusing to read it.")

    return zip_file.open(best), best.file_size


def fraction_read(xml_file, total_bytes):
    try:
        return min(xml_file.tell() / max(total_bytes, 1), 0.99)
    except (OSError, ValueError):
        return 0.5


def forget_finished_element(element):
    """Free the memory used by records we've already handled (keeps memory use flat)."""
    parent = element.getparent()
    if parent is not None and parent.tag == "HealthData":
        element.clear()
        while element.getprevious() is not None:
            del parent[0]


# ---------------------------------------------------------------------------------
# Reading each kind of record
# ---------------------------------------------------------------------------------
def local_time(text):
    """'2026-03-01 07:12:44 -0800' -> '2026-03-01 07:12:44' (the time on Dad's clock)."""
    if not text:
        return None
    return text[:19]


def to_number(text):
    """Turn text into a number, or None if it isn't one."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def read_record(element, person_id, waiting, blood_pressure):
    apple_type = element.get("type", "")
    start = local_time(element.get("startDate"))
    end = local_time(element.get("endDate"))
    source = element.get("sourceName")

    if apple_type.startswith(types.QUANTITY_PREFIX):
        value = to_number(element.get("value"))
        if value is None:
            return

        # Blood pressure arrives as two separate records (top and bottom number)
        # with the same time; collect both halves, pair them up later.
        if apple_type == types.BP_SYSTOLIC or apple_type == types.BP_DIASTOLIC:
            key = (start, source)
            if key not in blood_pressure:
                blood_pressure[key] = {"ts": start, "source": source}
            if apple_type == types.BP_SYSTOLIC:
                blood_pressure[key]["sys"] = value
            else:
                blood_pressure[key]["dia"] = value
            return

        apple_name = apple_type[len(types.QUANTITY_PREFIX):]
        unit = element.get("unit") or ""
        if apple_name in types.QUANTITY_TYPES:
            value = types.convert(apple_name, value, unit)
            if value is None:
                return
            our_name, unit = types.QUANTITY_TYPES[apple_name]
        else:
            our_name = apple_name  # not used yet: keep it under Apple's name for later
        waiting["samples"].append((person_id, our_name, start, end, value, unit, source))

    elif apple_type == types.SLEEP:
        stage = types.SLEEP_STAGES.get(element.get("value"))
        if stage is not None:
            waiting["sleep_segments"].append((person_id, start, end, stage, source))

    elif apple_type.startswith(types.CATEGORY_PREFIX):
        apple_name = apple_type[len(types.CATEGORY_PREFIX):]
        waiting["events"].append((person_id, apple_name, start, end, element.get("value"), source))


def read_workout(element, person_id):
    activity = (element.get("workoutActivityType") or "").replace("HKWorkoutActivityType", "")

    minutes = to_number(element.get("duration"))
    duration_unit = element.get("durationUnit")
    if minutes is not None and duration_unit in ("s", "sec"):
        minutes = minutes / 60
    if minutes is not None and duration_unit in ("hr", "h"):
        minutes = minutes * 60

    energy = None
    distance = None
    for statistic in element.iter("WorkoutStatistics"):
        stat_type = statistic.get("type", "")
        total = to_number(statistic.get("sum"))
        unit = statistic.get("unit") or ""
        if total is None:
            continue
        if stat_type.endswith("ActiveEnergyBurned"):
            energy = types.convert("ActiveEnergyBurned", total, unit)
        elif stat_type.startswith(types.QUANTITY_PREFIX + "Distance"):
            distance = types.convert("DistanceWalkingRunning", total, unit)

    # Older exports put the totals directly on the workout.
    if energy is None and element.get("totalEnergyBurned"):
        energy = types.convert("ActiveEnergyBurned", to_number(element.get("totalEnergyBurned")) or 0,
                               element.get("totalEnergyBurnedUnit") or "kcal")
    if distance is None and element.get("totalDistance"):
        distance = types.convert("DistanceWalkingRunning", to_number(element.get("totalDistance")) or 0,
                                 element.get("totalDistanceUnit") or "km")

    return (person_id, activity, local_time(element.get("startDate")), local_time(element.get("endDate")),
            minutes, energy, distance, element.get("sourceName"))


def read_activity_summary(element, person_id):
    day = element.get("dateComponents")
    if not day:
        return None
    return (person_id, day,
            to_number(element.get("activeEnergyBurned")), to_number(element.get("activeEnergyBurnedGoal")),
            to_number(element.get("appleExerciseTime")), to_number(element.get("appleExerciseTimeGoal")),
            to_number(element.get("appleStandHours")), to_number(element.get("appleStandHoursGoal")))


# ---------------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------------
def save_waiting_rows(waiting, added):
    """Save every collected row to the database (skipping duplicates) and empty the lists."""
    for table in waiting:
        rows = waiting[table]
        if not rows:
            continue
        frame = pd.DataFrame(rows, columns=COLUMNS[table])
        added[table] = added[table] + db.insert_new_rows(table, frame, COLUMNS[table], SAME_RECORD[table])
        waiting[table] = []


def save_blood_pressure(person_id, blood_pressure):
    from healthdash.ingest.blood_pressure import save_readings

    readings = []
    for pair in blood_pressure.values():
        if "sys" in pair and "dia" in pair:
            readings.append({"ts": pair["ts"], "systolic": pair["sys"], "diastolic": pair["dia"],
                             "pulse": None, "source": pair["source"] or "Apple Health"})
    added = save_readings(person_id, readings)

    # The cuff saves the pulse as a separate heart-rate record at the same moment.
    db.execute("""
        UPDATE bp_readings SET pulse = s.value FROM samples s
        WHERE bp_readings.person_id = ? AND bp_readings.pulse IS NULL
          AND s.person_id = bp_readings.person_id AND s.type = 'heart_rate'
          AND s.source = bp_readings.source AND s.start_ts = bp_readings.ts""", [person_id])
    return added


def fill_in_profile(person_id, about_me):
    """Use the birth date and sex from the export, if the profile doesn't have them yet."""
    person = db.get_person(person_id)
    if person is None:
        return
    birth_date = about_me.get("HKCharacteristicTypeIdentifierDateOfBirth")
    if birth_date and not person.get("birth_year") and birth_date[:4].isdigit():
        db.update_person(person_id, birth_year=int(birth_date[:4]))
    sex = about_me.get("HKCharacteristicTypeIdentifierBiologicalSex", "")
    if not person.get("sex"):
        if sex == "HKBiologicalSexMale":
            db.update_person(person_id, sex="male")
        elif sex == "HKBiologicalSexFemale":
            db.update_person(person_id, sex="female")
