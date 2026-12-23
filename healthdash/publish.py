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


def encrypt(payload, passphrase):
    """Lock a dictionary with a passphrase. Returns a dictionary that's safe to publish."""
    salt = os.urandom(16)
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
    files = []
    for person in db.get_people():
        problem = passphrase_problem(person.get("publish_passphrase"))
        if problem:
            skipped.append({"name": person["name"], "reason": problem})
            continue
        payload = build_payload(person["id"], include_pdf=True)
        if with_phone:
            keys = phone.keys_for(person)
            payload["phone"] = {"token": keys["token"], "key": keys["key"]}
            mailboxes.append(keys["mailbox"])
        blob = encrypt(payload, person["publish_passphrase"])
        filename = secrets.token_hex(8) + ".json"   # random, so file names reveal nothing
        (building / "data" / filename).write_text(json.dumps(blob))
        files.append(filename)
        published.append(person["name"])

    (building / "data" / "manifest.json").write_text(json.dumps({"files": files}))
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
