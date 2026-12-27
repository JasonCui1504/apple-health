"""
The local dashboard website (http://127.0.0.1:8765).

It only listens on 127.0.0.1, which means "this Mac only": nothing else on the
network or the internet can reach it.

How it's laid out: each web address (like /p/1/data) has one function below that
answers it. The list called ROUTES at the bottom connects addresses to functions.
A function gets what was typed into a form as ordinary arguments; `Form("")` just
means "this comes from a form field, and is empty if left blank".
"""

import glob
import json
import os
import shlex
import subprocess
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from itertools import zip_longest
from pathlib import Path
from urllib.parse import quote_plus

import pandas as pd

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from healthdash import config, db, labs, phone, publish, settings, standing, visit, weather
from healthdash.analysis import load_person_data
from healthdash.goals import edit_page_rows, goals_from_form
from healthdash.importer import FILE_TYPES, JOBS, start_import_in_background, start_inbox_watcher
from healthdash.ingest import blood_pressure
from healthdash.ingest.apple_export import ImportProblem
from healthdash.insights import run_all_insights
from healthdash.metrics import load_readings, rebuild_daily
from healthdash.payload import build_payload
from healthdash.report import make_pdf

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")


def english(text):
    """
    The pages on this Mac (Data, Profile, Goals, Publish) are in English.
    Text that comes in both languages is a dictionary {"en": ..., "zh": ...}; this picks the English.
    Used in templates as {{ something|english }}.
    """
    if isinstance(text, dict):
        return text.get("en", "")
    return text


templates.env.filters["english"] = english


def static_version():
    """
    A number that changes whenever a file in web/static changes. It's added to the addresses of
    the styling and scripts (style.css?v=...), so after an update the browser can't keep using old ones.
    """
    return max(int(file.stat().st_mtime) for file in (HERE / "static").iterdir())


templates.env.globals["static_version"] = static_version

# What happened the last few times we published (shown on the Publish page).
PUBLISH_LOG = []


# ---------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------
def person_or_404(person_id):
    person = db.get_person(person_id)
    if person is None:
        raise HTTPException(404, "No such person")
    return person


def show_page(request, template_name, **values):
    """Fill in an HTML template from web/templates/ and send it."""
    values.setdefault("people", db.get_people())
    values.setdefault("site_changes", site_changes())
    return templates.TemplateResponse(request, template_name, values)


def go_to(address):
    """Send the browser on to another page (after a form is submitted)."""
    return RedirectResponse(address, 303)


def for_address(text):
    """Make text safe to put in a web address ('Saved!' -> 'Saved%21')."""
    return quote_plus(text)


def payload_for_page(payload):
    """The dashboard data, made safe to put inside the page's HTML."""
    return json.dumps(payload).replace("</", "<\\/")


def after_data_changes(person_id):
    """
    Called after every import, new reading, or other change: republish if that's switched on.
    It doesn't publish right away: it waits until nothing has changed for a few seconds (so
    a burst of changes publishes once), and it does it in the background so pages stay fast.
    """
    if settings.load()["auto_publish"]:
        AUTO_PUBLISH["last_change"] = time.time()
        AUTO_PUBLISH["wanted"].set()


# Automatic publishing: one background helper that waits for changes, then publishes.
AUTO_PUBLISH = {"wanted": threading.Event(), "last_change": 0.0, "waiting": False, "started": False}
QUIET_SECONDS = 20                 # wait until nothing has changed for this long
PUBLISHING = threading.Lock()      # only one build at a time (manual or automatic)
VERCEL_COMMAND = "vercel deploy --prod --yes"


def start_auto_publisher():
    if not AUTO_PUBLISH["started"]:
        AUTO_PUBLISH["started"] = True
        threading.Thread(target=auto_publish_forever, daemon=True).start()


def auto_publish_forever():
    while True:
        AUTO_PUBLISH["wanted"].wait()
        AUTO_PUBLISH["waiting"] = True
        while time.time() - AUTO_PUBLISH["last_change"] < QUIET_SECONDS:
            time.sleep(1)
        AUTO_PUBLISH["wanted"].clear()   # a change from now on means "publish again afterwards"
        AUTO_PUBLISH["waiting"] = False
        try:
            publish_and_deploy(automatic=True)
        except Exception as error:   # keep the helper alive whatever happens
            print("Automatic publish failed:", error, flush=True)


def deploy_command():
    """
    The command that uploads the site. If none is set but the site folder has been linked to
    Vercel (`vercel link`), it's the usual Vercel one, so linking is all it takes.
    """
    command = settings.load()["deploy_command"]
    if not command and (config.site_dir() / ".vercel").is_dir():
        command = VERCEL_COMMAND
    return command


def path_for_commands():
    """
    When HealthDash runs in the background (at login, or from the Dock app), macOS gives it a
    bare list of places to look for programs, without Homebrew, npm or nvm. Add the usual
    places, and the ones your own Terminal uses, so a plain `vercel ...` is found.
    """
    home = Path.home()
    places = os.environ.get("PATH", "").split(os.pathsep)
    extra = ["/opt/homebrew/bin", "/usr/local/bin", str(home / ".npm-global/bin"), str(home / ".volta/bin"),
             str(home / ".local/bin"), str(home / "Library/pnpm"), str(home / ".bun/bin")]
    extra += sorted(glob.glob(str(home / ".nvm/versions/node/*/bin")), reverse=True)
    extra += terminal_path()
    for place in extra:
        if place and place not in places:
            places.append(place)
    return os.pathsep.join(places)


TERMINAL_PATH = []


def terminal_path():
    """The places your Terminal looks for programs (asked once, from your login shell)."""
    if not TERMINAL_PATH:
        shell = os.environ.get("SHELL") or "/bin/zsh"
        try:
            finished = subprocess.run([shell, "-ilc", "echo HEALTHDASH-PATH:$PATH:END"], capture_output=True,
                                      text=True, timeout=15, stdin=subprocess.DEVNULL)
            found = finished.stdout.split("HEALTHDASH-PATH:")[1].split(":END")[0]
            TERMINAL_PATH.extend(found.split(os.pathsep))
        except (OSError, IndexError, subprocess.TimeoutExpired):
            TERMINAL_PATH.append("")   # couldn't ask; don't try again
    return TERMINAL_PATH


# What publishing is doing right now, for the progress sign on the Publish page.
# stage: None (nothing), "building" or "deploying".
PROGRESS = {"stage": None, "started": 0.0}


def publish_and_deploy(deploy=True, automatic=False):
    with PUBLISHING:
        PROGRESS.update(stage="building", started=time.time())
        try:
            return build_then_deploy(deploy, automatic)
        except Exception as error:   # show it on the page, not only in the log
            PUBLISH_LOG.append({"published": [], "skipped": [], "automatic": automatic,
                                "at": datetime.now().strftime("%b %-d, %-I:%M %p"),
                                "deploy": {"ok": False, "output": "Couldn't build the website: " + str(error)}})
            raise
        finally:
            PROGRESS["stage"] = None


def build_then_deploy(deploy, automatic):
    fingerprint = publish.website_fingerprint()   # taken first: a change during the build counts as new
    result = publish.build_site()
    result["deploy"] = None
    result["automatic"] = automatic
    command = deploy_command()
    if deploy and command:
        PROGRESS["stage"] = "deploying"
        try:
            environment = dict(os.environ, PATH=path_for_commands())
            finished = subprocess.run(shlex.split(command), cwd=result["out"], capture_output=True,
                                      text=True, timeout=600, env=environment)
            output = (finished.stdout + finished.stderr)[-3000:]
            result["deploy"] = {"ok": finished.returncode == 0, "output": output}
        except FileNotFoundError:
            program = shlex.split(command)[0]
            result["deploy"] = {"ok": False, "output": (
                "Couldn't find the program '" + program + "'. In Terminal, run:  which " + program + "\n"
                "then put the full path it prints at the start of the deploy command, for example:\n"
                "  /opt/homebrew/bin/" + program + " deploy --prod --yes")}
        except (OSError, subprocess.TimeoutExpired) as error:
            result["deploy"] = {"ok": False, "output": str(error)}
    if result["deploy"] is None or result["deploy"]["ok"]:
        publish.remember_deployed(fingerprint)
    result["at"] = datetime.now().strftime("%b %-d, %-I:%M %p")
    PUBLISH_LOG.append(result)
    del PUBLISH_LOG[:-20]
    deployed = "no deploy command" if result["deploy"] is None else ("deployed" if result["deploy"]["ok"] else "DEPLOY FAILED")
    print(result["at"], "Published", ", ".join(result["published"]) or "nobody", "-", deployed, flush=True)
    return result


# ---------------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------------
def home_page(request: Request):
    overview = []
    for person in db.get_people():
        payload = build_payload(person["id"])
        overview.append({"person": person, "cards": payload["cards"][:2], "asof": payload["asof"],
                         "has_data": payload["has_data"]})
    return show_page(request, "people.html", overview=overview)


def add_person(name: str = Form(...)):
    name = name.strip()[:60]
    if not name:
        return go_to("/")
    person_id = db.add_person(name)
    return go_to("/p/" + str(person_id) + "/data?welcome=1")


# ---------------------------------------------------------------------------------
# Dashboard and doctor's report
# ---------------------------------------------------------------------------------
def dashboard_page(request: Request, person_id: int):
    person = person_or_404(person_id)
    payload = build_payload(person_id)
    return show_page(request, "dashboard.html", person=person, payload_json=payload_for_page(payload),
                     active="dashboard")


def payload_json(person_id: int):
    person_or_404(person_id)
    return JSONResponse(build_payload(person_id))


def report_pdf(person_id: int):
    return send_pdf(person_id, "health-report-", only_summary=False)


def summary_pdf(person_id: int):
    return send_pdf(person_id, "visit-summary-", only_summary=True)


def send_pdf(person_id, name, only_summary):
    person = person_or_404(person_id)
    data = load_person_data(person_id)
    report = visit.full_report(data, run_all_insights(data))
    filename = name + person["name"].lower().replace(" ", "-") + ".pdf"
    safe_filename = "".join(c for c in filename if c.isalnum() or c in "-.") or "health-report.pdf"
    return Response(make_pdf(report, only_summary), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="' + safe_filename + '"'})


# ---------------------------------------------------------------------------------
# Adding data
# ---------------------------------------------------------------------------------
def data_page(request: Request, person_id: int, job: str = "", error: str = "", added: str = "",
              welcome: int = 0):
    return draw_data_page(request, person_id, job, error, added, welcome)


def draw_data_page(request, person_id, job="", error="", added="", welcome=0, typed=None):
    """`typed` is what was in the standing-up form when something was wrong with it."""
    person = person_or_404(person_id)
    readings = load_readings(person_id).sort_values("ts", ascending=False)
    rows = []
    for reading in readings.head(200).to_dict("records"):
        pulse = None
        if not pd.isna(reading["pulse"]):   # isna = "is missing"
            pulse = round(reading["pulse"])
        note = ""
        if isinstance(reading["note"], str):
            note = reading["note"]
        rows.append({
            "id": int(reading["id"]), "ts": reading["ts"],
            "sys": round(reading["systolic"]), "dia": round(reading["diastolic"]),
            "pulse": pulse,
            "tags": json.loads(reading["tags"] or "[]"),
            "note": note,
            "source": reading["source"] or "",
        })
    uploads = db.query("SELECT * FROM uploads WHERE person_id = ? ORDER BY uploaded_at DESC LIMIT 15",
                       [person_id]).to_dict("records")
    for upload_row in uploads:
        upload_row["summary"] = json.loads(upload_row["summary"] or "{}")
    return show_page(request, "data.html", person=person, readings=rows, total=len(readings),
                     uploads=uploads, tags=blood_pressure.TAGS, job=JOBS.get(job), error=error,
                     added=added, welcome=welcome, checks=standing.load_checks(person_id)[::-1], typed=typed or {},
                     now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
                     active="data")


async def upload(person_id: int, file: UploadFile = File(...)):
    person_or_404(person_id)
    data_address = "/p/" + str(person_id) + "/data"
    extension = Path(file.filename or "upload").suffix.lower()
    if extension not in FILE_TYPES:
        return go_to(data_address + "?error=" + for_address("Upload the export.zip from the Health app, or a .csv"))

    # Save the upload to a temporary file, 1 MB at a time (exports can be huge).
    handle, temporary_path = tempfile.mkstemp(suffix=extension, dir=config.uploads_dir())
    with open(handle, "wb") as saved:
        chunk = await file.read(1024 * 1024)
        while chunk:
            saved.write(chunk)
            chunk = await file.read(1024 * 1024)

    job_id = start_import_in_background(person_id, temporary_path, file.filename or "upload",
                                        when_done=after_data_changes)
    return go_to(data_address + "?job=" + job_id)


def job_status(job_id: str):
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404)
    return {"status": job["status"], "progress": job["progress"], "message": job["message"],
            "summary": job["summary"]}


def add_reading(person_id: int, when: str = Form(...), systolic: float = Form(...),
                diastolic: float = Form(...), pulse: str = Form(""), note: str = Form(""),
                tags: list[str] = Form(default=[])):
    person_or_404(person_id)
    data_address = "/p/" + str(person_id) + "/data"
    try:
        pulse_number = float(pulse) if pulse.strip() else None
        added = blood_pressure.add_reading_by_hand(person_id, datetime.fromisoformat(when), systolic,
                                                   diastolic, pulse_number, tags, note)
    except (ValueError, ImportProblem) as problem:
        return go_to(data_address + "?error=" + for_address(str(problem)))
    rebuild_daily(person_id)
    after_data_changes(person_id)
    message = "Reading saved." if added else "That reading was already in the log."
    return go_to(data_address + "?added=" + for_address(message) + "#log")


def delete_reading(person_id: int, reading_id: int):
    person_or_404(person_id)
    blood_pressure.delete_reading(person_id, reading_id)
    rebuild_daily(person_id)
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/data#log")


def change_reading_tags(person_id: int, reading_id: int, note: str = Form(""),
                        tags: list[str] = Form(default=[])):
    person_or_404(person_id)
    blood_pressure.change_tags(person_id, reading_id, tags, note)
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/data#log")


async def add_standing_check(request: Request, person_id: int):
    person_or_404(person_id)
    form = await request.form()
    readings = {}
    for name in ["sit", "one", "three"]:
        readings[name] = [str(form.get(name + "_" + part, "")).strip() for part in ["sys", "dia", "pulse"]]
    try:
        when = datetime.fromisoformat(str(form.get("when", "")))
        if when > datetime.now() + timedelta(minutes=5):
            raise ValueError("That time hasn't happened yet.")
        added = standing.save_check(person_id, when, readings["sit"], readings["one"], readings["three"],
                                    bool(form.get("dizzy")))
    except ValueError as problem:   # includes standing.CheckProblem
        message = str(problem)
        if "isoformat" in message or "could not convert" in message:
            message = "Please check the time and the numbers."
        return draw_data_page(request, person_id, error=message + " Nothing was saved yet.", typed=dict(form))
    if added:   # the sitting reading is an ordinary reading too
        top, bottom, pulse = readings["sit"]
        blood_pressure.add_reading_by_hand(person_id, when, float(top), float(bottom), float(pulse) if pulse else None)
    rebuild_daily(person_id)
    after_data_changes(person_id)
    message = "Standing-up check saved." if added else "That check was already saved."
    return go_to("/p/" + str(person_id) + "/data?added=" + for_address(message))


def delete_standing_check(person_id: int, check_id: int):
    person_or_404(person_id)
    standing.delete_check(person_id, check_id)
    rebuild_daily(person_id)
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/data#standing")


# ---------------------------------------------------------------------------------
# Visit: what to bring to the doctor
# ---------------------------------------------------------------------------------
def visit_page(request: Request, person_id: int, saved: int = 0):
    return draw_visit_page(request, person_id, saved=saved)


def draw_visit_page(request, person_id, saved=0, error="", typed=None):
    person = person_or_404(person_id)
    details = person["visit"]
    medications = []
    for medication in visit.current_medications(person, pd.Timestamp.today()):
        medications.append({"name": medication["name"], "missed": (details.get("missed") or {}).get(medication["name"], "")})
    values = {"last": details.get("last", ""), "next": details.get("next", "")}
    for number, question in enumerate(details.get("questions") or []):
        values["question_" + str(number)] = question
    for number, medication in enumerate(medications):
        values["missed_" + str(number)] = medication["missed"]
    top, bottom = visit.target_for(person)
    return show_page(request, "visit.html", person=person, values=typed or values, medications=medications,
                     missed_on=details.get("missed_on") and date.fromisoformat(details["missed_on"]),
                     questions=range(visit.QUESTIONS), target="{}/{}".format(top, bottom),
                     today=date.today().isoformat(), saved=saved, error=error, active="visit")


async def save_visit(request: Request, person_id: int):
    person = person_or_404(person_id)
    form = await request.form()
    try:
        details = visit.visit_from_form(person, form)
    except visit.VisitProblem as problem:
        return draw_visit_page(request, person_id, error=str(problem), typed=dict(form))
    db.update_person(person_id, visit=details)
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/visit?saved=1")


def finish_visit(person_id: int):
    person = person_or_404(person_id)
    db.update_person(person_id, visit=visit.after_the_visit(person))
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/visit?saved=2")


# ---------------------------------------------------------------------------------
# Labs: numbers from blood and urine test reports
# ---------------------------------------------------------------------------------
def labs_page(request: Request, person_id: int, added: str = ""):
    return draw_labs_page(request, person_id, added=added)


def draw_labs_page(request, person_id, added="", error="", typed=None):
    """`typed` is what was in the form when something was wrong with it, so nothing has to be typed again."""
    person = person_or_404(person_id)
    typed = typed or {}
    results = labs.load_labs(person_id)
    last_unit = dict(zip(results["test"], results["typed_unit"]))   # start with the unit used last time
    groups = {group: [] for group in labs.GROUPS}
    for test, about in labs.LAB_TESTS.items():
        groups[about["where"]].append({
            "id": test, "label": about["label"]["en"], "units": list(about["units"]),
            "unit": typed.get("unit_" + test) or last_unit.get(test), "typed": typed.get("value_" + test, "")})
    rows = []
    for row in results.sort_values(["day", "id"], ascending=[False, True]).to_dict("records"):
        if row["test"] in labs.LAB_TESTS:
            rows.append({"id": int(row["id"]), "day": row["day"], "label": labs.LAB_TESTS[row["test"]]["label"]["en"],
                         "text": labs.typed_text(row["typed_value"], row["typed_unit"])})
    return show_page(request, "labs.html", person=person, groups=groups, results=rows, questions=labs.HEALTH_FACTS,
                     added=added, error=error, day=typed.get("day", ""), today=date.today().isoformat(), active="labs")


async def save_labs(request: Request, person_id: int):
    person_or_404(person_id)
    form = await request.form()   # every box on the form, by name
    numbers = {}
    for test in labs.LAB_TESTS:
        numbers[test] = (str(form.get("value_" + test, "")), str(form.get("unit_" + test, "")))
    try:
        count = labs.save_report(person_id, form.get("day", ""), numbers)
    except labs.LabProblem as problem:
        return draw_labs_page(request, person_id, error=str(problem), typed=dict(form))
    after_data_changes(person_id)
    message = "1 number saved." if count == 1 else "{} numbers saved.".format(count)
    return go_to("/p/" + str(person_id) + "/labs?added=" + for_address(message))


def delete_lab_result(person_id: int, result_id: int):
    person_or_404(person_id)
    labs.delete_result(person_id, result_id)
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/labs#results")


async def save_health_facts(request: Request, person_id: int):
    person_or_404(person_id)
    form = await request.form()
    facts = {}
    for question in labs.HEALTH_FACTS:
        if form.get(question) in ["yes", "no"]:
            facts[question] = form.get(question) == "yes"
    db.update_person(person_id, health_facts=facts)
    after_data_changes(person_id)
    return go_to("/p/" + str(person_id) + "/labs?added=" + for_address("Answers saved."))


# ---------------------------------------------------------------------------------
# Goals
# ---------------------------------------------------------------------------------
def goals_page(request: Request, person_id: int, saved: int = 0):
    person = person_or_404(person_id)
    rows = edit_page_rows(load_person_data(person_id))
    return show_page(request, "goals.html", person=person, rows=rows, saved=saved, active="goals")


async def save_goals(request: Request, person_id: int):
    person_or_404(person_id)
    form = await request.form()   # every box on the form, by name
    if form.get("reset"):
        db.update_person(person_id, goals=None)   # back to the suggested goals in goals.py
    else:
        db.update_person(person_id, goals=goals_from_form(form))
    after_data_changes(person_id)                  # republish if that's switched on
    return go_to("/p/" + str(person_id) + "/goals?saved=1")


# ---------------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------------
def profile_page(request: Request, person_id: int, saved: int = 0, passphrase_changed: int = 0,
                 problem: str = ""):
    person = person_or_404(person_id)
    return show_page(request, "profile.html", person=person, saved=saved, passphrase_changed=passphrase_changed,
                     problem=problem,
                     auto_publish=settings.load()["auto_publish"], active="profile",
                     suggestion=publish.suggest_passphrase(),
                     pass_problem=publish.passphrase_problem(person.get("publish_passphrase")))


def save_profile(person_id: int, name: str = Form(...), birth_year: str = Form(""), sex: str = Form(""),
                 inbox_dir: str = Form(""), publish_passphrase: str = Form(""),
                 med_name: list[str] = Form(default=[]), med_time: list[str] = Form(default=[]),
                 med_start: list[str] = Form(default=[]), med_end: list[str] = Form(default=[]),
                 city: str = Form("")):
    before = person_or_404(person_id)
    problems = []
    medications = []
    for name_typed, dose_time, start, end in zip_longest(med_name, med_time, med_start, med_end, fillvalue=""):
        if not name_typed.strip():
            continue
        medication = {"name": name_typed.strip()[:80], "time": dose_time.strip()[:5]}
        start, end = valid_date(start), valid_date(end)
        if start and end and end < start:
            problems.append("{} can't stop before it starts, so its stop date wasn't saved.".format(medication["name"]))
            end = None
        if start:
            medication["start"] = start
        if end:
            medication["end"] = end
        medications.append(medication)

    year = None
    if birth_year.strip().isdigit() and 1900 < int(birth_year) <= datetime.now().year:
        year = int(birth_year)
    if sex not in ["male", "female"]:
        sex = None

    city = city.strip()[:120]
    if city != (before.get("city") or ""):
        try:
            weather.set_city(person_id, weather.find_city(city) if city else None)
        except weather.WeatherProblem as problem:
            problems.append(str(problem))

    old_passphrase = before.get("publish_passphrase")
    new_passphrase = publish_passphrase.strip() or None
    db.update_person(person_id, name=name.strip()[:60] or "Unnamed", birth_year=year, sex=sex,
                     inbox_dir=inbox_dir.strip() or None,
                     publish_passphrase=new_passphrase, medications=medications)
    address = "/p/" + str(person_id) + "/profile?saved=1"
    if problems:
        address = address + "&problem=" + for_address(" ".join(problems))
    if new_passphrase != old_passphrase:
        after_data_changes(person_id)   # the website still has the old passphrase until it's rebuilt
        return go_to(address + "&passphrase_changed=1")
    if medications != before["medications"]:
        after_data_changes(person_id)
    return go_to(address)


def valid_date(text):
    """'2026-03-01' -> '2026-03-01'; anything that isn't a date -> None."""
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        return None


def delete_person(person_id: int, confirm: str = Form("")):
    person = person_or_404(person_id)
    if confirm.strip() != person["name"]:   # they must type the name to confirm
        return go_to("/p/" + str(person_id) + "/profile")
    db.delete_person(person_id)
    return go_to("/")


# ---------------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------------
def publish_page(request: Request, check=None):
    status = []
    for person in db.get_people():
        status.append({"name": person["name"], "id": person["id"], "linked": person["linked"],
                       "problem": publish.passphrase_problem(person.get("publish_passphrase"))})
    last = PUBLISH_LOG[-1] if PUBLISH_LOG else None
    manifest = config.site_dir() / "data" / "manifest.json"
    built_at = None
    if manifest.exists():
        built_at = datetime.fromtimestamp(manifest.stat().st_mtime).strftime("%b %-d, %-I:%M %p")
    return show_page(request, "publish.html", status=status, settings=settings.load(), log=last, progress=publish_progress(),
                     site_dir=str(config.site_dir()), built_at=built_at, check=check, active="publish",
                     phone=phone.STATUS,
                     deploy_command=deploy_command(), vercel_linked=(config.site_dir() / ".vercel").is_dir())


def check_passphrase(request: Request, passphrase: str = Form("")):
    """
    "Test a passphrase" on the Publish page: says whose dashboard it opens in the site
    that was last built, and whose profile it matches now. If those differ, the site is
    out of date (or the passphrase has a typo).
    """
    typed = passphrase.strip()
    profile_match = None
    for person in db.get_people():
        if typed and person.get("publish_passphrase") == typed:
            profile_match = person["name"]
    check = {"opens": publish.check_passphrase(typed), "profile": profile_match}
    return publish_page(request, check=check)


def publish_now(deploy: str = Form("")):
    """Starts it in the background: the page shows how it's going (see publish_progress)."""
    if PROGRESS["stage"] is None:
        PROGRESS.update(stage="building", started=time.time())   # so the page shows it straight away
        threading.Thread(target=publish_in_background, args=[bool(deploy)], daemon=True).start()
    return go_to("/publish")


def publish_in_background(deploy):
    try:
        publish_and_deploy(deploy=deploy)
    except Exception as error:   # it's already on the Publish page
        print("Publish failed:", error, flush=True)


def about_to_publish():
    return AUTO_PUBLISH["waiting"] or AUTO_PUBLISH["wanted"].is_set()


def site_changes():
    """For the "Update needed" marker: what changed since the last deploy. Empty while it's being handled."""
    if PROGRESS["stage"] or about_to_publish():
        return []
    return publish.website_changes()


def publish_progress():
    """Asked every 2 seconds by the Publish page, and every 30 by the others (for the marker)."""
    waiting = about_to_publish()
    return {"stage": PROGRESS["stage"] or ("waiting" if waiting else "idle"),
            "seconds": round(time.time() - PROGRESS["started"]) if PROGRESS["stage"] else 0,
            "changes": ", ".join(site_changes()),
            "finished": PUBLISH_LOG[-1]["at"] + str(len(PUBLISH_LOG)) if PUBLISH_LOG else ""}


def save_publish_settings(auto_publish: str = Form(""), deploy_command: str = Form(""),
                          site_url: str = Form(""), phone_app: str = Form("")):
    settings.save({"auto_publish": bool(auto_publish), "deploy_command": deploy_command.strip(),
                   "site_url": site_url.strip(), "phone_app": bool(phone_app)})
    return go_to("/publish")


def save_links(link: list[str] = Form(default=[]), everyone: str = Form("")):
    """Who may open whose dashboard. Each ticked box arrives as "1-2": person 1 may also open person 2's."""
    shown = [person for person in db.get_people() if not publish.passphrase_problem(person.get("publish_passphrase"))]
    changed = False
    for person in shown:
        # Keep links to people who aren't on the website right now: their boxes weren't on the page.
        linked = [other_id for other_id in person["linked"] if other_id not in [other["id"] for other in shown]]
        for other in shown:
            if other["id"] != person["id"] and (everyone or "{}-{}".format(person["id"], other["id"]) in link):
                linked.append(other["id"])
        if sorted(linked) != sorted(person["linked"]):
            db.update_person(person["id"], linked=sorted(linked))
            changed = True
    if changed and shown:
        after_data_changes(shown[0]["id"])
    return go_to("/publish#links")


# ---------------------------------------------------------------------------------
# Which function answers which address.
#   (method, address, function, kind of answer)
# {person_id} in an address is filled in from the address itself, e.g. /p/2 -> person_id=2.
# ---------------------------------------------------------------------------------
PAGE = HTMLResponse
ROUTES = [
    ("GET", "/", home_page, PAGE),
    ("POST", "/people", add_person, None),
    ("GET", "/p/{person_id}", dashboard_page, PAGE),
    ("GET", "/p/{person_id}/payload.json", payload_json, None),
    ("GET", "/p/{person_id}/report.pdf", report_pdf, None),
    ("GET", "/p/{person_id}/summary.pdf", summary_pdf, None),
    ("GET", "/p/{person_id}/visit", visit_page, PAGE),
    ("POST", "/p/{person_id}/visit", save_visit, PAGE),
    ("POST", "/p/{person_id}/visit/done", finish_visit, None),
    ("GET", "/p/{person_id}/data", data_page, PAGE),
    ("POST", "/p/{person_id}/upload", upload, None),
    ("GET", "/api/jobs/{job_id}", job_status, None),
    ("POST", "/p/{person_id}/bp", add_reading, None),
    ("POST", "/p/{person_id}/bp/{reading_id}/delete", delete_reading, None),
    ("POST", "/p/{person_id}/bp/{reading_id}/tags", change_reading_tags, None),
    ("POST", "/p/{person_id}/standing", add_standing_check, PAGE),
    ("POST", "/p/{person_id}/standing/{check_id}/delete", delete_standing_check, None),
    ("GET", "/p/{person_id}/labs", labs_page, PAGE),
    ("POST", "/p/{person_id}/labs", save_labs, PAGE),
    ("POST", "/p/{person_id}/labs/{result_id}/delete", delete_lab_result, None),
    ("POST", "/p/{person_id}/health-facts", save_health_facts, None),
    ("GET", "/p/{person_id}/goals", goals_page, PAGE),
    ("POST", "/p/{person_id}/goals", save_goals, None),
    ("GET", "/p/{person_id}/profile", profile_page, PAGE),
    ("POST", "/p/{person_id}/profile", save_profile, None),
    ("POST", "/p/{person_id}/delete", delete_person, None),
    ("GET", "/publish", publish_page, PAGE),
    ("POST", "/publish", publish_now, None),
    ("GET", "/api/publish", publish_progress, None),
    ("POST", "/publish/settings", save_publish_settings, None),
    ("POST", "/publish/check", check_passphrase, PAGE),
    ("POST", "/publish/links", save_links, None),
]


def create_app(watch_inboxes=True):
    """Build the web app. The database must already be open (db.open_database())."""
    app = FastAPI(title="HealthDash", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    for method, address, function, answer_kind in ROUTES:
        if answer_kind is None:
            app.add_api_route(address, function, methods=[method])
        else:
            app.add_api_route(address, function, methods=[method], response_class=answer_kind)
    if watch_inboxes:
        start_inbox_watcher(when_imported=after_data_changes)
        phone.start_phone_helper(when_changed=after_data_changes)
        weather.start_weather_helper(when_changed=after_data_changes)
    start_auto_publisher()
    return app
