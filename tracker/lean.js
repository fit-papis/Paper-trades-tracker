// Index lean timeline on the Live Desk: SPY across the session, a Calls / Puts / Neither lane under it, a marker at
// each change, and the reads (one line per change, naming the rule that fired). Information only.
"use strict";
(function () {
  const POLL_MS = 60000, OPEN = 9 * 60 + 30;
  // Drawn at the chart's real width in CSS pixels (redrawn when it changes) so the labels keep their size.
  const PX0 = 8, TOP = 24, LANE_H = 14, MIN_W = 300;
  function geom(width) {
    const W = Math.max(MIN_W, Math.round(width) || 1000), narrow = W < 560;
    const H = narrow ? 150 : 170;
    return {W, H, narrow, PX1: W - (narrow ? 70 : 104), BOT: H - 56, LANE_Y: H - 46};
  }
  const NS = "http://www.w3.org/2000/svg";
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const hm12 = (m) => { const h = Math.floor(m / 60), mm = m % 60; return `${h > 12 ? h - 12 : h}:${String(mm).padStart(2, "0")}`; };
  const WORD = {calls: "Calls", puts: "Puts", neither: "Neither"};

  function el(svg, tag, attrs, text) {
    const n = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
    if (text != null) n.textContent = text;
    svg.appendChild(n);
    return n;
  }
  function chip(c) {
    if (!c || !c.lean) return `<span class="ln-chip">No lean yet</span>`;
    const half = c.weight === "half" ? " · half" : "", aside = c.posture === "sit_aside" ? " · sit aside" : "";
    return `<span class="ln-chip ${esc(c.lean)}${c.weight === "half" ? " half" : ""}">${WORD[c.lean]}${half}${aside}</span>`;
  }
  function dayLabel(d) {
    return new Date(d + "T12:00:00").toLocaleDateString("en-US", {weekday: "short", month: "short", day: "numeric"});
  }
  function summary(d) {
    const n = d.changes.length, c = d.now;
    return `Index lean for ${dayLabel(d.day)}: ${n} change${n === 1 ? "" : "s"}.` +
      (c ? ` Now ${WORD[c.lean]}${c.weight === "half" ? " at half weight" : ""} since ${c.time}.` : " No lean yet.");
  }

  function drawChart(svg, d, g) {
    const {W, H, PX1, BOT, LANE_Y, narrow} = g;
    svg.innerHTML = "";
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("height", H);
    const end = d.early_close ? 13 * 60 : 16 * 60;
    const X = (m) => PX0 + (m - OPEN) / (end - OPEN) * (PX1 - PX0);
    const px = d.spy.map((p) => p.close);
    if (d.spy_range) px.push(d.spy_range.high, d.spy_range.low);
    const lo = Math.min(...px), hi = Math.max(...px), pad = (hi - lo) * 0.08 || 0.5;
    const Y = (p) => BOT - (p - (lo - pad)) / ((hi + pad) - (lo - pad)) * (BOT - TOP);
    if (d.spy_range) {
      [["high", "--buy"], ["low", "--sell"]].forEach(([k, c]) => {
        el(svg, "line", {x1: PX0, x2: PX1, y1: Y(d.spy_range[k]), y2: Y(d.spy_range[k]), class: "ln-or", style: `stroke:var(${c})`});
        el(svg, "text", {x: PX1 + 4, y: Y(d.spy_range[k]) + 4, class: "ln-tag"}, narrow ? d.spy_range[k].toFixed(2) : `OR ${k === "high" ? "hi" : "lo"} ${d.spy_range[k].toFixed(2)}`);
      });
    }
    if (d.spy.length) {
      el(svg, "polyline", {points: d.spy.map((p) => `${X(p.m).toFixed(1)},${Y(p.close).toFixed(1)}`).join(" "), class: "ln-price"});
      const last = d.spy[d.spy.length - 1];
      el(svg, "text", {x: PX1 + 4, y: Y(last.close) + 4, class: "ln-tag now"}, narrow ? last.close.toFixed(2) : `SPY ${last.close.toFixed(2)}`);
    }
    // lane
    el(svg, "rect", {x: X(OPEN), y: LANE_Y, width: X(OPEN + d.or_minutes) - X(OPEN), height: LANE_H, class: "ln-seg building"});
    d.segments.forEach((s) => {
      const x = X(s.start), w = Math.max(2, X(s.end === s.start ? s.end + 5 : s.end) - x);
      el(svg, "rect", {x, y: LANE_Y, width: w, height: LANE_H, rx: 3, class: `ln-seg ${s.lean}${s.weight === "half" ? " half" : ""}`});
    });
    // change markers, labels thinned so they don't overlap
    let lastX = -1e9;
    d.changes.forEach((c) => {
      const x = X(c.m);
      el(svg, "line", {x1: x, x2: x, y1: TOP - 4, y2: LANE_Y + LANE_H, class: "ln-mark"});
      if (x - lastX > 44) { el(svg, "text", {x, y: 14, class: "ln-time", "text-anchor": "middle"}, c.time); lastX = x; }
    });
    // axis
    (narrow ? [OPEN, 12 * 60, 14 * 60, 16 * 60] : [OPEN, 11 * 60, 12 * 60, 13 * 60, 14 * 60, 15 * 60, 16 * 60]).filter((m) => m <= end).forEach((m) => {
      el(svg, "text", {x: X(m), y: H - 8, class: "ln-axis", "text-anchor": m === OPEN ? "start" : m === end ? "end" : "middle"}, hm12(m));
    });
  }

  function render(box, d) {
    const head = box.querySelector(".ln-meta"), svg = box.querySelector("svg"), reads = box.querySelector(".ln-reads");
    if (!d || d.error) {
      head.innerHTML = `<span class="ln-dot unavailable"></span><span>${esc((d && d.error) || "Lean unavailable.")}</span><button type="button" class="ln-retry">Retry</button>`;
      svg.innerHTML = ""; reads.innerHTML = ""; svg.setAttribute("aria-label", "Index lean unavailable.");
      return;
    }
    const f = d.freshness || {};
    const since = d.now ? ` since ${esc(d.now.time)}` : "";
    head.innerHTML = `${d.live ? "" : `<span class="ln-last">Last session · ${esc(dayLabel(d.day))}</span>`}` +
      `${chip(d.now)}<span class="ln-since">${since}</span><span class="spacer"></span>` +
      `<span class="ln-dot ${esc(f.state)}" title="${esc(f.source)}"></span><span class="ln-fresh" title="${esc([f.source, f.reason].filter(Boolean).join(" · "))}">${esc(f.state)}${f.delayed ? " · delayed" : ""}</span>`;
    svg.setAttribute("aria-label", summary(d));
    drawChart(svg, d, geom(svg.getBoundingClientRect().width || box.clientWidth));
    svg.dataset.w = String(Math.round(svg.getBoundingClientRect().width));
    const n = d.changes.length;
    reads.innerHTML = n
      ? `<details><summary>Reads <b>${n}</b></summary><ol>${d.changes.slice().reverse().map((c) =>
          `<li><span class="ln-t">${esc(c.time)}</span>${chip(c)}<span>${esc(c.rule)}</span><span class="ln-rid" title="Rule that fired">${esc(c.rule_id)}</span></li>`).join("")}</ol></details>`
      : `<div class="ln-empty">${d.live ? "Building the range: the lean starts after the first bar closes past " + esc(d.or_end) + "." : "No lean that session."}</div>`;
  }

  function mount(box) {
    box.innerHTML = `<div class="ln-head"><h2>Index lean</h2><span class="ln-sub">SPY &amp; QQQ vs VWAP and their opening range</span></div>
      <div class="ln-meta"><span class="ln-skel"></span></div>
      <svg class="ln-svg" role="img" aria-label="Loading the index lean"></svg>
      <div class="ln-reads"></div>`;
    let last = null;
    const load = () => fetch("/api/lean", {cache: "no-store"}).then((r) => r.json()).then((d) => { last = d; render(box, d); })
      .catch(() => { last = null; render(box, {error: "Tracker not responding."}); });
    const svg = box.querySelector("svg");
    if (window.ResizeObserver) {   // redraw at the new width
      new ResizeObserver(() => { const w = Math.round(svg.getBoundingClientRect().width); if (last && !last.error && w && Math.abs(w - Number(svg.dataset.w || 0)) > 4) render(box, last); }).observe(svg);
    }
    box.addEventListener("click", (e) => { if (e.target.closest(".ln-retry")) load(); });
    load();
    setInterval(() => { if (document.visibilityState === "visible") load(); }, POLL_MS);
  }

  const STYLES = `
.ln-head{display:flex;align-items:baseline;gap:10px}.ln-head h2{margin:0;font:700 13px var(--sans);letter-spacing:.04em;text-transform:uppercase}
.ln-sub{font-size:11.5px;color:var(--dim,var(--mid))}
.ln-meta{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);min-height:24px}.ln-meta .spacer{flex:1}
.ln-last{font:700 11px var(--mono);text-transform:uppercase;color:var(--muted)}
.ln-chip{font:700 11.5px var(--mono);padding:2px 9px;border-radius:999px;border:1px solid var(--dim,var(--mid));color:var(--muted)}
.ln-chip.calls{background:color-mix(in srgb,var(--buy) 22%,transparent);border-color:var(--buy);color:var(--buy)}
.ln-chip.puts{background:color-mix(in srgb,var(--sell) 22%,transparent);border-color:var(--sell);color:var(--sell)}
.ln-chip.half{background:transparent}
.ln-dot{width:8px;height:8px;border-radius:50%;background:var(--dim,var(--mid))}.ln-dot.fresh{background:var(--buy)}.ln-dot.stale{background:var(--warn)}
.ln-fresh{font:11px var(--mono)}
.ln-retry{border:1px solid var(--line);background:var(--panel2,var(--soft));color:var(--ink);border-radius:8px;padding:4px 10px;cursor:pointer}
.ln-skel{display:block;width:180px;height:12px;border-radius:6px;background:var(--panel2,var(--soft))}
.ln-svg{width:100%;display:block}
.ln-price{fill:none;stroke:var(--ink);stroke-width:1.6}
.ln-or{stroke-dasharray:5 4;stroke-width:1;opacity:.6}
.ln-mark{stroke:var(--muted);stroke-dasharray:1 3;stroke-width:1}
.ln-time,.ln-axis,.ln-tag{font:11.5px var(--mono);fill:var(--muted)}.ln-tag.now{fill:var(--ink);font-weight:700}
.ln-seg{fill:transparent;stroke:var(--dim,var(--mid));stroke-width:1}
.ln-seg.calls{fill:var(--buy);stroke:none}.ln-seg.puts{fill:var(--sell);stroke:none}.ln-seg.half{opacity:.45}
.ln-seg.building{fill:var(--panel2,var(--soft));stroke:none}
.ln-reads summary{cursor:pointer;font-size:12px;color:var(--muted)}.ln-reads b{color:var(--ink)}
.ln-reads ol{list-style:none;margin:6px 0 0;padding:0;display:flex;flex-direction:column;gap:4px;max-height:180px;overflow:auto}
.ln-reads li{display:grid;grid-template-columns:44px auto 1fr auto;gap:8px;align-items:center;font-size:12px;color:var(--muted)}
.ln-t,.ln-rid{font:11px var(--mono);color:var(--dim,var(--mid))}
.ln-empty{font-size:12px;color:var(--muted)}`;
  function addStyles() {
    if (document.getElementById("ln-styles")) return;
    const st = document.createElement("style");
    st.id = "ln-styles";
    st.textContent = STYLES;
    document.head.appendChild(st);
  }

  window.LeanLine = {mount: (box) => { addStyles(); return mount(box); }};
  addStyles();
  const box = document.getElementById("lean");
  if (box) mount(box);
})();
