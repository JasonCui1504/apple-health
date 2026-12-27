// Published site: finds and decrypts the dashboards this device may open (WebCrypto), and switches between them.
//
// signedIn: one entry for each passphrase typed here: { id, name, pass, remember, payload, links, files }
// links:    dashboards that passphrase may open too: { id, name, file, key } (see "Linked accounts" in publish.py)
(function () {
  "use strict";
  const SAVED = "healthdash-accounts";   // [{ id, pass }] for the accounts to remember on this device
  const LAST = "healthdash-last";        // { id, from }: who was on screen, and whose passphrase opened it
  const OLD_KEY = "healthdash-pass";     // from when only one account could be remembered
  const byId = (id) => document.getElementById(id);
  const form = byId("unlock-form");
  if (!form) return;
  const app = byId("app"), unlockScreen = app.querySelector(".unlock"), menu = byId("accounts");
  const err = byId("err"), btn = byId("open-btn"), cancel = byId("cancel-add"), lock = byId("lock");
  const t = (en, zh) => window.HealthApp.t(en, zh);
  const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

  let signedIn = [], current = null;
  const linkedPayloads = {};             // dashboards opened through a link, by id

  // ---- remembering ---------------------------------------------------------------------
  function read(name, otherwise) {
    try { return JSON.parse(localStorage.getItem(name)) || otherwise; } catch (e) { return otherwise; }
  }
  function saveAccounts() {
    const keep = signedIn.filter((a) => a.remember).map((a) => ({ id: a.id, pass: a.pass }));
    localStorage.removeItem(OLD_KEY);
    if (keep.length) localStorage.setItem(SAVED, JSON.stringify(keep)); else localStorage.removeItem(SAVED);
  }
  function lockAll() {
    [SAVED, LAST, OLD_KEY].forEach((name) => localStorage.removeItem(name));
    location.hash = "";
    location.reload();
  }

  // ---- unlocking -----------------------------------------------------------------------
  async function unlock(blob, key) {
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64(blob.iv), additionalData: new TextEncoder().encode(blob.aad) }, key, b64(blob.ct));
    const stream = new Blob([plain]).stream().pipeThrough(new DecompressionStream("gzip"));
    return JSON.parse(await new Response(stream).text());
  }
  async function unlockWithPass(blob, pass) {
    const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(pass), "PBKDF2", false, ["deriveKey"]);
    return unlock(blob, await crypto.subtle.deriveKey({ name: "PBKDF2", salt: b64(blob.salt), iterations: blob.iter, hash: "SHA-256" },
      base, { name: "AES-GCM", length: 256 }, false, ["decrypt"]));
  }
  async function download() {
    const get = async (name) => {
      const r = await fetch("data/" + name, { cache: "no-store" });
      if (!r.ok) throw new Error(name);
      return r.json();
    };
    const names = (await get("manifest.json")).files, files = {};
    await Promise.all(names.map(async (name) => { files[name] = await get(name); }));
    return files;
  }
  // Returns the account, or null if this passphrase opens nothing.
  async function signIn(files, pass, remember) {
    for (const blob of Object.values(files)) {
      let payload;
      try { payload = await unlockWithPass(blob, pass); } catch (e) { continue; }   // wrong key for this file; try the next
      const own = blob.own ? await unlockWithPass(blob.own, pass) : {};
      const account = { id: payload.person.id, name: payload.person.name, pass, remember, payload, links: own.links || [], files };
      signedIn = signedIn.filter((a) => a.id !== account.id).concat(account);
      return account;
    }
    return null;
  }

  // ---- switching -----------------------------------------------------------------------
  // Everyone this device can open: { id, name, account } or { id, name, account, link }.
  function everyone() {
    const list = signedIn.map((a) => ({ id: a.id, name: a.name, account: a }));
    signedIn.forEach((a) => a.links.forEach((link) => {
      if (!list.some((x) => x.id === link.id)) list.push({ id: link.id, name: link.name, account: a, link });
    }));
    return list;
  }
  async function show(who) {
    if (who.link && !linkedPayloads[who.id]) {
      const key = await crypto.subtle.importKey("raw", b64(who.link.key), "AES-GCM", false, ["decrypt"]);
      linkedPayloads[who.id] = await unlock(who.account.files[who.link.file], key);
    }
    current = who.id;
    if (who.account.remember) localStorage.setItem(LAST, JSON.stringify({ id: who.id, from: who.account.id }));
    menu.hidden = false; menu.open = false; lock.hidden = false;
    window.HealthApp.mount(app, who.link ? linkedPayloads[who.id] : who.account.payload, { mode: "static" });
    window.scrollTo(0, 0);
  }
  function signOut(account) {
    signedIn = signedIn.filter((a) => a !== account);
    if (!signedIn.length) return lockAll();
    Object.keys(linkedPayloads).forEach((id) => delete linkedPayloads[id]);
    saveAccounts();
    const list = everyone();
    show(list.find((x) => x.id === current) || list[0]);
  }
  function addAccount() {
    menu.open = false; menu.hidden = true;
    window.HealthApp.unmount();
    app.replaceChildren(unlockScreen);
    byId("pass").value = ""; err.textContent = "";
    byId("remember").checked = signedIn.some((a) => a.remember);
    cancel.hidden = false;
    cancel.textContent = t("Cancel", "取消");
    byId("pass").focus();
  }

  function make(tag, className, text, parent) {
    const node = document.createElement(tag);
    node.className = className; node.textContent = text;
    parent.appendChild(node);
    if (tag === "button") node.type = "button";
    return node;
  }
  function drawMenu() {
    const list = everyone(), box = byId("account-list");
    byId("account-name").textContent = (list.find((x) => x.id === current) || list[0]).name;
    byId("account-name").setAttribute("aria-label", t("Switch account. Now showing: ", "切换账户。当前：") + byId("account-name").textContent);
    box.textContent = "";
    list.forEach((who) => {
      const row = make("div", "account-row", "", box);
      const pick = make("button", "account-pick" + (who.id === current ? " on" : ""), "", row);
      make("span", "account-tick", who.id === current ? "✓" : "", pick);
      make("span", "", who.name, pick);
      if (who.id === current) pick.setAttribute("aria-current", "true");
      pick.onclick = () => show(who);
      if (who.link) make("span", "account-note", t("Linked", "已关联"), row);
      else if (signedIn.length > 1) make("button", "account-out", t("Sign out", "退出"), row).onclick = () => signOut(who.account);
    });
    make("button", "account-add", t("+ Add another account", "+ 添加其他账户"), box).onclick = addAccount;
  }
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.open = false; });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && menu.open) { menu.open = false; byId("account-name").focus(); }
  });

  // Once a dashboard is open, the header and footer follow the English | 中文 switch.
  window.HealthSite = {
    translate() {
      drawMenu();
      lock.textContent = signedIn.length > 1 ? t("Lock all", "全部锁定") : t("Lock", "锁定");
      byId("foot-left").textContent = t("Read-only copy · updated when new data arrives", "只读副本 · 有新数据时更新");
      byId("foot-right").textContent = t("Not medical advice", "不构成医疗建议");
    },
  };

  // ---- the passphrase screen -------------------------------------------------------------
  function busy(on) {
    btn.disabled = on;
    btn.textContent = on ? "Opening… · 正在打开…" : "Open · 打开";
  }
  const CANT_LOAD = "Couldn't load the dashboard. Check your connection and try again. · 无法加载，请检查网络后再试。";
  const WRONG = "That passphrase didn't open a dashboard. Check it and try again. · 密码不对，请检查后再试一次。";

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    busy(true); err.textContent = "";
    try {
      const account = await signIn(await download(), byId("pass").value.trim(), byId("remember").checked);
      if (!account) { err.textContent = WRONG; return; }
      byId("pass").value = "";
      saveAccounts();
      await show(everyone().find((x) => x.id === account.id));
    } catch (x) {
      err.textContent = CANT_LOAD;
    } finally { busy(false); }
  });
  cancel.onclick = () => show(everyone().find((x) => x.id === current) || everyone()[0]);
  lock.onclick = lockAll;

  // Opens the remembered accounts: the one that was on screen last first, the others behind it.
  async function start() {
    const old = localStorage.getItem(OLD_KEY);
    const saved = read(SAVED, old ? [{ id: null, pass: old }] : []);
    if (!saved.length) return;
    const last = read(LAST, {});
    const order = saved.slice().sort((a, b) => (b.id === last.from) - (a.id === last.from));
    busy(true);
    try {
      const files = await download();
      for (const entry of order) {
        const account = await signIn(files, entry.pass, true);
        if (!account) continue;   // the passphrase was changed: forgotten below
        const list = everyone();
        if (current === null) await show(list.find((x) => x.id === last.id) || list[0]);
        else window.HealthSite.translate();
      }
      signedIn.sort((a, b) => saved.findIndex((s) => s.pass === a.pass) - saved.findIndex((s) => s.pass === b.pass));
      saveAccounts();
      if (signedIn.length) window.HealthSite.translate(); else err.textContent = WRONG;
    } catch (e) {
      if (current === null) err.textContent = CANT_LOAD;
    } finally { busy(false); }
  }
  start();
})();
