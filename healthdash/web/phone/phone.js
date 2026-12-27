// The phone app. One screen at a time is drawn into <main id="app">.
//
//   readings are saved on this phone first, then locked (encrypted) and sent to the website's
//   mailbox, where the Mac at home collects them. No internet? They wait here and go later.
(function () {
  "use strict";
  const { two, dayOf, daysAgo, streak } = self.Store;
  const app = document.getElementById("app");
  const fresh = () => ({ lang: (navigator.language || "zh").toLowerCase().startsWith("en") ? "en" : "zh",
    token: null, key: null, device: null, readings: [], checks: [], queue: [], on: false, times: ["08:00", "19:00"], second: true, asked: false });
  let state = fresh(), screen = "", skipInstall = false, installPrompt = null, trouble = false, vapidKey = null;

  const t = (name, n) => self.say(state.lang, name, n);
  const save = () => self.Store.save(state);
  const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
  const toBytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

  // h("button.big", {onclick: ...}, "Save")  ->  <button class="big">Save</button>
  function h(kind, props, ...children) {
    const [tag, ...classes] = kind.split(".");
    const node = document.createElement(tag);
    if (classes.length) node.className = classes.join(" ");
    for (const [k, v] of Object.entries(props || {})) {
      if (k.startsWith("on") || k === "value" || k === "checked" || k === "disabled") node[k] = v;
      else if (v !== null && v !== undefined) node.setAttribute(k, v);
    }
    node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
    return node;
  }
  function show(name, ...children) {
    const moved = screen !== name;
    screen = name;
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
    app.className = name;
    app.replaceChildren(...children.flat().filter(Boolean));
    if (moved) scrollTo(0, 0);
  }

  // ---- talking to the website ------------------------------------------------------
  async function ask(body) {
    const r = await fetch("/api/phone", {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + state.token }, body: JSON.stringify(body),
    });
    if (!r.ok) {
      const e = new Error("answer " + r.status);
      e.answered = true;
      e.step = r.status + " " + ((await r.json().catch(() => ({}))).error || "");
      throw e;
    }
    return r.json();
  }

  async function lock(message) {
    const id = newId(), iv = crypto.getRandomValues(new Uint8Array(12));
    const key = await crypto.subtle.importKey("raw", toBytes(state.key), "AES-GCM", false, ["encrypt"]);
    const ct = new Uint8Array(await crypto.subtle.encrypt(
      { name: "AES-GCM", iv, additionalData: new TextEncoder().encode("healthdash-phone-v1:" + id) },
      key, new TextEncoder().encode(JSON.stringify(message))));
    return { id, box: btoa(String.fromCharCode(...iv, ...ct)) };
  }

  let sending = false;
  async function sendWaiting() {
    if (sending || !state.token || !state.queue.length) return;
    sending = true;
    try {
      while (state.queue.length) {
        const batch = state.queue.slice(0, 50);
        const days = state.readings.map((r) => r.ts.slice(0, 10)).sort();
        await ask({ do: "add", messages: batch, day: days.pop() });
        state.queue = state.queue.filter((m) => !batch.includes(m));
        await save();
      }
      trouble = false;
    } catch (e) { trouble = !!e.answered; }   // stays in the queue; tried again later
    sending = false;
    if (screen === "home") home();
  }

  // ---- reminders ------------------------------------------------------------------
  const canNotify = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const helper = () => navigator.serviceWorker.register("/bp/sw.js", { scope: "/bp/" });

  async function helperReady() {
    const r = await helper();
    if (r.active) return r;
    const worker = r.installing || r.waiting;
    await new Promise((resolve, reject) => {
      worker.addEventListener("statechange", () => {
        if (worker.state === "activated") resolve();
        if (worker.state === "redundant") reject(new Error("helper didn't start"));
      });
      if (worker.state === "activated") resolve();
    });
    return r;
  }

  // What went wrong, in words, with a short code that says exactly which step failed.
  const reason = (e) => (e.answered ? t("fail_website") : e.step ? t("fail_phone") : t("remind_failed")) + (e.step ? " (" + e.step.trim() + ")" : "");
  const step = async (name, work) => {
    try { return await work; } catch (e) { e.step = e.step || name + ": " + e.name; throw e; }
  };

  async function subscription() {
    const r = await step("helper", helperReady());
    vapidKey = vapidKey || (await ask({ do: "key" })).key;
    let sub = await step("subscription", r.pushManager.getSubscription());
    if (sub && state.vapid !== vapidKey) { await sub.unsubscribe(); sub = null; }   // the website's key changed
    if (!sub) sub = await step("subscribe", r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(vapidKey) }));
    state.vapid = vapidKey;
    return sub.toJSON();
  }

  // Tell the website the current choice. Throws if it can't be reached.
  async function syncReminders() {
    const sub = state.on ? await subscription() : null;
    await ask({ do: "settings", device: state.device, on: state.on, times: state.second ? state.times : state.times.slice(0, 1),
      tz: Intl.DateTimeFormat().resolvedOptions().timeZone, lang: state.lang, sub });
    await save();
  }

  // Turn reminders on. Must be called straight from a tap (iPhones insist). Returns a message if it fails.
  async function turnOn() {
    if (!canNotify()) return t("unsupported");
    if ((await Notification.requestPermission()) !== "granted") return t("blocked");
    state.on = true;
    try { await syncReminders(); return ""; } catch (e) { state.on = false; await save(); return reason(e); }
  }

  // ---- setting up -------------------------------------------------------------------
  const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  const isApple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const isAndroid = /Android/.test(navigator.userAgent);

  const languageButtons = (after) => h("div.languages", { role: "group", "aria-label": "语言 Language" },
    [["zh", "中文"], ["en", "English"]].map(([code, label]) =>
      h("button" + (state.lang === code ? ".on" : ""), { type: "button", "aria-pressed": String(state.lang === code),
        onclick: async () => { state.lang = code; await save(); after(); if (state.token) syncReminders().catch(() => {}); } }, label)));

  function wechat() {
    show("setup", languageButtons(wechat), h("h1", null, t("wechat_title")), h("p", null, t("wechat_text")));
  }

  function install() {
    const steps = isApple
      ? h("ol", null, h("li", null, t("install_1")), h("li", null, t("install_2")), h("li", null, t("install_3")))
      : installPrompt ? h("button.big", { onclick: async () => { installPrompt.prompt(); installPrompt = null; } }, t("install_button"))
        : h("p", null, t("install_android"));
    show("setup", languageButtons(install), h("h1", null, t("install_title")), h("p", null, t("install_text")), steps,
      h("button.plain", { onclick: () => { skipInstall = true; route(); } }, t("skip_install")));
  }

  async function openBlob(blob, pass) {
    const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pass), "PBKDF2", false, ["deriveKey"]);
    const key = await crypto.subtle.deriveKey({ name: "PBKDF2", salt: toBytes(blob.salt), iterations: blob.iter, hash: "SHA-256" },
      base, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: toBytes(blob.iv), additionalData: new TextEncoder().encode(blob.aad) }, key, toBytes(blob.ct));
    return JSON.parse(await new Response(new Blob([plain]).stream().pipeThrough(new DecompressionStream("gzip"))).text());
  }

  // Finds the dashboard this passphrase opens, and takes the mailbox keys out of it.
  async function connect(typed) {
    const get = async (f) => { const r = await fetch("/data/" + f, { cache: "no-store" }); if (!r.ok) throw new Error(f); return r.json(); };
    const blobs = await Promise.all((await get("manifest.json")).files.map(get));
    // Also try it the way we write them: "Maple orbit cactus" -> "maple-orbit-cactus"
    for (const pass of new Set([typed.trim(), typed.trim().toLowerCase().split(/[\s-]+/).join("-")])) {
      for (const blob of blobs) {
        let payload;
        try { payload = await openBlob(blob, pass); } catch (e) { continue; }
        const phone = blob.own && (await openBlob(blob.own, pass)).phone;
        if (!phone) return "pass_old";
        state.token = phone.token;
        state.key = phone.key;
        state.device = newId();
        // Start with what's already known, so days in a row carry over.
        state.readings = payload.bp_sessions.slice(-200).map((s) => ({ id: null, ts: s.ts, sys: s.sys, dia: s.dia, pulse: s.pulse }));
        await save();
        if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
        return "";
      }
    }
    return "pass_wrong";
  }

  function passphrase() {
    const box = h("input", { id: "pass", type: "text", autocomplete: "off", autocapitalize: "none", autocorrect: "off", spellcheck: "false" });
    const error = h("p.error", { role: "alert" });
    const button = h("button.big", { type: "submit" }, t("pass_button"));
    const form = h("form", { onsubmit: async (e) => {
      e.preventDefault();
      if (!box.value.trim()) return;
      button.disabled = true; button.textContent = t("pass_wait"); error.textContent = "";
      let problem;
      try { problem = await connect(box.value); } catch (x) { problem = "pass_offline"; }
      if (!problem) return route();
      button.disabled = false; button.textContent = t("pass_button"); error.textContent = t(problem);
    } }, h("label", { for: "pass" }, t("pass_label")), box, button, error);
    show("setup", languageButtons(passphrase), h("h1", null, t("pass_title")), h("p", null, t("pass_text")), form);
  }

  function askReminders() {
    const time = h("input", { id: "first", type: "time", value: state.times[0] });
    const error = h("p.error", { role: "alert" });
    const done = async () => { state.asked = true; await save(); route(); };
    const yes = h("button.big", { onclick: async () => {
      state.times[0] = time.value || state.times[0];
      yes.disabled = true;
      const problem = await turnOn();
      yes.disabled = false;
      if (problem) error.textContent = problem; else done();
    } }, t("remind_yes"));
    show("setup", h("h1", null, t("remind_title")), h("p", null, t("remind_text")),
      h("label", { for: "first" }, t("first_time")), time, yes, h("button.plain", { onclick: done }, t("remind_no")), error);
  }

  // ---- recording --------------------------------------------------------------------
  const PARTS = ["sys", "dia", "pulse"];
  let typed, part, when;
  let check = null;   // while a standing-up check is going on (see below)
  // A number starting with 1 or 2 has three digits (128), any other has two (82).
  const complete = (s) => s.length === (/^[12]/.test(s) ? 3 : 2);

  function clearPad() { typed = { sys: "", dia: "", pulse: "" }; part = "sys"; when = ""; }
  function startRecord() { check = null; clearPad(); record(); }

  function press(key) {
    if (key === "erase") {
      if (!typed[part] && part !== "sys") part = PARTS[PARTS.indexOf(part) - 1];
      typed[part] = typed[part].slice(0, -1);
    } else {
      if (complete(typed[part])) typed[part] = "";   // typing over a finished number starts it again
      if (!typed[part] && key === "0") return;
      typed[part] += key;
      if (complete(typed[part]) && part !== "pulse") {
        const next = PARTS[PARTS.indexOf(part) + 1];
        if (!typed[next]) part = next;
      }
    }
    record();
  }

  function problemWith(sys, dia, pulse, at) {
    if (!(sys >= 50 && sys <= 300)) return ["err_sys", "sys"];
    if (!(dia >= 30 && dia <= 200)) return ["err_dia", "dia"];
    if (typed.pulse && !(pulse >= 25 && pulse <= 250)) return ["err_pulse", "pulse"];
    if (dia >= sys) return ["err_order", "sys"];
    if (at > new Date(Date.now() + 60000)) return ["err_when", part];
    return null;
  }

  let saving = false;
  async function saveReading() {
    if (saving) return;
    const at = when ? new Date(when) : new Date();
    const sys = Number(typed.sys), dia = Number(typed.dia), pulse = Number(typed.pulse) || null;
    const problem = problemWith(sys, dia, pulse, at);
    if (problem) { part = problem[1]; return record(t(problem[0])); }
    if (check && check.step !== "sit") return savedStanding([sys, dia, pulse]);
    saving = true;
    const before = { readings: state.readings, queue: state.queue };
    try {
      const reading = { id: newId(), ts: dayOf(at) + "T" + two(at.getHours()) + ":" + two(at.getMinutes()), sys, dia, pulse };
      const message = await lock({ type: "add", ...reading });
      state.readings = [...state.readings, reading].sort((a, b) => (a.ts < b.ts ? -1 : 1)).slice(-400);
      state.queue = [...state.queue, message];
      await save();
      if (navigator.clearAppBadge) navigator.clearAppBadge().catch(() => {});
      if (!check || ["critical", "low"].includes(level(sys, dia))) { check = null; home(reading); }   // no standing up now
      else { justSaved = reading; Object.assign(check, { ts: reading.ts, sit: [sys, dia, pulse] }); standUp(); }
      sendWaiting();
    } catch (e) {
      Object.assign(state, before);
      record(t("err_store"));
    } finally { saving = false; }
  }

  function record(error) {
    const boxes = PARTS.map((p) => h("button.number" + (p === part ? ".now" : ""), {
      type: "button", "aria-label": t(p) + " " + (typed[p] || "–"), "aria-pressed": String(p === part), onclick: () => { part = p; record(); } },
    h("span.name", null, t(p)),
    h("span.value", null, typed[p], p === part && !complete(typed[p]) ? h("span.cursor", { "aria-hidden": "true" }) : null),
    h("span.hint", null, t(p + "_hint"))));
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", "erase"].map((k) => (k === "" ? h("span")
      : h("button.key" + (k === "erase" ? ".erase" : ""), { type: "button", "aria-label": k === "erase" ? t("erase") : k, onclick: () => press(k) }, k === "erase" ? "⌫" : k)));
    const now = new Date();
    const today = dayOf(now);
    const time = when
      ? h("div.when", null, h("label", { for: "when" }, t("when_label")),
        h("input", { id: "when", type: "datetime-local", value: when, onchange: (e) => { when = e.target.value; record(); } }))
      : h("button.date", { type: "button", onclick: () => { when = today + "T" + two(now.getHours()) + ":" + two(now.getMinutes()); record(); } },
        h("strong", null, fullDate(today)), h("span", null, t("when_now")), h("span.link", null, t("when_change")));
    const standing = check && check.step !== "sit";
    const middle = !check ? time : !standing ? h("p.step", null, t("check_sit"))
      : h("div.step", null, h("strong", { id: "clock" }, standingFor()), " ", h("span", null, t("check_" + check.step)));
    const ready = complete(typed.sys) && complete(typed.dia);
    const prompt = ready && complete(typed.pulse) ? "type_done" : "type_" + part;
    show("record", topBar(t(check ? "check_title" : "record_title"), state.readings.length ? () => { check = null; home(); } : null),
      h("p.prompt" + (error ? ".error" : ""), { role: error ? "alert" : "status" }, error || t(prompt)),
      h("div.numbers", null, boxes), middle,
      h("button.big", { type: "button", disabled: !ready, onclick: saveReading }, t(check ? "check_next" : "save")),
      standing ? h("div.stops", null, h("button.plain", { type: "button", onclick: () => finishCheck(true) }, t("check_dizzy")),
        check.step === "three" ? h("button.plain", { type: "button", onclick: askDizzy }, t("check_skip")) : null) : null,
      h("div.keys", { role: "group", "aria-label": t("keyboard") }, keys));
  }

  document.addEventListener("keydown", (e) => {   // a real keyboard works too
    if (screen !== "record" || e.target.tagName === "INPUT" || e.metaKey || e.ctrlKey) return;
    if (/^[0-9]$/.test(e.key)) press(e.key);
    else if (e.key === "Backspace") press("erase");
  });

  // ---- standing-up check --------------------------------------------------------------
  // Sitting, then 1 and 3 minutes after standing. The numbers are typed on the same pad. The sitting
  // reading is saved like any other; the standing ones are sent on their own, so no average uses them.
  const standingFor = () => {
    const seconds = Math.floor((Date.now() - check.stoodAt) / 1000);
    return Math.floor(seconds / 60) + ":" + two(seconds % 60);
  };
  setInterval(() => {
    const clock = document.getElementById("clock");
    if (clock && check && check.stoodAt) clock.textContent = standingFor();
  }, 500);

  // The same limits as BIG_DROP_TOP and BIG_DROP_BOTTOM in standing.py.
  function bigDrop(sit, later) { return later.some((r) => r && (sit[0] - r[0] >= 20 || sit[1] - r[1] >= 10)); }

  function startCheck() {
    show("setup", topBar(t("check_title"), () => home()), h("p", null, t("check_about")),
      h("ol", null, h("li", null, t("check_1")), h("li", null, t("check_2")), h("li", null, t("check_3"))),
      h("p.card", null, t("check_safe")),
      h("button.big", { type: "button", onclick: () => { check = { step: "sit", sit: null, one: null, three: null }; clearPad(); record(); } }, t("check_start")));
  }
  function standUp() {
    show("setup", h("h1", null, t("check_up")), h("p", null, t("check_up_text")),
      h("button.big", { type: "button", onclick: () => { check.step = "one"; check.stoodAt = Date.now(); clearPad(); record(); } }, t("check_standing")),
      h("button.plain", { type: "button", onclick: () => { check = null; home(); } }, t("back")));
  }
  function savedStanding(numbers) {
    check[check.step] = numbers;
    if (check.step === "three" || level(numbers[0], numbers[1]) === "low") return askDizzy();
    check.step = "three"; clearPad(); record();
  }
  function askDizzy() {
    show("setup", h("h1", null, t("check_ask")),
      h("button.big.second", { type: "button", onclick: () => finishCheck(false) }, t("check_no")),
      h("button.big.second", { type: "button", onclick: () => finishCheck(true) }, t("check_yes")));
  }
  async function finishCheck(dizzy) {
    if (saving) return;
    saving = true;
    const before = { checks: state.checks, queue: state.queue };
    try {
      const done = { id: newId(), ts: check.ts, sit: check.sit, one: check.one, three: check.three, dizzy };
      const message = await lock({ type: "standing", ...done });
      state.checks = [...state.checks, done].slice(-50);
      state.queue = [...state.queue, message];
      await save();
      check = null;
      checkResult(done);
      sendWaiting();
    } catch (e) {
      Object.assign(state, before);
      show("setup", h("p.error", { role: "alert" }, t("err_store")), h("button.big", { type: "button", onclick: () => home() }, t("back")));
    } finally { saving = false; }
  }
  const checkNumbers = (c) => [c.sit, c.one, c.three].filter(Boolean).map((r) => r[0] + "/" + r[1]).join(" → ");
  function checkResult(c) {
    const drop = bigDrop(c.sit, [c.one, c.three]);
    show("setup", h("h1", null, t("check_title")), h("section.card.result", { role: "status" },
      h("div.reading.steps", null, checkNumbers(c)),
      drop ? h("p", null, t("check_drop")) : null, c.dizzy ? h("p", null, t("check_felt")) : null,
      !drop && !c.dizzy ? h("p", null, t("check_fine")) : null),
    h("button.big", { type: "button", onclick: () => home() }, t("check_done")));
  }
  async function removeCheck(c) {
    if (!confirm(t("check_remove"))) return;
    const message = await lock({ type: "delete_standing", id: c.id });
    state.checks = state.checks.filter((other) => other !== c);
    state.queue = [...state.queue, message];
    await save();
    home();
    sendWaiting();
  }
  const pastChecks = () => (state.checks.length ? [h("h2", null, t("check_past")), h("ul.list", null, state.checks.slice(-5).reverse().map((c) =>
    h("li.check", null, h("span", null, fullDate(c.ts.slice(0, 10)), h("strong", null, checkNumbers(c))),
      h("button.plain", { type: "button", onclick: () => removeCheck(c) }, t("remove")))))] : null);

  // ---- main screen ------------------------------------------------------------------
  // The same limits as bp_category in analysis.py, plus a gentle note for low readings.
  function level(sys, dia) {
    if (sys > 180 || dia > 120) return "critical";
    if (sys >= 140 || dia >= 90) return "serious";
    if (sys >= 130 || dia >= 80) return "warning";
    if (sys >= 120) return "elevated";
    return sys < 90 ? "low" : "good";
  }
  // A colored dot and the category's name, never the color alone.
  const mark = (l, short) => h("span.mark", null, h("span.swatch." + l, { "aria-hidden": "true" }), t((short ? "short_" : "") + l));

  // Where a number falls between the limits. Each zone: [where it ends, its color].
  const SCALES = {
    sys: { from: 80, zones: [[90, "low"], [120, "good"], [130, "elevated"], [140, "warning"], [180, "serious"], [200, "critical"]] },
    dia: { from: 50, zones: [[80, "good"], [90, "warning"], [120, "serious"], [130, "critical"]] },
  };
  function scale(name, value) {
    const { from, zones } = SCALES[name], wide = 100 / zones.length;
    // Every zone is drawn equally wide, so the limits underneath have room.
    const starts = [from, ...zones.map(([end]) => end)];
    const place = (n) => {
      const i = Math.max(0, zones.findIndex(([end]) => n < end)), over = n >= starts[zones.length];
      const inside = over ? 1 : Math.max(0, (n - starts[i]) / (starts[i + 1] - starts[i]));
      return Math.min(99, Math.max(1, ((over ? zones.length - 1 : i) + inside) * wide)) + "%";
    };
    const at = (node, left) => { node.style.left = left; return node; };
    return h("div.scale", null,
      h("div.scale-name", null, h("span", null, t("scale_" + name)), h("strong", null, String(value))),
      h("div.track", { "aria-hidden": "true" }, h("div.zones", null, zones.map(([, color]) => h("span." + color))), at(h("span.pointer"), place(value))),
      h("div.limits", { "aria-hidden": "true" }, zones.slice(0, -1).map(([end], i) => at(h("span", null, String(end)), (i + 1) * wide + "%"))));
  }

  const topBar = (title, back) => h("header", null,
    back ? h("button.icon", { type: "button", "aria-label": t("back"), onclick: back }, "‹") : h("span.icon"),
    h("h1", null, title),
    screenIsSettings() ? h("span.icon") : h("button.open-settings", { type: "button", onclick: () => { settingsOpen = true; settings(); } }, t("settings")));
  let settingsOpen = false;
  const screenIsSettings = () => settingsOpen;

  // "2026-12-23" -> "Wednesday, Dec 23" or "12月23日星期三" (with the year if it isn't this year)
  function fullDate(day) {
    const year = day.slice(0, 4) === daysAgo(0).slice(0, 4) ? undefined : "numeric";
    return new Date(day + "T12:00").toLocaleDateString(state.lang === "zh" ? "zh-CN" : "en-US",
      { weekday: "long", month: "short", day: "numeric", year });
  }
  function dayTitle(day) {
    const near = day === daysAgo(0) ? t("today") : day === daysAgo(1) ? t("yesterday") : "";
    return (near ? near + " · " : "") + fullDate(day);
  }

  // The history: each day's date, with all of that day's readings under it (newest first).
  function history(list) {
    const days = [...new Set(list.map((r) => r.ts.slice(0, 10)))].sort().reverse().slice(0, 14);
    return days.map((day) => h("section.day", null, h("h3", null, dayTitle(day)),
      h("ul.list", null, list.filter((r) => r.ts.slice(0, 10) === day).reverse().map((r) => h("li", null,
        h("span.time", null, r.ts.slice(11, 16)), h("strong", null, r.sys + "/" + r.dia), mark(level(r.sys, r.dia), true),
        r.id ? h("button.plain", { type: "button", onclick: () => remove(r) }, t("remove")) : h("span"))))));
  }

  async function remove(reading) {
    if (!confirm(t("remove_ask"))) return;
    const message = await lock({ type: "delete", id: reading.id });
    state.readings = state.readings.filter((r) => r !== reading);
    state.queue = [...state.queue, message];
    await save();
    home();
    sendWaiting();
  }

  let justSaved = null;
  function home(saved) {
    if (saved) justSaved = saved;
    if (justSaved && !state.readings.includes(justSaved)) justSaved = null;
    const list = state.readings;
    const count = list.filter((r) => r.ts.slice(0, 10) === daysAgo(0)).length, doneToday = count > 0;

    const week = [6, 5, 4, 3, 2, 1, 0].map((n) => {
      const day = daysAgo(n), done = list.some((r) => r.ts.slice(0, 10) === day);
      const name = new Date(day + "T12:00").toLocaleDateString(state.lang === "zh" ? "zh-CN" : "en-US", { weekday: "narrow" });
      return h("li" + (done ? ".done" : "") + (n === 0 ? ".today" : ""), null, h("span.dot", { "aria-hidden": "true" }, done ? "✓" : ""), h("span", null, name));
    });

    const shown = justSaved || list.filter((r) => r.ts.slice(0, 10) === daysAgo(0)).pop();
    const category = shown && level(shown.sys, shown.dia);
    const result = shown ? h("section.card.result", { role: "status" },
      h("div.reading", null, shown.sys + "/" + shown.dia, h("small", null, "mmHg")),
      h("p.details", null, t("at_time") + " " + (shown.ts.slice(0, 10) === daysAgo(0) ? "" : fullDate(shown.ts.slice(0, 10)) + " ") + shown.ts.slice(11, 16)
        + (shown.pulse ? " · " + t("pulse") + " " + shown.pulse : "")),
      h("p.category", null, mark(category)),
      scale("sys", shown.sys), scale("dia", shown.dia),
      category === "critical" ? h("p.alert", { role: "alert" }, t("say_critical")) : null,
      category === "low" ? null : h("p.small.center", null, t("source")))   // "Low" isn't one of the AHA's
      : h("section.card.result", null, h("p.category", null, t("no_reading")));
    const recentWeek = list.filter((r) => r.ts.slice(0, 10) >= daysAgo(6));
    const mean = (k) => Math.round(recentWeek.reduce((sum, r) => sum + r[k], 0) / recentWeek.length);
    const waiting = state.queue.length > 0;
    const button = h("button.big" + (doneToday ? ".second" : ""), { type: "button", onclick: startRecord }, t(doneToday ? "again" : "record"));

    show("home", topBar(t("home_title")), h("p.today-date", null, fullDate(daysAgo(0))),
      result, h("section.card", null,
        h("dl.stats", null, [["stat_today", count], ["stat_days", streak(list)], ["stat_average", recentWeek.length ? mean("sys") + "/" + mean("dia") : "–"]]
          .map(([name, value]) => h("div", null, h("dt", null, t(name)), h("dd", null, String(value))))),
        h("ul.week", { "aria-label": t("last_week") }, week)), button,
      justSaved || waiting ? h("p.sent", { role: "status" }, !waiting ? "✓ " + t("sent") : t(trouble ? "trouble" : "waiting")) : null,
      h("button.plain", { type: "button", onclick: startCheck }, t("check_title")),
      list.length ? h("h2", null, t("recent")) : null,
      history(list), pastChecks(),
      h("p.small", null, t("medical")));
  }

  // ---- settings ---------------------------------------------------------------------
  // For when the wrong person's passphrase was typed. Never throws away an unsent reading.
  async function switchPerson() {
    await sendWaiting();
    if (state.queue.length) return settings(t("switch_wait"), true);
    if (!confirm(t("switch_ask"))) return;
    state.on = false;
    try { await syncReminders(); } catch (e) { return settings(reason(e), true); }   // or they'd keep coming
    state = Object.assign(fresh(), { lang: state.lang });
    await save();
    settingsOpen = false; skipInstall = true;
    route();
  }

  function settings(note, isError) {
    if (!note && state.on && !(canNotify() && Notification.permission === "granted")) { note = t("blocked"); isError = true; }
    const redraw = () => settings();
    // Saves a change; if the website can't be told, puts it back so the screen never lies.
    const change = async (fields) => {
      const old = { on: state.on, times: state.times, second: state.second };
      Object.assign(state, fields);
      let problem = "";
      if (fields.on) problem = await turnOn();
      else { try { await syncReminders(); } catch (e) { problem = reason(e); } }
      if (problem) { Object.assign(state, old); await save(); }
      if (settingsOpen) settings(problem || t("saved"), !!problem);
    };
    const toggle = (id, label, checked, onchange) => h("label.toggle", { for: id }, h("span", null, label),
      h("input", { id, type: "checkbox", role: "switch", checked, onchange: (e) => { e.target.disabled = true; onchange(e.target.checked); } }));
    const time = (id, label, index) => h("label.toggle", { for: id }, h("span", null, label),
      h("input", { id, type: "time", value: state.times[index], onblur: (e) => {   // on leaving: iPhones report every turn of the wheel
        if (!e.target.value || e.target.value === state.times[index]) return;
        const times = [...state.times]; times[index] = e.target.value; change({ times });
      } }));
    show("settings", topBar(t("settings"), () => { settingsOpen = false; route(); }),
      h("section.card", null, h("h2", null, t("language")), languageButtons(redraw)),
      h("section.card", null, h("h2", null, t("reminders")),
        toggle("on", t("reminders_on"), state.on, (on) => change({ on })),
        state.on ? [time("t1", t("first_time"), 0), toggle("second", t("second_on"), state.second, (second) => change({ second })),
          state.second ? time("t2", t("second_time"), 1) : null, h("p.small", null, t("punctual")),
          h("button.big.second", { type: "button", onclick: async (e) => {
            e.target.disabled = true;
            try { await ask({ do: "test", device: state.device }); settings(t("test_sent")); } catch (x) { settings(reason(x), true); }
          } }, t("test"))] : null,
        h("p" + (isError ? ".error" : ".sent"), { role: "status" }, note || "")),
      h("button.plain", { type: "button", onclick: switchPerson }, t("switch_person")));
  }

  // ---- which screen? ------------------------------------------------------------------
  function route() {
    if (/MicroMessenger/i.test(navigator.userAgent)) return wechat();
    if (!state.token) return (isApple || isAndroid) && !standalone() && !skipInstall ? install() : passphrase();
    if (!state.asked) return askReminders();
    // Straight to the number pad if today isn't done yet.
    if (state.readings.some((r) => r.ts.slice(0, 10) === daysAgo(0))) return home();
    startRecord();
  }

  let openedOn = daysAgo(0);
  function wakeUp() {
    if (document.visibilityState !== "visible") return;
    if (openedOn !== daysAgo(0)) {   // left open overnight
      openedOn = daysAgo(0); justSaved = null;
      if (screen === "home") route();
      if (screen === "record") record();   // shows the new date
    }
    sendWaiting();
  }
  document.addEventListener("visibilitychange", wakeUp);
  addEventListener("online", wakeUp);
  addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installPrompt = e; if (screen === "setup" && !state.token && !skipInstall) route(); });

  (async function start() {
    try { state = Object.assign(fresh(), await self.Store.load()); } catch (e) { /* first visit, or storage is off */ }
    if ("serviceWorker" in navigator) helper().catch(() => {});
    route();
    sendWaiting();
    if (state.token && state.asked) syncReminders().catch(() => {});   // keeps time zone and phone address current
  })();
})();
