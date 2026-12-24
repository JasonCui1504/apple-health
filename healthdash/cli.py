"""
Command line:  healthdash serve | import | publish | people | demo

    healthdash serve                      start the dashboard (what `make run` does)
    healthdash import Dad ~/export.zip    import a file without the dashboard
    healthdash publish                    build the encrypted website folder
    healthdash people                     list people
    healthdash demo                       make a demo folder with made-up Dad and Mom data
"""

import argparse
import math
import os
import random
import sys
import threading
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path

from healthdash import config, db


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="healthdash", description="Apple Health + blood pressure dashboard")
    parser.add_argument("--home", help="data folder (default ~/HealthDash)")
    commands = parser.add_subparsers(dest="command")

    serve = commands.add_parser("serve", help="run the dashboard (default)")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-browser", action="store_true")
    serve.add_argument("--no-watch", action="store_true", help="don't watch inbox folders")

    import_command = commands.add_parser("import", help="import a file for a person (stop the dashboard first)")
    import_command.add_argument("person")
    import_command.add_argument("file")

    commands.add_parser("publish", help="build the encrypted website folder")
    commands.add_parser("people", help="list people")

    demo = commands.add_parser("demo", help="create a demo data folder with made-up Dad and Mom")
    demo.add_argument("--days", type=int, default=180)

    args = parser.parse_args(arguments)
    if args.home:
        os.environ["HEALTHDASH_HOME"] = str(Path(args.home).expanduser().resolve())
    command = args.command or "serve"

    if command == "demo":
        if not args.home:
            os.environ["HEALTHDASH_HOME"] = str(Path("demo_home").resolve())
        print(make_demo(days=args.days))
        print("Demo data is in " + os.environ["HEALTHDASH_HOME"] + ". Run: make demo-run")
        return

    try:
        db.open_database()
    except Exception as error:   # usually: the dashboard already has it open
        sys.exit("Couldn't open the database (" + str(error) + "). Is the dashboard already running?")

    if command == "serve":
        serve_dashboard(args.port, open_browser=not args.no_browser, watch_inboxes=not args.no_watch)
    elif command == "import":
        import_from_command_line(args.person, args.file)
    elif command == "publish":
        from healthdash.publish import build_site
        print(build_site())
    elif command == "people":
        for person in db.get_people():
            print(str(person["id"]).rjust(3) + "  " + person["name"])


def serve_dashboard(port, open_browser=True, watch_inboxes=True):
    import uvicorn

    from healthdash.web.app import create_app

    app = create_app(watch_inboxes=watch_inboxes)
    address = "http://127.0.0.1:" + str(port)
    print("HealthDash running at " + address + "  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.2, webbrowser.open, args=[address]).start()
    # 127.0.0.1 = this Mac only. Never reachable from other machines.
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def import_from_command_line(name, file):
    from healthdash.importer import import_file
    from healthdash.ingest.apple_export import ImportProblem

    person = db.get_person_by_name(name)
    if person is None:
        person_id = db.add_person(name)
    else:
        person_id = person["id"]

    def show_progress(fraction, message):
        print("\r{:5.1f}%  {:<40}".format(fraction * 100, message), end="", flush=True)

    try:
        summary = import_file(person_id, Path(file), progress=show_progress)
    except ImportProblem as problem:
        sys.exit("\nImport failed: " + str(problem))
    print("\nDone: " + str(summary))


def make_demo(days=180):
    """Made-up Dad (6 months, ~3 blood pressure sittings a week) and Mom (3 weeks, a few readings)."""
    from healthdash.importer import import_file
    from healthdash.ingest.blood_pressure import add_reading_by_hand
    from healthdash.metrics import rebuild_daily
    from healthdash.synth import generate

    home = config.home()
    for name in ["health.duckdb", "health.duckdb.wal"]:
        (home / name).unlink(missing_ok=True)
    db.open_database()
    end = date.today()

    dad = db.add_person("Dad", birth_year=end.year - 65, sex="male",
                        medications=[{"name": "Amlodipine 5 mg", "time": "08:00",
                                      "start": (end - timedelta(days=90)).isoformat()}],
                        publish_passphrase="demo-dad-passphrase-only")
    dad_file = home / "dad_export.zip"
    generate(dad_file, days=days, end=end, seed=11, bp_per_week=3.2, owner="Dad")
    import_file(dad, dad_file)

    # A few hand-typed, tagged afternoon readings.
    rng = random.Random(3)
    for _ in range(14):
        day = end - timedelta(days=rng.randint(1, days - 1))
        tags = rng.choice([["coffee"], ["stress"], ["coffee", "stress"], ["meds"], []])
        systolic = 136 + rng.randint(-5, 5)
        if "coffee" in tags:
            systolic = systolic + 5
        if "stress" in tags:
            systolic = systolic + 6
        when = datetime.combine(day, datetime.min.time()) + timedelta(hours=13, minutes=rng.randint(0, 50))
        add_reading_by_hand(dad, when, systolic, 84 + rng.randint(-4, 4), 70 + rng.randint(-5, 5), tags)
    rebuild_daily(dad)
    add_demo_records(dad, end, days)

    mom = db.add_person("Mom")
    mom_file = home / "mom_export.zip"
    generate(mom_file, days=24, end=end, seed=5, owner="Mom", with_bp=False)
    import_file(mom, mom_file)
    mom_readings = [(124, 79), (118, 76), (127, 81), (121, 77), (119, 75)]
    for number, (systolic, diastolic) in enumerate(mom_readings):
        when = datetime.combine(end - timedelta(days=2 + number * 4), datetime.min.time()) + timedelta(hours=8)
        tags = ["coffee"] if number % 2 else []
        add_reading_by_hand(mom, when, systolic, diastolic, 66, tags)
    rebuild_daily(mom)

    dad_file.unlink(missing_ok=True)
    mom_file.unlink(missing_ok=True)
    db.close_database()
    return {"people": ["Dad", "Mom"], "home": str(home)}


def add_demo_records(person_id, end, days):
    """Made-up blood tests, standing-up checks, Watch alerts, visit and weather (so the demo never goes online)."""
    import pandas as pd

    from healthdash import labs, standing

    db.update_person(person_id, health_facts={"heart_disease": False, "diabetes": False, "smoker": False, "statin": False})
    older = {"total_chol": "221", "ldl": "148", "hdl": "44", "triglycerides": "165", "creatinine": "1.02",
             "uacr": "24", "hba1c": "6.1"}
    newer = {"total_chol": "192", "ldl": "104", "hdl": "47", "triglycerides": "140", "creatinine": "1.05",
             "uacr": "18", "hba1c": "5.6", "hemoglobin": "14.6", "tsh": "2.1", "crp": "1.4", "lpa_nmol": "38"}
    for days_ago, numbers in [(max(days - 20, 30), older), (12, newer)]:
        labs.save_report(person_id, end - timedelta(days=days_ago),
                         {test: (text, labs.standard_unit(test)) for test, text in numbers.items()})
    for days_ago, sitting, one, three, dizzy in [(75, [136, 84, 66], [130, 82, 72], [131, 83, 71], False),
                                                 (6, [134, 82, 65], [112, 74, 78], [121, 78, 74], True)]:
        when = datetime.combine(end - timedelta(days=days_ago), datetime.min.time()) + timedelta(hours=9)
        standing.save_check(person_id, when, sitting, one, three, dizzy)
    for name, days_ago in [("IrregularHeartRhythmEvent", 40), ("IrregularHeartRhythmEvent", 9), ("HighHeartRateEvent", 70)]:
        when = datetime.combine(end - timedelta(days=days_ago), datetime.min.time()) + timedelta(hours=14)
        db.execute("INSERT INTO events (person_id, type, start_ts, end_ts, source) VALUES (?, ?, ?, ?, ?)",
                   [person_id, name, when, when, "Dad's Apple Watch"])
    db.update_person(person_id, visit={
        "last": (end - timedelta(days=95)).isoformat(), "next": (end + timedelta(days=7)).isoformat(),
        "missed": {"Amlodipine 5 mg": 1}, "missed_on": end.isoformat(),
        "questions": ["Should I worry about feeling dizzy when I stand up?", "Do I need a heart monitor for the Watch alerts?"]})
    rng = random.Random(8)
    rows = []
    for number in range(days + 1):
        day = end - timedelta(days=number)
        season = math.cos((day.timetuple().tm_yday - 20) / 365 * 2 * math.pi)   # coldest around January 20
        rows.append({"person_id": person_id, "day": pd.Timestamp(day), "temp_c": round(11 - 12 * season + rng.gauss(0, 3), 1)})
    db.insert_new_rows("weather", pd.DataFrame(rows), ["person_id", "day", "temp_c"], ["person_id", "day"])


if __name__ == "__main__":
    main()
