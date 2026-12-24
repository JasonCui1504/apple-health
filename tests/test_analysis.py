import json

import numpy as np
import pandas as pd

from healthdash import db
from healthdash.analysis import (adjust_for_many_tests, bp_category, compare_groups, group_into_sittings,
                                 load_person_data, make_data)
from healthdash.importer import import_file
from healthdash.insights import INSIGHTS, run_all_insights
from healthdash.payload import build_payload
from healthdash.report import build_report, make_pdf


def test_blood_pressure_categories():
    assert bp_category(118, 76)[0] == "Normal"
    assert bp_category(125, 78)[0] == "Elevated"
    assert bp_category(125, 82)[0] == "Stage 1 high"
    assert bp_category(142, 85)[0] == "Stage 2 high"
    assert bp_category(185, 100)[0] == "Severe range"


def test_compare_finds_real_differences_but_not_noise():
    rng = np.random.default_rng(0)
    real = compare_groups(rng.normal(140, 5, 40), rng.normal(130, 5, 40))
    assert real["low"] > 5 and real["p"] < 0.001
    noise = compare_groups(rng.normal(130, 5, 10), rng.normal(130, 5, 10))
    assert noise["low"] < 0 < noise["high"]


def test_many_tests_adjustment():
    adjusted = adjust_for_many_tests([0.01, 0.04, 0.03, 0.5])
    assert all(p <= 1 for p in adjusted) and adjusted[0] <= adjusted[1]


def test_readings_minutes_apart_are_one_sitting():
    readings = pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-01 07:00", "2026-01-01 07:01", "2026-01-01 19:00"]),
        "systolic": [130, 134, 120], "diastolic": [80, 84, 78], "pulse": [60, 62, 64],
        "tags": ["[]", '["coffee"]', "[]"]})
    sittings = group_into_sittings(readings, pd.DataFrame(), {})
    assert len(sittings) == 2
    assert sittings.iloc[0]["systolic"] == 132 and sittings.iloc[0]["tags"] == ["coffee"]
    assert list(sittings["period"]) == ["morning", "evening"]


def test_every_insight_copes_with_no_data():
    no_readings = pd.DataFrame(columns=["ts", "systolic", "diastolic", "pulse", "tags"])
    data = make_data({"medications": []}, pd.DataFrame(), no_readings)
    results = run_all_insights(data)
    assert len(results) == len([i for i in INSIGHTS if i["category"] not in ["checks", "records"]])   # the extras are hidden
    for result in results:
        assert result["status"] in ["collecting", "needs_setup"]
    # The report still has every section, with dashes where data is missing.
    report = build_report(data, results)
    assert len(report["sections"]) == 8
    assert make_pdf(report).startswith(b"%PDF")


def test_insights_unlock_with_data(home, export_zip):
    dad = db.add_person("Dad", medications=[{"name": "X", "time": "08:00"}])
    import_file(dad, export_zip)
    payload = build_payload(dad)
    json.dumps(payload)   # must be plain JSON
    ready = set()
    for insight in payload["insights"]:
        if insight["status"] == "ready":
            ready.add(insight["id"])
    assert {"bp_status", "rhr_trend", "sleep_consistency", "sleep_vs_bp"} <= ready
    assert payload["cards"][0]["value"] != "–"


def test_report_has_fixed_sections_and_identical_pdf(home, export_zip):
    dad = db.add_person("Dad", birth_year=1961, medications=[{"name": "Amlodipine 5 mg", "time": "08:00"}])
    import_file(dad, export_zip)
    data = load_person_data(dad)
    report = build_report(data, run_all_insights(data))
    titles = [section["title"] for section in report["sections"]]
    assert titles[0] == "1. Home blood pressure" and len(titles) == 8
    assert len(report["sections"][0]["table"]["rows"]) == 8   # the same 8 rows every time
    assert len(report["sections"][5]["table"]["rows"]) == 6   # 6 months, every time
    assert len(report["sections"][6]["table"]["rows"]) == 15  # every blood pressure and heart analysis

    # Same data -> byte-for-byte the same PDF, even when built again from scratch.
    first = make_pdf(report)
    data_again = load_person_data(dad)
    second = make_pdf(build_report(data_again, run_all_insights(data_again)))
    assert first == second
