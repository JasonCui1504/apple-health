"""Build the read-only, encrypted static site for health.<your-domain>.

Each person's dashboard payload is gzipped and encrypted with AES-256-GCM using a key
derived from *their* passphrase (PBKDF2-SHA256, 600k iterations). The host only ever
stores ciphertext; decryption happens in the viewer's browser with WebCrypto. The page
shows a single passphrase box and lists no names: whichever blob the passphrase opens
is the dashboard you see.
"""

from __future__ import annotations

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

from . import config
from .db import Store
from .payload import build

ITERATIONS = 600_000
STATIC = Path(__file__).parent / "web" / "static"
TEMPLATES = Path(__file__).parent / "web" / "templates"
WORDS = Path(__file__).parent / "data" / "words.txt"


def suggest_passphrase(n: int = 6) -> str:
    words = [w.strip() for w in WORDS.read_text().split() if w.strip()]
    return "-".join(secrets.choice(words) for _ in range(n))


def passphrase_problem(p: str | None) -> str | None:
    if not p:
        return "No passphrase set."
    if len(p) < 16:
        return "Passphrase is too short (use at least 16 characters; 4–5 random words is ideal)."
    return None


def _key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt(payload: dict, passphrase: str) -> dict:
    salt, iv = os.urandom(16), os.urandom(12)
    data = gzip.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"), mtime=0)
    ct = AESGCM(_key(passphrase, salt)).encrypt(iv, data, b"healthdash-v1")
    b64 = lambda b: base64.b64encode(b).decode()
    return {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITERATIONS, "salt": b64(salt), "iv": b64(iv),
            "aad": "healthdash-v1", "ct": b64(ct)}


def decrypt(blob: dict, passphrase: str) -> dict:
    """Python mirror of the browser code; used by tests and `healthdash verify-site`."""
    b = lambda k: base64.b64decode(blob[k])
    data = AESGCM(_key(passphrase, b("salt"))).decrypt(b("iv"), b("ct"), blob["aad"].encode())
    return json.loads(gzip.decompress(data))


def build_site(store: Store, out: Path | None = None) -> dict:
    out = Path(out or config.site_dir())
    tmp = out.with_name(out.name + ".building")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "data").mkdir(parents=True)
    (tmp / "static").mkdir()
    for f in ("app.js", "charts.js", "site.js", "style.css", "favicon.svg"):
        shutil.copy(STATIC / f, tmp / "static" / f)
    shutil.copy(TEMPLATES / "site_index.html", tmp / "index.html")

    published, skipped, files = [], [], []
    for person in store.people():
        problem = passphrase_problem(person.get("publish_passphrase"))
        if problem:
            skipped.append({"name": person["name"], "reason": problem})
            continue
        blob = encrypt(build(store, person["id"]), person["publish_passphrase"])
        name = secrets.token_hex(8) + ".json"   # random, so file names reveal nothing
        (tmp / "data" / name).write_text(json.dumps(blob))
        files.append(name)
        published.append(person["name"])
    (tmp / "data" / "manifest.json").write_text(json.dumps({"files": files}))
    (tmp / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    (tmp / "vercel.json").write_text(json.dumps({
        "headers": [{"source": "/(.*)", "headers": [
            {"key": "X-Robots-Tag", "value": "noindex, nofollow"},
            {"key": "Cache-Control", "value": "no-store"},
            {"key": "Referrer-Policy", "value": "no-referrer"},
            {"key": "X-Content-Type-Options", "value": "nosniff"},
            {"key": "Content-Security-Policy", "value":
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"},
        ]}]}, indent=2))
    (tmp / "_headers").write_text(  # same headers for Cloudflare Pages / Netlify
        "/*\n  X-Robots-Tag: noindex, nofollow\n  Cache-Control: no-store\n  Referrer-Policy: no-referrer\n"
        "  X-Content-Type-Options: nosniff\n  Content-Security-Policy: default-src 'self'; script-src 'self'; "
        "style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'none'\n")
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return {"out": str(out), "published": published, "skipped": skipped}
