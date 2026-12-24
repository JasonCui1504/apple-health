"""
The phone app: Mom and Dad type a blood pressure reading on their phone, and it ends up here.

The phone can't reach this Mac, so the website keeps a small mailbox for each person:

    phone  --locks the reading-->  mailbox on the website  <--collects every 2 minutes--  this Mac

The phone locks (encrypts) each reading before sending it, and only this Mac and that phone
have the key, so the mailbox can't be read by anyone else. Once a reading is saved here, it's
removed from the mailbox.

Each person has one random secret. Two things are made from it:
    token   proves to the website that this phone (or this Mac) may use the mailbox
    key     locks and unlocks the readings
The phone receives both inside the person's locked dashboard, so typing the passphrase once
is all the setup it needs.
"""

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import traceback
from datetime import datetime, timedelta

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from healthdash import db, settings
from healthdash.ingest.blood_pressure import delete_phone_reading, save_phone_reading
from healthdash.metrics import rebuild_daily
from healthdash.standing import delete_check, save_check

LABEL = "healthdash-phone-v1:"
SECONDS_BETWEEN_CHECKS = 120

# How the last check went (shown on the Publish page).
STATUS = {"at": None, "problem": None, "phones": {}}


# ---------------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------------
def keys_for(person):
    """The person's token, key and mailbox name. Makes their secret the first time."""
    secret = person.get("phone_secret")
    if not secret:
        secret = secrets.token_hex(32)
        db.update_person(person["id"], phone_secret=secret)
        person["phone_secret"] = secret
    token = hmac.new(bytes.fromhex(secret), b"token", hashlib.sha256).hexdigest()
    key = hmac.new(bytes.fromhex(secret), b"key", hashlib.sha256).digest()
    return {"token": token, "key": base64.b64encode(key).decode(),
            "mailbox": hashlib.sha256(token.encode()).hexdigest()}


def unlock(box, message_id, key):
    """Decrypt one message from the phone. The first 12 bytes are the IV, the rest is the message."""
    raw = base64.b64decode(box)
    plain = AESGCM(base64.b64decode(key)).decrypt(raw[:12], raw[12:], (LABEL + message_id).encode())
    return json.loads(plain)


# ---------------------------------------------------------------------------------
# Collecting readings
# ---------------------------------------------------------------------------------
DATABASE_PROBLEMS = {
    "database-address": "UPSTASH_REDIS_REST_URL has to be the address that starts with https:// (not redis://).",
    "database-not-upstash": "UPSTASH_REDIS_REST_URL leads to a web page, not to the database. It should end in .upstash.io.",
    "database-unreachable": "Nothing answers at UPSTASH_REDIS_REST_URL. Check it's complete, and that the database still exists.",
    "database-token": "Upstash didn't accept UPSTASH_REDIS_REST_TOKEN. Copy it again.",
    "database-read-only": "UPSTASH_REDIS_REST_TOKEN is the read-only one. Use the standard token.",
    "database-limit": "The Upstash database has reached its limit.",
}


class PhoneProblem(Exception):
    """Something went wrong, with a message for the Publish page."""


def site_address():
    address = settings.load()["site_url"].strip().rstrip("/")
    if not address:
        raise PhoneProblem("Fill in the site address above, so this Mac knows where to collect readings.")
    if "://" not in address:
        address = "https://" + address
    if not address.startswith(("https://", "http://127.0.0.1")):
        raise PhoneProblem("The site address has to start with https://")
    return address


def ask_website(client, address, token, **request):
    try:
        response = client.post(address + "/api/phone", json=request, headers={"Authorization": "Bearer " + token})
    except httpx.HTTPError:
        raise PhoneProblem("Couldn't reach " + address + ". It tries again every 2 minutes.")
    if response.status_code == 200:
        return response.json()
    if response.status_code == 503:
        raise PhoneProblem("The website has no database yet. Connect Upstash in Vercel (step 1), with "
                           "Production ticked, then Build and deploy again.")
    if response.status_code == 502:
        code = response.json().get("error", "")
        raise PhoneProblem("The website can't use its database. " + DATABASE_PROBLEMS.get(code, "(" + code + ")")
                           + " After changing it in Vercel, Build and deploy again.")
    if response.status_code in [401, 404, 405]:
        raise PhoneProblem("The website doesn't have the phone app yet, or it's out of date: Build and deploy.")
    try:
        code = " (" + response.json()["error"] + ")"
    except (ValueError, KeyError, TypeError):
        code = ""
    raise PhoneProblem("The website answered with error " + str(response.status_code) + code + ". "
                       "If HealthDash was just updated, Build and deploy first.")


def save_message(person_id, message):
    """Do what one message from the phone says. Returns True if anything changed."""
    if message["type"] == "delete":
        return delete_phone_reading(person_id, str(message["id"]))
    if message["type"] == "delete_standing":
        return delete_check(person_id, phone_id=str(message["id"]))
    if message["type"] in ["add", "standing"]:
        when = datetime.fromisoformat(message["ts"]).replace(tzinfo=None)
        if when > datetime.now() + timedelta(days=2):   # 2 days: allows for any time zone
            raise ValueError("reading is dated in the future")
        if message["type"] == "standing":   # the sitting reading also arrives by itself, as an "add"
            return save_check(person_id, when, message["sit"], message.get("one"), message.get("three"),
                              bool(message.get("dizzy")), phone_id=str(message["id"]))
        pulse = message.get("pulse")
        return save_phone_reading(person_id, str(message["id"]), when, float(message["sys"]), float(message["dia"]),
                                  float(pulse) if pulse else None)
    raise ValueError("unknown message type")


def collect_for_person(client, address, person):
    """Bring in one person's waiting readings. Returns True if there was anything new."""
    keys = keys_for(person)
    answer = ask_website(client, address, keys["token"], do="pull")
    changed = False
    finished = []
    unreadable = 0
    for waiting in answer["messages"]:
        try:
            message = unlock(waiting["box"], waiting["id"], keys["key"])
        except (InvalidTag, ValueError):
            unreadable = unreadable + 1   # leave it there: better to ask than to lose a reading
            continue
        try:
            changed = save_message(person["id"], message) or changed
        except (ValueError, KeyError, TypeError) as error:
            print("[phone] skipped a message that makes no sense:", error, flush=True)
        finished.append(waiting["id"])
    if changed:
        rebuild_daily(person["id"])
    if finished:
        ask_website(client, address, keys["token"], do="ack", ids=finished)
    STATUS["phones"][person["id"]] = answer["phones"]
    if unreadable:
        raise PhoneProblem(str(unreadable) + " reading(s) from " + person["name"] + "'s phone couldn't be unlocked.")
    return changed


def check_once(when_changed=None, client=None):
    """Collect everyone's readings, and nudge the website to send any reminder that's due."""
    problem = None
    client = client or httpx.Client(timeout=20)
    with client:
        try:
            address = site_address()
            for person in db.get_people():
                if not person.get("publish_passphrase"):
                    continue
                try:
                    changed = collect_for_person(client, address, person)
                except PhoneProblem as this_problem:   # still try the other people
                    problem = str(this_problem)
                    continue
                if changed and when_changed is not None:
                    when_changed(person["id"])
            client.get(address + "/api/remind")
        except PhoneProblem as this_problem:
            problem = str(this_problem)
        except httpx.HTTPError:
            problem = problem or "Couldn't reach the website. It tries again every 2 minutes."
    STATUS["at"] = datetime.now().strftime("%b %-d, %-I:%M %p")
    STATUS["problem"] = problem


def check_forever(when_changed):
    while True:
        if settings.load()["phone_app"]:
            try:
                check_once(when_changed)
            except Exception:   # keep going whatever happens
                traceback.print_exc()
                STATUS["problem"] = "Something unexpected went wrong. The details are in healthdash.log."
        time.sleep(SECONDS_BETWEEN_CHECKS)


def start_phone_helper(when_changed=None):
    threading.Thread(target=check_forever, args=[when_changed], daemon=True).start()
