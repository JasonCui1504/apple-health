"""Local web app. Binds to 127.0.0.1 only: nothing outside this Mac can reach it."""

from __future__ import annotations

import json
import shlex
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import config, publish, settings
from ..db import Store
from ..importer import JOBS, InboxWatcher, start_job
from ..ingest import bp as bp_ingest
from ..ingest.apple_export import ImportErrorUser
from ..metrics import load_bp, rebuild_daily
from ..payload import build

HERE = Path(__file__).parent


def create_app(store: Store | None = None, watch: bool = True) -> FastAPI:
    store = store or Store()
    app = FastAPI(title="HealthDash", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    app.state.store = store
    app.state.publish_log = []

    def after_import(pid: int):
        if settings.load()["auto_publish"]:
            _publish_and_deploy(store, app.state.publish_log)

    if watch:
        watcher = InboxWatcher(store, on_imported=after_import)
        watcher.start()
        app.state.watcher = watcher

    def person_or_404(pid: int) -> dict:
        p = store.person(pid)
        if not p:
            raise HTTPException(404, "No such person")
        return p

    def render(request, name, **ctx):
        ctx.setdefault("people", store.people())
        return templates.TemplateResponse(request, name, ctx)

    # ---- people ---------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        people = store.people()
        overview = []
        for p in people:
            payload = build(store, p["id"])
            overview.append({"person": p, "cards": payload["cards"][:2], "asof": payload["asof"],
                             "has_data": payload["has_data"]})
        return render(request, "people.html", overview=overview, people=people)

    @app.post("/people")
    def add_person(name: str = Form(...)):
        name = name.strip()[:60]
        if not name:
            return RedirectResponse("/", 303)
        pid = store.add_person(name)
        return RedirectResponse(f"/p/{pid}/data?welcome=1", 303)

    # ---- dashboard + report ----------------------------------------------------
    @app.get("/p/{pid}", response_class=HTMLResponse)
    def dashboard(request: Request, pid: int):
        person = person_or_404(pid)
        payload = build(store, pid)
        return render(request, "dashboard.html", person=person, payload_json=_json(payload), active="dashboard")

    @app.get("/p/{pid}/payload.json")
    def payload_json(pid: int):
        person_or_404(pid)
        return JSONResponse(build(store, pid))

    # ---- data ------------------------------------------------------------------
    @app.get("/p/{pid}/data", response_class=HTMLResponse)
    def data_page(request: Request, pid: int, job: str | None = None, error: str | None = None,
                  added: str | None = None, welcome: int = 0):
        person = person_or_404(pid)
        readings = load_bp(store, pid).sort_values("ts", ascending=False)
        rows = [{"id": int(r.id), "ts": r.ts, "sys": round(r.systolic), "dia": round(r.diastolic),
                 "pulse": None if r.pulse != r.pulse or r.pulse is None else round(r.pulse),
                 "tags": json.loads(r.tags or "[]"), "note": r.note or "", "source": r.source or ""}
                for r in readings.head(200).itertuples()]
        with store.conn() as con:
            uploads = con.execute("SELECT * FROM uploads WHERE person_id = ? ORDER BY uploaded_at DESC LIMIT 15",
                                  [pid]).fetchdf().to_dict("records")
        for u in uploads:
            u["summary"] = json.loads(u["summary"] or "{}")
        return render(request, "data.html", person=person, readings=rows, total=len(readings), uploads=uploads,
                      tags=bp_ingest.TAGS, job=JOBS.get(job) if job else None, error=error, added=added,
                      welcome=welcome, now=datetime.now().strftime("%Y-%m-%dT%H:%M"), active="data")

    @app.post("/p/{pid}/upload")
    async def upload(pid: int, file: UploadFile = File(...)):
        person_or_404(pid)
        suffix = Path(file.filename or "upload").suffix.lower()
        if suffix not in (".zip", ".xml", ".csv"):
            return RedirectResponse(f"/p/{pid}/data?error=Upload+the+export.zip+from+the+Health+app,+or+a+.csv", 303)
        fd, tmp = tempfile.mkstemp(suffix=suffix, dir=config.uploads_dir())
        with open(fd, "wb") as out:
            while chunk := await file.read(1 << 20):
                out.write(chunk)
        job = start_job(store, pid, Path(tmp), file.filename or "upload", on_done=after_import)
        return RedirectResponse(f"/p/{pid}/data?job={job.id}", 303)

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(404)
        return {"status": job.status, "progress": job.progress, "message": job.message, "summary": job.summary}

    @app.post("/p/{pid}/bp")
    def add_bp(pid: int, when: str = Form(...), systolic: float = Form(...), diastolic: float = Form(...),
               pulse: str = Form(""), note: str = Form(""), tags: list[str] = Form(default=[])):
        person_or_404(pid)
        try:
            ts = datetime.fromisoformat(when)
            n = bp_ingest.add_manual(store, pid, ts, systolic, diastolic, float(pulse) if pulse.strip() else None,
                                     tags, note)
        except (ValueError, ImportErrorUser) as exc:
            return RedirectResponse(f"/p/{pid}/data?error={_q(str(exc))}", 303)
        rebuild_daily(store, pid)
        after_import(pid)
        msg = "Reading saved." if n else "That reading was already in the log."
        return RedirectResponse(f"/p/{pid}/data?added={_q(msg)}#log", 303)

    @app.post("/p/{pid}/bp/{rid}/delete")
    def delete_bp(pid: int, rid: int):
        person_or_404(pid)
        bp_ingest.delete_reading(store, pid, rid)
        rebuild_daily(store, pid)
        return RedirectResponse(f"/p/{pid}/data#log", 303)

    @app.post("/p/{pid}/bp/{rid}/tags")
    def tag_bp(pid: int, rid: int, note: str = Form(""), tags: list[str] = Form(default=[])):
        person_or_404(pid)
        bp_ingest.update_tags(store, pid, rid, tags, note)
        return RedirectResponse(f"/p/{pid}/data#log", 303)

    # ---- profile ---------------------------------------------------------------
    @app.get("/p/{pid}/profile", response_class=HTMLResponse)
    def profile_page(request: Request, pid: int, saved: int = 0):
        person = person_or_404(pid)
        return render(request, "profile.html", person=person, saved=saved, active="profile",
                      suggestion=publish.suggest_passphrase(),
                      pass_problem=publish.passphrase_problem(person.get("publish_passphrase")))

    @app.post("/p/{pid}/profile")
    def save_profile(pid: int, name: str = Form(...), birth_year: str = Form(""), sex: str = Form(""),
                     inbox_dir: str = Form(""), publish_passphrase: str = Form(""),
                     med_name: list[str] = Form(default=[]), med_time: list[str] = Form(default=[])):
        person_or_404(pid)
        meds = [{"name": n.strip()[:80], "time": t.strip()[:5]} for n, t in zip(med_name, med_time) if n.strip()]
        by = int(birth_year) if birth_year.strip().isdigit() and 1900 < int(birth_year) <= datetime.now().year else None
        store.update_person(pid, name=name.strip()[:60] or "Unnamed", birth_year=by,
                            sex=sex if sex in ("male", "female") else None, inbox_dir=inbox_dir.strip() or None,
                            publish_passphrase=publish_passphrase.strip() or None, medications=meds)
        return RedirectResponse(f"/p/{pid}/profile?saved=1", 303)

    @app.post("/p/{pid}/delete")
    def delete_person(pid: int, confirm: str = Form("")):
        person = person_or_404(pid)
        if confirm.strip() != person["name"]:
            return RedirectResponse(f"/p/{pid}/profile", 303)
        store.delete_person(pid)
        return RedirectResponse("/", 303)

    # ---- publish ---------------------------------------------------------------
    @app.get("/publish", response_class=HTMLResponse)
    def publish_page(request: Request, done: int = 0):
        people = store.people()
        status = [{"name": p["name"], "id": p["id"], "problem": publish.passphrase_problem(p.get("publish_passphrase"))}
                  for p in people]
        return render(request, "publish.html", status=status, settings=settings.load(),
                      log=app.state.publish_log[-1] if app.state.publish_log else None, done=done,
                      site_dir=str(config.site_dir()), active="publish")

    @app.post("/publish")
    def do_publish(deploy: str = Form("")):
        _publish_and_deploy(store, app.state.publish_log, deploy=bool(deploy))
        return RedirectResponse("/publish?done=1", 303)

    @app.post("/publish/settings")
    def publish_settings(auto_publish: str = Form(""), deploy_command: str = Form(""), site_url: str = Form("")):
        settings.save({"auto_publish": bool(auto_publish), "deploy_command": deploy_command.strip(),
                       "site_url": site_url.strip()})
        return RedirectResponse("/publish", 303)

    return app


def _publish_and_deploy(store: Store, log: list, deploy: bool = True):
    result = publish.build_site(store)
    cfg = settings.load()
    result["deploy"] = None
    if deploy and cfg["deploy_command"]:
        try:
            proc = subprocess.run(shlex.split(cfg["deploy_command"]), cwd=result["out"], capture_output=True,
                                  text=True, timeout=600)
            result["deploy"] = {"ok": proc.returncode == 0, "output": (proc.stdout + proc.stderr)[-3000:]}
        except (OSError, subprocess.TimeoutExpired) as exc:
            result["deploy"] = {"ok": False, "output": str(exc)}
    result["at"] = datetime.now().strftime("%b %-d, %-I:%M %p")
    log.append(result)
    return result


def _json(payload: dict) -> str:
    # Safe to embed in <script type="application/json">: escape the closing-tag sequence.
    return json.dumps(payload).replace("</", "<\\/")


def _q(s: str) -> str:
    from urllib.parse import quote_plus
    return quote_plus(s)
