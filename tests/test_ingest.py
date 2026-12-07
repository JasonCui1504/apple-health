import zipfile
from datetime import datetime

import pytest

from healthdash.importer import import_file
from healthdash.ingest.apple_export import ImportErrorUser, parse_export
from healthdash.ingest.bp import add_manual, import_csv
from healthdash.metrics import load_bp, load_daily, rebuild_daily


def test_import_is_idempotent(store, export_zip):
    pid = store.add_person("Dad")
    first = parse_export(store, pid, export_zip)
    second = parse_export(store, pid, export_zip)
    assert first["samples"] > 10_000 and first["bp_readings"] > 20 and first["sleep_segments"] > 500
    assert all(second[k] == 0 for k in ("samples", "events", "sleep_segments", "workouts", "bp_readings"))


def test_daily_rollup_dedupes_phone_and_watch_steps(store, export_zip):
    pid = store.add_person("Dad")
    parse_export(store, pid, export_zip)
    rebuild_daily(store, pid)
    d = load_daily(store, pid)
    with store.conn() as con:
        naive = con.execute("SELECT sum(value) FROM samples WHERE type='steps' AND person_id=?", [pid]).fetchone()[0]
    # Phone + Watch both record steps; the rollup must not add them together.
    assert d["steps"].sum() < naive * 0.7
    assert d["sleep_min"].between(200, 600).mean() > 0.95
    assert d["resting_hr"].notna().sum() >= 115
    assert d["distance_km"].median() > 2  # miles were converted


def test_profile_filled_from_export(store, export_zip):
    pid = store.add_person("Dad")
    parse_export(store, pid, export_zip)
    p = store.person(pid)
    assert p["birth_year"] == 1961 and p["sex"] == "male"


def test_bp_pulse_linked_from_heart_rate_sample(store, export_zip):
    pid = store.add_person("Dad")
    parse_export(store, pid, export_zip)
    assert load_bp(store, pid)["pulse"].notna().mean() > 0.9


def test_manual_and_duplicate_readings(store):
    pid = store.add_person("Mom")
    ts = datetime(2026, 3, 1, 8, 0)
    assert add_manual(store, pid, ts, 128, 82, 66, ["coffee", "bogus"]) == 1
    assert add_manual(store, pid, ts.replace(second=30), 128, 82) == 0  # same minute + values
    bp = load_bp(store, pid)
    assert len(bp) == 1 and bp.iloc[0]["tags"] == '["coffee"]'
    with pytest.raises(ImportErrorUser):
        add_manual(store, pid, ts, 80, 120)


def test_csv_import_flexible_headers(store, tmp_path):
    pid = store.add_person("Dad")
    f = tmp_path / "ihealth.csv"
    f.write_text("iHealth export\nDate,Time,SYS(mmHg),DIA(mmHg),Pulse(bpm),Note\n"
                 "03/01/2026,07:30,131,84,70,left arm\n03/02/2026,19:05,127,80,68,\nbad,row,x,y,z,\n")
    res = import_csv(store, pid, f)
    assert res == {"bp_readings": 2, "rows": 2, "skipped": 1}
    assert import_csv(store, pid, f)["bp_readings"] == 0


def test_rejects_non_exports(store, tmp_path):
    pid = store.add_person("Dad")
    bad = tmp_path / "x.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ImportErrorUser):
        import_file(store, pid, bad)
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as zf:
        zf.writestr("readme.txt", "hi")
    with pytest.raises(ImportErrorUser):
        import_file(store, pid, empty)


def test_xml_entities_are_not_expanded(store, tmp_path):
    pid = store.add_person("Dad")
    evil = tmp_path / "export.xml"
    evil.write_text('<?xml version="1.0"?><!DOCTYPE HealthData [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
                    '<HealthData><Record type="HKQuantityTypeIdentifierStepCount" sourceName="&x;" unit="count" '
                    'startDate="2026-01-01 08:00:00 -0800" endDate="2026-01-01 08:10:00 -0800" value="10"/></HealthData>')
    try:
        parse_export(store, pid, evil)  # either refused outright...
    except ImportErrorUser:
        return
    with store.conn() as con:            # ...or imported without expanding the entity
        src = con.execute("SELECT source FROM samples").fetchone()[0]
    assert "root:" not in (src or "")


def test_people_are_isolated(store, export_zip):
    a, b = store.add_person("Dad"), store.add_person("Mom")
    parse_export(store, a, export_zip)
    assert parse_export(store, b, export_zip)["samples"] > 0  # same file, different person
    store.delete_person(a)
    with store.conn() as con:
        assert con.execute("SELECT count(*) FROM samples WHERE person_id=?", [a]).fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM samples WHERE person_id=?", [b]).fetchone()[0] > 0
