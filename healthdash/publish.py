"""
Building the read-only website (health.jascui.com).

For each person who has a passphrase, we take their dashboard data, compress it, and
lock it with their passphrase (AES-256 encryption). The website only ever holds the
locked version: it's unlocked inside the viewer's browser when they type the passphrase.
The page lists no names, and the files have random names, so nothing leaks.

Run it with:  make publish   (or the "Publish" page in the dashboard)
"""

import base64
import gzip
import hashlib
import json
import os
import secrets
import shutil
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from healthdash import config, db, phone, settings
from healthdash.payload import build_payload

# How many times the passphrase is scrambled to make the key. Higher = slower to guess.
ITERATIONS = 600_000
LABEL = b"healthdash-v1"

HERE = Path(__file__).parent
STATIC = HERE / "web" / "static"
TEMPLATES = HERE / "web" / "templates"
PHONE = HERE / "web" / "phone"     # the phone app (health.jascui.com/bp/)
API = HERE / "web" / "api"         # the small programs Vercel runs for it
WORDS = HERE / "data" / "words.txt"

# Folders in the site folder that a rebuild must not delete: they say which website to deploy to.
KEEP_FOLDERS = [".vercel", ".netlify"]

# Security headers for the website (stop search engines, caching, and outside scripts).
HEADERS = {
    "X-Robots-Tag": "noindex, nofollow",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; "
                                "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; "
                                "base-uri 'none'; form-action 'none'"),
}


def suggest_passphrase(word_count=6):
    """Random words joined by dashes, e.g. 'maple-orbit-cactus-ferry-lunar-plum'."""
    words = WORDS.read_text().split()
    chosen = []
    for _ in range(word_count):
        chosen.append(secrets.choice(words))
    return "-".join(chosen)


def passphrase_problem(passphrase):
    """Returns a message if the passphrase isn't good enough, otherwise None."""
    if not passphrase:
        return "No passphrase set."
    if len(passphrase) < 16:
        return "Passphrase is too short (use at least 16 characters; 4–5 random words is ideal)."
    return None


def make_key(passphrase, salt):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return kdf.derive(passphrase.encode("utf-8"))


def to_text(raw_bytes):
    return base64.b64encode(raw_bytes).decode()


def encrypt(payload, passphrase, salt=None):
    """Lock a dictionary with a passphrase. Returns a dictionary that's safe to publish."""
    salt = salt or os.urandom(16)
    iv = os.urandom(12)
    compressed = gzip.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"), mtime=0)
    locked = AESGCM(make_key(passphrase, salt)).encrypt(iv, compressed, LABEL)
    return {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITERATIONS, "salt": to_text(salt), "iv": to_text(iv),
            "aad": LABEL.decode(), "ct": to_text(locked)}


def decrypt(blob, passphrase):
    """The reverse of encrypt (the browser does the same thing in site.js). Used by tests."""
    salt = base64.b64decode(blob["salt"])
    iv = base64.b64decode(blob["iv"])
    locked = base64.b64decode(blob["ct"])
    compressed = AESGCM(make_key(passphrase, salt)).decrypt(iv, locked, blob["aad"].encode())
    return json.loads(gzip.decompress(compressed))


# Linked accounts
#
# A person's file has two locked parts, both opened by their passphrase:
#   the dashboard itself
#   "own": what's only for them: the keys for their phone app, and their links. A link is
#          the file name and key of someone else's dashboard.
# The two parts have different keys, and a link only holds the dashboard's. So a linked person
# can look, but can't record readings in the other's name, or follow the other's links further.
# The salts are new in every build, so removing a link takes effect with the next deploy.

def links_of(person, files):
    """files: {person id: {"name", "file", "key"}} for everyone on the website."""
    links = []
    for other_id in person["linked"]:
        if other_id in files and other_id != person["id"]:
            links.append({"id": other_id, **files[other_id]})
    return links


def build_site(out=None):
    """Write the whole website into a folder (default ~/HealthDash/site). Returns a summary."""
    out = Path(out or config.site_dir())
    building = out.with_name(out.name + ".building")
    shutil.rmtree(building, ignore_errors=True)
    (building / "data").mkdir(parents=True)
    (building / "static").mkdir()
    for name in ["app.js", "charts.js", "site.js", "style.css", "favicon.svg", "apple-touch-icon.png", "icon-512.png",
                 "manifest.json"]:
        shutil.copy(STATIC / name, building / "static" / name)
    shutil.copy(TEMPLATES / "site_index.html", building / "index.html")

    with_phone = settings.load()["phone_app"]
    mailboxes = []
    published = []
    skipped = []
    files = {}
    salts = {}
    for person in db.get_people():   # first everyone's file name and key, because links need them
        passphrase = person.get("publish_passphrase")
        if not passphrase_problem(passphrase):
            salts[person["id"]] = os.urandom(16)
            files[person["id"]] = {"name": person["name"],
                                   "file": secrets.token_hex(8) + ".json",   # random, so file names reveal nothing
                                   "key": to_text(make_key(passphrase, salts[person["id"]]))}
    for person in db.get_people():
        problem = passphrase_problem(person.get("publish_passphrase"))
        if problem:
            skipped.append({"name": person["name"], "reason": problem})
            continue
        payload = build_payload(person["id"], include_pdf=True)
        own = {"links": links_of(person, files)}
        if with_phone:
            keys = phone.keys_for(person)
            own["phone"] = {"token": keys["token"], "key": keys["key"]}
            mailboxes.append(keys["mailbox"])
        blob = encrypt(payload, person["publish_passphrase"], salts[person["id"]])
        blob["own"] = encrypt(own, person["publish_passphrase"])
        (building / "data" / files[person["id"]]["file"]).write_text(json.dumps(blob))
        published.append(person["name"])

    (building / "data" / "manifest.json").write_text(json.dumps({"files": [entry["file"] for entry in files.values()]}))
    (building / "robots.txt").write_text("User-agent: *\nDisallow: /\n")

    # The same headers, in the formats Vercel and Netlify/Cloudflare expect.
    header_list = []
    for key, value in HEADERS.items():
        header_list.append({"key": key, "value": value})
    vercel = {"headers": [{"source": "/(.*)", "headers": header_list}]}
    if with_phone:
        shutil.copytree(PHONE, building / "bp")
        shutil.copytree(API, building / "api")
        (building / "api" / "_people.js").write_text("module.exports = " + json.dumps(mailboxes) + ";\n")
        # Every 15 minutes is the most often Vercel's free plan allows.
        vercel["schedules"] = {"reminders": {"schedule": "*/15 * * * *", "path": "/api/remind",
                                             "requestMethod": "GET"}}
    (building / "vercel.json").write_text(json.dumps(vercel, indent=2))
    lines = ["/*"]
    for key, value in HEADERS.items():
        lines.append("  " + key + ": " + value)
    (building / "_headers").write_text("\n".join(lines) + "\n")

    # Keep the folders that link this folder to the hosting service (made by `vercel link`
    # or `netlify link`). Without them, the next deploy wouldn't know which website to update.
    for link_folder in KEEP_FOLDERS:
        if (out / link_folder).is_dir():
            shutil.copytree(out / link_folder, building / link_folder)

    # Swap the new site in only once it's complete.
    shutil.rmtree(out, ignore_errors=True)
    building.rename(out)
    return {"out": str(out), "published": published, "skipped": skipped}


# ---------------------------------------------------------------------------------
# Is the website out of date?
#
# After each successful deploy we save a short code ("fingerprint") of everything the website
# is made from. If today's codes are different, something changed since, and we can say what.
# ---------------------------------------------------------------------------------
WHAT_CHANGED = {
    "data": "new or changed readings, test results or health data",
    "people": "a change to a profile, goal, passphrase or linked account",
    "settings": "the phone app was switched on or off",
    "code": "a new version of HealthDash",
}
CODE_FINGERPRINT = []


def fingerprint_of(value):
    return hashlib.sha256(json.dumps(value, default=str, sort_keys=True).encode()).hexdigest()


def code_fingerprint():
    """The program's own files. Worked out once: they only matter after a restart."""
    if not CODE_FINGERPRINT:
        digest = hashlib.sha256()
        for file in sorted(HERE.rglob("*")):
            if file.is_file() and file.suffix in [".py", ".js", ".css", ".html", ".json", ".svg", ".png"]:
                digest.update(str(file.relative_to(HERE)).encode() + file.read_bytes())
        CODE_FINGERPRINT.append(digest.hexdigest())
    return CODE_FINGERPRINT[0]


def website_fingerprint():
    """The codes for everything on the website now. Only counts people who are published."""
    people = []
    data = []
    for person in db.get_people():
        if passphrase_problem(person.get("publish_passphrase")):
            continue
        people.append([person[field] for field in ["id", "name", "birth_year", "sex", "medications", "goals",
                                                   "publish_passphrase", "health_facts", "city", "visit", "linked"]])
        # bit_xor(hash(...)) boils all the readings down to one number that changes if any of them does.
        data.append([
            db.query_value("SELECT count(*) FROM bp_readings WHERE person_id = ?", [person["id"]]),
            db.query_value("""SELECT bit_xor(hash(ts, systolic, diastolic, pulse, tags, note))
                              FROM bp_readings WHERE person_id = ?""", [person["id"]]),
            db.query_value("""SELECT bit_xor(hash(day, test, typed_value, typed_unit))
                              FROM lab_results WHERE person_id = ?""", [person["id"]]),
            db.query_value("""SELECT bit_xor(hash(id, ts, sit_sys, one_sys, three_sys))
                              FROM standing_checks WHERE person_id = ?""", [person["id"]]),
            # Only whether there's weather at all: a new day of it isn't worth a republish.
            db.query_value("SELECT count(*) > 0 FROM weather WHERE person_id = ?", [person["id"]]),
            db.query_value("SELECT max(id) FROM uploads WHERE person_id = ? AND status = 'done'", [person["id"]])])
    return {"data": fingerprint_of(data), "people": fingerprint_of(people), "code": code_fingerprint(),
            "settings": fingerprint_of(settings.load()["phone_app"])}


def remember_deployed(fingerprint):
    (config.home() / "deployed.json").write_text(json.dumps(fingerprint))


def website_changes():
    """What has changed since the website was last deployed: a list of phrases, empty if nothing."""
    if all(passphrase_problem(person.get("publish_passphrase")) for person in db.get_people()):
        return []   # nobody is on the website
    try:
        deployed = json.loads((config.home() / "deployed.json").read_text())
    except (OSError, json.JSONDecodeError):
        return ["HealthDash itself, which hasn't been deployed since it was updated"]
    now = website_fingerprint()
    return [words for part, words in WHAT_CHANGED.items() if deployed.get(part) != now[part]]


def check_passphrase(passphrase, out=None):
    """
    Which dashboard does this passphrase open in the site that was last built?
    Returns that person's name, or None if it opens none of them. Slow on purpose
    (about half a second per person), just like on the website.
    """
    passphrase = passphrase.strip()
    data = Path(out or config.site_dir()) / "data"
    if not passphrase or not (data / "manifest.json").exists():
        return None
    for filename in json.loads((data / "manifest.json").read_text())["files"]:
        blob = json.loads((data / filename).read_text())
        try:
            return decrypt(blob, passphrase)["person"]["name"]
        except Exception:
            continue   # wrong key for this file; try the next
    return None
