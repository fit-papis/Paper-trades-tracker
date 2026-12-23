// The workspace's opening-range chart: SPY / QQQ / IWM or a board stock, candles or a line, with the opening range
// (shaded), VWAP, chase limits, previous close, gamma flip and walls, the index lean lane under it, off-chart
// levels named below, and a crosshair you can move with the arrow keys. Drawing only; data from /api/orb.
"use strict";
(function () {
  // Drawn at the chart's real width in CSS pixels (redrawn when it changes), so labels stay a readable size on any
  // screen instead of shrinking with the picture. Everything below is in pixels.
  const OPEN = 9 * 60 + 30, L = 10, TOP = 14, LANE_H = 12, MIN_W = 300;
  function geom(width) {
    const W = Math.max(MIN_W, Math.round(width) || 1000), narrow = W < 560;
    const H = Math.round(Math.min(360, Math.max(240, W * 0.36)));
    const TAG_W = narrow ? 84 : 124;
    return {W, H, narrow, TAG_W, R: W - TAG_W - 8, BOT: H - 62, LANE_Y: H - 46};
  }
  const NS = "http://www.w3.org/2000/svg";
  const INDEXES = ["SPY", "QQQ", "IWM"];
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const px = (v) => v == null ? "–" : Number(v).toFixed(2);
  const endMin = (d) => { const [h, m] = String(d.close || "16:00").split(":").map(Number); return h * 60 + m; };   // 1:00 PM on early-close days
  const minOf = (iso) => Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16));
  const hm = (m) => { const h = Math.floor(m / 60), mm = m % 60; return `${h > 12 ? h - 12 : h}:${String(mm).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`; };
  const store = {
    get(k, d) { try { const v = localStorage.getItem("tt-" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("tt-" + k, JSON.stringify(v)); } catch (e) { /* private window: fine */ } },
  };

  function el(svg, tag, attrs, text) {
    const n = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
    if (text != null) n.textContent = text;
    svg.appendChild(n);
    return n;
  }
  /** Spread right-edge tags so none overlap; keeps their order. */
  function spread(tags) {
    const s = tags.slice().sort((a, b) => a.y - b.y).map((t) => ({...t, ty: t.y}));
    for (let k = 1; k < s.length; k++) s[k].ty = Math.max(s[k].y, s[k - 1].ty + 17);
    return s;
  }
  function levelLines(d) {
    const lv = d.levels || {}, r = d.range || {};
    return [
      {key: "orh", label: "OR high", price: r.high, cls: "or-hi"}, {key: "orl", label: "OR low", price: r.low, cls: "or-lo"},
      {key: "chase", label: "Chase", price: d.chase_limit, cls: "chase"}, {key: "chasep", label: "Put chase", price: d.chase_limit_put, cls: "chase"},
      {key: "prev", label: "Prev", price: d.prev_close, cls: "prev"}, {key: "flip", label: "Flip", price: lv.flip, cls: "flip"},
      {key: "cw", label: "Call wall", price: lv.call_wall, cls: "cwall"}, {key: "pw", label: "Put wall", price: lv.put_wall, cls: "pwall"},
      {key: "mp", label: "Max pain", price: lv.max_pain, cls: "pain"},
    ].filter((l) => l.price != null && isFinite(l.price));
  }

  function draw(svg, d, lean, style, cursor, g) {
    const {W, H, R, BOT, LANE_Y, TAG_W, narrow} = g;
    svg.innerHTML = "";
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("height", H);
    const c = d.candles || [];
    const end = endMin(d);
    const X = (m) => L + (m - OPEN) / (end - OPEN) * (R - L);
    const lines = levelLines(d);
    const inRange = [d.range && d.range.high, d.range && d.range.low, d.prev_close].filter((v) => v != null);
    const ys = c.flatMap((b) => [b[2], b[3]]).concat(inRange);
    if (!ys.length) return {lines, off: lines};
    let lo = Math.min(...ys), hi = Math.max(...ys);
    const pad = (hi - lo) * 0.06 || hi * 0.002; lo -= pad; hi += pad;
    const Y = (p) => BOT - (p - lo) / (hi - lo) * (BOT - TOP);
    const inView = (p) => p >= lo && p <= hi;
    // grid + range shading
    for (let k = 1; k < 4; k++) el(svg, "line", {x1: L, x2: R, y1: TOP + (BOT - TOP) * k / 4, y2: TOP + (BOT - TOP) * k / 4, class: "grid"});
    if (d.range) el(svg, "rect", {x: X(OPEN), y: Y(d.range.high), width: X(OPEN + d.or_minutes) - X(OPEN), height: Y(d.range.low) - Y(d.range.high), class: "or-band"});
    // level lines (in view) and their tags
    const tags = [];
    lines.filter((l) => inView(l.price)).forEach((l) => {
      el(svg, "line", {x1: L, x2: R, y1: Y(l.price), y2: Y(l.price), class: "lv " + l.cls});
      tags.push({y: Y(l.price), text: narrow ? px(l.price) : `${l.label} ${px(l.price)}`, cls: l.cls});
    });
    // VWAP
    if (d.vwap && d.vwap.length) {
      el(svg, "polyline", {points: c.map((b, k) => `${X(minOf(b[0]) + 2.5).toFixed(1)},${Y(d.vwap[k]).toFixed(1)}`).join(" "), class: "vwap"});
      tags.push({y: Y(d.vwap[d.vwap.length - 1]), text: narrow ? px(d.vwap[d.vwap.length - 1]) : `VWAP ${px(d.vwap[d.vwap.length - 1])}`, cls: "vwap-t"});
    }
    // price
    const slot = Math.max(1.5, (X(OPEN + 5) - X(OPEN)) * 0.66);
    if (style === "line") {
      el(svg, "polyline", {points: c.map((b) => `${X(minOf(b[0]) + 5).toFixed(1)},${Y(b[4]).toFixed(1)}`).join(" "), class: "pline"});
    } else {
      c.forEach((b, k) => {
        const x = X(minOf(b[0]) + 2.5), up = b[4] >= b[1], cls = up ? "cup" : "cdn";
        const forming = d.live && k === c.length - 1;
        el(svg, "line", {x1: x, x2: x, y1: Y(b[2]), y2: Y(b[3]), class: "wick " + cls});
        el(svg, "rect", {x: x - slot / 2, y: Y(Math.max(b[1], b[4])), width: slot, height: Math.max(1.2, Math.abs(Y(b[1]) - Y(b[4]))),
          class: "body " + cls + (forming ? " forming" : "")});
      });
    }
    const last = c[c.length - 1];
    if (last) tags.push({y: Y(last[4]), text: narrow ? px(last[4]) : `${d.symbol} ${px(last[4])}`, cls: "now"});
    spread(tags).forEach((t) => {
      el(svg, "rect", {x: R + 4, y: t.ty - 8, width: TAG_W, height: 16, rx: 4, class: "tagbg " + t.cls});
      el(svg, "text", {x: R + 9, y: t.ty + 4, class: "tag " + t.cls}, t.text);
    });
    // lean lane
    el(svg, "rect", {x: X(OPEN), y: LANE_Y, width: X(OPEN + d.or_minutes) - X(OPEN), height: LANE_H, rx: 3, class: "lane building"});
    ((lean && lean.day === d.day && lean.segments) || []).forEach((s) => {
      el(svg, "rect", {x: X(s.start), y: LANE_Y, width: Math.max(2, X(s.end === s.start ? s.end + 5 : s.end) - X(s.start)),
        height: LANE_H, rx: 3, class: `lane ${s.lean}${s.weight === "half" ? " half" : ""}`});
    });
    // axis
    const ticks = narrow ? [OPEN, 12 * 60, 14 * 60, 16 * 60] : [OPEN, 11 * 60, 12 * 60, 13 * 60, 14 * 60, 15 * 60, 16 * 60];
    ticks.filter((m) => m <= end).forEach((m) => {
      const label = narrow ? hm(m).replace(/ [AP]M$/, "").replace(":00", "") : hm(m).replace(":00", "");
      el(svg, "text", {x: X(m), y: H - 6, class: "axis", "text-anchor": m === OPEN ? "start" : m === end ? "end" : "middle"}, label);
    });
    // crosshair
    if (cursor != null && c[cursor]) {
      const b = c[cursor], x = X(minOf(b[0]) + 2.5);
      el(svg, "line", {x1: x, x2: x, y1: TOP, y2: LANE_Y + LANE_H, class: "cross"});
    }
    return {lines, off: lines.filter((l) => !inView(l.price)), X, minOf, R};
  }

  function summary(d, lines) {
    const last = (d.candles || []).slice(-1)[0];
    const near = lines.filter((l) => last).map((l) => ({...l, dist: Math.abs(l.price - last[4])})).sort((a, b) => a.dist - b.dist)[0];
    return `${d.symbol} 5-minute ${d.live ? "today" : "last session"}. ${last ? "Last " + px(last[4]) + ". " : ""}` +
      `${d.range ? "Opening range " + px(d.range.low) + " to " + px(d.range.high) + ". " : "Opening range not set. "}` +
      `${lines.length} levels.${near ? " Nearest: " + near.label + " " + px(near.price) + "." : ""}`;
  }

  function mount(box, opts) {
    let sym = store.get("orbSym", "SPY"), style = store.get("orbStyle", "candles"), data = null, lean = null, cursor = null;
    box.innerHTML = `<div class="chead"><h2 id="orbH">Opening range</h2>
        <div class="seg" role="group" aria-label="Chart symbol">${INDEXES.map((s) => `<button type="button" data-osym="${s}">${s}</button>`).join("")}</div>
        <select class="osel" aria-label="Board stock"><option value="">Board stock…</option></select>
        <span class="spacer"></span>
        <div class="seg" role="group" aria-label="Chart style"><button type="button" data-style="line">Line</button><button type="button" data-style="candles">Candles</button></div></div>
      <div class="ometa meta"></div>
      <svg class="ochart" tabindex="0" role="img" aria-label="Loading the chart"></svg>
      <div class="oread meta" aria-live="polite"></div><div class="ooff"></div>`;
    const svg = box.querySelector("svg"), meta = box.querySelector(".ometa"), read = box.querySelector(".oread"), off = box.querySelector(".ooff");
    const sel = box.querySelector(".osel");
    let g = geom(svg.getBoundingClientRect().width), drawnW = 0;
    function paint() {
      g = geom(svg.getBoundingClientRect().width || box.clientWidth);
      box.querySelectorAll("[data-osym]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.osym === sym)));
      box.querySelectorAll("[data-style]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.style === style)));
      if (!data) { svg.innerHTML = ""; meta.innerHTML = `<span class="skel" style="width:40%"></span>`; return; }
      if (data.error) {
        svg.innerHTML = ""; svg.setAttribute("aria-label", data.error);
        meta.innerHTML = `<span class="err"><i class="dot"></i>${esc(data.error)} <button class="btn" type="button" data-oretry>Retry</button></span>`;
        read.textContent = ""; off.innerHTML = ""; return;
      }
      const f = data.freshness || {};
      meta.innerHTML = `${data.live ? "" : `<b>Last session · ${esc(data.day)}</b> · `}<i class="dot ${f.state === "fresh" ? "open" : f.state === "stale" ? "warn" : ""}"></i> <span title="${esc([f.source, f.reason].filter(Boolean).join(" · "))}">${esc(f.state)}${f.delayed ? " · delayed" : ""}</span>` +
        ` · levels ${esc(data.levels_state)} (estimated) · ${data.range ? "" : "range building until 10:00 · "}${data.close === "13:00" ? "<b>early close 1:00 PM</b> · " : ""}times ET`;
      const out = draw(svg, data, lean, style, cursor, g);
      drawnW = g.W;
      svg.setAttribute("aria-label", summary(data, out.lines));
      off.innerHTML = out.off.length ? `<span class="meta">Off chart:</span> ` + out.off.map((l) => {
        const last = (data.candles || []).slice(-1)[0], up = last && l.price > last[4];
        return `<span class="pill">${esc(l.label)} ${px(l.price)} ${up ? "↑" : "↓"}</span>`;
      }).join(" ") : "";
      const b = cursor != null && data.candles[cursor];
      read.textContent = b ? `${data.symbol} ${hm(minOf(b[0]))}: open ${px(b[1])} high ${px(b[2])} low ${px(b[3])} close ${px(b[4])}` +
        (data.vwap[cursor] != null ? ` · VWAP ${px(data.vwap[cursor])}` : "") : "Use ← → on the chart to step through the candles.";
    }
    async function load() {
      try { data = await (await fetch("/api/orb?symbol=" + encodeURIComponent(sym), {cache: "no-store"})).json(); }
      catch (e) { data = {error: "Tracker not responding."}; }
      if (cursor != null && (!data.candles || cursor >= data.candles.length)) cursor = null;
      paint();
    }
    box.addEventListener("click", (e) => {
      const s = e.target.closest("[data-osym]"), st = e.target.closest("[data-style]");
      if (s) show(s.dataset.osym);
      if (st) { style = st.dataset.style; store.set("orbStyle", style); paint(); }
      if (e.target.closest("[data-oretry]")) load();
    });
    function show(next) {
      sym = next; store.set("orbSym", sym); data = null; cursor = null;
      if (![...sel.options].some((o) => o.value === sym)) sel.value = "";
      else sel.value = INDEXES.includes(sym) ? "" : sym;
      paint(); load();
    }
    sel.addEventListener("change", () => { if (sel.value) show(sel.value); });
    svg.addEventListener("keydown", (e) => {
      const n = (data && data.candles || []).length;
      if (!n || !["ArrowLeft", "ArrowRight", "Home", "End", "Escape"].includes(e.key)) return;
      e.preventDefault();
      if (e.key === "Escape") cursor = null;
      else if (e.key === "Home") cursor = 0;
      else if (e.key === "End") cursor = n - 1;
      else cursor = Math.max(0, Math.min(n - 1, (cursor == null ? n - 1 : cursor) + (e.key === "ArrowLeft" ? -1 : 1)));
      paint();
    });
    svg.addEventListener("mousemove", (e) => {
      const n = (data && data.candles || []).length;
      if (!n) return;
      const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * g.W;
      const m = OPEN + (x - L) / (g.R - L) * (endMin(data) - OPEN);
      let best = 0;
      data.candles.forEach((b, k) => { if (Math.abs(minOf(b[0]) + 2.5 - m) < Math.abs(minOf(data.candles[best][0]) + 2.5 - m)) best = k; });
      cursor = best; paint();
    });
    svg.addEventListener("mouseleave", () => { cursor = null; paint(); });
    if (window.ResizeObserver) {   // redraw at the new width (a window resize, the sidebar collapsing, a phone turning)
      new ResizeObserver(() => { const w = Math.round(svg.getBoundingClientRect().width); if (data && w && Math.abs(w - drawnW) > 4) paint(); }).observe(svg);
    }
    paint(); load();
    setInterval(() => { if (document.visibilityState === "visible") load(); }, (opts && opts.pollMs) || 30000);
    return {
      show,   // any symbol: /api/orb takes it even when it isn't on the board
      setLean(l) { lean = l; if (data) paint(); },
      setBoard(symbols) {
        const cur = sel.value;
        sel.innerHTML = `<option value="">Board stock…</option>` + symbols.filter((s) => !INDEXES.includes(s)).map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
        sel.value = symbols.includes(cur) ? cur : (!INDEXES.includes(sym) && symbols.includes(sym) ? sym : "");
      },
    };
  }

  const CSS = `
.osel{min-height:44px;border:1px solid var(--line);background:var(--bg);border-radius:12px;padding:0 10px}
.ochart{width:100%;display:block;border-radius:12px}
.ochart .grid{stroke:var(--line);stroke-width:1}
.ochart .or-band{fill:color-mix(in srgb,var(--accent) 9%,transparent)}
.ochart .lv{stroke-width:1.2;stroke-dasharray:6 4}
.ochart .or-hi{stroke:var(--buy)}.ochart .or-lo{stroke:var(--sell)}.ochart .chase{stroke:var(--warn);stroke-dasharray:2 3}
.ochart .prev{stroke:var(--mid)}.ochart .flip{stroke:var(--warn);stroke-dasharray:1 3;stroke-width:2}
.ochart .cwall{stroke:var(--buy);stroke-dasharray:12 3;opacity:.8}.ochart .pwall{stroke:var(--sell);stroke-dasharray:12 3;opacity:.8}.ochart .pain{stroke:var(--mid);stroke-dasharray:2 2}
.ochart .vwap{fill:none;stroke:var(--vwap);stroke-width:1.6}
.ochart .pline{fill:none;stroke:var(--ink);stroke-width:1.8}
.ochart .wick{stroke-width:1}.ochart .cup{stroke:var(--buy);fill:var(--buy)}.ochart .cdn{stroke:var(--sell);fill:var(--sell)}
.ochart .forming{fill:none;stroke-width:1.4}
.ochart .tagbg{fill:var(--soft)}.ochart .tagbg.now{fill:var(--ink)}
.ochart .tag{font:600 11.5px var(--mono);fill:var(--ink)}.ochart .tag.now{fill:var(--card)}
.ochart .tag.or-hi,.ochart .tag.cwall{fill:var(--buy)}.ochart .tag.or-lo,.ochart .tag.pwall{fill:var(--sell)}.ochart .tag.chase,.ochart .tag.flip{fill:var(--warn)}.ochart .tag.vwap-t{fill:var(--vwap)}
.ochart .lane{fill:transparent;stroke:var(--mid)}.ochart .lane.calls{fill:var(--buy);stroke:none}.ochart .lane.puts{fill:var(--sell);stroke:none}
.ochart .lane.half{opacity:.45}.ochart .lane.building{fill:var(--soft);stroke:none}
.ochart .axis{font:11.5px var(--mono);fill:var(--muted)}
.ochart .cross{stroke:var(--accent);stroke-width:1;stroke-dasharray:3 3}
.ooff{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:6px}
.oread{min-height:18px;margin-top:4px}
.ometa{display:flex;align-items:center;gap:4px;min-height:22px;margin-bottom:6px}`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  window.OrbChart = {mount};
})();
