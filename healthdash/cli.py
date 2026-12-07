"""Command line: `healthdash serve | import | publish | demo | people`."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from datetime import date, datetime, timedelta
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="healthdash", description="Local-first Apple Health + blood pressure dashboard")
    ap.add_argument("--home", help="data folder (default ~/HealthDash or $HEALTHDASH_HOME)")
    sub = ap.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="run the local dashboard (default)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--no-watch", action="store_true", help="don't watch inbox folders")

    i = sub.add_parser("import", help="import a file for a person (stop the server first)")
    i.add_argument("person")
    i.add_argument("file")

    sub.add_parser("publish", help="build the encrypted static site")
    sub.add_parser("people", help="list people")

    d = sub.add_parser("demo", help="create a demo data folder with synthetic Dad and Mom")
    d.add_argument("--days", type=int, default=180)

    args = ap.parse_args(argv)
    if args.home:
        os.environ["HEALTHDASH_HOME"] = str(Path(args.home).expanduser().resolve())
    cmd = args.cmd or "serve"

    if cmd == "demo":
        if not args.home:
            os.environ["HEALTHDASH_HOME"] = str(Path("demo_home").resolve())
        print(seed_demo(days=args.days))
        print(f"Demo data in {os.environ['HEALTHDASH_HOME']}. Run: healthdash --home {os.environ['HEALTHDASH_HOME']} serve")
        return

    from .db import Store
    try:
        store = Store()
    except Exception as exc:  # duckdb lock: the server is probably running
        sys.exit(f"Couldn't open the database ({exc}). Is the dashboard already running?")

    if cmd == "serve":
        import uvicorn
        from .web.app import create_app

        app = create_app(store, watch=not args.no_watch)
        url = f"http://127.0.0.1:{args.port}"
        print(f"HealthDash running at {url}  (Ctrl+C to stop)")
        if not args.no_browser:
            threading.Timer(1.2, lambda: webbrowser.open(url)).start()
        # 127.0.0.1 only: never reachable from other machines on the network.
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    elif cmd == "import":
        from .importer import import_file
        from .ingest.apple_export import ImportErrorUser

        person = store.person_by_name(args.person)
        pid = person["id"] if person else store.add_person(args.person)
        try:
            summary = import_file(store, pid, Path(args.file),
                                  progress=lambda f, m: print(f"\r{f * 100:5.1f}%  {m:<40}", end="", flush=True))
        except ImportErrorUser as exc:
            sys.exit(f"\nImport failed: {exc}")
        print(f"\nDone: {summary}")
    elif cmd == "publish":
        from .publish import build_site

        print(build_site(store))
    elif cmd == "people":
        for p in store.people():
            print(f"{p['id']:>3}  {p['name']}")


def seed_demo(days: int = 180) -> dict:
    """Synthetic Dad (6 months, ~3 BP sittings a week) and Mom (3 weeks, a few manual readings)."""
    import random

    from . import config
    from .db import Store
    from .importer import import_file
    from .ingest.bp import add_manual
    from .metrics import rebuild_daily
    from .synth import generate

    home = config.home()
    for f in ("health.duckdb", "health.duckdb.wal"):
        (home / f).unlink(missing_ok=True)
    store = Store()
    end = date.today()

    dad = store.add_person("Dad", medications=[{"name": "Amlodipine 5 mg", "time": "08:00"}],
                           publish_passphrase="demo-dad-passphrase-only")
    path = home / "dad_export.zip"
    generate(path, days=days, end=end, seed=11, bp_per_week=3.2, owner="Dad")
    import_file(store, dad, path)
    rnd = random.Random(3)
    for k in range(14):  # a few hand-typed, tagged readings
        day = end - timedelta(days=rnd.randint(1, days - 1))
        tag = rnd.choice([["coffee"], ["stress"], ["coffee", "stress"], ["meds"], []])
        base = 136 + (5 if "coffee" in tag else 0) + (6 if "stress" in tag else 0)
        add_manual(store, dad, datetime.combine(day, datetime.min.time()) + timedelta(hours=13, minutes=rnd.randint(0, 50)),
                   base + rnd.randint(-5, 5), 84 + rnd.randint(-4, 4), 70 + rnd.randint(-5, 5), tag)
    rebuild_daily(store, dad)

    mom = store.add_person("Mom")
    path = home / "mom_export.zip"
    generate(path, days=24, end=end, seed=5, owner="Mom", with_bp=False)
    import_file(store, mom, path)
    for k, (s, d) in enumerate([(124, 79), (118, 76), (127, 81), (121, 77), (119, 75)]):
        add_manual(store, mom, datetime.combine(end - timedelta(days=2 + k * 4), datetime.min.time()) + timedelta(hours=8),
                   s, d, 66, ["coffee"] if k % 2 else [])
    rebuild_daily(store, mom)
    for p in (path, home / "dad_export.zip"):
        p.unlink(missing_ok=True)
    store.close()
    return {"people": ["Dad", "Mom"], "home": str(home)}


if __name__ == "__main__":
    main()
