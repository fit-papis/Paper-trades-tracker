// Signal board rendering: tiles, sparklines and the detail chart. Pure functions of /api/signals data;
// the page script owns state and events. Every string from the data goes through esc().
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const money = (v) => v == null ? "–" : "$" + Number(v).toFixed(2);
  const signed = (v, suffix = "%") => v == null ? "–" : (v > 0 ? "+" : "") + Number(v).toFixed(2) + suffix;
  const TONE = {BUY:"buy", SELL:"sell", CHASE:"chase", HOLD:"hold", WAIT:"wait", AVOID:"avoid", "NO DATA":"wait"};
  const SOURCE = {held:"holding", plan:"plan", focus:"focus", watch:"watchlist", callout:"their levels"};
  const tone = (s) => TONE[s.signal] || "wait";
  const sourceLabel = (s) => {
    if (s.source !== "watch") return SOURCE[s.source] || s.source || "";
    if (!s.watch_until) return "watchlist";
    if (s.watch_until === (s.as_of_date || "")) return "watch · today";
    return "watch · thru " + new Date(s.watch_until + "T12:00:00").toLocaleDateString("en-US", {weekday: "short"});
  };
  const style = document.createElement("style");
  style.textContent = `
.tfseg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;margin:2px 0 6px}
.tfseg button{border:none;border-radius:0;padding:3px 10px;font-size:12px;background:var(--card)}
.tfseg button.on{background:var(--accent);color:var(--accent-ink);font-weight:650}
.lv-neck{stroke:var(--vwap);fill:var(--vwap)}
.tfbox{background:var(--bg);border-radius:10px;padding:8px 11px;margin-top:10px}
.tfbox h4{margin:0 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.tfrow{display:grid;grid-template-columns:62px 72px 1fr;gap:8px;align-items:baseline;padding:3px 0;font-size:12.5px}
.tfrow b{font-variant-numeric:tabular-nums}.tf-up{color:var(--buy)}.tf-down{color:var(--sell)}.tf-mixed{color:var(--muted)}
.tfsum{margin-top:6px;font-size:12.5px;font-weight:600}
.his{display:flex;gap:6px;align-items:baseline;font-size:11.5px;margin-top:4px;color:var(--muted);text-align:left}
.his b{font-size:10px;padding:1px 5px;border-radius:5px;background:var(--bg);color:var(--ink);white-space:nowrap}
.his .h-OVER{background:var(--buy);color:#fff}.his .h-UNDER{background:var(--sell);color:#fff}
.his-off .h-OVER{background:var(--line);color:var(--ink)}
.lv-his{stroke:var(--hold);fill:var(--hold);stroke-dasharray:2 3}
.hisbox{background:var(--soft);border-radius:10px;padding:8px 11px;margin-top:10px;font-size:12.5px}
.hisbox h4{margin:0 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.hisbox p{margin:3px 0}.hisbox q{color:var(--muted)}
.vx{display:flex;gap:6px;align-items:baseline;font-size:11.5px;margin-top:4px;color:var(--muted);text-align:left}
.vx b{font-size:10px;padding:1px 5px;border-radius:5px;background:var(--bg);color:var(--ink);white-space:nowrap;font-variant-numeric:tabular-nums}
.vx .vx-against{background:color-mix(in srgb,var(--sell) 14%,transparent);color:var(--sell)}
.vxchip{font-size:12px;padding:2px 9px;border-radius:999px;background:var(--soft);white-space:nowrap}
.vxchip.m-nervous,.vxchip.m-fear{background:color-mix(in srgb,var(--sell) 12%,transparent);color:var(--sell);font-weight:600}
.vxbox{background:var(--soft);border-radius:10px;padding:8px 11px;margin-top:10px;font-size:12.5px}
.vxbox h4{margin:0 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.vxbox p{margin:3px 0}`;
  document.head.appendChild(style);

  const compact = (n) => n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "K" : String(n);

  // ------------------------------------------------------------ tiles
  function spark(s, w = 168, h = 40) {
    const b = s.bars || [];
    if (b.length < 2) return `<svg class="spark" viewBox="0 0 ${w} ${h}"></svg>`;
    const r = s.range, vals = b.flatMap((x) => [x.h, x.l]).concat(r ? [r.high, r.low] : []);
    const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo || 1;
    const y = (v) => (h - 2 - (v - lo) / span * (h - 4)).toFixed(1), x = (i) => (i / (b.length - 1) * w).toFixed(1);
    const band = r ? `<rect x="0" y="${y(r.high)}" width="${w}" height="${Math.max(1, y(r.low) - y(r.high))}" class="sp-band"/>` : "";
    const line = b.map((p, i) => `${x(i)},${y(p.c)}`).join(" ");
    const vw = b.map((p, i) => `${x(i)},${y(p.vw)}`).join(" ");
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${band}
      <polyline points="${vw}" class="sp-vwap"/><polyline points="${line}" class="sp-line"/></svg>`;
  }

  function flowBar(share) {
    if (share == null) return `<div class="flow"><span class="small">no volume data</span></div>`;
    return `<div class="flow" title="Share of the last 30 minutes' volume on up bars (buying) vs down bars (selling)">
      <div class="flowbar"><i class="fb-buy" style="width:${share}%"></i><i class="fb-sell" style="width:${100 - share}%"></i></div>
      <div class="flowlbl"><span class="up">${share}% buy</span><span class="down">${100 - share}% sell</span></div></div>`;
  }

  function strengthMeter(v) {
    if (v == null) return "";
    const lvl = v >= 70 ? "hi" : v >= 45 ? "mid" : "lo";
    return `<div class="str" title="Momentum score 0-100: range position, VWAP, buy flow, volume. Not odds of winning.">
      <span class="small">momentum</span><div class="strtrack"><i class="str-${lvl}" style="width:${v}%"></i></div><b>${v}</b></div>`;
  }

  function tile(s, selected) {
    const t = tone(s), chg = s.change_pct;
    return `<button class="tile t-${t} ${s.symbol === selected ? "sel" : ""}" data-pick="${esc(s.symbol)}" aria-pressed="${s.symbol === selected}">
      <div class="tile-top"><span class="sym">${esc(s.symbol)}</span><span class="badge b-${t}">${esc(s.signal)}</span></div>
      <div class="tile-px"><b>${money(s.price)}</b> <span class="${chg > 0 ? "up" : chg < 0 ? "down" : "small"}">${signed(chg)}</span>
        <span class="src-tag" title="${esc(s.note || "")}">${esc(sourceLabel(s))}</span></div>
      ${spark(s)}
      ${flowBar(s.buy_share)}
      ${strengthMeter(s.strength)}
      <div class="tile-why">${esc(s.headline)}</div>${pmLine(s)}${hisLine(s)}${vixLine(s)}</button>`;
  }

  // pre-market (4:00-9:30): gap from yesterday's close, high and low
  function pmLine(s) {
    const p = s.premarket;
    if (!p) return "";
    const gap = p.gap_pct == null ? "" : `<b class="${p.gap_pct > 0 ? "up" : p.gap_pct < 0 ? "down" : ""}">${esc(signed(p.gap_pct))}</b> `;
    return `<div class="pm" title="Pre-market 4:00-9:30 ET, as of ${esc(p.as_of)}. Yahoo shows no pre-market volume. Info only: entries still wait for 10:00.">
      Pre-market ${gap}· high ${esc(money(p.high))} · low ${esc(money(p.low))}</div>`;
  }

  // VIX: how this ticker's daily moves have lined up with the fear gauge
  const corr = (v) => v == null ? "–" : (v > 0 ? "+" : "") + Number(v).toFixed(2);
  const vixMove = (x) => x.beta == null ? null : (x.beta * 10 > 0 ? "+" : "") + (x.beta * 10).toFixed(1) + "%";

  function vixLine(s) {
    const x = s.vix;
    if (!x || !x.label || x.label.key === "unknown") return "";
    return `<div class="vx" title="Correlation of daily % changes with the VIX, last 60 days (20-day: ${esc(corr(x.corr_20d))}). -1 = moves opposite fear.">
      <b class="vx-${esc(x.label.key)}">VIX ${esc(corr(x.corr_60d != null ? x.corr_60d : x.corr_20d))}</b><span>${esc(x.label.text)}</span></div>`;
  }

  function vixBox(s) {
    const x = s.vix;
    if (!x) return "";
    const move = vixMove(x);
    return `<div class="vxbox"><h4>Moves with the VIX (fear gauge)</h4>
      <p><b>${esc(x.label.text)}</b></p>
      <p>Correlation: 20 days <b>${esc(corr(x.corr_20d))}</b> · 60 days <b>${esc(corr(x.corr_60d))}</b> (${esc(x.days)} days of history)</p>
      ${move ? `<p>When the VIX jumped 10%, ${esc(s.symbol)} typically moved <b>${esc(move)}</b> that day.</p>` : ""}
      <p class="small">-1 means it moves opposite fear, 0 means unrelated. Past behaviour, not a forecast, and it never changes the signal.</p></div>`;
  }

  function vixChip(v) {
    if (!v) return "";
    const chg = v.change_pct == null ? "" : " " + signed(v.change_pct);
    return `<span class="vxchip m-${esc(v.mood)}" title="${v.live ? "VIX live, refreshed about once a minute (Yahoo, may lag a few minutes)" : "VIX as of the " + esc(v.date) + " close"}: under 13 calm, 13-20 normal, 20-30 nervous, 30+ fear">${v.live ? "● " : ""}VIX ${esc(Number(v.value).toFixed(2))}${esc(chg)} · ${esc(v.mood)}</span>`;
  }

  // their levels (an account you follow): a short line on the tile
  function hisLine(s) {
    const c = s.callout;
    if (!c) return "";
    const off = c.on === false ? " his-off" : "";
    return `<div class="his${off}" title="${esc(c.post || "")}"><b class="h-${esc(c.state)}">${esc(c.state === "NOTE" ? "HIS NOTE" : c.state)}</b><span>${esc(c.summary)}</span></div>`;
  }

  function hisLevels(c) {
    if (!c) return [];
    const up = [c.above].concat(c.up_targets || []), dn = [c.below].concat(c.down_targets || []);
    return up.map((v, i) => [v, i ? "lvl ↑" : "lvl >"]).concat(dn.map((v, i) => [v, i ? "lvl ↓" : "lvl <"]), [[c.stretch, "his ⇡"]])
      .filter((x) => x[0] != null);
  }

  function hisBox(s) {
    const c = s.callout;
    if (!c) return "";
    return `<div class="hisbox"><h4>${esc(c.handle || "His")} levels today</h4>
      <p><b>${esc(c.summary)}</b></p><p class="${c.state === "OVER" && c.on !== false ? "up" : c.state === "UNDER" ? "down" : ""}">${esc(c.text)}</p>
      ${c.post ? `<p><q>${esc(c.post)}</q></p>` : ""}
      ${(c.notes || []).map((n) => `<p class="small">Note: ${esc(n)}</p>`).join("")}
      <p class="small">His read of the day, not a signal of yours. A BUY still needs your own breakout, stop and risk check.</p></div>`;
  }

  function counts(list) {
    const c = {all: list.length, buy: 0, sell: 0, wait: 0};
    list.forEach((s) => { if (["BUY", "HOLD"].includes(s.signal)) c.buy++; else if (["SELL", "AVOID", "CHASE"].includes(s.signal)) c.sell++; else c.wait++; });
    return c;
  }

  function matches(s, filter) {
    if (filter === "buy") return ["BUY", "HOLD"].includes(s.signal);
    if (filter === "sell") return ["SELL", "AVOID", "CHASE"].includes(s.signal);
    if (filter === "wait") return !["BUY", "HOLD", "SELL", "AVOID", "CHASE"].includes(s.signal);
    return true;
  }

  function tiles(list, selected, filter) {
    const shown = list.filter((s) => matches(s, filter));
    if (!list.length) return `<p class="muted empty">No symbols yet. Run morning prep for a focus list, or add a ticker above.</p>`;
    if (!shown.length) return `<p class="muted empty">Nothing in this group right now.</p>`;
    return shown.map((s) => tile(s, selected)).join("");
  }

  // ------------------------------------------------------------ detail chart
  function chart(s, width) {
    const b = s.bars || [];
    if (!b.length) return `<div class="nochart muted">${esc(s.headline || "No bars yet.")}</div>`;
    const W = Math.max(320, width), PH = 230, VH = 54, FH = 54, GAP = 10, L = 6, R = 84, H = PH + VH + FH + GAP * 2 + 18;
    const lv = s.levels || {}, r = s.range;
    const his = hisLevels(s.callout).filter((x) => !b.length || Math.abs(x[0] - b[b.length - 1].c) / b[b.length - 1].c < 0.12);
    const marks = [r && r.high, r && r.low, lv.trigger, lv.chase_limit, lv.stop, lv.target, lv.entry, s._neck].concat(his.map((x) => x[0])).filter((v) => v != null);
    const prices = b.flatMap((p) => [p.h, p.l, p.vw]).concat(marks);
    let lo = Math.min(...prices), hi = Math.max(...prices); const pad = (hi - lo) * 0.06 || 0.5; lo -= pad; hi += pad;
    const n = Math.max(b.length, 12), step = (W - L - R) / n, cw = Math.max(2, Math.min(10, step * 0.62));
    const X = (i) => L + step * (i + 0.5), Y = (v) => 6 + (hi - v) / (hi - lo) * (PH - 12);
    const out = [];
    // opening range band
    if (r) out.push(`<rect x="${L}" y="${Y(r.high)}" width="${W - L - R}" height="${Math.max(1, Y(r.low) - Y(r.high))}" class="c-band"/>`,
      `<text x="${L + 4}" y="${Y(r.high) - 4}" class="c-lbl">opening range</text>`);
    // horizontal levels
    const level = (v, cls, label) => v == null ? "" : `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="c-lv ${cls}"/>
      <rect x="${W - R + 2}" y="${Y(v) - 8}" width="${R - 4}" height="16" rx="3" class="c-tagbg ${cls}"/>
      <text x="${W - R + 6}" y="${Y(v) + 4}" class="c-tag">${label} ${Number(v).toFixed(2)}</text>`;
    if (r) out.push(level(r.high, "lv-hi", "H"), level(r.low, "lv-lo", "L"));
    out.push(level(s._neck, "lv-neck", "neck"), level(lv.chase_limit, "lv-chase", "chase"), level(lv.stop, "lv-stop", "stop"), level(lv.target, "lv-target", "tgt"), level(lv.entry, "lv-entry", "in"));
    his.forEach((x) => out.push(level(x[0], "lv-his", x[1])));
    // candles
    b.forEach((p, i) => {
      const up = p.c >= p.o, cls = up ? "c-up" : "c-dn", top = Y(Math.max(p.o, p.c)), bh = Math.max(1, Math.abs(Y(p.o) - Y(p.c)));
      out.push(`<line x1="${X(i)}" x2="${X(i)}" y1="${Y(p.h)}" y2="${Y(p.l)}" class="${cls}"/><rect x="${X(i) - cw / 2}" y="${top}" width="${cw}" height="${bh}" class="${cls}"/>`);
    });
    out.push(`<polyline points="${b.map((p, i) => `${X(i)},${Y(p.vw)}`).join(" ")}" class="c-vwap"/>`);
    // signal markers
    (s.markers || []).forEach((m) => {
      const p = b[m.i]; if (!p) return;
      if (m.kind === "buy") { const y = Y(p.l) + 8; out.push(`<path d="M${X(m.i)},${y} l6,10 h-12z" class="m-buy"/><text x="${X(m.i)}" y="${y + 22}" class="m-txt m-buy-t">BUY</text>`); }
      else { const y = Y(p.h) - 8; out.push(`<path d="M${X(m.i)},${y} l6,-10 h-12z" class="m-sell"/><text x="${X(m.i)}" y="${y - 14}" class="m-txt m-sell-t">BELOW</text>`); }
    });
    // volume, colored by flow
    const vTop = PH + GAP, vMax = Math.max(...b.map((p) => p.v), 1);
    out.push(`<text x="${L}" y="${vTop + 9}" class="c-lbl">volume</text>`);
    b.forEach((p, i) => { const vh = p.v / vMax * (VH - 4); out.push(`<rect x="${X(i) - cw / 2}" y="${vTop + VH - vh}" width="${cw}" height="${vh}" class="${p.up ? "v-up" : "v-dn"}"/>`); });
    // cumulative flow (buy volume minus sell volume)
    const fTop = vTop + VH + GAP, cds = b.map((p) => p.cd), fmax = Math.max(...cds.map(Math.abs), 1);
    const FY = (v) => fTop + FH / 2 - v / fmax * (FH / 2 - 3);
    const last = cds[cds.length - 1];
    out.push(`<line x1="${L}" x2="${W - R}" y1="${FY(0)}" y2="${FY(0)}" class="c-zero"/>`,
      `<polyline points="${L},${FY(0)} ${b.map((p, i) => `${X(i)},${FY(p.cd)}`).join(" ")} ${X(b.length - 1)},${FY(0)}" class="${last >= 0 ? "f-pos" : "f-neg"}"/>`,
      `<text x="${L}" y="${fTop + 9}" class="c-lbl">net flow ${last >= 0 ? "+" : "−"}${compact(Math.abs(last))} shares</text>`);
    // time axis
    b.forEach((p, i) => { if (/:(00|30)$/.test(p.t)) out.push(`<text x="${X(i)}" y="${H - 3}" class="c-time">${esc(p.t)}</text>`); });
    out.push(`<line class="c-cross" x1="0" x2="0" y1="0" y2="${H - 14}" style="display:none"/>`);
    return `<svg class="chart" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" data-step="${step}" data-left="${L}" role="img"
      aria-label="${esc(s.symbol)} ${s._tf === "15m" ? "15" : "5"}-minute chart with opening range, VWAP, volume and flow">${out.join("")}</svg>`;
  }

  function hover(svg, s, ev, tip) {
    const b = s.bars || [], step = +svg.dataset.step, left = +svg.dataset.left, rect = svg.getBoundingClientRect();
    const i = Math.floor((ev.clientX - rect.left - left) / step), cross = svg.querySelector(".c-cross");
    if (i < 0 || i >= b.length) { cross.style.display = "none"; tip.hidden = true; return; }
    const p = b[i], x = left + step * (i + 0.5);
    cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.style.display = "";
    tip.hidden = false;
    tip.innerHTML = `<b>${esc(p.t)}</b> O ${p.o.toFixed(2)} H ${p.h.toFixed(2)} L ${p.l.toFixed(2)} C ${p.c.toFixed(2)}<br>
      VWAP ${p.vw.toFixed(2)} · vol ${compact(p.v)} <span class="${p.up ? "up" : "down"}">${p.up ? "buying" : "selling"}</span>`;
    tip.style.left = Math.min(rect.width - 230, Math.max(0, x - 115)) + "px";
  }

  function stats(s) {
    const r = s.range || {}, lv = s.levels || {};
    const cell = (label, value, cls = "") => `<div><span>${label}</span><b class="${cls}">${value}</b></div>`;
    return `<div class="stats">${cell("Price", money(s.price))}${cell("VWAP", money(s.vwap), s.price > s.vwap ? "up" : "down")}
      ${cell("Range high", money(r.high))}${cell("Range low", money(r.low))}
      ${lv.trigger ? cell("Trigger", money(lv.trigger)) + cell("Chase limit", money(lv.chase_limit), "chase-ink") : ""}
      ${lv.stop ? cell(s.held ? "Stop" : "Stop (range mid)", money(lv.stop), "down") : ""}${lv.target ? cell(s.held ? "Target" : "Target (2R)", money(lv.target), "up") : ""}
      ${cell("Buy flow 30m", s.buy_share == null ? "–" : s.buy_share + "%", s.buy_share >= 55 ? "up" : s.buy_share <= 45 ? "down" : "")}
      ${cell("Rel. volume", s.rvol == null ? "–" : s.rvol + "×", s.rvol >= 1 ? "up" : "")}</div>`;
  }

  function checks(s) {
    if (!(s.checks || []).length) return "";
    return `<ul class="checks">${s.checks.map((c) => `<li class="${c.ok ? "ck-ok" : "ck-no"}"><i aria-hidden="true">${c.ok ? "✓" : "✕"}</i>${esc(c.text)}</li>`).join("")}</ul>`;
  }

  // ------------------------------------------------------------ 5-min / 15-min
  function view(s, tf) {
    const frame = (s.timeframes || {})[tf] || {}, neck = frame.pattern ? frame.pattern.neckline : null;
    return tf === "15m" ? {...s, bars: s.bars15 || [], markers: [], _tf: tf, _neck: neck} : {...s, _tf: "5m", _neck: neck};
  }

  function tfPanel(s) {
    const t = s.timeframes;
    if (!t) return "";
    const row = (f) => !f ? "" : `<div class="tfrow"><b>${esc(f.tf)}</b><span class="tf-${esc(f.trend)}">${{up: "▲ up", down: "▼ down", mixed: "◆ mixed"}[f.trend]}</span>
      <span>RSI ${f.rsi == null ? "–" : Math.round(f.rsi)}${f.rsi >= 70 ? " (stretched)" : f.rsi <= 30 ? " (washed out)" : ""} · EMA9 ${money(f.ema9)} / EMA20 ${money(f.ema20)}
      ${f.pattern ? `<br><span class="${f.pattern.bias === "bullish" ? "up" : "down"}">${esc(f.pattern.kind)} ${esc(f.pattern.status)}</span>: neckline ${money(f.pattern.neckline)}, head ${money(f.pattern.head)}, target ${money(f.pattern.target)}` : ""}</span></div>`;
    const cls = t.agree === true ? "up" : t.agree === false ? "down" : "muted";
    return `<div class="tfbox"><h4>5-min and 15-min</h4>${row(t["5m"])}${row(t["15m"])}<div class="tfsum ${cls}">${esc(t.summary)}</div></div>`;
  }

  function detail(s, width, onWatch, tf = "5m") {
    const v = view(s, tf);
    const t = tone(s);
    const actions = s.held ? `<button data-detail="sold">Record a sale…</button>`
      : `<button class="primary" data-detail="plan" ${s.signal === "BUY" ? "" : "title=\"Plan works best on a BUY signal\""}>Plan ${esc(s.symbol)}</button>`;
    const watchBtn = onWatch ? `<button data-detail="unwatch">Remove from watchlist</button>` : s.source === "watch" ? "" : `<button data-detail="watch">Pin to watchlist</button>`;
    return `<div class="dhead"><div><span class="dsym">${esc(s.symbol)}</span> <span class="badge big b-${t}">${esc(s.signal)}</span>
        <span class="small">as of ${esc(s.as_of)} NY · ${esc(sourceLabel(s))}</span></div>
        <div class="dact">${actions}${watchBtn}</div></div>
      <p class="dline t-${t}">${esc(s.headline)}</p>${pmLine(s)}
      ${s.note ? `<p class="dnote">Your note: ${esc(s.note)}</p>` : ""}
      <span class="tfseg" role="group" aria-label="Chart timeframe">${["5m", "15m"].map((x) =>
        `<button type="button" data-tf="${x}" class="${x === tf ? "on" : ""}" aria-pressed="${x === tf}">${x === "5m" ? "5 min" : "15 min"}</button>`).join("")}</span>
      <div class="chartwrap">${chart(v, width)}<div class="ctip" hidden></div></div>
      <div class="dgrid">${stats(s)}${checks(s)}</div>${hisBox(s)}${vixBox(s)}${tfPanel(s)}
      <p class="small legend"><i class="lg lg-band"></i>opening range <i class="lg lg-vwap"></i>VWAP <i class="lg lg-buy"></i>up bar / buying
        <i class="lg lg-sell"></i>down bar / selling ${v._neck != null ? `<i class="lg lg-vwap"></i>neckline (purple dashes)` : ""}${s.callout ? " · blue dots: their levels" : ""}. Signals are rules on delayed 5-min bars, not predictions.</p>`;
  }

  window.Board = {esc, tiles, vixChip, counts, detail, hover, view};
})();
