// Remembers things on this phone. The page and the notification helper (sw.js) both use it.
// Everything is one object, saved under the name "state" in the browser's own database.
self.Store = (function () {
  "use strict";
  let opened;
  function database() {
    if (!opened) {
      opened = new Promise((resolve, reject) => {
        const request = indexedDB.open("bp-app", 1);
        request.onupgradeneeded = () => request.result.createObjectStore("things");
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => { opened = null; reject(request.error); };
      });
    }
    return opened;
  }
  async function run(mode, work) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction("things", mode);
      const request = work(transaction.objectStore("things"));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = transaction.onabort = () => reject(transaction.error);
    });
  }

  // "2026-03-01" for a date, in this phone's own time zone
  const two = (n) => String(n).padStart(2, "0");
  const dayOf = (d) => d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate());
  const daysAgo = (n, from) => { const d = new Date(from || Date.now()); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - n); return dayOf(d); };

  // Days in a row with a reading. Today not being done yet doesn't break it.
  function streak(readings, now) {
    const days = new Set(readings.map((r) => r.ts.slice(0, 10)));
    let back = days.has(daysAgo(0, now)) ? 0 : 1, count = 0;
    while (days.has(daysAgo(back, now))) { count++; back++; }
    return count;
  }
  return {
    load: () => run("readonly", (s) => s.get("state")),
    save: (state) => run("readwrite", (s) => s.put(state, "state")),
    two, dayOf, daysAgo, streak,
  };
})();
