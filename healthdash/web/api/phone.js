// The mailbox between a parent's phone and the Mac. Phones drop encrypted readings in;
// the Mac collects them. Every request says what it wants in "do".
"use strict";
const { redis, pairs, boxFor, vapidKeys, subscriptionOk, sendPush, contactFor, answer } = require("./_shared.js");

const ID = /^[A-Za-z0-9-]{8,64}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;
const MOST_WAITING = 1000;   // readings held if the Mac is off for a long time
const MOST_PHONES = 5;       // per person
const bad = (error, status = 400) => ({ status, error });

async function readBody(req) {
  if (req.body !== undefined) return req.body;   // Vercel has already read it
  let text = "";
  for await (const chunk of req) { text += chunk; if (text.length > 300000) throw new Error("too big"); }
  return JSON.parse(text);
}

function zoneOk(tz) {
  try { new Intl.DateTimeFormat("en", { timeZone: tz }); return typeof tz === "string" && tz.length < 60; } catch (e) { return false; }
}

const actions = {
  // Phone: here are some readings (or deletions), and the date of my latest reading.
  async add(box, b) {
    const ok = Array.isArray(b.messages) && b.messages.length > 0 && b.messages.length <= 100
      && b.messages.every((m) => m && ID.test(m.id) && typeof m.box === "string" && m.box.length <= 2000);
    if (!ok || (b.day && !DAY.test(b.day))) return bad("bad-message");
    const [waiting] = await redis(["HLEN", "box:" + box]);
    if (waiting + b.messages.length > MOST_WAITING) return bad("full", 429);
    const save = ["HSET", "box:" + box];
    b.messages.forEach((m, i) => save.push(m.id, JSON.stringify({ box: m.box, at: Date.now() + i / 1000 })));
    await redis(save, b.day ? ["SET", "day:" + box, b.day] : ["DEL", "day:" + box]);
    return { ok: true };
  },

  // Phone: remember when to remind me. Sent every time the app opens, so it stays correct.
  async settings(box, b) {
    const ok = ID.test(b.device) && typeof b.on === "boolean" && Array.isArray(b.times) && b.times.length <= 2
      && b.times.every((t) => TIME.test(t)) && zoneOk(b.tz) && (b.lang === "zh" || b.lang === "en")
      && (!b.on || subscriptionOk(b.sub));
    if (!ok) return bad("bad-settings");
    const [all] = await redis(["HGETALL", "dev:" + box]);
    const phones = pairs(all);
    const before = (phones.find(([id]) => id === b.device) || [])[1];
    if (!before && phones.length >= MOST_PHONES) {
      // Make room by dropping the phone that hasn't been opened for the longest.
      phones.sort((x, y) => x[1].seen - y[1].seen);
      await redis(["HDEL", "dev:" + box, phones[0][0]]);
    }
    const same = before && before.on === b.on && before.tz === b.tz && before.times.join() === b.times.join();
    const phone = {
      on: b.on, times: b.times, tz: b.tz, lang: b.lang, seen: Date.now(),
      since: same ? before.since : Date.now(),   // don't fire a reminder time that passed before it was chosen
      sub: b.on ? { endpoint: b.sub.endpoint, keys: { p256dh: b.sub.keys.p256dh, auth: b.sub.keys.auth } } : null,
    };
    await redis(["HSET", "dev:" + box, b.device, JSON.stringify(phone)]);
    return { ok: true };
  },

  // Phone: the key it needs before it can switch notifications on.
  async key() { return { key: (await vapidKeys()).publicKey }; },

  // Phone: show me what a reminder looks like.
  async test(box, b, req) {
    if (!ID.test(b.device)) return bad("bad-settings");
    const [saved] = await redis(["HGET", "dev:" + box, b.device]);
    const phone = saved && JSON.parse(saved);
    if (!phone || !phone.sub) return bad("notifications-off");
    const result = await sendPush(phone.sub, { kind: "test", lang: phone.lang }, await vapidKeys(), contactFor(req));
    return result === "ok" ? { ok: true } : bad("push-" + result, 502);
  },

  // Mac: what's waiting? (Nothing is removed until the Mac says it has saved it.)
  async pull(box) {
    const [waiting, devices] = await redis(["HGETALL", "box:" + box], ["HGETALL", "dev:" + box]);
    const messages = pairs(waiting).sort((x, y) => x[1].at - y[1].at).map(([id, m]) => ({ id, box: m.box }));
    const phones = pairs(devices).map(([, d]) => ({ on: d.on, times: d.times, seen: d.seen }));
    return { messages, phones };
  },

  // Mac: these are safely saved, remove them.
  async ack(box, b) {
    if (!Array.isArray(b.ids) || !b.ids.length || !b.ids.every((id) => ID.test(id))) return bad("bad-message");
    await redis(["HDEL", "box:" + box, ...b.ids]);
    return { ok: true };
  },
};

module.exports = answer(async (req) => {
  if (req.method !== "POST") return bad("post-only", 405);
  const box = boxFor(req);
  if (!box) return bad("unknown-phone", 401);
  let body;
  try { body = await readBody(req); } catch (e) { return bad("bad-message"); }
  if (!body || typeof body !== "object" || !Object.hasOwn(actions, body.do)) return bad("bad-message");
  return actions[body.do](box, body, req);
});
