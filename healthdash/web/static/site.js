// Published site: find and decrypt the dashboard that this passphrase opens (WebCrypto).
(function () {
  "use strict";
  const KEY = "healthdash-pass";
  const form = document.getElementById("unlock-form");
  if (!form) return;
  const err = document.getElementById("err"), btn = document.getElementById("open-btn");
  const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

  async function tryBlob(blob, pass) {
    const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pass), "PBKDF2", false, ["deriveKey"]);
    const key = await crypto.subtle.deriveKey({ name: "PBKDF2", salt: b64(blob.salt), iterations: blob.iter, hash: "SHA-256" },
      base, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64(blob.iv), additionalData: new TextEncoder().encode(blob.aad) }, key, b64(blob.ct));
    const stream = new Blob([plain]).stream().pipeThrough(new DecompressionStream("gzip"));
    return JSON.parse(await new Response(stream).text());
  }

  async function open(pass, remember) {
    btn.disabled = true; err.textContent = ""; btn.textContent = "Opening… · 正在打开…";
    try {
      const manifest = await (await fetch("data/manifest.json", { cache: "no-store" })).json();
      for (const f of manifest.files) {
        const blob = await (await fetch("data/" + f, { cache: "no-store" })).json();
        try {
          const payload = await tryBlob(blob, pass);
          if (remember) localStorage.setItem(KEY, pass);
          const lock = document.getElementById("lock");
          lock.hidden = false;
          lock.onclick = () => { localStorage.removeItem(KEY); location.hash = ""; location.reload(); };
          window.HealthApp.mount(document.getElementById("app"), payload, { mode: "static" });
          return;
        } catch (e) { /* wrong key for this file; try the next */ }
      }
      localStorage.removeItem(KEY);
      err.textContent = "That passphrase didn't open a dashboard. Check it and try again. · 密码不对，请检查后再试一次。";
    } catch (e) {
      err.textContent = "Couldn't load the dashboard. Check your connection and try again. · 无法加载，请检查网络后再试。";
    } finally {
      btn.disabled = false; btn.textContent = "Open · 打开";
    }
  }

  // Once a dashboard is open, the header and footer follow the English | 中文 switch.
  window.HealthSite = {
    translate() {
      const t = window.HealthApp.t;
      document.getElementById("lock").textContent = t("Lock", "锁定");
      document.getElementById("foot-left").textContent = t("Read-only copy · updated when new data arrives", "只读副本 · 有新数据时更新");
      document.getElementById("foot-right").textContent = t("Not medical advice", "不构成医疗建议");
    },
  };

  form.addEventListener("submit", (e) => { e.preventDefault(); open(document.getElementById("pass").value.trim(), document.getElementById("remember").checked); });
  const saved = localStorage.getItem(KEY);
  if (saved) open(saved, true);
})();
