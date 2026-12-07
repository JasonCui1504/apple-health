import json

from fastapi.testclient import TestClient

from healthdash.importer import import_file
from healthdash.publish import build_site, decrypt, suggest_passphrase
from healthdash.web.app import create_app


def test_site_is_encrypted_and_only_opens_with_right_passphrase(store, export_zip, tmp_path):
    a = store.add_person("Dad", publish_passphrase="correct horse battery staple")
    store.add_person("Mom")  # no passphrase -> not published
    import_file(store, a, export_zip)
    res = build_site(store, tmp_path / "site")
    assert res["published"] == ["Dad"] and res["skipped"][0]["name"] == "Mom"
    files = json.loads((tmp_path / "site/data/manifest.json").read_text())["files"]
    assert len(files) == 1
    raw = (tmp_path / "site/data" / files[0]).read_text()
    assert "Dad" not in raw and "systolic" not in raw  # ciphertext only
    blob = json.loads(raw)
    assert decrypt(blob, "correct horse battery staple")["person"]["name"] == "Dad"
    try:
        decrypt(blob, "wrong passphrase entirely")
        raise AssertionError("decrypted with wrong passphrase")
    except Exception as exc:
        assert "InvalidTag" in type(exc).__name__
    for f in ("index.html", "static/app.js", "static/site.js", "robots.txt", "vercel.json", "_headers"):
        assert (tmp_path / "site" / f).exists()


def test_passphrase_suggestion():
    assert len(suggest_passphrase().split("-")) == 6


def test_web_flow(store, export_zip):
    client = TestClient(create_app(store, watch=False))
    r = client.post("/people", data={"name": "Dad"}, follow_redirects=False)
    assert r.status_code == 303
    pid = store.people()[0]["id"]
    for url in ("/", f"/p/{pid}", f"/p/{pid}/data", f"/p/{pid}/profile", "/publish"):
        assert client.get(url).status_code == 200, url
    r = client.post(f"/p/{pid}/bp", data={"when": "2026-03-01T08:00", "systolic": "131", "diastolic": "84",
                                          "tags": ["coffee"]}, follow_redirects=False)
    assert r.status_code == 303 and "saved" in r.headers["location"].lower()
    assert client.get(f"/p/{pid}/payload.json").json()["bp_sessions"][0]["sys"] == 131
    with open(export_zip, "rb") as f:
        r = client.post(f"/p/{pid}/upload", files={"file": ("export.zip", f, "application/zip")}, follow_redirects=False)
    assert "job=" in r.headers["location"]
    import time
    job = r.headers["location"].split("job=")[1]
    for _ in range(100):
        status = client.get(f"/api/jobs/{job}").json()["status"]
        if status in ("done", "failed"):
            break
        time.sleep(0.1)
    assert status == "done"
    client.post(f"/p/{pid}/profile", data={"name": "Dad", "birth_year": "1961", "med_name": ["Amlodipine"],
                                           "med_time": ["08:00"], "publish_passphrase": ""})
    assert store.person(pid)["medications"] == [{"name": "Amlodipine", "time": "08:00"}]
    # Embedded payload can't break out of its script tag.
    store.update_person(pid, name="</script><script>alert(1)</script>")
    assert "</script><script>alert(1)" not in client.get(f"/p/{pid}").text


def test_inbox_watcher_imports_settled_files(store, export_zip, tmp_path):
    import shutil

    from healthdash.importer import InboxWatcher

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    pid = store.add_person("Dad", inbox_dir=str(inbox))
    shutil.copy(export_zip, inbox / "export.zip")
    w = InboxWatcher(store)
    assert w.scan_once() == []          # first sight: wait for size to settle
    assert w.scan_once() == ["export.zip"]
    assert not (inbox / "export.zip").exists() and list((inbox / "imported").iterdir())
    with store.conn() as con:
        assert con.execute("SELECT count(*) FROM samples WHERE person_id=?", [pid]).fetchone()[0] > 0
