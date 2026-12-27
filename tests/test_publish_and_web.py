import json
import shutil
import time

from fastapi.testclient import TestClient

from healthdash import db
from healthdash.importer import check_inboxes_once, import_file
from healthdash.publish import build_site, check_passphrase, decrypt, suggest_passphrase
from healthdash.web.app import create_app


def test_website_is_locked_and_only_opens_with_the_right_passphrase(home, export_zip, tmp_path):
    dad = db.add_person("Dad", publish_passphrase="correct horse battery staple")
    db.add_person("Mom")   # no passphrase -> not published
    import_file(dad, export_zip)
    result = build_site(tmp_path / "site")
    assert result["published"] == ["Dad"] and result["skipped"][0]["name"] == "Mom"
    files = json.loads((tmp_path / "site/data/manifest.json").read_text())["files"]
    assert len(files) == 1
    raw = (tmp_path / "site/data" / files[0]).read_text()
    # Only scrambled data. (Look for the words with quotes around them: scrambled text never has
    # quotes, but it can contain the letters D-a-d by chance.)
    assert '"Dad"' not in raw and '"systolic"' not in raw
    blob = json.loads(raw)
    unlocked = decrypt(blob, "correct horse battery staple")
    assert unlocked["person"]["name"] == "Dad"
    assert unlocked["report_pdf"]   # the PDF travels with the locked data
    try:
        decrypt(blob, "wrong passphrase entirely")
        raise AssertionError("opened with the wrong passphrase")
    except Exception as error:
        assert "InvalidTag" in type(error).__name__
    for name in ["index.html", "static/app.js", "static/site.js", "static/apple-touch-icon.png",
                 "static/manifest.json", "robots.txt", "vercel.json", "_headers"]:
        assert (tmp_path / "site" / name).exists()


def test_passphrase_suggestion():
    assert len(suggest_passphrase().split("-")) == 6


def test_clicking_through_the_dashboard(home, export_zip):
    client = TestClient(create_app(watch_inboxes=False))
    response = client.post("/people", data={"name": "Dad"}, follow_redirects=False)
    assert response.status_code == 303
    dad = db.get_people()[0]["id"]
    for address in ["/", "/p/" + str(dad), "/p/" + str(dad) + "/data", "/p/" + str(dad) + "/profile", "/publish"]:
        assert client.get(address).status_code == 200, address

    response = client.post("/p/" + str(dad) + "/bp", follow_redirects=False,
                           data={"when": "2026-03-01T08:00", "systolic": "131", "diastolic": "84", "tags": ["coffee"]})
    assert response.status_code == 303 and "saved" in response.headers["location"].lower()
    assert client.get("/p/" + str(dad) + "/payload.json").json()["bp_sessions"][0]["sys"] == 131

    with open(export_zip, "rb") as file:
        response = client.post("/p/" + str(dad) + "/upload", follow_redirects=False,
                               files={"file": ("export.zip", file, "application/zip")})
    assert "job=" in response.headers["location"]
    job = response.headers["location"].split("job=")[1]
    for _ in range(150):
        status = client.get("/api/jobs/" + job).json()["status"]
        if status in ["done", "failed"]:
            break
        time.sleep(0.1)
    assert status == "done"

    pdf = client.get("/p/" + str(dad) + "/report.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"

    client.post("/p/" + str(dad) + "/profile", data={"name": "Dad", "birth_year": "1961", "med_name": ["Amlodipine"],
                                                     "med_time": ["08:00"], "publish_passphrase": ""})
    assert db.get_person(dad)["medications"] == [{"name": "Amlodipine", "time": "08:00"}]
    # A sneaky name can't break out of the page's data block.
    db.update_person(dad, name="</script><script>alert(1)</script>")
    assert "</script><script>alert(1)" not in client.get("/p/" + str(dad)).text


def test_inbox_waits_for_files_to_finish_arriving(home, export_zip, tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    dad = db.add_person("Dad", inbox_dir=str(inbox))
    shutil.copy(export_zip, inbox / "export.zip")
    sizes = {}
    assert check_inboxes_once(sizes) == []               # first look: wait for the size to settle
    assert check_inboxes_once(sizes) == ["export.zip"]
    assert not (inbox / "export.zip").exists() and list((inbox / "imported").iterdir())
    assert db.query_value("SELECT count(*) FROM samples WHERE person_id = ?", [dad]) > 0


def test_rebuilding_keeps_the_vercel_link(home, tmp_path):
    db.add_person("Dad", publish_passphrase="correct horse battery staple")
    build_site(tmp_path / "site")
    (tmp_path / "site/.vercel").mkdir()
    (tmp_path / "site/.vercel/project.json").write_text('{"projectId": "x"}')
    build_site(tmp_path / "site")
    assert (tmp_path / "site/.vercel/project.json").read_text() == '{"projectId": "x"}'


def test_testing_a_passphrase_explains_why_it_does_not_open(home):
    client = TestClient(create_app(watch_inboxes=False))
    dad = db.add_person("Dad", publish_passphrase="correct horse battery staple")
    build_site()
    assert check_passphrase("  correct horse battery staple ") == "Dad"
    assert check_passphrase("correct horse battery stapel") is None

    page = client.post("/publish/check", data={"passphrase": "correct horse battery staple"}).text
    assert "Opens Dad&#39;s dashboard" in page or "Opens Dad's dashboard" in page
    assert "Doesn" in client.post("/publish/check", data={"passphrase": "typo typo typo typo"}).text

    # Change the passphrase without rebuilding: the test says the site is out of date.
    client.post("/p/" + str(dad) + "/profile", data={"name": "Dad", "publish_passphrase": "a brand new passphrase"})
    page = client.post("/publish/check", data={"passphrase": "a brand new passphrase"}).text
    assert "built before it was set" in page


def test_new_data_publishes_by_itself_once_things_go_quiet(home, monkeypatch):
    from healthdash import settings
    from healthdash.web import app as web

    monkeypatch.setattr(web, "QUIET_SECONDS", 0.5)
    client = TestClient(create_app(watch_inboxes=False))
    dad = db.add_person("Dad", publish_passphrase="correct horse battery staple")
    settings.save({"auto_publish": True})
    (home / "site/.vercel").mkdir(parents=True)                       # linked to Vercel...
    (home / "fake-bin").mkdir()
    fake_vercel = home / "fake-bin/vercel"                             # ...with a stand-in for the vercel program
    fake_vercel.write_text("#!/bin/sh\necho deployed \"$@\"\n")
    fake_vercel.chmod(0o755)
    monkeypatch.setenv("PATH", str(home / "fake-bin") + ":/usr/bin:/bin")
    assert web.deploy_command() == "vercel deploy --prod --yes"         # nothing to type
    assert "/opt/homebrew/bin" in web.path_for_commands()

    web.PUBLISH_LOG.clear()
    for systolic in ["131", "128", "125"]:                              # three quick changes...
        response = client.post("/p/" + str(dad) + "/bp", follow_redirects=False,
                               data={"when": "2026-03-0" + systolic[-1] + "T08:00", "systolic": systolic,
                                     "diastolic": "84"})
        assert response.status_code == 303                            # ...and the page doesn't wait for publishing
    for _ in range(100):
        if web.PUBLISH_LOG:
            break
        time.sleep(0.1)
    time.sleep(1.5)
    assert len(web.PUBLISH_LOG) == 1                                   # ...publish once
    result = web.PUBLISH_LOG[0]
    assert result["automatic"] and result["published"] == ["Dad"]
    assert result["deploy"]["ok"] and "deployed deploy --prod --yes" in result["deploy"]["output"]
    assert (home / "site/.vercel").is_dir()
    assert "Automatically built" in client.get("/publish").text


def test_a_missing_deploy_program_says_how_to_fix_it(home):
    from healthdash import settings
    from healthdash.web import app as web

    db.add_person("Dad", publish_passphrase="correct horse battery staple")
    settings.save({"deploy_command": "no-such-program-here deploy"})
    output = web.publish_and_deploy()["deploy"]["output"]
    assert "which no-such-program-here" in output


def test_the_publish_page_shows_progress_and_the_result(home, monkeypatch):
    from healthdash import settings
    from healthdash.web import app as web

    client = TestClient(create_app(watch_inboxes=False))
    db.add_person("Dad", publish_passphrase="correct horse battery staple")
    slow = home / "slow-deploy"
    slow.write_text("#!/bin/sh\nsleep 1.5\necho all good\n")
    slow.chmod(0o755)
    web.PUBLISH_LOG.clear()

    def publish_and_watch():
        assert client.post("/publish", data={"deploy": "1"}, follow_redirects=False).status_code == 303
        stages = []
        for _ in range(200):
            stage = client.get("/api/publish").json()["stage"]
            if stage not in stages:
                stages.append(stage)
                if stage == "deploying":
                    page = client.get("/publish").text
                    assert "Deploying to the internet" in page and "spinner" in page
                    client.post("/publish", data={"deploy": "1"})   # a second click doesn't start another
            if stage == "idle":
                return stages
            time.sleep(0.05)
        raise AssertionError("never finished")

    settings.save({"deploy_command": str(slow)})
    assert publish_and_watch() == ["building", "deploying", "idle"]
    assert len(web.PUBLISH_LOG) == 1 and "✓ Deployed" in client.get("/publish").text

    settings.save({"deploy_command": "false"})
    publish_and_watch()
    assert "▲ Deploy failed" in client.get("/publish").text

    def broken():
        raise OSError("disk is full")
    monkeypatch.setattr(web.publish, "build_site", broken)
    publish_and_watch()
    assert "disk is full" in client.get("/publish").text
    web.PUBLISH_LOG.clear()


def test_an_update_reaches_the_browser(home):
    """The browser keeps files it has seen, so their address has to change when they do."""
    import re

    page = TestClient(create_app(watch_inboxes=False)).get("/publish").text
    files = re.findall(r'/static/[^"]+\.(?:css|js)\b[^"]*', page)
    assert len(files) == 4
    assert all(re.search(r"\?v=\d+$", file) for file in files), files


def test_update_needed_marker(home):
    from healthdash import settings
    from healthdash.ingest.blood_pressure import add_reading_by_hand
    from healthdash.web import app as web

    client = TestClient(create_app(watch_inboxes=False))
    changes = lambda: client.get("/api/publish").json()["changes"]
    mom = db.add_person("Mom")
    assert changes() == ""                                   # nobody is on the website
    dad = db.add_person("Dad", publish_passphrase="correct horse battery staple")
    assert "hasn't been deployed" in changes()

    settings.save({"deploy_command": "true"})                # a deploy that works
    web.publish_and_deploy()
    assert changes() == ""
    assert 'hidden>● Update needed' in client.get("/p/" + str(dad)).text

    add_reading_by_hand(mom, "2026-03-01 08:00", 120, 80)    # Mom isn't on the website
    assert changes() == ""
    add_reading_by_hand(dad, "2026-03-01 08:00", 131, 84)
    assert "readings" in changes()
    page = client.get("/p/" + str(dad)).text                 # shown on every page
    assert "Update needed" in page and "hidden>● Update needed" not in page
    assert "Click <b>Build and deploy</b>" in client.get("/publish").text

    settings.save({"deploy_command": "false"})               # a deploy that fails doesn't count
    web.publish_and_deploy()
    assert "readings" in changes()
    settings.save({"deploy_command": "true"})
    web.publish_and_deploy()
    assert changes() == ""

    db.update_person(dad, goals=[{"type": "steps", "target": 9000}])
    assert "goal" in changes() and "readings" not in changes()
    web.publish_and_deploy()
    settings.save({"phone_app": True})
    assert "phone app" in changes()
    web.publish_and_deploy()                                 # making the phone's keys isn't a change
    assert changes() == ""
    web.PUBLISH_LOG.clear()


def test_linked_accounts(home, tmp_path):
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from healthdash import publish, settings

    settings.save({"phone_app": True})
    words = {"Jason": "jason has a long passphrase", "Dad": "dad has a long passphrase", "Mom": "mom has a long passphrase"}
    ids = {name: db.add_person(name, publish_passphrase=words[name]) for name in words}
    hidden = db.add_person("Hidden")                                     # not on the website
    db.update_person(ids["Jason"], linked=[hidden])
    client = TestClient(create_app(watch_inboxes=False))
    before = publish.website_fingerprint()["people"]
    # Jason -> Dad -> Mom
    client.post("/publish/links", data={"link": ["{}-{}".format(ids["Jason"], ids["Dad"]), "{}-{}".format(ids["Dad"], ids["Mom"])]})
    assert db.get_person(ids["Jason"])["linked"] == sorted([hidden, ids["Dad"]])
    assert db.get_person(ids["Mom"])["linked"] == []
    assert publish.website_fingerprint()["people"] != before             # so "Update needed" shows
    page = client.get("/publish").text
    assert page.count('name="link"') == 6 and page.count("checked> ") >= 2

    def open_site():
        build_site(tmp_path / "site")
        blobs = {}
        for file in json.loads((tmp_path / "site/data/manifest.json").read_text())["files"]:
            blobs[file] = json.loads((tmp_path / "site/data" / file).read_text())
        links = {}
        for name in words:
            for blob in blobs.values():
                try:
                    links[name] = decrypt(blob["own"], words[name])["links"]
                except Exception:
                    continue
        return blobs, links

    def opens(blob, key):
        try:
            AESGCM(base64.b64decode(key)).decrypt(base64.b64decode(blob["iv"]), base64.b64decode(blob["ct"]), blob["aad"].encode())
            return True
        except Exception:
            return False

    blobs, links = open_site()
    assert [link["name"] for link in links["Jason"]] == ["Dad"] and links["Mom"] == []
    link = links["Jason"][0]
    assert opens(blobs[link["file"]], link["key"])                       # Jason can read Dad's dashboard...
    assert [opens(blob, link["key"]) for blob in blobs.values()].count(True) == 1
    assert not opens(blobs[link["file"]]["own"], link["key"])            # ...but not his phone keys or his links
    old_key = link["key"]

    client.post("/publish/links", data={})                               # untick everything
    blobs, links = open_site()
    assert links == {"Jason": [], "Dad": [], "Mom": []}
    assert not any(opens(blob, old_key) for blob in blobs.values())      # the old link opens nothing now
    client.post("/publish/links", data={"everyone": "1"})
    blobs, links = open_site()
    assert [len(links[name]) for name in words] == [2, 2, 2]
