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
