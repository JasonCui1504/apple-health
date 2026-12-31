/* Draws the dashboard and the doctor report from one payload (see payload.py).
 * Used both by the local app (mode "local") and the published encrypted site ("static").
 *
 * Two languages: text that comes from Python is {"en": "...", "zh": "..."} and is shown with tr(...).
 * Words that only appear here are written as t("English", "中文"). The "English | 中文" switch at the
 * top of the page picks which one is shown, and the choice is remembered on that device.
 */
(function () {
  "use strict";
  const C = window.Charts;
  const DAY = 864e5;
  const LANG_KEY = "healthdash-lang";
  const PERIOD_KEY = "healthdash-period";      // the time range of the trend charts, remembered on this device
  const GOAL_KEY = "healthdash-goal-period";   // the same for the goals

  // ---- language ----------------------------------------------------------------------
  let LANG = localStorage.getItem(LANG_KEY) === "zh" ? "zh" : "en";
  let EXPLANATIONS = {};

  // Text from Python: pick the current language (plain strings are shown as they are).
  function tr(text) {
    if (text === null || text === undefined) return "";
    if (typeof text === "string" || typeof text === "number") return String(text);
    return text[LANG] || text.en || "";
  }
  // Words written here in the page code.
  function t(english, chinese) {
    return LANG === "zh" ? chinese : english;
  }
  function setLanguage(lang) {
    LANG = lang;
    localStorage.setItem(LANG_KEY, lang);
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
    C.setLanguage(lang);
  }

  // ---- small helpers -----------------------------------------------------------------
  function el(tag, cls, text, parent) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }
  const parseDay = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d).getTime(); };
  const parseTs = (s) => { const [d, time] = s.split("T"); const [h, mi] = time.split(":").map(Number); return parseDay(d) + (h * 60 + mi) * 6e4; };
  const locale = () => (LANG === "zh" ? "zh-CN" : "en-US");
  const longDate = (s) => new Date(parseDay(s)).toLocaleDateString(locale(), { month: LANG === "zh" ? "long" : "short", day: "numeric", year: "numeric" });
  function hm(min) {
    if (min === null || min === undefined) return "–";
    const h = Math.floor(min / 60), m = String(Math.round(min % 60)).padStart(2, "0");
    return LANG === "zh" ? `${h}小时${m}分` : `${h}h ${m}m`;
  }
  const varOf = (name, node) => getComputedStyle(node || document.documentElement).getPropertyValue(name).trim();

  const STATUS_ICON = { good: "●", elevated: "▲", warning: "▲", serious: "▲", critical: "■" };
  const CONF = {
    clear: { label: () => t("Clear pattern", "明确规律"), cls: "conf-clear" },
    likely: { label: () => t("Likely pattern", "可能有规律"), cls: "conf-likely" },
    unclear: { label: () => t("No clear pattern yet", "暂无明确规律"), cls: "conf-unclear" },
  };

  // ---- the "?" explanation buttons -------------------------------------------------------
  // help(parent, "card_bp") adds a small "?" button. Hovering (computer) or tapping (phone)
  // shows the explanation with that name from explanations.py.
  function help(parent, key) {
    const text = EXPLANATIONS[key];
    if (!text) return null;
    const b = el("button", "help", "?", parent);
    b.type = "button";
    b.dataset.help = tr(text);
    b.setAttribute("aria-label", t("What does this mean?", "这是什么意思？"));
    return b;
  }

  let bubble = null, bubbleFor = null, pinned = false;
  function showBubble(button) {
    if (!bubble) {
      bubble = el("div", "help-bubble", null, document.body);
      bubble.setAttribute("role", "tooltip");
      bubble.id = "help-bubble";
    }
    bubble.textContent = button.dataset.help;
    bubble.hidden = false;
    bubbleFor = button;
    button.setAttribute("aria-describedby", "help-bubble");
    // Place it under the button, kept inside the window.
    const r = button.getBoundingClientRect();
    const width = Math.min(320, window.innerWidth - 24);
    bubble.style.width = width + "px";
    let left = r.left + r.width / 2 - width / 2;
    left = Math.max(12, Math.min(left, window.innerWidth - width - 12));
    let top = r.bottom + 8;
    if (top + bubble.offsetHeight > window.innerHeight - 8 && r.top - bubble.offsetHeight - 8 > 0) {
      top = r.top - bubble.offsetHeight - 8;   // not enough room below: show it above
    }
    bubble.style.left = left + window.scrollX + "px";
    bubble.style.top = top + window.scrollY + "px";
  }
  function hideBubble() {
    if (bubble) bubble.hidden = true;
    if (bubbleFor) bubbleFor.removeAttribute("aria-describedby");
    bubbleFor = null;
    pinned = false;
  }
  function setUpHelpBubbles() {
    document.addEventListener("mouseover", (e) => { const b = e.target.closest(".help"); if (b && !pinned) showBubble(b); });
    document.addEventListener("mouseout", (e) => { if (e.target.closest(".help") && !pinned) hideBubble(); });
    document.addEventListener("focusin", (e) => { const b = e.target.closest(".help"); if (b) showBubble(b); });
    document.addEventListener("focusout", (e) => { if (e.target.closest(".help") && !pinned) hideBubble(); });
    document.addEventListener("click", (e) => {
      const b = e.target.closest(".help");
      if (b) {   // a tap or click keeps it open until the next tap
        if (pinned && bubbleFor === b) { hideBubble(); return; }
        showBubble(b);
        pinned = true;
        return;
      }
      if (!e.target.closest(".help-bubble")) hideBubble();
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideBubble(); });
    window.addEventListener("resize", hideBubble);
  }

  // ---- language switch -------------------------------------------------------------------
  function languageSwitch(parent, rerender) {
    const seg = el("div", "segmented lang-switch", null, parent);
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "Language / 语言");
    [["en", "English"], ["zh", "中文"]].forEach(([code, label]) => {
      const b = el("button", code === LANG ? "on" : "", label, seg);
      b.type = "button";
      b.lang = code === "zh" ? "zh-CN" : "en";
      b.setAttribute("aria-pressed", code === LANG);
      b.onclick = () => { if (code !== LANG) { setLanguage(code); rerender(); } };
    });
  }

  // ---------------------------------------------------------------------------------
  // The website can switch between people, so only the newest mount is drawn again when the window changes.
  let redraw = null;
  function listenOnce() {
    let timer;
    setUpHelpBubbles();
    window.addEventListener("hashchange", () => { if (redraw) redraw(); });
    window.addEventListener("resize", () => { clearTimeout(timer); timer = setTimeout(() => { if (redraw) redraw(); }, 150); });
  }
  function unmount() {
    redraw = null;
    hideBubble();
    document.body.classList.remove("report-mode");
  }

  let listening = false;
  function mount(root, payload, opts) {
    opts = Object.assign({ mode: "local" }, opts);
    EXPLANATIONS = payload.explanations || {};
    setLanguage(LANG);
    if (!listening) { listening = true; listenOnce(); }
    const goalRange = localStorage.getItem(GOAL_KEY);
    const state = { period: savedPeriod(), goalRange: GOAL_RANGES.some(([key]) => key === goalRange) ? goalRange : "30" };
    const render = () => {
      hideBubble();
      root.textContent = "";
      const view = location.hash === "#report" ? "report" : "dashboard";
      document.body.classList.toggle("report-mode", view === "report");
      document.querySelectorAll(".nav a[data-view]").forEach((a) => a.classList.toggle("on", a.dataset.view === view));
      if (view === "report") report(root, payload, opts, render);
      else dashboard(root, payload, opts, state, render);
      if (window.HealthSite) window.HealthSite.translate();   // the published site's own buttons
    };
    redraw = render;
    render();
  }

  // ---- dashboard ---------------------------------------------------------------------
  function dashboard(root, p, opts, state, rerender) {
    const head = el("section", "page-head", null, root);
    const titles = el("div", null, null, head);
    el("h1", null, p.person.name, titles);
    let meta = t("No data yet", "还没有数据");
    if (p.has_data) {
      meta = t("Data through ", "数据截至 ") + longDate(p.asof);
      if (p.last_upload) meta += t(" · last import ", " · 最近导入 ") + longDate(p.last_upload);
    }
    el("p", "meta", meta, titles);
    const actions = el("div", "actions", null, head);
    languageSwitch(actions, rerender);
    if (opts.mode === "local") {
      const add = el("a", "btn", t("Add a reading", "添加读数"), actions);
      add.href = `/p/${p.person.id}/data#manual`;
    }
    const rep = el("a", "btn primary", t("Doctor report", "医生报告"), actions);
    rep.href = "#report";

    if (!p.has_data) return emptyState(root, p, opts);

    // At a glance
    const glance = el("section", "block", null, root);
    sectionTitle(glance, t("At a glance", "概览"), "section_glance",
      t("Your key numbers, each compared with your own usual.", "最重要的几个数字，每个都和您自己平时的水平相比。"));
    const cards = el("div", "cards", null, glance);
    p.cards.forEach((c) => card(cards, c));

    // Goals
    goalsSection(root, p, opts, state);

    // Trends
    const trends = el("section", "block", null, root);
    const th = el("div", "block-head", null, trends);
    sectionTitle(th, t("Trends", "趋势"), "section_trends",
      t("How things have moved over time. Tap a chart to see a day's numbers.", "各项指标随时间的变化。点一下图表可以看到某一天的数字。"));
    const chooser = el("div", "period", null, trends);
    const grid = el("div", "chart-grid", null, trends);
    periodChooser(chooser, p, state, () => trendCharts(grid, p, state.period));
    trendCharts(grid, p, state.period);

    // Insights
    insightsSection(root, p, opts);
    el("p", "disclaimer", t(
      "This dashboard summarizes data from an Apple Watch and a home blood pressure monitor. It shows patterns, not diagnoses; talk to a doctor before changing any treatment.",
      "本页面汇总了 Apple Watch 和家用血压计的数据。它显示的是规律，不是诊断；调整任何治疗前请先咨询医生。"), root);
  }

  // A section heading with its "?" button, and an optional one-line description under it.
  function sectionTitle(parent, title, helpKey, description) {
    const wrap = el("div", "section-title", null, parent);
    const h = el("h2", null, title, wrap);
    help(h, helpKey);
    if (description) el("p", "meta", description, wrap);
    return wrap;
  }

  function emptyState(root, p, opts) {
    const box = el("section", "block empty-state", null, root);
    el("h2", null, t("Let's get some data in", "先导入一些数据"), box);
    const ol = el("ol", null, null, box);
    el("li", null, t("On the iPhone, open the Health app, tap the profile picture (top right), then Export All Health Data. It can take a few minutes.",
      "在 iPhone 上打开“健康”App，点右上角的头像，然后选“导出所有健康数据”。可能需要几分钟。"), ol);
    el("li", null, t("Send the export.zip here: upload it on the Data page, or save it into the shared iCloud folder.",
      "把导出的 export.zip 文件发过来：在“数据”页面上传，或者存到共享的 iCloud 文件夹里。"), ol);
    el("li", null, t("Blood pressure from the iHealth app comes along automatically if iHealth is allowed to write to Apple Health. You can also type readings in by hand.",
      "如果 iHealth App 允许写入“健康”App，血压数据会自动一起导入。也可以手动输入读数。"), ol);
    if (opts.mode === "local") {
      const a = el("a", "btn primary", t("Go to Data", "前往“数据”页面"), box);
      a.href = `/p/${p.person.id}/data`;
    }
  }

  function card(parent, c) {
    const box = el("article", "card", null, parent);
    const top = el("div", "card-top", null, box);
    const labelWrap = el("span", "card-label", tr(c.label), top);
    help(labelWrap, "card_" + c.id);
    if (c.status) {
      const chip = el("span", "status " + c.status.level, null, top);
      el("span", "icon", STATUS_ICON[c.status.level] || "●", chip).setAttribute("aria-hidden", "true");
      el("span", null, tr(c.status.label), chip);
    }
    const val = el("div", "card-value", null, box);
    el("span", "num", tr(c.value), val);
    if (c.unit) el("span", "unit", tr(c.unit), val);
    if (c.goal) {
      const meter = el("div", "meter", null, box);
      const fill = el("div", "meter-fill", null, meter);
      fill.style.width = Math.min(100, (c.progress / c.goal) * 100) + "%";
      meter.setAttribute("role", "img");
      meter.setAttribute("aria-label", t(`${Math.round(c.progress)} of ${c.goal} minutes`, `${c.goal}分钟中已完成${Math.round(c.progress)}分钟`));
    }
    const bottom = el("div", "card-bottom", null, box);
    const textCol = el("div", null, null, bottom);
    if (c.delta) {
      const cls = c.delta.good === true ? "up-good" : c.delta.good === false ? "down-bad" : "flat";
      const d = el("div", "delta " + cls, null, textCol);
      const english = typeof c.delta.text === "string" ? c.delta.text : c.delta.text.en;
      const arrow = english.startsWith("+") ? "↑ " : english.startsWith("−") ? "↓ " : "";
      d.textContent = arrow + tr(c.delta.text);
    }
    el("div", "card-sub", tr(c.sub), textCol);
    const sp = el("div", "spark", null, bottom);
    if (c.spark && c.spark.length > 1) C.spark(sp, c.spark);
  }

  // ---- goals -------------------------------------------------------------------------
  // The counting happens in goals.py; this draws it. One card per goal.
  const GOAL_RANGES = [["7", ["7 days", "7天"]], ["30", ["30 days", "30天"]], ["90", ["90 days", "90天"]], ["365", ["1 year", "1年"]], ["all", ["All", "全部"]]];
  const STATUS_WORD = {
    hit: ["goal reached", "达成"], missed: ["not reached", "未达成"],
    none: ["no data", "没有数据"], "in progress": ["today, still going", "今天，还在进行中"],
  };

  function goalsSection(root, p, opts, state) {
    const box = el("section", "block", null, root);
    box.id = "goals";
    const head = el("div", "block-head", null, box);
    sectionTitle(head, t("Goals", "目标"), "section_goals",
      t("How many days each daily goal was reached. Days with no data are left out.", "每个每日目标达成了多少天。没有数据的日子不计入。"));
    const right = el("div", "block-tools", null, head);
    const seg = el("div", "segmented", null, right);
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", t("Goal period", "时间范围"));
    if (opts.mode === "local") {
      const edit = el("a", "btn small", t("Change goals", "修改目标"), right);
      edit.href = `/p/${p.person.id}/goals`;
    }
    const grid = el("div", "goal-grid", null, box);
    const legend = el("div", "goal-legend", null, box);
    [["hit", t("Reached", "达成")], ["missed", t("Not reached", "未达成")], ["none", t("No data", "没有数据")]].forEach(([cls, label]) => {
      const item = el("span", null, null, legend);
      el("span", "goal-day " + cls, null, item).setAttribute("aria-hidden", "true");
      item.appendChild(document.createTextNode(label));
    });
    help(legend, "goal_squares");

    const draw = () => {
      grid.textContent = "";
      if (!p.goals || !p.goals.length) {
        el("p", "muted", t("No goals are switched on.", "还没有设置目标。") + (opts.mode === "local" ? t(" Use “Change goals” to pick some.", " 点“修改目标”来选择。") : ""), grid);
        return;
      }
      p.goals.forEach((g) => goalCard(grid, g, state.goalRange));
    };
    GOAL_RANGES.forEach(([key, words]) => {
      const b = el("button", key === state.goalRange ? "on" : "", t(words[0], words[1]), seg);
      b.type = "button";
      b.setAttribute("aria-pressed", key === state.goalRange);
      b.onclick = () => {
        state.goalRange = key;
        localStorage.setItem(GOAL_KEY, key);
        seg.querySelectorAll("button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); });
        draw();
      };
    });
    draw();
  }

  function goalCard(grid, g, range) {
    const box = el("article", "card goal-card", null, grid);
    const top = el("div", "card-top", null, box);
    const label = el("span", "card-label", tr(g.label), top);
    help(label, "goal_" + g.type);
    el("span", "goal-target-text", tr(g.goal), top);
    if (!g.has_data) {
      el("p", "muted", t("No data for this yet.", "这一项还没有数据。"), box);
      return;
    }
    const w = g.windows[range];
    const val = el("div", "card-value", null, box);
    if (w.counted) {
      el("span", "num", t(`${w.hit} of ${w.counted}`, `${w.hit} / ${w.counted}`), val);
      el("span", "unit", t("days", "天"), val);
      el("span", "goal-percent", `${w.percent}%`, val);
    } else {
      el("span", "num", "–", val);
    }
    const meter = el("div", "meter", null, box);
    el("div", "meter-fill", null, meter).style.width = (w.percent || 0) + "%";
    meter.setAttribute("role", "img");
    meter.setAttribute("aria-label", t(`Goal reached on ${w.hit} of ${w.counted} days`, `${w.counted}天中有${w.hit}天达成目标`));

    if (range === "365" || range === "all") goalMonths(box, g, range);
    else goalDays(box, g.days.slice(-Number(range)), range);

    const facts = [];
    if (w.average) facts.push(t("Average ", "平均 ") + tr(w.average));
    facts.push(t(`Streak ${g.current_streak} day${g.current_streak === 1 ? "" : "s"}`, `连续 ${g.current_streak} 天`));
    facts.push(t(`Best ${g.best_streak}`, `最长 ${g.best_streak} 天`));
    if (w.no_data) facts.push(t(`${w.no_data} day${w.no_data === 1 ? "" : "s"} no data`, `${w.no_data}天没有数据`));
    const factLine = el("div", "card-sub", facts.join(" · "), box);
    help(factLine, "goal_streak");
  }

  function goalDays(box, days, range) {
    const strip = el("div", "goal-days r" + range, null, box);
    days.forEach((d) => {
      const sq = el("span", "goal-day " + d.status.replace(" ", "-"), null, strip);
      const date = new Date(parseDay(d.day)).toLocaleDateString(locale(), { weekday: "short", month: "short", day: "numeric" });
      const word = STATUS_WORD[d.status];
      sq.title = `${date}: ${tr(d.text)} (${t(word[0], word[1])})`;
    });
    strip.setAttribute("role", "img");
    const hits = days.filter((d) => d.status === "hit").length;
    strip.setAttribute("aria-label", t(`Day by day: goal reached on ${hits} of ${days.length} days`, `逐日：${days.length}天中有${hits}天达成`));
  }

  function goalMonths(box, g, range) {
    const months = range === "365" ? g.months.slice(-12) : g.months;
    const row = el("div", "goal-months", null, box);
    months.forEach((m) => {
      const col = el("div", "goal-month", null, row);
      const track = el("div", "goal-month-track", null, col);
      const bar = el("div", "goal-month-bar", null, track);
      bar.style.height = (m.percent || 0) + "%";
      if (m.counted) col.title = t(`${tr(m.label)}: reached on ${m.hit} of ${m.counted} days (${m.percent}%)`, `${tr(m.label)}：${m.counted}天中有${m.hit}天达成（${m.percent}%）`);
      else col.title = t(`${tr(m.label)}: no data`, `${tr(m.label)}：没有数据`);
      el("span", "goal-month-label", tr(m.label), col);
    });
  }

  // ---- trend charts -------------------------------------------------------------------
  // ---- the time range of the trend charts ----------------------------------------------
  // A period is { key }, or { key: "dates", from: "2024-01-01", to: "2024-06-30" }.
  const PERIODS = [["30", 30, ["30 days", "30天"]], ["90", 90, ["90 days", "90天"]], ["180", 180, ["6 months", "半年"]],
    ["365", 365, ["1 year", "1年"]], ["all", 0, ["All", "全部"]], ["dates", 0, ["Choose dates", "选择日期"]]];
  const isDay = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || "");
  const dayText = (time) => { const d = new Date(time); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, "0")).join("-"); };

  function savedPeriod() {
    try {
      const saved = JSON.parse(localStorage.getItem(PERIOD_KEY));
      if (PERIODS.some(([key]) => key === saved.key) && (saved.key !== "dates" || (isDay(saved.from) && isDay(saved.to)))) return saved;
    } catch (e) { /* nothing saved yet */ }
    return { key: "all" };
  }
  // The first and last day of a period. "All" starts at the first day that has any data for the charts.
  function periodDays(p, period) {
    if (period.key === "dates") return [parseDay(period.from), parseDay(period.to)];
    const end = parseDay(p.asof), length = PERIODS.find(([key]) => key === period.key)[1];
    if (length) { const d = new Date(end); d.setDate(d.getDate() - length + 1); return [d.getTime(), end]; }
    const columns = ["resting_hr", "hrv", "sleep_min", "steps"].map((name) => p.series[name]);
    const first = p.series.day.findIndex((_, i) => columns.some((c) => c[i] !== null));
    const starts = [first < 0 ? null : p.series.day[first], p.bp_sessions.length ? p.bp_sessions[0].ts.slice(0, 10) : null].filter(Boolean);
    return [starts.length ? parseDay(starts.sort()[0]) : end, end];
  }

  function periodChooser(box, p, state, redrawCharts) {
    const [oldest, newest] = periodDays(p, { key: "all" }).map(dayText);
    const seg = el("div", "segmented", null, box);
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", t("Date range", "时间范围"));
    const dates = el("div", "period-dates", null, box);
    const dateBox = (label) => {
      const wrap = el("label", null, label, dates), input = el("input", null, null, wrap);
      input.type = "date"; input.min = oldest; input.max = newest;
      return input;
    };
    const from = dateBox(t("From", "从")), to = dateBox(t("To", "到"));
    const note = el("p", "period-note", null, box);
    note.setAttribute("role", "status");

    const update = () => {
      seg.querySelectorAll("button").forEach((b) => { const on = b.dataset.key === state.period.key; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
      dates.hidden = state.period.key !== "dates";
      const days = periodDays(p, state.period).map(dayText);
      [from.value, to.value] = days;
      const goesBack = t(" Data goes back to ", " 最早的数据：") + longDate(oldest) + t(".", "。");
      note.textContent = state.period.key === "all"
        ? t("Everything since ", "全部数据，从 ") + longDate(oldest) + t(". Each chart starts where its own data starts.", " 开始。每个图表从各自最早的数据开始。")
        : t("Showing ", "显示 ") + longDate(days[0]) + " – " + longDate(days[1]) + t(".", "。") + goesBack;
    };
    const choose = (period) => {
      state.period = period;
      localStorage.setItem(PERIOD_KEY, JSON.stringify(period));
      update();
      redrawCharts();
    };
    PERIODS.forEach(([key, , words]) => {
      const b = el("button", "", t(words[0], words[1]), seg);
      b.type = "button";
      b.dataset.key = key;
      b.onclick = () => {
        if (key !== "dates") return choose({ key });
        const days = periodDays(p, state.period).map(dayText);   // start from what's on screen now
        choose({ key, from: days[0], to: days[1] });
      };
    });
    from.onchange = to.onchange = () => {
      if (!isDay(from.value) || !isDay(to.value)) return;   // still typing, or cleared
      const [first, last] = [from.value, to.value].sort();
      if (first < "1990-01-01") return;                     // a year typed halfway, like 0002
      choose({ key: "dates", from: first, to: last });
    };
    update();
  }

  function trendCharts(grid, p, period) {
    grid.textContent = "";
    const [start, end] = periodDays(p, period);
    const chosen = [start, end];
    // Under "All", a chart starts where its own data starts, so ten years of steps don't squeeze one year of readings.
    const domainOf = (times) => (period.key === "all" && times.length ? [Math.min(times[0], end - 6 * DAY), end] : chosen);
    // Long ranges are averaged, or the bars would be too thin to see.
    const stepOf = (domain) => { const days = (domain[1] - domain[0]) / DAY; return days > 730 ? "month" : days > 120 ? "week" : "day"; };
    const UNIT_DAYS = { day: 1, week: 7, month: 30.44 };
    const S = p.series;
    const days = S.day.map(parseDay);
    const idx = days.map((x, i) => i).filter((i) => days[i] >= start && days[i] <= end);
    const col = (name) => idx.map((i) => [days[i], S[name][i]]).filter((q) => q[1] !== null);
    const g1 = varOf("--series-1"), g2 = varOf("--series-2"), g3 = varOf("--series-3");
    const tipOf = { day: undefined, week: (d) => t("Week of " + C.fmtDayYear(d), C.fmtDayYear(d) + "当周"),
      month: (d) => d.toLocaleDateString(locale(), { month: "long", year: "numeric" }) };
    const noData = t("No data in this range yet", "这段时间还没有数据");

    // Blood pressure. Sittings have a time of day, so this chart runs to the end of the last day, not to its first minute.
    const lastDay = new Date(end);
    const bpEnd = lastDay.setDate(lastDay.getDate() + 1);
    const bp = p.bp_sessions.map((s) => ({ t: parseTs(s.ts), ...s })).filter((s) => s.t >= start && s.t < bpEnd);
    const bpCard = chartCard(grid, t("Blood pressure", "血压"), "chart_bp",
      t("Each dot is one sitting. The lines show your running average; the guide lines mark 130/80, where 'high' starts.",
        "每个点是一次测量。实线是滑动平均；130/80 处的参考线是高血压的起点。"), true);
    const avg = (key) => bp.map((s, i) => { const w = bp.slice(Math.max(0, i - 4), i + 1); return [s.t, Math.round(w.reduce((a, b) => a + b[key], 0) / w.length)]; });
    const bpDot = bp.length > 200 ? 3 : 4;
    C.line(bpCard, {
      domain: [domainOf(bp.map((s) => s.t))[0], bpEnd], height: 260, label: t("Blood pressure readings over time", "血压读数随时间的变化"),
      legend: [{ name: t("Top number (systolic)", "高压（收缩压）"), color: g1, kind: "line" }, { name: t("Bottom number (diastolic)", "低压（舒张压）"), color: g2, kind: "line" }],
      series: [
        { name: t("Top", "高压"), color: g1, points: bp.map((s) => [s.t, s.sys]), line: false, dots: true, faint: true, r: bpDot },
        { name: t("Bottom", "低压"), color: g2, points: bp.map((s) => [s.t, s.dia]), line: false, dots: true, faint: true, r: bpDot },
        { name: "", color: g1, points: avg("sys"), noTip: true },
        { name: "", color: g2, points: avg("dia"), noTip: true },
      ],
      refs: [{ y: 130, label: "130" }, { y: 80, label: "80" }],
      empty: t("No blood pressure readings in this range", "这段时间没有血压读数"),
      tipTitle: (d) => C.fmtDayLong(d) + ", " + d.toLocaleTimeString(locale(), { hour: "numeric", minute: "2-digit" }),
      fmt: (v) => v + " mmHg",
    });

    // Resting HR and HRV (two charts: never two y-axes on one chart)
    const roll = (pts, n) => pts.map((q, i) => { const w = pts.slice(Math.max(0, i - n + 1), i + 1); return [q[0], Math.round((w.reduce((a, b) => a + b[1], 0) / w.length) * 10) / 10]; });
    const smooth = (step) => (step === "month" ? 30 : 7);
    const averageName = (step) => t(`${smooth(step)}-day average`, `${smooth(step)}天平均`);
    const rhr = col("resting_hr"), rhrDomain = domainOf(rhr.map((q) => q[0])), rhrStep = stepOf(rhrDomain);
    C.line(chartCard(grid, t("Resting heart rate", "静息心率"), "chart_rhr",
      rhrStep === "day" ? t("Lower usually means better fitness. Daily values, with a 7-day average.", "通常越低体能越好。点是每天的数值，线是7天平均。")
        : t(`Lower usually means better fitness. The line is the ${smooth(rhrStep)}-day average.`, `通常越低体能越好。线是${smooth(rhrStep)}天平均。`)), {
      domain: rhrDomain, label: t("Resting heart rate", "静息心率"), legend: [], empty: noData,
      series: [{ name: t("Daily", "当天"), color: g1, points: rhr, line: false, dots: rhrStep === "day", faint: true, r: 3 },
               { name: averageName(rhrStep), color: g1, points: roll(rhr, smooth(rhrStep)), maxGapDays: 4 }],
      fmt: (v) => v + t(" bpm", " 次/分"),
    });
    const hrv = col("hrv"), hrvDomain = domainOf(hrv.map((q) => q[0])), hrvStep = stepOf(hrvDomain);
    C.line(chartCard(grid, t("Heart-rate variability (HRV)", "心率变异性（HRV）"), "chart_hrv",
      t(`Higher usually means better recovery. It's noisy day to day, so watch the ${smooth(hrvStep)}-day line.`, `通常越高恢复越好。每天波动大，所以看${smooth(hrvStep)}天平均线。`)), {
      domain: hrvDomain, label: t("Heart-rate variability", "心率变异性"), legend: [], empty: noData,
      series: [{ name: t("Daily", "当天"), color: g2, points: hrv, line: false, dots: hrvStep === "day", faint: true, r: 3 },
               { name: averageName(hrvStep), color: g2, points: roll(hrv, smooth(hrvStep)), maxGapDays: 4 }],
      fmt: (v) => v + t(" ms", " 毫秒"),
    });

    // Sleep (stacked stages)
    const sleepPts = idx.filter((i) => S.sleep_min[i] !== null).map((i) => ({
      t: days[i], values: [S.deep_min[i] || 0, S.core_min[i] || 0, S.rem_min[i] || 0].map((v) => v / 60),
      total: S.sleep_min[i] / 60,
    })).map((q) => {
      // Nights without stage detail: show the total as "core".
      const sum = q.values.reduce((a, b) => a + b, 0);
      if (sum < q.total * 0.5) q.values = [0, q.total, 0];
      return q;
    });
    const sleepStep = stepOf(domainOf(sleepPts.map((q) => q.t)));
    C.bars(chartCard(grid, t("Sleep", "睡眠"), "chart_sleep", sleepStep !== "day"
      ? (sleepStep === "week" ? t("Average per night, by week.", "按周显示每晚平均。") : t("Average per night, by month.", "按月显示每晚平均。"))
      : t("Hours asleep each night, by stage. The guide line marks 7 hours.", "每晚睡眠小时数，按阶段显示。参考线是7小时。")), {
      domain: sleepStep === "day" ? domainOf(sleepPts.map((q) => q.t)) : undefined, unitDays: UNIT_DAYS[sleepStep], label: t("Sleep per night", "每晚睡眠"), empty: noData,
      series: [{ name: t("Deep", "深度睡眠"), color: g2 }, { name: t("Core", "核心睡眠"), color: g1 }, { name: t("REM", "快速眼动"), color: g3 }],
      points: averaged(sleepPts, sleepStep), refs: [{ y: 7, label: t("7 h", "7小时") }],
      fmt: (v) => hm(v * 60), totalLabel: t("Total asleep", "总睡眠"),
      tipTitle: tipOf[sleepStep],
    });

    // Steps
    const steps = col("steps").map(([day, v]) => ({ t: day, values: [v] }));
    const mean = steps.length ? Math.round(steps.reduce((a, b) => a + b.values[0], 0) / steps.length) : null;
    const meanText = mean ? mean.toLocaleString() : "–";
    const stepsStep = stepOf(domainOf(steps.map((q) => q.t)));
    C.bars(chartCard(grid, t("Steps", "步数"), "chart_steps", stepsStep !== "day"
      ? (stepsStep === "week" ? t(`Daily average, by week. Average over this range: ${meanText}.`, `按周显示每天平均。这段时间平均：${meanText} 步。`)
        : t(`Daily average, by month. Average over this range: ${meanText}.`, `按月显示每天平均。这段时间平均：${meanText} 步。`))
      : t(`Steps per day. Average over this range: ${meanText}.`, `每天的步数。这段时间平均：${meanText} 步。`)), {
      domain: stepsStep === "day" ? domainOf(steps.map((q) => q.t)) : undefined, unitDays: UNIT_DAYS[stepsStep], label: t("Steps per day", "每天步数"), empty: noData,
      series: [{ name: t("Steps", "步数"), color: g1 }], points: averaged(steps, stepsStep),
      fmt: (v) => Math.round(v).toLocaleString(),
      tipTitle: tipOf[stepsStep],
    });
  }

  // One bar per day, or the average of each week (from Monday) or month.
  function averaged(pts, step) {
    if (step === "day") return pts;
    const groups = new Map();
    pts.forEach((q) => {
      const d = new Date(q.t);
      d.setDate(step === "month" ? 1 : d.getDate() - ((d.getDay() + 6) % 7));
      d.setHours(0, 0, 0, 0);
      const k = d.getTime();
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(q.values);
    });
    return [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([time, vals]) => ({
      t: time, values: vals[0].map((_, j) => vals.reduce((a, v) => a + v[j], 0) / vals.length),
    }));
  }

  function chartCard(grid, title, helpKey, sub, wide) {
    const box = el("article", "chart-card" + (wide ? " wide" : ""), null, grid);
    const h = el("h3", null, title, box);
    help(h, helpKey);
    el("p", "chart-sub", sub, box);
    return el("div", "chart-host", null, box);
  }

  // ---- insights -------------------------------------------------------------------------
  function insightsSection(root, p, opts) {
    const sec = el("section", "block", null, root);
    sectionTitle(sec, t("Insights", "分析发现"), "section_insights",
      t("Findings from your own data. Each one waits until there's enough data to say something honest, and gets more reliable as data keeps coming in.",
        "根据您自己的数据得出的发现。每一项都要等数据足够才会下结论，数据越多越可靠。"));
    const ready = p.insights.filter((i) => i.status === "ready");
    const waiting = p.insights.filter((i) => i.status !== "ready");
    Object.entries(p.categories).forEach(([key, label]) => {
      const list = ready.filter((i) => i.category === key);
      if (!list.length) return;
      el("h3", "cat-title", tr(label), sec);
      const grid = el("div", "insight-grid", null, sec);
      list.forEach((i) => insightCard(grid, i));
    });
    if (waiting.length) {
      const h = el("h3", "cat-title", t("Unlocking as data comes in", "数据足够后解锁"), sec);
      help(h, "insight_waiting");
      const ul = el("div", "waiting", null, sec);
      waiting.forEach((i) => {
        const row = el("div", "wait-row", null, ul);
        const left = el("div", "wait-text", null, row);
        el("strong", null, tr(i.title), left);
        el("span", "wait-q", tr(i.question), left);
        if (i.hint) el("span", "wait-hint", tr(i.hint), left);
        const right = el("div", "wait-progress", null, row);
        if (i.status === "needs_setup") {
          if (opts.mode === "local") {
            const a = el("a", "btn small", t("Set up", "去设置"), right);
            a.href = `/p/${p.person.id}/${i.setup_page || "profile"}`;
          } else el("span", "wait-count", t("Needs setup", "需要设置"), right);
        } else {
          const bar = el("div", "meter", null, right);
          el("div", "meter-fill", null, bar).style.width = Math.round((i.have / i.need) * 100) + "%";
          el("span", "wait-count", t(`${i.have} of ${i.need} ${tr(i.unit)}`, `${i.have} / ${i.need} ${tr(i.unit)}`), right);
        }
      });
    }
  }

  function insightCard(grid, i) {
    const box = el("article", "insight tone-" + (i.tone || "neutral"), null, grid);
    const top = el("div", "insight-top", null, box);
    el("h4", null, tr(i.title), top);
    if (i.confidence && CONF[i.confidence]) {
      const chipWrap = el("span", "conf-wrap", null, top);
      el("span", "conf " + CONF[i.confidence].cls, CONF[i.confidence].label(), chipWrap);
      help(chipWrap, "confidence_" + i.confidence);
    }
    el("p", "insight-q", tr(i.question), box);
    el("p", "insight-head", tr(i.headline), box);
    if (i.chart) {
      const host = el("div", "insight-chart", null, box);
      requestAnimationFrame(() => insightChart(host, i.chart));
    }
    const det = el("details", null, null, box);
    el("summary", null, t("How this was worked out", "是怎么算出来的"), det);
    el("p", null, tr(i.detail), det);
  }

  function insightChart(host, ch) {
    if (!ch.items || !ch.items.length) return;
    // Chart labels come in both languages; give the chart code plain text.
    const items = ch.items.map((x) => Object.assign({}, x, { label: tr(x.label) }));
    if (ch.kind === "compare") {
      const unit = ch.unit === "min" ? t("min", "分钟") : "";
      C.intervals(host, { items, unitShort: unit, label: t("Group averages with likely ranges", "各组平均值及可能范围") });
    } else if (ch.kind === "effects") {
      C.intervals(host, { items, zero: true, signed: true, label: t("Difference when tagged", "有标签时的差别") });
    } else if (ch.kind === "correlations") {
      C.diverging(host, {
        items: items.map((x) => Object.assign({}, x, { highlight: x.significant })), domain: [-1, 1], ticks: [-1, 0, 1],
        tickFmt: (v) => (v < 0 ? t("lower BP", "血压偏低") : v > 0 ? t("higher BP", "血压偏高") : t("no link", "无关联")),
        label: t("Correlation with blood pressure", "与血压的相关性"),
      });
    } else if (ch.kind === "zscores") {
      C.diverging(host, {
        items: items.map((x) => Object.assign({}, x, { highlight: x.flag })), domain: [-3, 3], band: [-1.5, 1.5], ticks: [-3, 0, 3],
        tickFmt: (v) => (v < 0 ? t("below normal", "低于平时") : v > 0 ? t("above normal", "高于平时") : t("your normal", "平时水平")),
        highlightColor: varOf("--status-warning"), label: t("Last 3 days vs your normal range", "最近3天与平时范围相比"),
      });
    } else if (ch.kind === "history") {   // dated test results, newest first
      const list = el("dl", "history", null, host);
      items.forEach((x) => { el("dt", null, x.label, list); el("dd", null, tr(x.value), list); });
    } else if (ch.kind === "segments") {
      C.segments(host, { items });
    }
  }

  // ---- doctor report ----------------------------------------------------------------------
  // The report's content is decided in report.py (same numbers, same order as the PDF).
  // It stays in English, because it's for the doctor.
  function report(root, p, opts, rerender) {
    const R = p.report;
    const bar = el("div", "report-bar no-print", null, root);
    const back = el("a", "btn", t("← Back to dashboard", "← 返回主页"), bar);
    back.href = "#";
    const right = el("div", "report-tools", null, bar);
    languageSwitch(right, rerender);
    const pdfButton = (cls, label, address, name, inside) => {
      if (opts.mode !== "local" && !inside) return;
      const pdf = el("a", cls, label, right);
      if (opts.mode === "local") {
        pdf.href = `/p/${p.person.id}/${address}`;
        pdf.target = "_blank";
        pdf.rel = "noopener";
      } else {   // Published site: the PDF came inside the locked data; turn it back into a file.
        const bytes = Uint8Array.from(atob(inside), (ch) => ch.charCodeAt(0));
        pdf.href = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
        pdf.download = name + (R.name || "report").toLowerCase().replace(/[^a-z0-9]+/g, "-") + ".pdf";
      }
    };
    pdfButton("btn", t("One-page PDF", "一页摘要 PDF"), "summary.pdf", "visit-summary-", p.summary_pdf);
    pdfButton("btn primary", t("Full PDF", "完整 PDF"), "report.pdf", "health-report-", p.report_pdf);
    if (LANG === "zh") {
      el("p", "report-note no-print", "医生报告保持英文，方便直接交给医生看。内容和下载的 PDF 完全一样。", root);
    }

    if (R.summary) drawPaper(root, R.summary, R.summary.details, R.footer);
    drawPaper(root, R, `${R.details} · Medications: ${R.medications}`, R.footer);
  }

  function drawPaper(root, doc, details, footer) {
    const paper = el("article", "paper", null, root);
    paper.lang = "en";
    const hd = el("header", "paper-head", null, paper);
    el("h1", null, doc.title, hd);
    el("p", "paper-meta", details, hd);
    el("p", "paper-meta", doc.period, hd);

    let pair = null;
    doc.sections.forEach((s) => {
      let parent = paper;
      if (s.side_by_side) {
        if (!pair) pair = el("div", "paper-pair", null, paper);
        parent = el("div", null, null, pair);
      } else pair = null;
      el("h2", s.new_page ? "page-break" : null, s.title, parent);
      if (s.big) {
        const line = el("p", "paper-big", null, parent);
        el("strong", null, s.big, line);
        line.append(s.big_text);
      }
      if (s.kind === "table") reportTable(parent, s.table);
      else if (s.kind === "chart") reportChart(parent, s.chart, paper);
      else if (s.kind === "list") {
        const ul = el(s.numbered ? "ol" : "ul", "paper-list", null, parent);
        s.items.forEach((item) => el("li", null, item, ul));
      }
      if (s.note) el("p", "paper-note", s.note, parent);
    });
    el("p", "paper-foot", footer, paper);
  }

  function reportTable(parent, table) {
    const wrap = el("div", "table-wrap", null, parent);
    const tableEl = el("table", null, null, wrap);
    const headRow = el("tr", null, null, el("thead", null, null, tableEl));
    table.columns.forEach((h) => el("th", null, h, headRow));
    const body = el("tbody", null, null, tableEl);
    table.rows.forEach((r) => {
      const row = el("tr", null, null, body);
      r.forEach((c) => el("td", null, String(c), row));
    });
  }

  function reportChart(parent, ch, paper) {
    const host = el("div", "paper-chart", null, parent);
    const start = parseDay(ch.start);
    const at = (pt) => start + pt.day * DAY;
    const sys = varOf("--series-1", paper), dia = varOf("--series-2", paper);
    requestAnimationFrame(() => {
      C.setLanguage("en");   // the report is in English
      C.line(host, {
        domain: [start, start + (ch.days - 1) * DAY], yMin: ch.y_min, yMax: ch.y_max, height: 200,
        label: "Blood pressure, last 90 days",
        legend: [{ name: "Top (systolic)", color: sys, kind: "dot" }, { name: "Bottom (diastolic)", color: dia, kind: "dot" }],
        series: [{ name: "Top", color: sys, points: ch.points.map((pt) => [at(pt), pt.sys]), line: false, dots: true },
                 { name: "Bottom", color: dia, points: ch.points.map((pt) => [at(pt), pt.dia]), line: false, dots: true }],
        refs: ch.lines.map((y) => ({ y, label: String(y) })), fmt: (v) => v + " mmHg",
      });
      C.setLanguage(LANG);
    });
  }

  window.HealthApp = { mount, unmount, t: (en, zh) => t(en, zh), language: () => LANG };
})();
