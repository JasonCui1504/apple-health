/* Tiny dependency-free SVG charts, styled for the jascui.com dark-green theme.
 * Specs: 2px lines, >=8px dots with a 2px surface ring, bars <=24px with 4px rounded
 * data-ends, hairline solid gridlines, crosshair + tooltip on line charts, per-mark
 * tooltips on bars. All text is inserted with textContent (never innerHTML).
 */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  let cur = document.documentElement; // element whose CSS variables theme the chart being drawn
  const css = (name) => getComputedStyle(cur).getPropertyValue(name).trim();

  function svg(tag, attrs, parent) {
    const el = document.createElementNS(NS, tag);
    for (const k in attrs || {}) if (attrs[k] !== undefined && attrs[k] !== null) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }
  function html(tag, cls, text, parent) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = text;
    if (parent) parent.appendChild(el);
    return el;
  }

  // ---- scales -------------------------------------------------------------------
  function niceTicks(min, max, count) {
    if (min === max) { min -= 1; max += 1; }
    const span = max - min, step0 = span / Math.max(count, 1);
    const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const norm = step0 / mag;
    const step = (norm >= 5 ? 10 : norm >= 2 ? 5 : norm >= 1 ? 2 : 1) * mag;
    const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
    const ticks = [];
    for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
    return { lo, hi, ticks };
  }
  const linear = (d0, d1, r0, r1) => (v) => r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);
  const axisFmt = (ticks) => { const big = Math.max(...ticks.map(Math.abs)) >= 10000; return (v) => v === 0 ? "0" : big ? (v / 1000).toFixed(v % 1000 ? 1 : 0) + "K" : fmtNum(v); };
  const fmtNum = (v) => Math.abs(v) >= 10000 ? (v / 1000).toFixed(0) + "K" : Math.abs(v) >= 1000 ? v.toLocaleString() : String(Math.round(v * 10) / 10);
  // ---- language: dates and the few words the charts write themselves -------------
  let LANG = "en";
  const setLanguage = (lang) => { LANG = lang === "zh" ? "zh" : "en"; };
  const say = (english, chinese) => (LANG === "zh" ? chinese : english);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const monthName = (d) => say(MONTHS[d.getMonth()], d.getMonth() + 1 + "月");
  const fmtDay = (d) => say(MONTHS[d.getMonth()] + " " + d.getDate(), d.getMonth() + 1 + "月" + d.getDate() + "日");
  // With the year, unless it's this year.
  const fmtDayYear = (d) => (d.getFullYear() === new Date().getFullYear() ? fmtDay(d) : say(fmtDay(d) + ", " + d.getFullYear(), d.getFullYear() + "年" + fmtDay(d)));
  const fmtDayLong = (d) => say(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()] + " " + fmtDayYear(d),
    fmtDayYear(d) + " 周" + "日一二三四五六"[d.getDay()]);
  // Rough text width in pixels: Chinese characters are about twice as wide as English letters.
  const textWidth = (text, perLetter) => { let w = 0; for (const ch of String(text)) w += ch.charCodeAt(0) > 0x2e80 ? perLetter * 1.9 : perLetter; return w; };

  function timeTicks(t0, t1, width) {
    const days = (t1 - t0) / 864e5, maxTicks = Math.max(2, Math.floor(width / 80));
    const ticks = [];
    const start = new Date(t0);
    if (days > 365 * 2) {   // several years: one label per year
      const every = Math.ceil(days / 365 / maxTicks);
      for (let year = start.getFullYear() + 1; +new Date(year, 0, 1) <= t1; year += every) ticks.push({ t: +new Date(year, 0, 1), label: say(String(year), year + "年") });
    } else if (days > 120) {
      const d = new Date(start.getFullYear(), start.getMonth() + 1, 1);
      const every = Math.ceil(days / 30 / maxTicks);
      for (let i = 0; d <= t1; i++, d.setMonth(d.getMonth() + 1)) if (i % every === 0) ticks.push({ t: +d, label: d.getMonth() === 0 ? say("Jan " + d.getFullYear(), d.getFullYear() + "年1月") : monthName(d) });
    } else {
      const every = Math.max(1, Math.ceil(days / maxTicks / 7)) * 7;
      const d = new Date(start); d.setHours(0, 0, 0, 0);
      while (d.getDay() !== 1) d.setDate(d.getDate() + 1); // Mondays
      for (; d <= t1; d.setDate(d.getDate() + every)) ticks.push({ t: +d, label: fmtDay(d) });
    }
    return ticks;
  }

  // ---- shared frame -------------------------------------------------------------
  function frame(el, opts) {
    el.textContent = "";
    el.classList.add("chart");
    if (opts.legend && opts.legend.length > 1) {
      const lg = html("div", "legend", null, el);
      opts.legend.forEach((s) => {
        const item = html("span", "legend-item", null, lg);
        const key = html("span", "key " + (s.kind || "line"), null, item);
        key.style.background = s.color;
        html("span", null, s.name, item);
      });
    }
    const wrap = html("div", "plot", null, el);
    const width = Math.max(wrap.clientWidth || el.clientWidth || 600, 240);
    const height = opts.height || 220;
    const m = Object.assign({ t: 10, r: opts.refs && opts.refs.length ? 34 : 14, b: 26, l: 44 }, opts.margin || {});
    const root = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": opts.label || "" }, wrap);
    const tip = html("div", "tooltip", null, wrap);
    tip.hidden = true;
    return { wrap, root, tip, width, height, m, iw: width - m.l - m.r, ih: height - m.t - m.b };
  }

  function yAxis(f, ys, opts) {
    const vals = ys.filter((v) => v !== null && v !== undefined && !isNaN(v));
    (opts.refs || []).forEach((r) => vals.push(r.y));
    let min = opts.yMin !== undefined ? opts.yMin : Math.min(...vals);
    let max = opts.yMax !== undefined ? opts.yMax : Math.max(...vals);
    if (!vals.length) { min = 0; max = 1; }
    if (opts.zero) min = Math.min(0, min);
    const pad = (max - min) * 0.08;
    const nt = niceTicks(opts.zero ? min : min - pad, max + pad, Math.max(2, Math.floor(f.ih / 34)));
    const y = linear(nt.lo, nt.hi, f.m.t + f.ih, f.m.t);
    const g = svg("g", { class: "axis" }, f.root);
    const af = axisFmt(nt.ticks);
    nt.ticks.forEach((v) => {
      svg("line", { x1: f.m.l, x2: f.m.l + f.iw, y1: y(v), y2: y(v), class: "grid" }, g);
      const t = svg("text", { x: f.m.l - 8, y: y(v) + 4, "text-anchor": "end" }, g);
      t.textContent = af(v);
    });
    return y;
  }

  function xAxis(f, t0, t1) {
    const x = linear(t0, t1, f.m.l, f.m.l + f.iw);
    const g = svg("g", { class: "axis" }, f.root);
    svg("line", { x1: f.m.l, x2: f.m.l + f.iw, y1: f.m.t + f.ih, y2: f.m.t + f.ih, class: "baseline" }, g);
    timeTicks(t0, t1, f.iw).forEach((tk) => {
      const t = svg("text", { x: x(tk.t), y: f.m.t + f.ih + 18, "text-anchor": "middle" }, g);
      t.textContent = tk.label;
    });
    return x;
  }

  function refs(f, y, list) {
    (list || []).forEach((r) => {
      const g = svg("g", { class: "ref" }, f.root);
      svg("line", { x1: f.m.l, x2: f.m.l + f.iw, y1: y(r.y), y2: y(r.y) }, g);
      const t = svg("text", { x: f.m.l + f.iw + 6, y: y(r.y) + 4, "text-anchor": "start" }, g);
      t.textContent = r.label;
    });
  }

  function showTip(f, px, py, title, rows) {
    f.tip.textContent = "";
    html("div", "tip-title", title, f.tip);
    rows.forEach((r) => {
      const row = html("div", "tip-row", null, f.tip);
      const key = html("span", "key line", null, row);
      key.style.background = r.color;
      html("strong", null, r.value, row);
      html("span", "tip-name", r.name, row);
    });
    f.tip.hidden = false;
    const tw = f.tip.offsetWidth, th = f.tip.offsetHeight;
    let left = px + 14;
    if (left + tw > f.width) left = px - tw - 14;
    f.tip.style.left = Math.max(0, left) + "px";
    f.tip.style.top = Math.max(0, Math.min(py - th / 2, f.height - th)) + "px";
  }

  // ---- line / dot chart ---------------------------------------------------------
  function line(el, opts) {
    cur = el;
    const series = opts.series.filter((s) => s.points.length);
    const f = frame(el, Object.assign({ legend: opts.series.map((s) => ({ name: s.name, color: s.color, kind: s.line === false ? "dot" : "line" })) }, opts));
    const all = series.flatMap((s) => s.points);
    if (!all.length) return empty(f, opts.empty);
    const t0 = opts.domain ? opts.domain[0] : Math.min(...all.map((p) => p[0]));
    const t1 = opts.domain ? opts.domain[1] : Math.max(...all.map((p) => p[0]));
    const y = yAxis(f, all.map((p) => p[1]), opts);
    const x = xAxis(f, t0, t1 === t0 ? t0 + 864e5 : t1);
    refs(f, y, opts.refs);
    const surface = css("--surface");
    series.forEach((s) => {
      if (s.line !== false) {
        let d = "", prev = null;
        s.points.forEach((p) => {
          const gap = prev && s.maxGapDays && (p[0] - prev[0]) / 864e5 > s.maxGapDays;
          d += (d && !gap ? "L" : "M") + x(p[0]).toFixed(1) + "," + y(p[1]).toFixed(1);
          prev = p;
        });
        svg("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round", opacity: s.faint ? 0.45 : 1 }, f.root);
      }
      if (s.dots) s.points.forEach((p) => svg("circle", { cx: x(p[0]), cy: y(p[1]), r: s.r || 4, fill: s.color, stroke: surface, "stroke-width": 2, opacity: s.faint ? 0.55 : 1 }, f.root));
    });
    // crosshair
    const xs = [...new Set(all.map((p) => p[0]))].sort((a, b) => a - b);
    const cross = svg("line", { y1: f.m.t, y2: f.m.t + f.ih, class: "crosshair", visibility: "hidden" }, f.root);
    const hit = svg("rect", { x: f.m.l, y: f.m.t, width: f.iw, height: f.ih, fill: "transparent", tabindex: 0 }, f.root);
    const at = (px) => {
      const t = t0 + ((px - f.m.l) / f.iw) * (t1 - t0);
      let best = xs[0];
      xs.forEach((v) => { if (Math.abs(v - t) < Math.abs(best - t)) best = v; });
      return best;
    };
    const move = (px, py) => {
      const t = at(px);
      cross.setAttribute("x1", x(t)); cross.setAttribute("x2", x(t)); cross.setAttribute("visibility", "visible");
      const rows = [];
      opts.series.forEach((s) => {
        const p = s.points.find((q) => q[0] === t);
        if (p && !s.noTip) rows.push({ color: s.color, name: s.name, value: (opts.fmt || fmtNum)(p[1], s) });
      });
      showTip(f, x(t), py, (opts.tipTitle || fmtDayLong)(new Date(t)), rows);
    };
    hit.addEventListener("pointermove", (e) => { const r = f.root.getBoundingClientRect(); move(e.clientX - r.left, e.clientY - r.top); });
    hit.addEventListener("pointerleave", () => { f.tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
    hit.addEventListener("focus", () => move(f.m.l + f.iw, f.m.t + f.ih / 2));
    hit.addEventListener("blur", () => { f.tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  }

  // ---- bars (single series or stacked) -----------------------------------------
  function bars(el, opts) {
    cur = el;
    const stack = opts.series; // [{name,color}]
    const pts = opts.points;   // [{t, values:[...] }]
    const f = frame(el, Object.assign({ legend: stack.map((s) => ({ name: s.name, color: s.color, kind: "rect" })) }, opts));
    if (!pts.length) return empty(f, opts.empty);
    const totals = pts.map((p) => p.values.reduce((a, b) => a + (b || 0), 0));
    const y = yAxis(f, totals.concat(opts.refs ? opts.refs.map((r) => r.y) : []), Object.assign({ zero: true, yMin: 0 }, opts));
    const t0 = opts.domain ? opts.domain[0] : pts[0].t, t1 = opts.domain ? opts.domain[1] : pts[pts.length - 1].t;
    const unitMs = opts.unitDays * 864e5;
    const x = xAxis(f, t0 - unitMs / 2, t1 + unitMs / 2);
    const slot = f.iw / Math.max(1, (t1 - t0) / unitMs + 1);
    const bw = Math.max(2, Math.min(24, slot - 2));
    const base = y(0);
    pts.forEach((p, i) => {
      let acc = 0;
      const g = svg("g", { class: "bar", tabindex: 0 }, f.root);
      const cx = x(p.t);
      const top = p.values.reduce((last, v, j) => (v ? j : last), -1);
      p.values.forEach((v, j) => {
        if (!v) return;
        const y0 = y(acc), y1 = y(acc + v);
        acc += v;
        const h = Math.max(0, y0 - y1 - (j === top ? 0 : 2)); // 2px surface gap between segments
        const r = j === top ? Math.min(4, bw / 2, h) : 0;
        svg("path", { d: roundedTop(cx - bw / 2, y0 - h, bw, h, r), fill: stack[j].color }, g);
      });
      svg("rect", { x: cx - slot / 2, y: f.m.t, width: slot, height: f.ih, fill: "transparent" }, g);
      const show = () => {
        const rows = p.values.map((v, j) => ({ color: stack[j].color, name: stack[j].name, value: (opts.fmt || fmtNum)(v || 0) })).reverse();
        if (stack.length > 1 && opts.totalLabel) rows.unshift({ color: "transparent", name: opts.totalLabel, value: (opts.fmt || fmtNum)(totals[i]) });
        showTip(f, cx, y(totals[i]), (opts.tipTitle || fmtDayLong)(new Date(p.t)), rows);
        g.classList.add("hover");
      };
      const hide = () => { f.tip.hidden = true; g.classList.remove("hover"); };
      g.addEventListener("pointerenter", show); g.addEventListener("focus", show);
      g.addEventListener("pointerleave", hide); g.addEventListener("blur", hide);
    });
    svg("line", { x1: f.m.l, x2: f.m.l + f.iw, y1: base, y2: base, class: "baseline" }, f.root);
    refs(f, y, opts.refs);
  }

  function roundedTop(x, y, w, h, r) {
    if (h <= 0) return "";
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }

  function empty(f, msg) {
    const t = svg("text", { x: f.width / 2, y: f.height / 2, "text-anchor": "middle", class: "empty" }, f.root);
    t.textContent = msg || say("No data in this range yet", "这段时间还没有数据");
  }

  // ---- sparkline (stat tiles) ---------------------------------------------------
  function spark(el, values, color) {
    cur = el;
    el.textContent = "";
    const v = values.filter((x) => x !== null && x !== undefined);
    if (v.length < 2) return;
    const w = 96, h = 28;
    const root = svg("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, "aria-hidden": "true" }, el);
    const lo = Math.min(...v), hi = Math.max(...v);
    const x = linear(0, v.length - 1, 2, w - 6), y = linear(lo, hi === lo ? lo + 1 : hi, h - 4, 4);
    svg("path", { d: v.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(p).toFixed(1)).join(""), fill: "none", stroke: css("--faint"), "stroke-width": 1.5, "stroke-linejoin": "round", opacity: 0.7 }, root);
    svg("circle", { cx: x(v.length - 1), cy: y(v[v.length - 1]), r: 3, fill: color || css("--series-1") }, root);
  }

  // ---- interval rows: mean with 95% range (compare groups / effects) -------------
  function intervals(el, opts) {
    cur = el;
    el.textContent = "";
    el.classList.add("chart", "intervals");
    const items = opts.items;
    const lo = Math.min(...items.map((i) => i.lo), opts.zero ? 0 : Infinity);
    const hi = Math.max(...items.map((i) => i.hi), opts.zero ? 0 : -Infinity);
    const pad = (hi - lo) * 0.12 || 1;
    const longest = Math.max(...items.map((i) => textWidth(i.label, 6.6)));
    const width = Math.max(el.clientWidth || 300, 240), rowH = 30, labelW = Math.min(longest + 8, width * 0.48), valueW = 64;
    const height = items.length * rowH + 22;
    const root = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": opts.label || "" }, el);
    const x = linear(lo - pad, hi + pad, labelW + 8, width - valueW);
    const nt = niceTicks(lo - pad, hi + pad, 4);
    const shown = nt.ticks.filter((t) => x(t) >= labelW + 8 && x(t) <= width - valueW);
    const af = axisFmt(shown.length ? shown : [0]);
    shown.forEach((t) => {
      svg("line", { x1: x(t), x2: x(t), y1: 0, y2: items.length * rowH, class: "grid" }, root);
      const tx = svg("text", { x: x(t), y: height - 6, "text-anchor": "middle", class: "tick" }, root);
      tx.textContent = af(t);
    });
    if (opts.zero) svg("line", { x1: x(0), x2: x(0), y1: 0, y2: items.length * rowH, class: "zero" }, root);
    const surface = css("--surface");
    items.forEach((it, i) => {
      const cy = i * rowH + rowH / 2;
      const color = it.color || css("--series-1");
      const lab = svg("text", { x: 0, y: cy + 4, class: "row-label" }, root);
      lab.textContent = it.label;
      svg("line", { x1: x(it.lo), x2: x(it.hi), y1: cy, y2: cy, stroke: color, "stroke-width": 2, "stroke-linecap": "round", opacity: 0.6 }, root);
      svg("circle", { cx: x(it.value), cy, r: 5, fill: color, stroke: surface, "stroke-width": 2 }, root);
      const val = svg("text", { x: width, y: cy + 4, "text-anchor": "end", class: "row-value" }, root);
      val.textContent = (opts.signed && it.value > 0 ? "+" : "") + fmtNum(it.value) + (opts.unitShort ? " " + opts.unitShort : "");
      const title = svg("title", {}, svg("rect", { x: 0, y: i * rowH, width, height: rowH, fill: "transparent" }, root));
      title.textContent = say(`${it.label}: ${fmtNum(it.value)} (likely range ${fmtNum(it.lo)} to ${fmtNum(it.hi)})${it.n ? ", n=" + it.n : ""}`,
        `${it.label}：${fmtNum(it.value)}（可能范围 ${fmtNum(it.lo)} 到 ${fmtNum(it.hi)}）${it.n ? "，共" + it.n + "次" : ""}`);
    });
  }

  // ---- diverging bars around zero (correlations, z-scores) ----------------------
  function diverging(el, opts) {
    cur = el;
    el.textContent = "";
    el.classList.add("chart", "intervals");
    const items = opts.items, dom = opts.domain || [-1, 1];
    const width = Math.max(el.clientWidth || 300, 240), rowH = 26, labelW = Math.min(190, width * 0.45);
    const height = items.length * rowH + 22;
    const root = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": opts.label || "" }, el);
    const x = linear(dom[0], dom[1], labelW + 8, width - 8);
    if (opts.band) svg("rect", { x: x(opts.band[0]), y: 0, width: x(opts.band[1]) - x(opts.band[0]), height: items.length * rowH, class: "band" }, root);
    (opts.ticks || [dom[0], 0, dom[1]]).forEach((t) => {
      const tx = svg("text", { x: x(t), y: height - 6, "text-anchor": "middle", class: "tick" }, root);
      tx.textContent = opts.tickFmt ? opts.tickFmt(t) : fmtNum(t);
    });
    svg("line", { x1: x(0), x2: x(0), y1: 0, y2: items.length * rowH, class: "zero" }, root);
    items.forEach((it, i) => {
      const cy = i * rowH + rowH / 2, v = Math.max(dom[0], Math.min(dom[1], it.value));
      const lab = svg("text", { x: 0, y: cy + 4, class: "row-label" }, root);
      lab.textContent = it.label;
      const x0 = Math.min(x(0), x(v)), w = Math.abs(x(v) - x(0));
      svg("rect", { x: x0, y: cy - 6, width: Math.max(w, 2), height: 12, rx: 3, fill: it.highlight ? (opts.highlightColor || css("--series-1")) : css("--muted-mark") }, root);
      const title = svg("title", {}, svg("rect", { x: 0, y: i * rowH, width, height: rowH, fill: "transparent" }, root));
      title.textContent = `${it.label}: ${it.value}${it.n ? " (n=" + it.n + ")" : ""}`;
    });
  }

  // ---- tall segmented bar (share of readings per category) ----------------------
  function segments(el, opts) {
    cur = el;
    el.textContent = "";
    el.classList.add("segments");
    const total = opts.items.reduce((a, b) => a + b.value, 0) || 1;
    const bar = html("div", "seg-bar", null, el);
    opts.items.forEach((it) => {
      const part = html("div", "seg " + it.status, null, bar);
      part.style.flex = String(it.value);
      part.title = say(`${it.label}: ${it.value} of ${total}`, `${it.label}：${total}次中的${it.value}次`);
      if (it.value / total > 0.12) part.textContent = Math.round((it.value / total) * 100) + "%";
    });
    const lg = html("div", "legend", null, el);
    opts.items.forEach((it) => {
      const item = html("span", "legend-item", null, lg);
      html("span", "key rect seg-key " + it.status, null, item);
      html("span", null, `${it.label} (${it.value})`, item);
    });
  }

  window.Charts = { line, bars, spark, intervals, diverging, segments, fmtDay, fmtDayYear, fmtDayLong, fmtNum, setLanguage };
})();
