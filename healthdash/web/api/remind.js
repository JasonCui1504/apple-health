// Sends the reminders that are due. Vercel calls this every 15 minutes, and the Mac every
// 2 minutes while it's on, which makes them more punctual. Calling it more often (or by a
// stranger) is harmless: each reminder goes out once a day, and none after measuring.
"use strict";
const { PEOPLE, redis, pairs, vapidKeys, sendPush, contactFor, answer } = require("./_shared.js");

const LATEST = 180;   // minutes: a reminder that's later than this is skipped

function localTime(when, tz) {
  const parts = {};
  for (const p of new Intl.DateTimeFormat("en-US", {
    timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  }).formatToParts(new Date(when))) parts[p.type] = p.value;
  return { day: parts.year + "-" + parts.month + "-" + parts.day, minute: Number(parts.hour) * 60 + Number(parts.minute) };
}

// Which reminder (0 = the first, 1 = the evening one) is due right now? null = none.
function dueSlot(phone, lastDay, now) {
  if (!phone.on || !phone.sub) return null;
  const here = localTime(now, phone.tz);
  if (lastDay === here.day) return null;   // already measured today
  const chosen = localTime(phone.since, phone.tz);
  let due = null;
  phone.times.forEach((t, slot) => {
    const minute = Number(t.slice(0, 2)) * 60 + Number(t.slice(3));
    const passedBeforeChosen = chosen.day === here.day && chosen.minute > minute;
    if (here.minute >= minute && here.minute < minute + LATEST && !passedBeforeChosen) due = slot;
  });
  return due === null ? null : { slot: due, day: here.day };
}

module.exports = answer(async (req) => {
  let sent = 0;
  for (const box of PEOPLE) {
    const [devices, lastDay] = await redis(["HGETALL", "dev:" + box], ["GET", "day:" + box]);
    for (const [id, phone] of pairs(devices)) {
      const due = dueSlot(phone, lastDay, Date.now());
      if (!due) continue;
      // Claim it first (NX = only if nobody has), so two calls at once can't both send it.
      const mark = ["sent", box, id, due.day, due.slot].join(":");
      const [claimed] = await redis(["SET", mark, "1", "NX", "EX", 172800]);
      if (!claimed) continue;
      const message = { kind: due.slot === 0 ? "first" : "again", lang: phone.lang };
      const result = await sendPush(phone.sub, message, await vapidKeys(), contactFor(req));
      if (result === "ok") sent++;
      if (result === "failed") await redis(["DEL", mark]);   // try again next time
      if (result === "gone") await redis(["HDEL", "dev:" + box, id]);
    }
  }
  return { ok: true, sent };
});
module.exports.dueSlot = dueSlot;
