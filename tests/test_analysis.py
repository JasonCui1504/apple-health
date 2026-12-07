import json

import numpy as np
import pandas as pd

from healthdash.analysis import Context, bh_adjust, bp_category, build_sessions, compare
from healthdash.importer import import_file
from healthdash.insights import REGISTRY, run_all
from healthdash.metrics import load_bp, load_daily
from healthdash.payload import build


def test_bp_categories():
    assert bp_category(118, 76)[0] == "Normal"
    assert bp_category(125, 78)[0] == "Elevated"
    assert bp_category(125, 82)[0] == "Stage 1 high"
    assert bp_category(142, 85)[0] == "Stage 2 high"
    assert bp_category(185, 100)[0] == "Severe range"


def test_compare_finds_real_difference_and_not_noise():
    rng = np.random.default_rng(0)
    real = compare(rng.normal(140, 5, 40), rng.normal(130, 5, 40))
    assert real["lo"] > 5 and real["p"] < 0.001
    noise = compare(rng.normal(130, 5, 10), rng.normal(130, 5, 10))
    assert noise["lo"] < 0 < noise["hi"]


def test_bh_adjust_monotone():
    q = bh_adjust([0.01, 0.04, 0.03, 0.5])
    assert all(a <= 1 for a in q) and q[0] <= q[1]


def test_sessions_group_readings_minutes_apart():
    r = pd.DataFrame({"ts": pd.to_datetime(["2026-01-01 07:00", "2026-01-01 07:01", "2026-01-01 19:00"]),
                      "systolic": [130, 134, 120], "diastolic": [80, 84, 78], "pulse": [60, 62, 64],
                      "tags": ["[]", '["coffee"]', "[]"]})
    s = build_sessions(r, pd.DataFrame(), {})
    assert len(s) == 2 and s.iloc[0]["systolic"] == 132 and s.iloc[0]["tags"] == ["coffee"]
    assert list(s["period"]) == ["morning", "evening"]


def test_every_insight_handles_empty_data():
    ctx = Context({"medications": []}, pd.DataFrame(), pd.DataFrame(columns=["ts", "systolic", "diastolic", "pulse", "tags"]))
    out = run_all(ctx)
    assert len(out) == len(REGISTRY)
    assert all(i["status"] in ("collecting", "needs_setup") for i in out)


def test_insights_unlock_with_data_and_payload_is_json(store, export_zip):
    pid = store.add_person("Dad", medications=[{"name": "X", "time": "08:00"}])
    import_file(store, pid, export_zip)
    payload = build(store, pid)
    json.dumps(payload)  # must be plain JSON
    ready = {i["id"] for i in payload["insights"] if i["status"] == "ready"}
    assert {"bp_status", "rhr_trend", "sleep_consistency", "sleep_vs_bp"} <= ready
    assert payload["cards"][0]["value"] != "–"
    assert payload["report"]["bp30"]["n"] > 0
