"""One entry point for every kind of file, plus background jobs and the inbox watcher."""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .db import Store
from .ingest import bp as bp_ingest
from .ingest.apple_export import ImportErrorUser, parse_export
from .metrics import rebuild_daily

SUPPORTED = (".zip", ".xml", ".csv")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def import_file(store: Store, pid: int, path: Path, filename: str | None = None, progress=None) -> dict:
    path = Path(path)
    filename = filename or path.name
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise ImportErrorUser("Upload the export.zip from the Health app, or a blood pressure .csv file.")
    digest = sha256(path)
    with store.conn() as con:
        uid = con.execute("INSERT INTO uploads (person_id, filename, kind, sha256, status) VALUES (?, ?, ?, ?, 'running') "
                          "RETURNING id", [pid, filename, "csv" if ext == ".csv" else "apple", digest]).fetchone()[0]
    try:
        if ext == ".csv":
            summary = bp_ingest.import_csv(store, pid, path)
        else:
            summary = parse_export(store, pid, path, progress)
        if progress:
            progress(0.995, "Updating daily summaries")
        rebuild_daily(store, pid)
        status = "done"
    except ImportErrorUser as exc:
        summary, status = {"error": str(exc)}, "failed"
    except Exception as exc:  # unexpected: keep the message, log the trace
        traceback.print_exc()
        summary, status = {"error": f"Unexpected error: {exc}"}, "failed"
    with store.conn() as con:
        con.execute("UPDATE uploads SET status = ?, summary = ? WHERE id = ?", [status, json.dumps(summary), uid])
    if status == "failed":
        raise ImportErrorUser(summary["error"])
    return summary


# ---- background jobs (so a 1 GB upload doesn't freeze the page) -----------------------

@dataclass
class Job:
    id: str
    person_id: int
    filename: str
    status: str = "queued"      # queued | running | done | failed
    progress: float = 0.0
    message: str = "Waiting to start"
    summary: dict = field(default_factory=dict)


JOBS: dict[str, Job] = {}


def start_job(store: Store, pid: int, path: Path, filename: str, cleanup: bool = True,
              on_done=None) -> Job:
    job = Job(id=uuid.uuid4().hex[:12], person_id=pid, filename=filename)
    JOBS[job.id] = job

    def progress(frac, msg):
        job.progress, job.message = frac, msg

    def run():
        job.status, job.message = "running", "Reading file"
        try:
            job.summary = import_file(store, pid, path, filename, progress)
            job.status, job.progress, job.message = "done", 1.0, "Done"
            if on_done:
                on_done(pid)
        except ImportErrorUser as exc:
            job.status, job.message = "failed", str(exc)
        finally:
            if cleanup:
                Path(path).unlink(missing_ok=True)

    threading.Thread(target=run, daemon=True).start()
    return job


# ---- inbox watcher ----------------------------------------------------------------------

class InboxWatcher(threading.Thread):
    """Polls each person's inbox folder (e.g. a shared iCloud Drive folder) for new files.

    A file is imported once it has stopped changing size (iCloud downloads in pieces).
    Imported files are moved into an `imported/` subfolder so the inbox stays tidy.
    """

    def __init__(self, store: Store, interval: float = 30, on_imported=None):
        super().__init__(daemon=True)
        self.store, self.interval, self.on_imported = store, interval, on_imported
        self._sizes: dict[Path, int] = {}
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.is_set():
            try:
                self.scan_once()
            except Exception:
                traceback.print_exc()
            self._stop.wait(self.interval)

    def scan_once(self) -> list[str]:
        imported = []
        for person in self.store.people():
            inbox = person.get("inbox_dir")
            if not inbox:
                continue
            inbox = Path(inbox).expanduser()
            if not inbox.is_dir():
                continue
            for f in sorted(inbox.iterdir()):
                if not f.is_file() or f.suffix.lower() not in SUPPORTED or f.name.startswith("."):
                    continue
                size = f.stat().st_size
                if self._sizes.get(f) != size:  # still syncing; check again next round
                    self._sizes[f] = size
                    continue
                self._sizes.pop(f, None)
                done_dir = inbox / "imported"
                done_dir.mkdir(exist_ok=True)
                try:
                    import_file(self.store, person["id"], f)
                    target = done_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{f.name}"
                except ImportErrorUser as exc:
                    print(f"[inbox] {f.name}: {exc}")
                    target = done_dir / f"FAILED-{time.strftime('%Y%m%d-%H%M%S')}-{f.name}"
                shutil.move(str(f), target)
                imported.append(f.name)
                if self.on_imported:
                    self.on_imported(person["id"])
        return imported
