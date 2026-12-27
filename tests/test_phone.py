"""The phone app: from a locked reading on the phone, through the website's mailbox, to the Mac."""

import base64
import json
import os
import re
import shutil
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from healthdash import db, phone, settings
from healthdash.analysis import bp_category
from healthdash.publish import build_site, decrypt

HERE = Path(__file__).parent
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
PASSPHRASE = "correct horse battery staple"


def lock(message, message_id, key):
    """What lock() in phone.js does."""
    iv = os.urandom(12)
    locked = AESGCM(base64.b64decode(key)).encrypt(iv, json.dumps(message).encode(),
                                                   ("healthdash-phone-v1:" + message_id).encode())
    return {"id": message_id, "box": base64.b64encode(iv + locked).decode()}


def start_website(site, **environment):
    with socket.socket() as finder:
        finder.bind(("127.0.0.1", 0))
        port = finder.getsockname()[1]
    process = subprocess.Popen(["node", str(HERE / "phone_website.js"), str(site), str(port)],
                               stdout=subprocess.PIPE, text=True, env=dict(os.environ, **environment))
    assert process.stdout.readline().strip() == "ready"
    return process, "http://127.0.0.1:" + str(port)


@pytest.fixture
def website(home):
    """Dad's site with the phone app, running on this computer. Gives what the tests need."""
    dad = db.add_person("Dad", publish_passphrase=PASSPHRASE)
    settings.save({"phone_app": True})
    build_site()
    process, address = start_website(home / "site")
    settings.save({"site_url": address})
    keys = phone.keys_for(db.get_person(dad))

    def ask(token=keys["token"], **request):
        return httpx.post(address + "/api/phone", json=request, headers={"Authorization": "Bearer " + token})

    yield {"dad": dad, "address": address, "keys": keys, "ask": ask, "site": home / "site"}
    process.kill()


def readings(person_id):
    return db.query("SELECT * FROM bp_readings WHERE person_id = ? ORDER BY ts", [person_id]).to_dict("records")


def subscription():
    """A pretend phone's notification address and keys."""
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    text = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": text(public), "auth": text(os.urandom(16))}}


def test_the_phone_app_is_only_published_when_switched_on(home):
    db.add_person("Dad", publish_passphrase=PASSPHRASE)
    db.add_person("Mom")
    build_site()
    site = home / "site"
    assert not (site / "bp").exists() and not (site / "api").exists()
    assert "schedules" not in json.loads((site / "vercel.json").read_text())

    settings.save({"phone_app": True})
    build_site()
    keys = phone.keys_for(db.get_person_by_name("Dad"))
    name = json.loads((site / "data/manifest.json").read_text())["files"][0]
    blob = json.loads((site / "data" / name).read_text())
    assert "phone" not in decrypt(blob, PASSPHRASE)   # that part can be opened by linked people too
    assert decrypt(blob["own"], PASSPHRASE)["phone"] == {"token": keys["token"], "key": keys["key"]}
    assert keys["mailbox"] in (site / "api/_people.js").read_text()   # Dad only: Mom has no passphrase
    assert len(re.findall("[0-9a-f]{64}", (site / "api/_people.js").read_text())) == 1
    for file in site.rglob("*"):   # the keys themselves are never in the open
        if file.is_file():
            assert keys["token"].encode() not in file.read_bytes() and keys["key"].encode() not in file.read_bytes()
    build_site()
    assert phone.keys_for(db.get_person_by_name("Dad")) == keys   # a rebuild doesn't disconnect the phones


@needs_node
def test_readings_travel_from_the_phone_to_the_mac(website):
    key, ask, dad = website["keys"]["key"], website["ask"], website["dad"]
    first = {"type": "add", "id": "reading-1", "ts": "2026-03-01T07:30", "sys": 128, "dia": 82, "pulse": 70}
    second = {"type": "add", "id": "reading-2", "ts": "2026-03-01T19:30", "sys": 131, "dia": 84, "pulse": None}
    batch = [lock(first, "message-1", key), lock(second, "message-2", key)]
    assert ask(do="add", messages=batch, day="2026-03-01").status_code == 200
    stored = httpx.get(website["address"] + "/_test").json()["redis"]
    assert stored and all(name.startswith("healthdash:") for name in stored)   # safe to share the database
    assert "128" not in json.dumps([m["box"] for m in ask(do="pull").json()["messages"]])

    changed = []
    phone.check_once(changed.append)
    assert phone.STATUS["problem"] is None and changed == [dad]
    assert [(r["systolic"], r["diastolic"], r["source"]) for r in readings(dad)] == [
        (128, 82, "Phone app"), (131, 84, "Phone app")]
    assert ask(do="pull").json()["messages"] == []                       # removed once saved

    ask(do="add", messages=batch, day="2026-03-01")                      # the phone sends them again...
    phone.check_once(changed.append)
    assert len(readings(dad)) == 2 and changed == [dad]                  # ...nothing is doubled

    ask(do="add", messages=[lock({"type": "delete", "id": "reading-1"}, "message-3", key)], day="2026-03-01")
    phone.check_once(changed.append)
    assert [r["systolic"] for r in readings(dad)] == [131]


@needs_node
def test_bad_messages_do_no_harm(website):
    key, ask, dad = website["keys"]["key"], website["ask"], website["dad"]
    good = {"type": "add", "id": "reading-1", "ts": "2026-03-01T07:30", "sys": 128, "dia": 82}
    ask(do="add", day="2026-03-01", messages=[
        lock({"type": "add", "id": "x", "ts": "nonsense", "sys": 1, "dia": 2}, "message-1", key),
        lock(dict(good, id="future", ts="2199-01-01T07:30"), "message-2", key),
        lock(dict(good, sys=80, dia=120), "message-3", key),
        lock(good, "message-4", key),
        lock(good, "message-5", base64.b64encode(b"x" * 32).decode())])
    phone.check_once()
    assert len(readings(dad)) == 1
    assert "unlocked" in phone.STATUS["problem"]                         # says so...
    assert [m["id"] for m in ask(do="pull").json()["messages"]] == ["message-5"]   # ...and keeps it


@needs_node
def test_strangers_cannot_use_the_mailbox(website):
    ask = website["ask"]
    assert ask(token="0" * 64, do="pull").status_code == 401
    assert ask(token="nonsense", do="pull").status_code == 401
    assert ask(do="constructor").status_code == 400
    assert ask(do="add", messages=[{"id": "../../etc", "box": "x"}]).status_code == 400
    wrong = subscription()
    for address in ["https://example.com/x", "http://web.push.apple.com/x", "https://evilpush.apple.com.example.com/x"]:
        wrong["endpoint"] = address
        answer = ask(do="settings", device="device-1", on=True, times=["08:00"], tz="UTC", lang="en", sub=wrong)
        assert answer.status_code == 400


@needs_node
def test_reminders_go_out_once_and_not_after_measuring(website):
    ask, address, key = website["ask"], website["address"], website["keys"]["key"]
    now = datetime.now(timezone.utc)
    # A time zone in which it's between noon and 1 pm now, so the test works at any hour.
    offset = now.hour - 12
    zone = "Etc/GMT" + ("+" if offset >= 0 else "") + str(offset)
    today = (now - timedelta(hours=offset)).strftime("%Y-%m-%d")

    def inside():
        return httpx.get(address + "/_test").json()

    def choose(times, on=True):
        return ask(do="settings", device="device-1", on=on, times=times, tz=zone, lang="zh", sub=subscription())

    assert choose(["11:30"]).status_code == 200
    assert httpx.get(address + "/api/remind").json()["sent"] == 0        # 11:30 had passed when it was chosen

    # Pretend it was chosen yesterday.
    script = """
      const {dueSlot} = require(process.argv[1]);
      const now = Date.now(), p = {on: true, sub: {}, tz: process.argv[2], times: JSON.parse(process.argv[3]), since: now - 864e5};
      console.log(JSON.stringify([dueSlot(p, null, now), dueSlot(p, process.argv[4], now), dueSlot({...p, on: false}, null, now)]));"""

    def due(times):
        finished = subprocess.run(["node", "-e", script, str(website["site"] / "api/remind.js"), zone,
                                   json.dumps(times), today], capture_output=True, text=True, check=True)
        return json.loads(finished.stdout)

    assert due(["11:30", "19:00"]) == [{"slot": 0, "day": today}, None, None]
    assert due(["08:00", "11:30"])[0] == {"slot": 1, "day": today}       # the second reminder
    assert due(["08:00", "19:00"])[0] is None                            # too late, and too early

    # For real: a reminder for this very minute.
    if datetime.now().second > 55:
        time.sleep(6)   # don't let the minute change half-way
    minute = (datetime.now(timezone.utc) - timedelta(hours=offset)).strftime("%H:%M")
    assert choose([minute]).status_code == 200
    before = len(inside()["pushes"])
    httpx.post(address + "/_test/status?is=500")
    assert httpx.get(address + "/api/remind").json()["sent"] == 0        # the service is down...
    httpx.post(address + "/_test/status?is=201")
    assert httpx.get(address + "/api/remind").json()["sent"] == 1        # ...so it's tried again
    assert httpx.get(address + "/api/remind").json()["sent"] == 0        # and then never twice
    assert len(inside()["pushes"]) == before + 2

    # An app that was removed is forgotten.
    httpx.post(address + "/_test/status?is=410")
    assert ask(do="test", device="device-1").status_code == 502


@needs_node
def test_the_test_notification_can_be_read_by_the_phone(website):
    ask = website["ask"]
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    auth = os.urandom(16)
    text = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")
    raw_from = lambda t: base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))
    sub = {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": text(public), "auth": text(auth)}}
    ask(do="settings", device="device-1", on=True, times=["08:00"], tz="Asia/Shanghai", lang="zh", sub=sub)
    assert ask(do="test", device="device-1").status_code == 200
    push = httpx.get(website["address"] + "/_test").json()["pushes"][-1]

    # Unlock it the way a phone does (RFC 8291).
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def stretch(secret, salt, info, length):
        return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)

    body = raw_from(push["body"])
    salt, sender, locked = body[:16], body[21:86], body[86:]
    shared = private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
    secret = stretch(shared, auth, b"WebPush: info\0" + public + sender, 32)
    plain = AESGCM(stretch(secret, salt, b"Content-Encoding: aes128gcm\0", 16)).decrypt(
        stretch(secret, salt, b"Content-Encoding: nonce\0", 12), locked, None)
    assert plain[-1] == 2 and json.loads(plain[:-1]) == {"kind": "test", "lang": "zh"}

    # The signature is ours, and says what Apple checks for.
    token, public_key = re.fullmatch(r"vapid t=(.+), k=(.+)", push["headers"]["Authorization"]).groups()
    assert public_key == ask(do="key").json()["key"]
    unsigned, signature = token.rsplit(".", 1)
    raw = raw_from(signature)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw_from(public_key)).verify(
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
        unsigned.encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(raw_from(unsigned.split(".")[1]))
    assert claims["aud"] == "https://web.push.apple.com" and claims["sub"].startswith("https://")


@needs_node
def test_a_missing_database_says_what_to_do(website):
    process, address = start_website(website["site"], NO_DATABASE="1")
    try:
        settings.save({"site_url": address})
        phone.check_once()
        assert "Upstash" in phone.STATUS["problem"]
    finally:
        process.kill()
    settings.save({"site_url": ""})
    phone.check_once()
    assert "site address" in phone.STATUS["problem"]


def test_every_phone_sentence_is_in_both_languages_and_used():
    folder = HERE.parent / "healthdash/web/phone"
    words = (folder / "words.js").read_text()
    pairs = re.findall(r'(\w+): \["([^"]*)", "([^"]*)"\]', words)
    assert len(pairs) > 80
    code = (folder / "phone.js").read_text() + (folder / "sw.js").read_text()
    for name, english, chinese in pairs:
        assert english and chinese, name
        assert ("{n}" in english) == ("{n}" in chinese), name
        if chinese not in ["SYS", "DIA"]:
            assert re.search("[\u4e00-\u9fff]", chinese), name
    names = {name for name, _, _ in pairs}
    for used in re.findall(r'\bt\("(\w+)"[,)]', code):
        assert used in names, used


@needs_node
def test_phone_uses_the_same_blood_pressure_limits_as_the_dashboard():
    code = (HERE.parent / "healthdash/web/phone/phone.js").read_text()
    level = re.search(r"  function level\(sys, dia\) \{.*?\n  \}", code, re.S).group(0)
    pairs = [(s, d) for s in range(90, 190) for d in [60, 79, 80, 89, 90, 120, 121]]
    script = level + ";console.log(JSON.stringify(" + json.dumps(pairs) + ".map(([s, d]) => level(s, d))))"
    finished = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(finished.stdout) == [bp_category(s, d)[1] for s, d in pairs]


@needs_node
@pytest.mark.parametrize("url, token, problem", [
    ('"https://redis.test/"', ' "t" ', None),                               # pasted with quote marks and spaces
    ("UPSTASH_REDIS_REST_URL=https://redis.test", "UPSTASH_REDIS_REST_TOKEN=t", None),
    ("rediss://default:t@redis.test:6379", "t", "starts with https://"),
    ("https://redis.test", "wrong", "didn't accept"),
    ("https://console.upstash.com/redis/abc", "t", "leads to a web page"),
])
def test_database_values_pasted_in_different_ways(website, url, token, problem):
    process, address = start_website(website["site"], UPSTASH_REDIS_REST_URL=url, UPSTASH_REDIS_REST_TOKEN=token)
    try:
        settings.save({"site_url": address})
        phone.check_once()
        if problem is None:
            assert phone.STATUS["problem"] is None
        else:
            assert problem in phone.STATUS["problem"]
    finally:
        process.kill()


def test_the_phone_app_has_its_own_icon():
    """Every icon it names exists, and none is the dashboard's."""
    from healthdash import publish
    folder = publish.PHONE
    text = "".join((folder / name).read_text() for name in ["index.html", "manifest.json", "sw.js"])
    icons = set(re.findall(r"/[a-z]+/[a-z0-9-]+\.(?:png|svg)", text))
    assert icons == {"/bp/icon-180.png", "/bp/icon-512.png"}
    for icon in icons:
        assert (folder / icon.split("/")[-1]).read_bytes() != (publish.STATIC / "icon-512.png").read_bytes()
