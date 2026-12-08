import pandas as pd
from fastapi.testclient import TestClient

from healthdash import db
from healthdash.analysis import make_data
from healthdash.goals import all_goal_results, day_by_day, goals_from_form, streaks
from healthdash.importer import import_file
from healthdash.web.app import create_app

NO_READINGS = pd.DataFrame(columns=["ts", "systolic", "diastolic", "pulse", "tags"])


def make_days(steps, sleep_min=None, worn=None):
    days = pd.date_range("2026-03-01", periods=len(steps), freq="D")
    daily = pd.DataFrame({"steps": steps, "sleep_min": sleep_min or [None] * len(steps),
                          "hr_mean": [70 if w else None for w in (worn or [True] * len(steps))]}, index=days)
    return make_data({"medications": [], "goals": None}, daily, NO_READINGS)


def test_counts_hits_and_skips_days_without_data():
    # 8000 hit, 5000 miss, (not worn, no data), 9000 hit, today 3000 (still in progress)
    data = make_days([8000, 5000, None, 9000, 3000], worn=[True, True, False, True, True])
    days = day_by_day(data, {"type": "steps", "target": 7000})
    assert [d["status"] for d in days] == ["hit", "missed", "none", "hit", "in progress"]
    result = [g for g in all_goal_results(data) if g["type"] == "steps"][0]
    week = result["windows"]["7"]
    assert week["hit"] == 2 and week["counted"] == 3 and week["percent"] == 67 and week["no_data"] == 1


def test_sleep_rounds_to_the_minute_it_shows():
    data = make_days([8000, 8000], sleep_min=[419.6, 300])
    days = day_by_day(data, {"type": "sleep", "target": 7})
    assert days[0]["status"] == "hit" and days[0]["text"] == {"en": "7h 00m", "zh": "7小时00分"}
    assert days[1]["status"] == "missed"


def test_streaks_skip_missing_days():
    # best run: 3 hits; current run: hit, (no data, skipped), hit = 2; "in progress" doesn't end it
    days = [{"status": s} for s in ["hit", "hit", "hit", "missed", "hit", "none", "hit", "in progress"]]
    assert streaks(days) == (2, 3)


def test_edit_form_and_reset():
    form = {"on_steps": "1", "target_steps": "9,000", "on_bp": "1", "target_bp": "135", "target_bottom_bp": "85",
            "target_sleep": "8"}   # sleep not ticked -> not tracked
    assert goals_from_form(form) == [{"type": "steps", "target": 9000},
                                     {"type": "bp", "target": 135, "target_bottom": 85}]


def test_goals_page_saves_and_dashboard_uses_them(home, export_zip):
    dad = db.add_person("Dad")
    import_file(dad, export_zip)
    client = TestClient(create_app(watch_inboxes=False))
    assert client.get("/p/" + str(dad) + "/goals").status_code == 200
    client.post("/p/" + str(dad) + "/goals", data={"on_steps": "1", "target_steps": "12000"})
    goals = client.get("/p/" + str(dad) + "/payload.json").json()["goals"]
    assert [g["goal"]["en"] for g in goals] == ["12,000 steps or more a day"]
    client.post("/p/" + str(dad) + "/goals", data={"reset": "1"})
    assert len(client.get("/p/" + str(dad) + "/payload.json").json()["goals"]) == 4
