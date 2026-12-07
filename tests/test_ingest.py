import zipfile
from datetime import datetime

import pytest

from healthdash import db
from healthdash.importer import import_file
from healthdash.ingest.apple_export import ImportProblem, import_apple_export
from healthdash.ingest.blood_pressure import add_reading_by_hand, import_blood_pressure_csv
from healthdash.metrics import load_daily, load_readings, rebuild_daily


def count_samples(person_id):
    return db.query_value("SELECT count(*) FROM samples WHERE person_id = ?", [person_id])


def test_importing_twice_adds_nothing_new(home, export_zip):
    dad = db.add_person("Dad")
    first = import_apple_export(dad, export_zip)
    second = import_apple_export(dad, export_zip)
    assert first["samples"] > 10_000 and first["bp_readings"] > 20 and first["sleep_segments"] > 500
    for table in ["samples", "events", "sleep_segments", "workouts", "bp_readings"]:
        assert second[table] == 0


def test_daily_summary_doesnt_double_count_phone_and_watch(home, export_zip):
    dad = db.add_person("Dad")
    import_apple_export(dad, export_zip)
    rebuild_daily(dad)
    daily = load_daily(dad)
    every_step_record = db.query_value("SELECT sum(value) FROM samples WHERE type = 'steps' AND person_id = ?", [dad])
    assert daily["steps"].sum() < every_step_record * 0.7
    assert daily["sleep_min"].between(200, 600).mean() > 0.95
    assert daily["resting_hr"].notna().sum() >= 115
    assert daily["distance_km"].median() > 2   # miles were converted


def test_profile_filled_in_from_export(home, export_zip):
    dad = db.add_person("Dad")
    import_apple_export(dad, export_zip)
    person = db.get_person(dad)
    assert person["birth_year"] == 1961 and person["sex"] == "male"


def test_pulse_linked_to_blood_pressure(home, export_zip):
    dad = db.add_person("Dad")
    import_apple_export(dad, export_zip)
    assert load_readings(dad)["pulse"].notna().mean() > 0.9


def test_typed_in_readings_and_duplicates(home):
    mom = db.add_person("Mom")
    when = datetime(2026, 3, 1, 8, 0)
    assert add_reading_by_hand(mom, when, 128, 82, 66, ["coffee", "bogus"]) == 1
    assert add_reading_by_hand(mom, when.replace(second=30), 128, 82) == 0   # same minute + numbers
    readings = load_readings(mom)
    assert len(readings) == 1 and readings.iloc[0]["tags"] == '["coffee"]'
    with pytest.raises(ImportProblem):
        add_reading_by_hand(mom, when, 80, 120)   # numbers the wrong way round


def test_csv_with_unusual_headers(home, tmp_path):
    dad = db.add_person("Dad")
    file = tmp_path / "ihealth.csv"
    file.write_text("iHealth export\nDate,Time,SYS(mmHg),DIA(mmHg),Pulse(bpm),Note\n"
                    "03/01/2026,07:30,131,84,70,left arm\n03/02/2026,19:05,127,80,68,\nbad,row,x,y,z,\n")
    assert import_blood_pressure_csv(dad, file) == {"bp_readings": 2, "rows": 2, "skipped": 1}
    assert import_blood_pressure_csv(dad, file)["bp_readings"] == 0


def test_rejects_files_that_arent_exports(home, tmp_path):
    dad = db.add_person("Dad")
    bad = tmp_path / "x.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ImportProblem):
        import_file(dad, bad)
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("readme.txt", "hi")
    with pytest.raises(ImportProblem):
        import_file(dad, empty)


def test_xml_tricks_are_not_followed(home, tmp_path):
    dad = db.add_person("Dad")
    evil = tmp_path / "export.xml"
    evil.write_text('<?xml version="1.0"?><!DOCTYPE HealthData [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
                    '<HealthData><Record type="HKQuantityTypeIdentifierStepCount" sourceName="&x;" unit="count" '
                    'startDate="2026-01-01 08:00:00 -0800" endDate="2026-01-01 08:10:00 -0800" value="10"/></HealthData>')
    try:
        import_apple_export(dad, evil)   # either refused outright...
    except ImportProblem:
        return
    source = db.query_value("SELECT source FROM samples")   # ...or imported without reading the file
    assert "root:" not in (source or "")


def test_people_are_kept_separate(home, export_zip):
    dad = db.add_person("Dad")
    mom = db.add_person("Mom")
    import_apple_export(dad, export_zip)
    assert import_apple_export(mom, export_zip)["samples"] > 0   # same file, different person
    db.delete_person(dad)
    assert count_samples(dad) == 0 and count_samples(mom) > 0
