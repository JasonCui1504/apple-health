// Runs in the background: shows the reminders, and lets the app open without internet.
importScripts("/bp/words.js", "/bp/store.js");
const CACHE = "bp-app";
const FILES = ["/bp/", "/bp/phone.css", "/bp/words.js", "/bp/store.js", "/bp/phone.js", "/bp/manifest.json",
  "/static/favicon.svg", "/static/apple-touch-icon.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: "reload" }))))
    .catch((x) => console.warn("Not saved for offline use yet:", x))   // reminders have to work anyway
    .then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

// Use the newest version from the internet; if that takes over 3 seconds, use the saved copy.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  const name = url.pathname === "/bp" ? "/bp/" : url.pathname;
  if (e.request.method !== "GET" || url.origin !== location.origin || !FILES.includes(name)) return;
  const fresh = fetch(e.request).then(async (r) => {
    if (r.ok) await (await caches.open(CACHE)).put(name, r.clone());
    return r;
  });
  const saved = () => caches.match(name);
  const slow = new Promise((resolve) => setTimeout(resolve, 3000)).then(saved);
  e.waitUntil(fresh.catch(() => {}));
  e.respondWith(Promise.race([fresh, slow.then((r) => r || fresh)]).catch(async () => (await saved()) || Response.error()));
});

self.addEventListener("push", (e) => e.waitUntil((async () => {
  let message = {}, state;
  try { message = e.data.json(); } catch (x) { /* show the normal reminder */ }
  try { state = await self.Store.load(); } catch (x) { /* fine without it */ }
  const lang = (state && state.lang) || message.lang || "zh";
  const days = state ? self.Store.streak(state.readings) : 0;
  const test = message.kind === "test";
  const title = self.say(lang, test ? "push_test" : message.kind === "again" ? "push_again" : "push_first");
  const body = test ? self.say(lang, "push_test_body") : days >= 2 ? self.say(lang, "push_streak", days) : self.say(lang, "push_body");
  await self.registration.showNotification(title, { body, lang: lang === "zh" ? "zh-CN" : "en", tag: "bp-reminder", renotify: true, icon: "/static/icon-512.png" });
  if (!test && navigator.setAppBadge) await navigator.setAppBadge(1).catch(() => {});
})()));

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil((async () => {
    for (const w of await self.clients.matchAll({ type: "window", includeUncontrolled: true })) {
      if (new URL(w.url).pathname.startsWith("/bp")) return w.focus();
    }
    return self.clients.openWindow("/bp/");
  })());
});
