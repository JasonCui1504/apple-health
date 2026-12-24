// Shared by api/phone.js and api/remind.js. No packages needed: only what Node has built in.
//
// What the online database (Upstash Redis) holds, per person. "box" is a scrambled name.
// Every name really starts with "healthdash:", so the database can be shared with another project.
//   box:<box>    readings waiting for the Mac to collect. Encrypted on the phone; unreadable here.
//   dev:<box>    each phone's reminder settings (times, time zone, language, where to push)
//   day:<box>    the date of the latest reading, so nobody is reminded after measuring
//   sent:...     "this reminder already went out today" (disappears after 2 days)
//   vapid        the key that signs our notifications (made the first time it's needed)
"use strict";
const crypto = require("crypto");
const PEOPLE = require("./_people.js"); // which boxes exist; written by publish.py

const b64u = (bytes) => Buffer.from(bytes).toString("base64url");
const sha256 = (text) => crypto.createHash("sha256").update(text).digest("hex");

// ---- database -----------------------------------------------------------------------
const PREFIX = "healthdash:";
class NotSetUp extends Error {}
class DatabaseProblem extends Error {}

// A setting from Vercel. Forgives what copying easily adds: spaces, quote marks, or "NAME=" in front.
function setting(...names) {
  for (const name of names) {
    const value = (process.env[name] || "").trim().replace(/^[A-Z_]+=/, "").replace(/^["']|["']$/g, "").trim();
    if (value) return value;
  }
  return "";
}

async function redis(...commands) {
  const url = setting("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL");
  const token = setting("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN");
  if (!url || !token) throw new NotSetUp("no database connected");
  if (!url.startsWith("https://")) throw new DatabaseProblem("database-address");   // e.g. the redis:// one
  let r;
  try { r = await fetch(url.replace(/\/$/, "") + "/pipeline", {
    method: "POST", headers: { Authorization: "Bearer " + token }, // In every command we use, the second word is the name of the thing.
    body: JSON.stringify(commands.map(([command, name, ...rest]) => [command, PREFIX + name, ...rest])),
  }); } catch (e) { console.error("Database:", e.message); throw new DatabaseProblem("database-unreachable"); }
  if (r.status === 401 || r.status === 403) throw new DatabaseProblem("database-token");
  if (!r.ok) { console.error("Database answered", r.status); throw new DatabaseProblem("database-" + r.status); }
  const answers = await r.json().catch(() => null);
  // A web page instead of data: the address is some other website, such as Upstash's own.
  if (!Array.isArray(answers)) throw new DatabaseProblem("database-not-upstash");
  return answers.map((x) => {
    if (x.error) {   // a read-only token can read but gets NOPERM when saving
      console.error("Database:", x.error);
      throw new DatabaseProblem(/NOPERM/i.test(x.error) ? "database-read-only" : /limit/i.test(x.error) ? "database-limit" : "database-refused");
    }
    return x.result;
  });
}

// Redis returns a hash as [name, value, name, value, ...]
function pairs(list) {
  const out = [];
  for (let i = 0; i < (list || []).length; i += 2) out.push([list[i], JSON.parse(list[i + 1])]);
  return out;
}

// ---- who is calling -------------------------------------------------------------------
// A phone or the Mac proves itself with a long random token. We only keep its fingerprint.
function boxFor(req) {
  const match = /^Bearer ([0-9a-f]{64})$/.exec(req.headers.authorization || "");
  if (!match) return null;
  const box = sha256(match[1]);
  return PEOPLE.includes(box) ? box : null;
}

// ---- push notifications (RFC 8291 encryption, RFC 8292 signature) ----------------------
async function vapidKeys() {
  let [saved] = await redis(["GET", "vapid"]);
  if (!saved) {
    const { privateKey } = crypto.generateKeyPairSync("ec", { namedCurve: "P-256" });
    // NX: if two requests get here at once, the first one wins and both use that key.
    [, saved] = await redis(["SET", "vapid", JSON.stringify(privateKey.export({ format: "jwk" })), "NX"], ["GET", "vapid"]);
  }
  const jwk = JSON.parse(saved);
  const publicKey = b64u(Buffer.concat([Buffer.from([4]), Buffer.from(jwk.x, "base64url"), Buffer.from(jwk.y, "base64url")]));
  return { jwk, publicKey };
}

function vapidHeader(endpoint, keys, contact) {
  const part = (o) => b64u(JSON.stringify(o));
  const claims = { aud: new URL(endpoint).origin, exp: Math.floor(Date.now() / 1000) + 12 * 3600, sub: contact };
  const unsigned = part({ typ: "JWT", alg: "ES256" }) + "." + part(claims);
  const key = crypto.createPrivateKey({ key: keys.jwk, format: "jwk" });
  const signature = crypto.sign("sha256", Buffer.from(unsigned), { key, dsaEncoding: "ieee-p1363" });
  return "vapid t=" + unsigned + "." + b64u(signature) + ", k=" + keys.publicKey;
}

function encryptPush(text, subscription, fixed = {}) {
  const phoneKey = Buffer.from(subscription.keys.p256dh, "base64url");
  const auth = Buffer.from(subscription.keys.auth, "base64url");
  const ecdh = crypto.createECDH("prime256v1");
  if (fixed.privateKey) ecdh.setPrivateKey(fixed.privateKey); else ecdh.generateKeys();
  const ourKey = ecdh.getPublicKey();
  const salt = fixed.salt || crypto.randomBytes(16);
  const hkdf = (secret, s, info, n) => Buffer.from(crypto.hkdfSync("sha256", secret, s, info, n));
  const ikm = hkdf(ecdh.computeSecret(phoneKey), auth, Buffer.concat([Buffer.from("WebPush: info\0"), phoneKey, ourKey]), 32);
  const cipher = crypto.createCipheriv("aes-128-gcm", hkdf(ikm, salt, Buffer.from("Content-Encoding: aes128gcm\0"), 16),
    hkdf(ikm, salt, Buffer.from("Content-Encoding: nonce\0"), 12));
  const locked = Buffer.concat([cipher.update(Buffer.concat([Buffer.from(text), Buffer.from([2])])), cipher.final(), cipher.getAuthTag()]);
  const size = Buffer.alloc(4);
  size.writeUInt32BE(4096);
  return Buffer.concat([salt, size, Buffer.from([ourKey.length]), ourKey, locked]);
}

// Only ever send to the real notification services, never to an address someone made up.
const PUSH_HOSTS = /(^|\.)(push\.apple\.com|fcm\.googleapis\.com|push\.services\.mozilla\.com|notify\.windows\.com)$/;

function subscriptionOk(s) {
  try {
    const url = new URL(s.endpoint);
    return url.protocol === "https:" && !url.port && PUSH_HOSTS.test(url.hostname) && s.endpoint.length < 1000
      && Buffer.from(s.keys.p256dh, "base64url").length === 65 && Buffer.from(s.keys.auth, "base64url").length === 16;
  } catch (e) { return false; }
}

// Returns "ok", "gone" (the app was removed or notifications turned off) or "failed".
async function sendPush(subscription, message, keys, contact) {
  try {
    const r = await fetch(subscription.endpoint, {
      method: "POST", redirect: "error", body: encryptPush(JSON.stringify(message), subscription),
      headers: {
        Authorization: vapidHeader(subscription.endpoint, keys, contact), "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream", TTL: "10800", Urgency: "high",
      },
    });
    if (r.ok) return "ok";
    if (r.status === 404 || r.status === 410) return "gone";
    console.error("Push refused:", r.status, (await r.text()).slice(0, 200));
  } catch (e) { console.error("Push failed:", e.message); }
  return "failed";
}

// Apple wants a contact in the signature; the website's own address will do.
const contactFor = (req) => "https://" + (process.env.VERCEL_PROJECT_PRODUCTION_URL || req.headers.host);

// Wraps a function so that problems become clear answers instead of crashes.
function answer(work) {
  return async (req, res) => {
    let status = 200, body;
    try {
      body = await work(req);
      if (body.status) { status = body.status; delete body.status; }
    } catch (e) {
      if (e instanceof NotSetUp) { status = 503; body = { error: "no-database" }; }
      else if (e instanceof DatabaseProblem) { status = 502; body = { error: e.message }; }
      else { console.error(e); status = 500; body = { error: "server-" + (e && e.name) }; }   // the details are in Vercel's Logs
    }
    res.statusCode = status;
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-store");
    res.end(JSON.stringify(body));
  };
}

module.exports = { PEOPLE, redis, pairs, boxFor, vapidKeys, encryptPush, vapidHeader, subscriptionOk, sendPush, contactFor, answer };
