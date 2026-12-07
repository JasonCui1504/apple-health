/* Renders the dashboard and the doctor report from one payload (see payload.py).
 * Used both by the local app (mode "local") and the published encrypted site ("static").
 */
(function () {
  "use strict";
  const C = window.Charts;
  const DAY = 864e5;

  function el(tag, cls, text, parent) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }
  const parseDay = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d).getTime(); };
  const parseTs = (s) => { const [d, t] = s.split("T"); const [h, mi] = t.split(":").map(Number); return parseDay(d) + (h * 60 + mi) * 6e4; };
  const longDate = (s) => new Date(parseDay(s)).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  const hm = (min) => min === null || min === undefined ? "–" : `${Math.floor(min / 60)}h ${String(Math.round(min % 60)).padStart(2, "0")}m`;
  const varOf = (name, node) => getComputedStyle(node || document.documentElement).getPropertyValue(name).trim();

  const STATUS_ICON = { good: "●", elevated: "▲", warning: "▲", serious: "▲", critical: "■" };
  const CONF = {
    clear: { label: "Clear pattern", cls: "conf-clear" },
    likely: { label: "Likely pattern", cls: "conf-likely" },
    unclear: { label: "No clear pattern yet", cls: "conf-unclear" },
  };

  // ---------------------------------------------------------------------------------
  function mount(root, payload, opts) {
    opts = Object.assign({ mode: "local" }, opts);
    const span = p0 => p0.first_day ? (parseDay(p0.asof) - parseDay(p0.first_day)) / DAY : 0;
    const state = { range: span(payload) <= 35 ? 30 : 90, goalRange: "30" };
    const render = () => {
      root.textContent = "";
      const view = location.hash === "#report" ? "report" : "dashboard";
      document.body.classList.toggle("report-mode", view === "report");
      document.querySelectorAll(".nav a[data-view]").forEach((a) => a.classList.toggle("on", a.dataset.view === view));
      if (view === "report") report(root, payload, opts);
      else dashboard(root, payload, opts, state);
    };
    window.addEventListener("hashchange", render);
    let t;
    window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(render, 150); });
    render();
  }

  // ---- dashboard ---------------------------------------------------------------------
  function dashboard(root, p, opts, state) {
    const head = el("section", "page-head", null, root);
    const titles = el("div", null, null, head);
    el("h1", null, p.person.name, titles);
    el("p", "meta", p.has_data
      ? `Data through ${longDate(p.asof)}` + (p.last_upload ? ` · last import ${longDate(p.last_upload)}` : "")
      : "No data yet", titles);
    const actions = el("div", "actions", null, head);
    if (opts.mode === "local") {
      const add = el("a", "btn", "Add a reading", actions);
      add.href = `/p/${p.person.id}/data#manual`;
    }
    const rep = el("a", "btn primary", "Doctor report", actions);
    rep.href = "#report";

    if (!p.has_data) return emptyState(root, p, opts);

    // At a glance
    const glance = el("section", "block", null, root);
    el("h2", null, "At a glance", glance);
    const cards = el("div", "cards", null, glance);
    p.cards.forEach((c) => card(cards, c));

    // Goals
    goalsSection(root, p, opts, state);

    // Trends
    const trends = el("section", "block", null, root);
    const th = el("div", "block-head", null, trends);
    el("h2", null, "Trends", th);
    const seg = el("div", "segmented", null, th);
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Date range");
    [[30, "30 days"], [90, "90 days"], [365, "1 year"], [0, "All"]].forEach(([d, label]) => {
      const b = el("button", d === state.range ? "on" : "", label, seg);
      b.type = "button";
      b.setAttribute("aria-pressed", d === state.range);
      b.onclick = () => { state.range = d; renderTrends(); seg.querySelectorAll("button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); }); };
    });
    const grid = el("div", "chart-grid", null, trends);
    const renderTrends = () => { grid.style.opacity = 0.6; trendCharts(grid, p, state.range); grid.style.opacity = 1; };
    renderTrends();

    // Insights
    insightsSection(root, p, opts);
    el("p", "disclaimer", "This dashboard summarizes data from an Apple Watch and a home blood pressure monitor. It shows patterns, not diagnoses; talk to a doctor before changing any treatment.", root);
  }

  function emptyState(root, p, opts) {
    const box = el("section", "block empty-state", null, root);
    el("h2", null, "Let's get some data in", box);
    const ol = el("ol", null, null, box);
    el("li", null, "On the iPhone, open the Health app, tap the profile picture (top right), then Export All Health Data. It can take a few minutes.", ol);
    el("li", null, "Send the export.zip here: upload it on the Data page, or save it into the shared iCloud folder.", ol);
    el("li", null, "Blood pressure from the iHealth app comes along automatically if iHealth is allowed to write to Apple Health. You can also type readings in by hand.", ol);
    if (opts.mode === "local") {
      const a = el("a", "btn primary", "Go to Data", box);
      a.href = `/p/${p.person.id}/data`;
    }
  }

  function card(parent, c) {
    const box = el("article", "card", null, parent);
    const top = el("div", "card-top", null, box);
    el("span", "card-label", c.label, top);
    if (c.status) {
      const chip = el("span", "status " + c.status.level, null, top);
      el("span", "icon", STATUS_ICON[c.status.level] || "●", chip).setAttribute("aria-hidden", "true");
      el("span", null, c.status.label, chip);
    }
    const val = el("div", "card-value", null, box);
    el("span", "num", c.value, val);
    if (c.unit) el("span", "unit", c.unit, val);
    if (c.goal) {
      const meter = el("div", "meter", null, box);
      const fill = el("div", "meter-fill", null, meter);
      fill.style.width = Math.min(100, (c.progress / c.goal) * 100) + "%";
      meter.setAttribute("role", "img");
      meter.setAttribute("aria-label", `${Math.round(c.progress)} of ${c.goal} minutes`);
    }
    const bottom = el("div", "card-bottom", null, box);
    const textCol = el("div", null, null, bottom);
    if (c.delta) {
      const d = el("div", "delta " + (c.delta.good === true ? "up-good" : c.delta.good === false ? "down-bad" : "flat"), null, textCol);
      const arrow = c.delta.text.startsWith("+") ? "↑ " : c.delta.text.startsWith("−") ? "↓ " : "";
      d.textContent = arrow + c.delta.text;
    }
    el("div", "card-sub", c.sub, textCol);
    const sp = el("div", "spark", null, bottom);
    if (c.spark && c.spark.length > 1) C.spark(sp, c.spark);
  }

  // ---- goals -------------------------------------------------------------------------
  // The counting happens in goals.py; this draws it. One card per goal.
  const GOAL_RANGES = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"], ["365", "1 year"], ["all", "All"]];
  const STATUS_WORD = { hit: "hit", missed: "missed", none: "no data", "in progress": "today, still going" };

  function goalsSection(root, p, opts, state) {
    const box = el("section", "block", null, root);
    box.id = "goals";
    const head = el("div", "block-head", null, box);
    const titleCol = el("div", null, null, head);
    el("h2", null, "Goals", titleCol);
    el("p", "meta", "How many days each daily goal was hit. Days with no data are left out.", titleCol);
    const right = el("div", "block-tools", null, head);
    const seg = el("div", "segmented", null, right);
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Goal period");
    if (opts.mode === "local") {
      const edit = el("a", "btn small", "Change goals", right);
      edit.href = `/p/${p.person.id}/goals`;
    }
    const grid = el("div", "goal-grid", null, box);
    const legend = el("div", "goal-legend", null, box);
    [["hit", "Hit"], ["missed", "Missed"], ["none", "No data"]].forEach(([cls, label]) => {
      const item = el("span", null, null, legend);
      el("span", "goal-day " + cls, null, item).setAttribute("aria-hidden", "true");
      item.appendChild(document.createTextNode(label));
    });

    const draw = () => {
      grid.textContent = "";
      if (!p.goals || !p.goals.length) {
        el("p", "muted", "No goals are switched on." + (opts.mode === "local" ? " Use “Change goals” to pick some." : ""), grid);
        return;
      }
      p.goals.forEach((g) => goalCard(grid, g, state.goalRange));
    };
    GOAL_RANGES.forEach(([key, label]) => {
      const b = el("button", key === state.goalRange ? "on" : "", label, seg);
      b.type = "button";
      b.setAttribute("aria-pressed", key === state.goalRange);
      b.onclick = () => {
        state.goalRange = key;
        seg.querySelectorAll("button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
        draw();
      };
    });
    draw();
  }

  function goalCard(grid, g, range) {
    const box = el("article", "card goal-card", null, grid);
    const top = el("div", "card-top", null, box);
    el("span", "card-label", g.label, top);
    el("span", "goal-target-text", g.goal, top);
    if (!g.has_data) {
      el("p", "muted", "No data for this yet.", box);
      return;
    }
    const w = g.windows[range];
    const val = el("div", "card-value", null, box);
    if (w.counted) {
      el("span", "num", `${w.hit} of ${w.counted}`, val);
      el("span", "unit", "days", val);
      el("span", "goal-percent", `${w.percent}%`, val);
    } else {
      el("span", "num", "–", val);
    }
    const meter = el("div", "meter", null, box);
    el("div", "meter-fill", null, meter).style.width = (w.percent || 0) + "%";
    meter.setAttribute("role", "img");
    meter.setAttribute("aria-label", `Goal hit on ${w.hit} of ${w.counted} days`);

    if (range === "365" || range === "all") goalMonths(box, g, range);
    else goalDays(box, g.days.slice(-Number(range)), range);

    const facts = [];
    if (w.average) facts.push(`Average ${w.average}`);
    facts.push(`Streak ${g.current_streak} day${g.current_streak === 1 ? "" : "s"}`);
    facts.push(`Best ${g.best_streak}`);
    if (w.no_data) facts.push(`${w.no_data} day${w.no_data === 1 ? "" : "s"} no data`);
    el("div", "card-sub", facts.join(" · "), box);
  }

  function goalDays(box, days, range) {
    const strip = el("div", "goal-days r" + range, null, box);
    days.forEach((d) => {
      const sq = el("span", "goal-day " + d.status.replace(" ", "-"), null, strip);
      const label = new Date(parseDay(d.day)).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
      sq.title = `${label}: ${d.text} (${STATUS_WORD[d.status]})`;
    });
    strip.setAttribute("role", "img");
    const hits = days.filter((d) => d.status === "hit").length;
    strip.setAttribute("aria-label", `Day by day: ${hits} of ${days.length} days hit`);
  }

  function goalMonths(box, g, range) {
    const months = range === "365" ? g.months.slice(-12) : g.months;
    const row = el("div", "goal-months", null, box);
    months.forEach((m) => {
      const col = el("div", "goal-month", null, row);
      const track = el("div", "goal-month-track", null, col);
      const bar = el("div", "goal-month-bar", null, track);
      bar.style.height = (m.percent || 0) + "%";
      col.title = m.counted ? `${m.label}: hit on ${m.hit} of ${m.counted} days (${m.percent}%)` : `${m.label}: no data`;
      el("span", "goal-month-label", m.label, col);
    });
  }

  // ---- trend charts -------------------------------------------------------------------
  function trendCharts(grid, p, rangeDays) {
    grid.textContent = "";
    const end = parseDay(p.asof);
    const start = rangeDays ? end - (rangeDays - 1) * DAY : parseDay(p.first_day || p.asof);
    const domain = [start, end];
    const weekly = (end - start) / DAY > 120;
    const S = p.series;
    const days = S.day.map(parseDay);
    const idx = days.map((t, i) => i).filter((i) => days[i] >= start && days[i] <= end);
    const col = (name) => idx.map((i) => [days[i], S[name][i]]).filter((q) => q[1] !== null);
    const g1 = varOf("--series-1"), g2 = varOf("--series-2"), g3 = varOf("--series-3");

    // Blood pressure
    const bp = p.bp_sessions.map((s) => ({ t: parseTs(s.ts), ...s })).filter((s) => s.t >= start && s.t <= end + DAY);
    const bpCard = chartCard(grid, "Blood pressure", "Each dot is one sitting (readings within 10 minutes averaged). The lines show your running average; the guide lines mark 130/80, where 'high' starts.", true);
    const avg = (key) => bp.map((s, i) => { const w = bp.slice(Math.max(0, i - 4), i + 1); return [s.t, Math.round(w.reduce((a, b) => a + b[key], 0) / w.length)]; });
    C.line(bpCard, {
      domain, height: 260, label: "Blood pressure readings over time",
      legend: [{ name: "Top number (systolic)", color: g1, kind: "line" }, { name: "Bottom number (diastolic)", color: g2, kind: "line" }],
      series: [
        { name: "Top", color: g1, points: bp.map((s) => [s.t, s.sys]), line: false, dots: true, faint: true },
        { name: "Bottom", color: g2, points: bp.map((s) => [s.t, s.dia]), line: false, dots: true, faint: true },
        { name: "Top, running avg", color: g1, points: avg("sys"), noTip: true },
        { name: "Bottom, running avg", color: g2, points: avg("dia"), noTip: true },
      ],
      refs: [{ y: 130, label: "130" }, { y: 80, label: "80" }],
      empty: "No blood pressure readings in this range",
      tipTitle: (d) => C.fmtDayLong(d) + ", " + d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }),
      fmt: (v) => v + " mmHg",
    });

    // Resting HR and HRV (two charts: never two y-axes on one chart)
    const roll = (pts, n) => pts.map((q, i) => { const w = pts.slice(Math.max(0, i - n + 1), i + 1); return [q[0], Math.round((w.reduce((a, b) => a + b[1], 0) / w.length) * 10) / 10]; });
    const rhr = col("resting_hr");
    C.line(chartCard(grid, "Resting heart rate", "Lower usually means better fitness. Daily values, with a 7-day average."), {
      domain, label: "Resting heart rate", legend: [],
      series: [{ name: "Daily", color: g1, points: rhr, line: false, dots: !weekly, faint: true, r: 3 },
               { name: "7-day average", color: g1, points: roll(rhr, 7), maxGapDays: 4 }],
      fmt: (v) => v + " bpm",
    });
    const hrv = col("hrv");
    C.line(chartCard(grid, "Heart-rate variability (HRV)", "Higher usually means better recovery. It's noisy day to day, so watch the 7-day line."), {
      domain, label: "Heart-rate variability", legend: [],
      series: [{ name: "Daily", color: g2, points: hrv, line: false, dots: !weekly, faint: true, r: 3 },
               { name: "7-day average", color: g2, points: roll(hrv, 7), maxGapDays: 4 }],
      fmt: (v) => v + " ms",
    });

    // Sleep (stacked stages)
    const sleepPts = idx.filter((i) => S.sleep_min[i] !== null).map((i) => ({
      t: days[i], values: [S.deep_min[i] || 0, S.core_min[i] || 0, S.rem_min[i] || 0,
        // nights without stage detail: show total as 'core'
      ].map((v) => v / 60),
      total: S.sleep_min[i] / 60,
    })).map((q) => { const sum = q.values.reduce((a, b) => a + b, 0); if (sum < q.total * 0.5) q.values = [0, q.total, 0]; return q; });
    C.bars(chartCard(grid, "Sleep", weekly ? "Average per night, by week." : "Hours asleep each night, by stage. The guide line marks 7 hours."), {
      domain: weekly ? undefined : domain, unitDays: weekly ? 7 : 1, label: "Sleep per night",
      series: [{ name: "Deep", color: g2 }, { name: "Core", color: g1 }, { name: "REM", color: g3 }],
      points: weekly ? weeklyStack(sleepPts) : sleepPts, refs: [{ y: 7, label: "7 h" }],
      fmt: (v) => hm(v * 60), totalLabel: "Total asleep",
      tipTitle: weekly ? (d) => "Week of " + C.fmtDay(d) : undefined,
    });

    // Steps
    const steps = col("steps").map(([t, v]) => ({ t, values: [v] }));
    const mean = steps.length ? Math.round(steps.reduce((a, b) => a + b.values[0], 0) / steps.length) : null;
    C.bars(chartCard(grid, "Steps", weekly ? "Daily average, by week." : `Steps per day. Average over this range: ${mean ? mean.toLocaleString() : "–"}.`), {
      domain: weekly ? undefined : domain, unitDays: weekly ? 7 : 1, label: "Steps per day",
      series: [{ name: "Steps", color: g1 }], points: weekly ? weeklyStack(steps) : steps,
      fmt: (v) => Math.round(v).toLocaleString(),
      tipTitle: weekly ? (d) => "Week of " + C.fmtDay(d) : undefined,
    });
  }

  function weeklyStack(pts) {
    const weeks = new Map();
    pts.forEach((q) => {
      const d = new Date(q.t); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); d.setHours(0, 0, 0, 0);
      const k = d.getTime();
      if (!weeks.has(k)) weeks.set(k, []);
      weeks.get(k).push(q.values);
    });
    return [...weeks.entries()].sort((a, b) => a[0] - b[0]).map(([t, vals]) => ({
      t, values: vals[0].map((_, j) => vals.reduce((a, v) => a + v[j], 0) / vals.length),
    }));
  }

  function chartCard(grid, title, sub, wide) {
    const box = el("article", "chart-card" + (wide ? " wide" : ""), null, grid);
    el("h3", null, title, box);
    el("p", "chart-sub", sub, box);
    return el("div", "chart-host", null, box);
  }

  // ---- insights -------------------------------------------------------------------------
  function insightsSection(root, p, opts) {
    const sec = el("section", "block", null, root);
    el("h2", null, "Insights", sec);
    el("p", "block-sub", "Plain-English findings from your own data. Each one waits until there's enough data to say something honest, and gets more reliable as data keeps coming in.", sec);
    const ready = p.insights.filter((i) => i.status === "ready");
    const waiting = p.insights.filter((i) => i.status !== "ready");
    Object.entries(p.categories).forEach(([key, label]) => {
      const list = ready.filter((i) => i.category === key);
      if (!list.length) return;
      el("h3", "cat-title", label, sec);
      const grid = el("div", "insight-grid", null, sec);
      list.forEach((i) => insightCard(grid, i));
    });
    if (waiting.length) {
      el("h3", "cat-title", "Unlocking as data comes in", sec);
      const ul = el("div", "waiting", null, sec);
      waiting.forEach((i) => {
        const row = el("div", "wait-row", null, ul);
        const left = el("div", "wait-text", null, row);
        el("strong", null, i.title, left);
        el("span", "wait-q", i.question, left);
        if (i.hint) el("span", "wait-hint", i.hint, left);
        const right = el("div", "wait-progress", null, row);
        if (i.status === "needs_setup") {
          if (opts.mode === "local") {
            const a = el("a", "btn small", "Set up", right);
            a.href = `/p/${p.person.id}/profile`;
          } else el("span", "wait-count", "Needs setup", right);
        } else {
          const bar = el("div", "meter", null, right);
          el("div", "meter-fill", null, bar).style.width = Math.round((i.have / i.need) * 100) + "%";
          el("span", "wait-count", `${i.have} of ${i.need} ${i.unit}`, right);
        }
      });
    }
  }

  function insightCard(grid, i) {
    const box = el("article", "insight tone-" + (i.tone || "neutral"), null, grid);
    const top = el("div", "insight-top", null, box);
    el("h4", null, i.title, top);
    if (i.confidence && CONF[i.confidence]) el("span", "conf " + CONF[i.confidence].cls, CONF[i.confidence].label, top);
    el("p", "insight-q", i.question, box);
    el("p", "insight-head", i.headline, box);
    if (i.chart) {
      const host = el("div", "insight-chart", null, box);
      requestAnimationFrame(() => insightChart(host, i.chart));
    }
    const det = el("details", null, null, box);
    el("summary", null, "How this was worked out", det);
    el("p", null, i.detail, det);
  }

  function insightChart(host, ch) {
    if (!ch.items || !ch.items.length) return;
    if (ch.kind === "compare") C.intervals(host, { items: ch.items, unitShort: ch.unit === "steps" ? "" : ch.unit === "min" ? "min" : "", label: "Group averages with likely ranges" });
    else if (ch.kind === "effects") C.intervals(host, { items: ch.items, zero: true, signed: true, label: "Difference when tagged" });
    else if (ch.kind === "correlations") C.diverging(host, { items: ch.items.map((x) => ({ ...x, highlight: x.significant })), domain: [-1, 1], ticks: [-1, 0, 1], tickFmt: (t) => t < 0 ? "lower BP" : t > 0 ? "higher BP" : "no link", label: "Correlation with blood pressure" });
    else if (ch.kind === "zscores") C.diverging(host, { items: ch.items.map((x) => ({ ...x, highlight: x.flag })), domain: [-3, 3], band: [-1.5, 1.5], ticks: [-3, 0, 3], tickFmt: (t) => t < 0 ? "below normal" : t > 0 ? "above normal" : "your normal", highlightColor: varOf("--status-warning"), label: "Last 3 days vs your normal range" });
    else if (ch.kind === "segments") C.segments(host, { items: ch.items });
  }

  // ---- doctor report ----------------------------------------------------------------------
  // The report's content is decided in report.py (same numbers, same order as the PDF).
  // This just draws its sections: "table", "chart" or "list".
  function report(root, p, opts) {
    const R = p.report;
    const bar = el("div", "report-bar no-print", null, root);
    const back = el("a", "btn", "← Back to dashboard", bar);
    back.href = "#";
    const pdf = el("a", "btn primary", "Download PDF", bar);
    const fileName = "health-report-" + (R.name || "report").toLowerCase().replace(/[^a-z0-9]+/g, "-") + ".pdf";
    if (opts.mode === "local") {
      pdf.href = `/p/${p.person.id}/report.pdf`;
      pdf.target = "_blank";
      pdf.rel = "noopener";
    } else if (p.report_pdf) {
      // Published site: the PDF came inside the locked data; turn it back into a file.
      const bytes = Uint8Array.from(atob(p.report_pdf), (c) => c.charCodeAt(0));
      pdf.href = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
      pdf.download = fileName;
    } else pdf.remove();

    const paper = el("article", "paper", null, root);
    const hd = el("header", "paper-head", null, paper);
    el("h1", null, R.title, hd);
    el("p", "paper-meta", `${R.details} · Medications: ${R.medications}`, hd);
    el("p", "paper-meta", R.period, hd);

    let pair = null;
    R.sections.forEach((s) => {
      let parent = paper;
      if (s.side_by_side) {
        if (!pair) pair = el("div", "paper-pair", null, paper);
        parent = el("div", null, null, pair);
      } else pair = null;
      el("h2", s.new_page ? "page-break" : null, s.title, parent);
      if (s.kind === "table") reportTable(parent, s.table);
      else if (s.kind === "chart") reportChart(parent, s.chart, paper);
      else if (s.kind === "list") {
        const ul = el("ul", "paper-list", null, parent);
        s.items.forEach((item) => el("li", null, item, ul));
      }
      if (s.note) el("p", "paper-note", s.note, parent);
    });
    el("p", "paper-foot", R.footer, paper);
  }

  function reportTable(parent, t) {
    const wrap = el("div", "table-wrap", null, parent);
    const table = el("table", null, null, wrap);
    const tr = el("tr", null, null, el("thead", null, null, table));
    t.columns.forEach((h) => el("th", null, h, tr));
    const body = el("tbody", null, null, table);
    t.rows.forEach((r) => {
      const row = el("tr", null, null, body);
      r.forEach((c) => el("td", null, String(c), row));
    });
  }

  function reportChart(parent, ch, paper) {
    const host = el("div", "paper-chart", null, parent);
    const start = parseDay(ch.start);
    const at = (pt) => start + pt.day * DAY;
    const sys = varOf("--series-1", paper), dia = varOf("--series-2", paper);
    requestAnimationFrame(() => C.line(host, {
      domain: [start, start + (ch.days - 1) * DAY], yMin: ch.y_min, yMax: ch.y_max, height: 200,
      label: "Blood pressure, last 90 days",
      legend: [{ name: "Top (systolic)", color: sys, kind: "dot" }, { name: "Bottom (diastolic)", color: dia, kind: "dot" }],
      series: [{ name: "Top", color: sys, points: ch.points.map((pt) => [at(pt), pt.sys]), line: false, dots: true },
               { name: "Bottom", color: dia, points: ch.points.map((pt) => [at(pt), pt.dia]), line: false, dots: true }],
      refs: ch.lines.map((y) => ({ y, label: String(y) })), fmt: (v) => v + " mmHg",
    }));
  }

  window.HealthApp = { mount };
})();
