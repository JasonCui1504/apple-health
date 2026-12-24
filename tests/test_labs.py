"""Test results, medication dates, heart risk and weather."""

from datetime import date, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from healthdash import db, labs, weather
from healthdash.analysis import load_person_data, make_data
from healthdash.heart_risk import ten_year_risk
from healthdash.ingest.blood_pressure import add_reading_by_hand
from healthdash.insights import run_all_insights
from healthdash.payload import build_payload
from healthdash.report import build_report, make_pdf
from healthdash.web.app import create_app
from test_language import find_missing_translations

EXTRAS = {"med_change", "heart_risk", "kidneys", "blood_sugar", "cholesterol", "lpa", "hr_blood_tests"}


def shown(person_id):
    return {insight["id"]: insight for insight in build_payload(person_id)["insights"]}


def add_sittings(person_id, count, systolic, start, every=2):
    for number in range(count):
        when = pd.Timestamp(start) + pd.Timedelta(days=number * every, hours=8)
        add_reading_by_hand(person_id, when.to_pydatetime(), systolic + (number % 5 - 2), 80 + number % 3)


def days_ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


# ---- the numbers -----------------------------------------------------------------------
def test_heart_risk_matches_the_published_calculator():
    # The paper's own example (Khan et al., Results): 5.4%, or 9.3% for a smoker.
    woman = dict(sex="female", age=50, total_chol=240, hdl=55, systolic=160, egfr=90, bp_meds=True, statin=False,
                 diabetes=False, smoker=False)
    assert round(ten_year_risk(**woman), 1) == 5.4
    assert round(ten_year_risk(**dict(woman, smoker=True)), 1) == 9.3
    # The example in the "preventr" package's documentation, and the same numbers for a man.
    other = dict(woman, total_chol=200, hdl=45, diabetes=True)
    assert round(ten_year_risk(**other), 1) == 14.7
    assert round(ten_year_risk(**dict(other, sex="male")), 1) == 16.3


@pytest.mark.parametrize("sex", ["female", "male"])
def test_heart_risk_moves_the_right_way(sex):
    usual = dict(sex=sex, age=60, total_chol=200, hdl=50, systolic=130, egfr=85, bp_meds=False, statin=False,
                 diabetes=False, smoker=False)
    risk = ten_year_risk(**usual)
    assert 2 < risk < 15
    # (Total cholesterol is left out: in the published formula it hardly counts for women of 60.)
    for worse in [{"age": 70}, {"hdl": 35}, {"systolic": 150}, {"egfr": 45}, {"diabetes": True},
                  {"smoker": True}, {"bp_meds": True}]:
        assert ten_year_risk(**dict(usual, **worse)) > risk, worse


def test_kidney_formula():
    # CKD-EPI 2021, worked by hand: at the turning point only age (and sex) are left.
    assert labs.egfr_from_creatinine(0.9, 50, "male") == pytest.approx(142 * 0.9938 ** 50)
    assert labs.egfr_from_creatinine(0.7, 50, "female") == pytest.approx(142 * 0.9938 ** 50 * 1.012)
    assert labs.egfr_from_creatinine(1.8, 50, "male") == pytest.approx(142 * 2 ** -1.2 * 0.9938 ** 50)


def test_units_are_converted_and_typing_mistakes_caught():
    assert labs.read_number("total_chol", "5.2", "mmol/L")[1] == pytest.approx(201, abs=0.5)
    assert labs.read_number("hba1c", "42", "mmol/mol")[1] == pytest.approx(6.0, abs=0.05)
    assert labs.read_number("creatinine", "88.42", "µmol/L")[1] == pytest.approx(1.0)
    assert labs.read_number("uacr", "<3", "mg/g")[1] == 3
    assert labs.read_number("hba1c", "5,4", "%")[1] == 5.4            # a decimal comma
    assert labs.read_number("triglycerides", "1,250", "mg/dL")[1] == 1250
    for test, text, unit in [("total_chol", "5.2", "mg/dL"), ("hba1c", "42", "%"), ("ldl", "abc", "mg/dL"),
                             ("ldl", "nan", "mg/dL"), ("ldl", "100", "stones")]:
        with pytest.raises(labs.LabProblem):
            labs.read_number(test, text, unit)


# ---- what's shown, and when ------------------------------------------------------------
def test_extras_are_hidden_until_something_is_typed_in(home):
    dad = db.add_person("Dad")
    add_sittings(dad, 10, 135, days_ago(30))
    before = shown(dad)
    assert not EXTRAS & set(before)
    assert before["weather_vs_bp"]["status"] == "needs_setup"      # weather is always there
    data = load_person_data(dad)
    assert len(build_report(data, run_all_insights(data))["sections"]) == 8

    labs.save_report(dad, days_ago(10), {"uacr": ("45", "mg/g")})
    after = shown(dad)
    assert EXTRAS & set(after) == {"kidneys"}                      # only the one it's for
    assert "raised" in after["kidneys"]["headline"]["en"]
    assert "BP 135/81" in after["kidneys"]["chart"]["items"][0]["value"]["en"]


def test_heart_risk_says_what_is_missing_then_appears(home):
    dad = db.add_person("Dad")
    add_sittings(dad, 10, 135, days_ago(30))
    labs.save_report(dad, days_ago(10), {"total_chol": ("5.2", "mmol/L"), "hdl": ("1.2", "mmol/L")})
    waiting = shown(dad)["heart_risk"]
    assert waiting["status"] == "needs_setup" and "birth year" in waiting["hint"]["en"]
    assert waiting["setup_page"] == "labs"
    labs.save_report(dad, days_ago(10), {"creatinine": ("90", "µmol/L")})
    facts = {"heart_disease": False, "diabetes": False, "smoker": False, "statin": False}
    db.update_person(dad, birth_year=date.today().year - 65, sex="male", health_facts=facts)
    risk = shown(dad)["heart_risk"]
    assert risk["status"] == "ready" and "% chance" in risk["headline"]["en"]
    assert "5.2 mmol/L" in risk["detail"]["en"]                    # shown as typed

    db.update_person(dad, birth_year=date.today().year - 84)
    assert "30 to 79" in shown(dad)["heart_risk"]["headline"]["en"]
    db.update_person(dad, health_facts=dict(facts, heart_disease=True))
    assert "haven't had heart disease" in shown(dad)["heart_risk"]["headline"]["en"]


def test_before_and_after_a_medication_change(home):
    change = days_ago(60)
    dad = db.add_person("Dad", medications=[{"name": "Amlodipine 5 mg", "time": "", "start": change}])
    add_sittings(dad, 20, 145, days_ago(105))
    add_sittings(dad, 25, 131, days_ago(58))
    result = shown(dad)["med_change"]
    assert result["status"] == "ready" and result["tone"] == "good"
    assert "14 mmHg lower after starting Amlodipine" in result["headline"]["en"]
    # A date from before the first reading has nothing to compare with.
    db.update_person(dad, medications=[{"name": "Old one", "time": "", "start": "2001-01-01"}])
    assert "med_change" not in shown(dad)


def test_a_stopped_medication_no_longer_counts(home):
    dad = db.add_person("Dad", medications=[{"name": "Old one", "time": "08:00", "end": days_ago(10)}])
    add_sittings(dad, 15, 135, days_ago(29))
    sittings = load_person_data(dad)["sittings"]
    assert sittings["hours_since_dose"].iloc[0] == 0 and np.isnan(sittings["hours_since_dose"].iloc[-1])
    data = load_person_data(dad)
    assert build_report(data, run_all_insights(data))["medications"] == "None listed"


def test_heart_rate_and_blood_tests(home):
    dad = db.add_person("Dad", sex="male")
    labs.save_report(dad, days_ago(5), {"hemoglobin": ("108", "g/L"), "tsh": ("2", "mIU/L")})
    days = pd.date_range(end=pd.Timestamp(date.today()), periods=90)
    daily = pd.DataFrame({"resting_hr": [60.0] * 71 + [68.0] * 19}, index=days)
    readings = pd.DataFrame(columns=["ts", "systolic", "diastolic", "pulse", "tags"])
    data = make_data(db.get_person(dad), daily, readings, labs.load_labs(dad))
    result = {i["id"]: i for i in run_all_insights(data)}["hr_blood_tests"]
    assert result["headline"]["en"] == ("Resting heart rate was 8 bpm higher than usual around this test. "
                                        "Low hemoglobin can do that.")


def test_everything_typed_in_is_in_both_languages_and_in_the_report(home):
    dad = db.add_person("Dad", birth_year=date.today().year - 65, sex="male",
                        medications=[{"name": "Amlodipine 5 mg", "time": "08:00", "start": days_ago(60)}])
    db.update_person(dad, health_facts={"heart_disease": False, "diabetes": False, "smoker": True, "statin": True})
    add_sittings(dad, 50, 138, days_ago(105))
    everything = {"total_chol": "190", "ldl": "120", "hdl": "48", "triglycerides": "150", "lpa_nmol": "150",
                  "creatinine": "1.1", "uacr": "20", "hba1c": "5.8", "fasting_glucose": "105", "hemoglobin": "15",
                  "tsh": "9", "crp": "2"}
    for day, change in [(days_ago(100), 1), (days_ago(9), 1.3)]:
        labs.save_report(dad, day, {test: ("{:.2f}".format(float(text) * change), labs.standard_unit(test))
                                    for test, text in everything.items()})
    payload = build_payload(dad)
    assert EXTRAS <= {i["id"] for i in payload["insights"] if i["status"] == "ready"}
    problems = []
    find_missing_translations(payload, "payload", problems)
    assert problems == []
    titles = [section["title"] for section in payload["report"]["sections"]]
    assert titles[8:] == ["9. Test results", "10. Medication dates", "11. What these show"]
    assert len(payload["report"]["sections"][6]["table"]["rows"]) == 15   # the fixed part doesn't change
    assert make_pdf(payload["report"]) == make_pdf(build_payload(dad)["report"])


# ---- the pages -------------------------------------------------------------------------
def test_labs_page(home):
    client = TestClient(create_app(watch_inboxes=False))
    dad = db.add_person("Dad", publish_passphrase="correct horse battery staple")
    page = "/p/{}/labs".format(dad)
    assert client.get(page).status_code == 200

    # One wrong number: nothing is saved, and what was typed is still there.
    wrong = client.post(page, data={"day": "2026-03-01", "value_ldl": "120", "unit_ldl": "mg/dL",
                                    "value_hba1c": "560", "unit_hba1c": "%"})
    assert "HbA1c: 560 %" in wrong.text and 'value="120"' in wrong.text and 'value="2026-03-01"' in wrong.text
    assert len(labs.load_labs(dad)) == 0
    for form in [{"day": "2026-03-01"}, {"day": "", "value_ldl": "120", "unit_ldl": "mg/dL"},
                 {"day": "2999-01-01", "value_ldl": "120", "unit_ldl": "mg/dL"}]:
        assert 'role="alert"' in client.post(page, data=form).text

    for value in ["3.1", "2.6"]:   # the second one corrects the first
        response = client.post(page, data={"day": "2026-03-01", "value_ldl": value, "unit_ldl": "mmol/L"},
                               follow_redirects=False)
        assert response.status_code == 303
    text = client.get(page).text
    assert "2.6 mmol/L" in text and "3.1 mmol/L" not in text
    assert "<option selected>mmol/L</option>" in text              # the unit used last time

    client.post("/p/{}/health-facts".format(dad), data={"diabetes": "no", "smoker": "yes", "statin": ""})
    assert db.get_person(dad)["health_facts"] == {"diabetes": False, "smoker": True}

    mom = db.add_person("Mom")
    result = int(labs.load_labs(dad)["id"].iloc[0])
    client.post("/p/{}/labs/{}/delete".format(mom, result))        # not hers
    assert len(labs.load_labs(dad)) == 1
    client.post("/p/{}/labs/{}/delete".format(dad, result))
    assert len(labs.load_labs(dad)) == 0


def test_medication_dates_and_city_in_profile(home, monkeypatch):
    client = TestClient(create_app(watch_inboxes=False))
    dad = db.add_person("Dad")
    page = "/p/{}/profile".format(dad)
    form = {"name": "Dad", "med_name": ["A", "B"], "med_time": ["08:00", ""], "med_start": ["2026-01-01", "2026-02-01"],
            "med_end": ["", "2026-01-01"], "city": "Springfield, Illinois"}
    places = {"results": [{"name": "Springfield", "admin1": "Missouri", "country": "United States",
                           "latitude": 37.21533, "longitude": -93.29824},
                          {"name": "Springfield", "admin1": "Illinois", "country": "United States",
                           "latitude": 39.80172, "longitude": -89.64371}]}
    monkeypatch.setattr(weather.httpx, "get", lambda address, **_: httpx.Response(
        200, json=places, request=httpx.Request("GET", address)))
    text = client.post(page, data=form).text
    person = db.get_person(dad)
    assert person["medications"] == [{"name": "A", "time": "08:00", "start": "2026-01-01"},
                                     {"name": "B", "time": "", "start": "2026-02-01"}]
    assert "B can&#39;t stop before it starts" in text
    assert weather.find_city("springfield, IL")["latitude"] == 39.8
    assert weather.find_city("Springfield, MO, USA")["latitude"] == 37.2
    assert (person["city"], person["latitude"]) == ("Springfield, Illinois, United States", 39.8)

    def offline(*_, **__):
        raise httpx.ConnectError("no internet")
    monkeypatch.setattr(weather.httpx, "get", offline)
    text = client.post(page, data=dict(form, city="Paris")).text
    assert "reach the weather service" in text
    assert db.get_person(dad)["city"].startswith("Springfield")    # keeps the old one
    client.post(page, data=dict(form, city=""))
    assert db.get_person(dad)["city"] is None and db.get_person(dad)["latitude"] is None


# ---- weather ---------------------------------------------------------------------------
def test_weather_is_collected_and_compared(home, monkeypatch):
    dad = db.add_person("Dad")
    start = date.today() - timedelta(days=90)
    for number in range(45):                    # colder days (every other sitting) are 8 mmHg higher
        day = start + timedelta(days=number * 2)
        add_reading_by_hand(dad, pd.Timestamp(day) + pd.Timedelta(hours=8), 138 - 8 * (number % 2) + number % 3, 80)
    asked = []

    def fake_service(address, params, timeout):
        asked.append(params)
        days = [d.date() for d in pd.date_range(params["start_date"], params["end_date"])]
        temperatures = [None if d > date.today() - timedelta(days=4) else 2.0 + 16 * ((d - start).days // 2 % 2) + d.day / 10
                        for d in days]          # the newest days aren't ready yet
        return httpx.Response(200, request=httpx.Request("GET", address), json={
            "daily": {"time": [d.isoformat() for d in days], "temperature_2m_mean": temperatures}})

    monkeypatch.setattr(weather.httpx, "get", fake_service)
    changed = []
    weather.check_everyone(changed.append)
    assert asked == []                          # no city: nothing is sent
    weather.set_city(dad, {"city": "Boston", "latitude": 42.4, "longitude": -71.1})
    weather.check_everyone(changed.append)
    weather.check_everyone(changed.append)
    assert changed == [dad]                     # only the first batch is worth republishing for
    assert set(asked[0]) == {"latitude", "longitude", "start_date", "end_date", "daily", "timezone"}
    assert asked[0]["start_date"] == start.isoformat() and asked[1]["start_date"] > asked[0]["start_date"]

    result = shown(dad)["weather_vs_bp"]
    assert result["status"] == "ready" and result["confidence"] == "clear"
    assert "8 mmHg higher" in result["headline"]["en"] and "°F" in result["headline"]["en"]
    assert "°C" in result["headline"]["zh"]
    db.delete_person(dad)
    assert db.query_value("SELECT count(*) FROM weather") == 0
