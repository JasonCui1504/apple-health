"""The standing-up check, the Watch's alerts, and the one-page visit summary."""

import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_language import find_missing_translations

from healthdash import db, phone, standing, visit
from healthdash.analysis import load_person_data
from healthdash.importer import import_file
from healthdash.ingest.blood_pressure import add_reading_by_hand, save_readings
from healthdash.insights import run_all_insights
from healthdash.metrics import load_daily, load_readings, rebuild_daily
from healthdash.payload import build_payload
from healthdash.report import make_pdf
from healthdash.web.app import create_app

MIDNIGHT = datetime.combine(date.today(), datetime.min.time())
NOON = MIDNIGHT - timedelta(hours=12)   # yesterday


def pages(pdf):
    return len(re.findall(rb"/Type /Page\b(?!s)", pdf))


def summary_of(person_id):
    data = load_person_data(person_id)
    return visit.full_report(data, run_all_insights(data))


def insight(person_id, name):
    found = [i for i in build_payload(person_id)["insights"] if i["id"] == name]
    return found[0] if found else None


def check_translations(person_id):
    problems = []
    find_missing_translations(build_payload(person_id), "payload", problems)
    assert problems == []


@pytest.fixture
def browser(home):
    return TestClient(create_app(watch_inboxes=False), follow_redirects=False)


# ---- standing-up check ----------------------------------------------------------------

@pytest.mark.parametrize("sit, one, three, dizzy, big, flagged", [
    ([130, 80], [111, 71], None, False, False, False),
    ([130, 80], [110, 78], None, False, True, True),         # exactly 20
    ([130, 80], [128, 78], [126, 70], False, True, True),    # exactly 10, at 3 minutes
    ([130, 80], [140, 85], None, False, False, False),       # it rose
    ([130, 80], [128, 78], None, True, False, True),         # dizzy without a drop
    ([130, 80], None, None, True, False, True),              # had to stop
])
def test_what_counts_as_a_big_drop(home, sit, one, three, dizzy, big, flagged):
    dad = db.add_person("Dad")
    assert standing.save_check(dad, NOON, sit, one, three, dizzy)
    check = standing.load_checks(dad)[0]
    assert (check["big_drop"], check["flagged"]) == (big, flagged)
    assert not standing.save_check(dad, NOON, sit, one, three, dizzy)   # not twice
    assert insight(dad, "standing_check")["tone"] == ("watch" if flagged else "good")
    check_translations(dad)
    assert make_pdf(summary_of(dad)).startswith(b"%PDF")


def test_standing_readings_never_reach_the_averages(home):
    dad = db.add_person("Dad")
    # The cuff sends all three to Apple Health; the check itself was typed in.
    readings = [(NOON, 140, 85), (NOON + timedelta(minutes=4), 112, 74), (NOON + timedelta(minutes=6), 118, 76),
                (NOON + timedelta(hours=5), 112, 74)]          # the last one is a normal reading, hours later
    save_readings(dad, [{"ts": ts, "systolic": top, "diastolic": bottom, "source": "iHealth"} for ts, top, bottom in readings])
    assert len(load_readings(dad)) == 4
    standing.save_check(dad, NOON, [140, 85], [112, 74], [118, 76])
    rebuild_daily(dad)
    assert list(load_readings(dad)["systolic"]) == [140, 112]
    assert load_daily(dad)["bp_n"].iloc[0] == 2
    standing.delete_check(dad, standing.load_checks(dad)[0]["id"])
    assert len(load_readings(dad)) == 4                        # nothing was thrown away


def test_a_check_from_the_phone(home):
    dad = db.add_person("Dad")
    message = {"type": "standing", "id": "c1", "ts": NOON.isoformat(), "sit": [134, 82, 66], "one": [112, 74, None],
               "three": None, "dizzy": False}
    assert phone.save_message(dad, message) and not phone.save_message(dad, message)
    assert standing.load_checks(dad)[0]["big_drop"]
    with pytest.raises(ValueError):
        phone.save_message(dad, dict(message, id="c2", one=[50, 90, None]))
    assert phone.save_message(dad, {"type": "delete_standing", "id": "c1"})
    assert standing.load_checks(dad) == []


def test_typing_a_check_on_the_data_page(browser):
    dad = db.add_person("Dad")
    form = {"when": NOON.strftime("%Y-%m-%dT%H:%M"), "sit_sys": "134", "sit_dia": "82", "one_sys": "112", "one_dia": "74"}
    wrong = browser.post(f"/p/{dad}/standing", data=dict(form, one_dia="120"))
    assert wrong.status_code == 200 and "bigger than the bottom" in wrong.text and 'value="134"' in wrong.text
    assert "Please check" in browser.post(f"/p/{dad}/standing", data=dict(form, sit_sys="abc")).text
    assert standing.load_checks(dad) == [] and len(load_readings(dad)) == 0
    assert browser.post(f"/p/{dad}/standing", data=form).status_code == 303
    assert list(load_readings(dad)["systolic"]) == [134]       # the sitting reading is a normal one too
    assert "Big drop" in browser.get(f"/p/{dad}/data").text
    browser.post(f"/p/{dad}/standing/{standing.load_checks(dad)[0]['id']}/delete")
    assert standing.load_checks(dad) == []


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_phone_and_mac_agree_on_a_big_drop(home):
    code = (Path(__file__).parent.parent / "healthdash/web/phone/phone.js").read_text()
    rule = re.search(r"function bigDrop\(sit, later\) \{.*\}", code).group(0)
    drops = [(top, bottom) for top in [-5, 0, 19, 20, 21] for bottom in [-5, 0, 9, 10, 11]]
    script = rule + ";console.log(JSON.stringify(" + json.dumps(drops) + ".map(([a, b]) => bigDrop([140, 90], [[140 - a, 90 - b], null]))))"
    answers = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert answers == [a >= standing.BIG_DROP_TOP or b >= standing.BIG_DROP_BOTTOM for a, b in drops]


# ---- Watch alerts ----------------------------------------------------------------------

def test_watch_alerts_from_an_export(home, tmp_path):
    record = ('<Record type="HKCategoryTypeIdentifier{}" sourceName="Watch" startDate="{} 10:00:00 -0800" '
              'endDate="{} 10:05:00 -0800" value="HKCategoryValueNotApplicable"/>')
    today, old = date.today().isoformat(), "2020-01-05"
    records = [record.format(name, day, day) for name, day in [
        ("IrregularHeartRhythmEvent", old), ("SleepApneaEvent", today), ("HighHeartRateEvent", today), ("AppleStandHour", today)]]
    file = tmp_path / "export.xml"
    file.write_text('<?xml version="1.0"?><HealthData>' + "".join(records) + "</HealthData>")
    dad, mom = db.add_person("Dad"), db.add_person("Mom")
    assert insight(dad, "watch_alerts") is None
    import_file(dad, file)
    result = insight(dad, "watch_alerts")
    assert result["headline"]["en"].startswith("Possible sleep apnea: 1 alert")   # recent goes before old
    assert [item["label"]["en"] for item in result["chart"]["items"]] == [
        "Irregular heart rhythm", "Possible sleep apnea", "High heart rate while at rest"]
    assert insight(mom, "watch_alerts") is None
    check_translations(dad)


# ---- visit summary ----------------------------------------------------------------------

def rows(report, section):
    return {row[0]: row[1:] for row in report["summary"]["sections"][section]["table"]["rows"]}


def test_the_summary_says_what_changed(home):
    visited = date.today() - timedelta(days=60)
    change = visited + timedelta(days=1)
    dad = db.add_person("Dad", medications=[{"name": "New pill", "time": "08:00", "start": change.isoformat()},
                                            {"name": "Old pill", "end": change.isoformat()}])
    for days_ago in range(110):
        top = (128 if days_ago < 60 else 142) + days_ago % 3
        add_reading_by_hand(dad, MIDNIGHT - timedelta(days=days_ago), top, 78)
    add_reading_by_hand(dad, NOON - timedelta(days=20), 186, 95)
    rebuild_daily(dad)
    db.update_person(dad, visit={"last": visited.isoformat(), "questions": ["Is it <b>working</b>?"],
                                 "missed": {"New pill": 2}, "missed_on": date.today().isoformat()})
    report = summary_of(dad)
    pressure, changed, _, _, questions = report["summary"]["sections"]
    assert pressure["big"] == "129/78" and "On target (below 130/80)" in pressure["big_text"]
    assert "Only 7 readings" in pressure["note"]
    assert "lower" in changed["items"][0] and "Started New pill" in changed["items"][1]
    assert "Stopped Old pill" in changed["items"][2]
    assert rows(report, 2) == {"New pill": ["08:00", change.strftime("%b %-d, %Y"), "2"]}
    assert rows(report, 3)["Readings above 180 or 120"][0].startswith("1 of")
    assert questions["items"] == ["Is it <b>working</b>?"] and questions["numbered"]
    # The target comes from the Goals page.
    db.update_person(dad, goals=[{"type": "bp", "target": 120, "target_bottom": 75}])
    assert "Not on target (below 120/75)" in summary_of(dad)["summary"]["sections"][0]["big_text"]


def test_a_medication_started_after_the_last_import_is_listed(home):
    dad = db.add_person("Dad", medications=[{"name": "New pill", "start": date.today().isoformat()}])
    add_reading_by_hand(dad, NOON - timedelta(days=9), 130, 80)
    rebuild_daily(dad)
    report = summary_of(dad)
    assert "New pill" in rows(report, 2)
    assert any("Started New pill" in item for item in report["summary"]["sections"][1]["items"])


def test_the_summary_is_always_one_page(home, export_zip):
    empty = db.add_person("Mom")
    assert pages(make_pdf(summary_of(empty), only_summary=True)) == 1
    dad = db.add_person("Dad", birth_year=1961, medications=[
        {"name": "A medicine with quite a long name number {} 100 mg twice daily".format(n), "time": "08:00", "start": "2026-01-01"}
        for n in range(15)])
    import_file(dad, export_zip)
    db.update_person(dad, visit={"last": "2026-01-01", "next": "2030-01-01", "questions": ["这个药会引起头晕吗？" * 20] + ["W" * 200] * 2})
    report = summary_of(dad)
    first = make_pdf(report, only_summary=True)
    assert pages(first) == 1 and b"STSong-Light" in first
    assert first == make_pdf(summary_of(dad), only_summary=True)
    whole = make_pdf(report)
    del report["summary"]
    assert pages(whole) == pages(make_pdf(report)) + 1


def test_the_visit_page(browser):
    dad = db.add_person("Dad", medications=[{"name": "Amlodipine", "time": "08:00"}])
    address, today = f"/p/{dad}/visit", date.today()
    form = {"last": "2026-01-10", "next": today.isoformat(), "missed_0": "2", "question_1": "  Why?  "}
    assert "future" in browser.post(address, data=dict(form, last=(today + timedelta(days=3)).isoformat())).text
    assert "whole number" in browser.post(address, data=dict(form, missed_0="some")).text
    assert db.get_person(dad)["visit"] == {}
    assert browser.post(address, data=form).status_code == 303
    assert db.get_person(dad)["visit"] == {"last": "2026-01-10", "next": today.isoformat(), "questions": ["Why?"],
                                           "missed": {"Amlodipine": 2}, "missed_on": today.isoformat()}
    page = browser.get(address).text
    assert "Why?" in page and "Last answered" in page
    # Saving again without touching the answer keeps the day it was given.
    person, later = db.get_person(dad), today + timedelta(days=40)
    assert visit.visit_from_form(person, form, later)["missed_on"] == today.isoformat()
    assert visit.visit_from_form(person, dict(form, still_true="1"), later)["missed_on"] == later.isoformat()
    for file in ["summary.pdf", "report.pdf"]:
        assert browser.get(f"/p/{dad}/{file}").content.startswith(b"%PDF")
    browser.post(address + "/done")
    assert db.get_person(dad)["visit"] == {"last": today.isoformat(), "questions": []}
