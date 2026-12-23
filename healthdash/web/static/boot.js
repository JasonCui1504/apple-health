// Local app: mount the dashboard from the JSON embedded in the page.
(function () {
  const node = document.getElementById("payload");
  if (node) window.HealthApp.mount(document.getElementById("app"), JSON.parse(node.textContent), { mode: "local" });
  const sw = document.getElementById("person-switch");
  if (sw) sw.addEventListener("change", () => { if (sw.value) location.href = sw.value; });
  // Confirm-before-submit for destructive forms.
  document.querySelectorAll("form[data-confirm]").forEach((f) =>
    f.addEventListener("submit", (e) => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));
  // Upload progress polling.
  const box = document.getElementById("job");
  if (box) {
    const fill = box.querySelector(".meter-fill"), msg = box.querySelector(".job-msg");
    const tick = async () => {
      const r = await fetch("/api/jobs/" + box.dataset.job);
      if (!r.ok) return;
      const j = await r.json();
      fill.style.width = Math.round(j.progress * 100) + "%";
      msg.textContent = j.message;
      if (j.status === "done") { msg.textContent = "Import finished. Opening the dashboard…"; setTimeout(() => (location.href = box.dataset.next), 900); }
      else if (j.status === "failed") { box.classList.add("err"); }
      else setTimeout(tick, 700);
    };
    tick();
  }
  // Publish page: show how the build and deploy is going, without reloading (so nothing typed is lost).
  // On every page: the "Update needed" marker next to Publish.
  const marker = document.getElementById("site-marker");
  if (marker) {
    const onPublishPage = !!document.getElementById("publish-status");
    const check = async () => {
      try {
        const now = await (await fetch("/api/publish")).json();
        marker.hidden = !now.changes;
        marker.title = "The website is out of date: " + now.changes;
        const shown = onPublishPage && document.getElementById("publish-status").dataset;
        if (shown && (now.stage !== shown.stage || now.finished !== shown.finished || now.changes !== shown.changes)) {
          const page = new DOMParser().parseFromString(await (await fetch("/publish")).text(), "text/html");
          ["publish-status", "publish-button", "deploy-output"].forEach((id) =>
            document.getElementById(id).replaceWith(page.getElementById(id)));
        }
        const seconds = document.getElementById("publish-seconds");
        if (seconds) seconds.textContent = now.seconds;
      } catch (e) { /* HealthDash is restarting; try again */ }
      setTimeout(check, onPublishPage ? 2000 : 30000);
    };
    setTimeout(check, onPublishPage ? 1000 : 30000);
  }
  // Medication rows.
  const addMed = document.getElementById("add-med");
  if (addMed) addMed.addEventListener("click", () => {
    const tpl = document.querySelector(".med-row");
    const row = tpl.cloneNode(true);
    row.querySelectorAll("input").forEach((i) => (i.value = ""));
    tpl.parentNode.insertBefore(row, addMed);
  });
  // Goals page: as a target is typed, show how often it would have been hit.
  document.querySelectorAll(".goal-edit").forEach((row) => {
    const recent = JSON.parse(row.dataset.recent || "[]");
    const out = row.querySelector(".goal-preview");
    const inputs = row.querySelectorAll("input[type=number]");
    const update = () => {
      if (!recent.length) { out.textContent = "No data yet for this one."; return; }
      const target = parseFloat(inputs[0].value);
      if (isNaN(target)) { out.textContent = ""; return; }
      let hit = 0;
      recent.forEach((v) => {
        if (row.dataset.type === "bp") { if (v[0] < target && v[1] < parseFloat(inputs[1].value)) hit++; }
        else if (row.dataset.direction === "at least" ? v >= target : v <= target) hit++;
      });
      const pct = Math.round((100 * hit) / recent.length);
      out.textContent = `Would have been hit on ${hit} of ${recent.length} days in the last 90 (${pct}%).`;
    };
    inputs.forEach((i) => i.addEventListener("input", update));
    update();
  });
  const sugg = document.getElementById("use-suggestion");
  const showPass = document.getElementById("show-passphrase");
  const showPassphrase = (visible) => {
    document.getElementById("publish_passphrase").type = visible ? "text" : "password";
    showPass.textContent = visible ? "Hide" : "Show";
  };
  if (showPass) showPass.addEventListener("click", () =>
    showPassphrase(document.getElementById("publish_passphrase").type === "password"));
  if (sugg) sugg.addEventListener("click", () => {
    document.getElementById("publish_passphrase").value = sugg.dataset.value;
    showPassphrase(true);
  });
})();
