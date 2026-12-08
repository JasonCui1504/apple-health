"""
Bringing files in: one function for every kind of file, background imports (so a
1 GB upload doesn't freeze the page), and the inbox folder watcher.
"""

import hashlib
import json
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path

from healthdash import db
from healthdash.ingest.apple_export import ImportProblem, import_apple_export
from healthdash.ingest.blood_pressure import import_blood_pressure_csv
from healthdash.metrics import rebuild_daily

FILE_TYPES = [".zip", ".xml", ".csv"]


def import_file(person_id, path, filename=None, progress=None):
    """
    Import one file for one person, then rebuild their daily summary.
    .zip / .xml -> Apple Health export;  .csv -> blood pressure log.
    Raises ImportProblem with a readable message if something's wrong.
    """
    path = Path(path)
    filename = filename or path.name
    extension = Path(filename).suffix.lower()
    if extension not in FILE_TYPES:
        raise ImportProblem("Upload the export.zip from the Health app, or a blood pressure .csv file.")

    kind = "csv" if extension == ".csv" else "apple"
    upload_id = db.query_value(
        "INSERT INTO uploads (person_id, filename, kind, sha256, status) VALUES (?, ?, ?, ?, 'running') RETURNING id",
        [person_id, filename, kind, file_fingerprint(path)])

    try:
        if kind == "csv":
            summary = import_blood_pressure_csv(person_id, path)
        else:
            summary = import_apple_export(person_id, path, progress)
        if progress is not None:
            progress(0.995, "Updating daily summaries")
        rebuild_daily(person_id)
        status = "done"
    except ImportProblem as problem:
        summary = {"error": str(problem)}
        status = "failed"
    except Exception as error:
        traceback.print_exc()
        summary = {"error": "Unexpected error: " + str(error)}
        status = "failed"

    db.execute("UPDATE uploads SET status = ?, summary = ? WHERE id = ?", [status, json.dumps(summary), upload_id])
    if status == "failed":
        raise ImportProblem(summary["error"])
    return summary


def file_fingerprint(path):
    """A short code that's the same for identical files (kept in the import history)."""
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        chunk = file.read(1024 * 1024)
        while chunk:
            digest.update(chunk)
            chunk = file.read(1024 * 1024)
    return digest.hexdigest()


# ---------------------------------------------------------------------------------
# Background imports. Each job is a small dictionary the progress bar asks about.
# ---------------------------------------------------------------------------------
JOBS = {}


def start_import_in_background(person_id, path, filename, delete_file_after=True, when_done=None):
    """Start importing without waiting. Returns the job's id (used by the progress bar)."""
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"id": job_id, "person_id": person_id, "filename": filename, "status": "queued",
                    "progress": 0.0, "message": "Waiting to start", "summary": {}}
    thread = threading.Thread(target=run_import_job, daemon=True,
                              args=(job_id, person_id, path, filename, delete_file_after, when_done))
    thread.start()
    return job_id


def run_import_job(job_id, person_id, path, filename, delete_file_after, when_done):
    job = JOBS[job_id]

    def report_progress(fraction, message):
        job["progress"] = fraction
        job["message"] = message

    job["status"] = "running"
    job["message"] = "Reading file"
    try:
        job["summary"] = import_file(person_id, path, filename, report_progress)
        job["status"] = "done"
        job["progress"] = 1.0
        job["message"] = "Done"
        if when_done is not None:
            when_done(person_id)
    except ImportProblem as problem:
        job["status"] = "failed"
        job["message"] = str(problem)
    finally:
        if delete_file_after:
            Path(path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------------
# Inbox folders (e.g. a shared iCloud Drive folder Dad saves exports into)
# ---------------------------------------------------------------------------------
def watch_inboxes_forever(seconds_between_checks=30, when_imported=None):
    """Check every person's inbox folder every 30 seconds. Runs in the background."""
    sizes_last_time = {}
    while True:
        try:
            check_inboxes_once(sizes_last_time, when_imported)
        except Exception:
            traceback.print_exc()
        time.sleep(seconds_between_checks)


def start_inbox_watcher(when_imported=None):
    thread = threading.Thread(target=watch_inboxes_forever, kwargs={"when_imported": when_imported}, daemon=True)
    thread.start()


def check_inboxes_once(sizes_last_time, when_imported=None):
    """
    Import any new file in any inbox. A file is only imported once its size has stopped
    changing between two checks (iCloud downloads files in pieces). Imported files are
    moved into an "imported" folder inside the inbox. Returns the names imported.
    """
    imported = []
    for person in db.get_people():
        if not person.get("inbox_dir"):
            continue
        inbox = Path(person["inbox_dir"]).expanduser()
        if not inbox.is_dir():
            continue
        for file in sorted(inbox.iterdir()):
            if not file.is_file() or file.name.startswith(".") or file.suffix.lower() not in FILE_TYPES:
                continue
            size = file.stat().st_size
            if sizes_last_time.get(str(file)) != size:
                sizes_last_time[str(file)] = size   # still arriving: look again next time
                continue
            sizes_last_time.pop(str(file), None)

            done_folder = inbox / "imported"
            done_folder.mkdir(exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            try:
                import_file(person["id"], file)
                destination = done_folder / (stamp + "-" + file.name)
            except ImportProblem as problem:
                print("[inbox] " + file.name + ": " + str(problem))
                destination = done_folder / ("FAILED-" + stamp + "-" + file.name)
            shutil.move(str(file), destination)
            imported.append(file.name)
            if when_imported is not None:
                when_imported(person["id"])
    return imported
