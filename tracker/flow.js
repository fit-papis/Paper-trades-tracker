// Options flow page: premium going into calls and puts by strike, for the tickers you track.
// Reads /api/flow (tracker/flow.py); adds and removes tickers with POST /api/flow. Everything shown is escaped.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const REFRESH_MS = 10000;
  const WINDOW_LABELS = {1: "1m", 3: "3m", 5: "5m", 15: "15m", 30: "30m", 60: "1h", 0: "Day"};
  const WINDOW_WORDS = {1: "the last minute", 3: "the last 3 minutes", 5: "the last 5 minutes", 15: "the last 15 minutes",
    30: "the last 30 minutes", 60: "the last hour", 0: "all day so far"};
  const STORE_KEY = "flow.view";
  const CHART = {w: 720, h: 170, left: 8, right: 64, top: 12, bottom: 20};

  const style = document.createElement("style");
  style.textContent = `
.fl{display:flex;flex-direction:column;gap:12px}
.fl-box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.fl-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.fl-list{display:flex;flex-direction:column;gap:10px}
.fl-listhead{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.fl-listhead b{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.fl-chips{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.fl-pill{display:inline-flex;align-items:stretch;border:1px solid var(--line);border-radius:999px;overflow:hidden;background:var(--card)}
.fl-pill:has([aria-pressed="true"]){background:var(--accent);border-color:var(--accent)}
.fl-chip{border:none;border-radius:0;background:none;padding:5px 4px 5px 13px;font-weight:650}
.fl-auto{border-style:dashed}.fl-chip small{display:inline;margin-left:6px;font-weight:400;font-size:11.5px;color:var(--muted)}
.fl-chip[aria-pressed="true"],.fl-pill:has([aria-pressed="true"]) .fl-chip-x{color:var(--accent-ink)}
.fl-chip-x{border:none;border-radius:0;background:none;padding:5px 11px 5px 7px;color:var(--muted);font-size:15px;line-height:1}
.fl-chip-x:hover:not(:disabled){color:var(--sell);border:none}
.fl-add{display:flex;gap:6px;width:min(440px,100%)}.fl-add input{flex:1;text-transform:uppercase}
.fl-add input::placeholder{text-transform:none}
.fl-sugg{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12.5px;color:var(--muted)}
.fl-sugg button{border-style:dashed;border-radius:999px;padding:3px 10px;font-size:12.5px;font-weight:600}
.fl-sugg .fl-all{border-style:solid}
.fl-said{font-size:12.5px;color:var(--muted);margin:0;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.fl-said b{color:var(--ink)}.fl-said.bad{color:var(--warn)}
.fl-seg{display:inline-flex;border:1px solid var(--line);border-radius:9px;overflow:hidden}
.fl-seg button{border:none;border-radius:0;padding:5px 10px;font-size:13px;background:none}
.fl-seg button[aria-pressed="true"]{background:var(--accent);color:var(--accent-ink);font-weight:650}
.fl-lbl{font-size:12.5px;color:var(--muted)}
.fl-strikes{width:64px}
.fl-live{display:inline-flex;align-items:center;gap:6px;font-weight:650}
.fl-live i{width:8px;height:8px;border-radius:50%;background:var(--muted)}
.fl-live.on i{background:var(--buy)}
.fl-live[aria-pressed="true"]{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.fl-hist{flex:1 1 200px;display:flex;gap:8px;align-items:center}.fl-hist input[type=range]{flex:1;padding:0}
.fl-meta{font-size:12.5px;color:var(--muted);display:flex;flex-wrap:wrap;gap:4px 16px;align-items:center}
.fl-meta b{color:var(--ink);font-variant-numeric:tabular-nums}
.fl-tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.fl-tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.fl-tile span{display:block;font-size:11.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.fl-tile b{font-size:24px;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.fl-tile small{display:block;font-size:11.5px;color:var(--muted)}
.fl-up{color:var(--buy)}.fl-down{color:var(--sell)}.fl-flat{color:var(--muted)}
.fl-legend{display:flex;justify-content:center;gap:14px;align-items:center;font-size:12.5px;color:var(--muted);flex-wrap:wrap}
.fl-legend b{color:var(--ink)}
.fl-sw{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.fl-sw.buy,.fl-bar .buy{background:var(--buy)}.fl-sw.sell,.fl-bar .sell{background:var(--sell)}
.fl-ladder{display:grid;grid-template-columns:minmax(0,1fr) auto auto auto minmax(0,1fr);gap:0 10px;align-items:center}
.fl-ladder>div{padding:5px 0;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums;min-height:32px;display:flex;align-items:center}
.fl-bar{height:18px;display:flex;border-radius:3px;overflow:hidden;min-width:0}
.fl-barcell.call{justify-content:flex-end}
.fl-amt{font-weight:650;font-size:13.5px}.fl-amt.call{justify-content:flex-end}
.fl-strike{justify-content:center;font-weight:750;font-size:15px;background:var(--bg);padding:5px 10px!important}
.fl-spot{grid-column:1/-1;justify-content:center;font-size:11.5px;color:var(--accent);font-weight:650;min-height:0!important;padding:2px 0!important;background:var(--soft)}
.fl-chart{display:block;width:100%;height:auto}
.fl-chart .zero{stroke:var(--line)}.fl-chart .call{fill:none;stroke:var(--accent);stroke-width:2}
.fl-chart .put{fill:none;stroke:var(--put);stroke-width:2}
.fl-chart text{font-size:11px;fill:var(--muted)}.fl-chart .tc{fill:var(--accent);font-weight:650}.fl-chart .tp{fill:var(--put);font-weight:650}
.fl h3{font-size:12px;text-transform:uppercase;letter-spacing:.05em;margin:0 0 8px;color:var(--muted)}
.fl-note{font-size:12.5px;color:var(--muted);margin:0}.fl-note b{color:var(--ink)}
.fl-cov{font-size:12.5px;color:var(--muted);display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;margin:0}.fl-cov b{color:var(--ink)}
.fl-cov .ok{color:var(--buy)}.fl-cov .part{color:var(--warn)}
@media (max-width:520px){.fl-chart text{display:none}}.fl-warn{color:var(--warn);font-size:13px;margin:0}
.fl-empty{color:var(--muted);text-align:center;padding:26px 8px}
.fl-basis{font-size:12.5px;color:var(--muted);margin:0 0 6px}.fl-basis b{color:var(--ink);font-weight:600}
.fl-nhead{display:flex;align-items:center;gap:12px}.fl-nhead h3{margin:0}.fl-chk{margin-left:auto;font-size:12.5px;display:flex;gap:6px;align-items:center}
.fl-ngrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}@media (max-width:760px){.fl-ngrid{grid-template-columns:1fr}}
.fl-names{width:100%;border-collapse:collapse;font-size:13px}.fl-names th{text-align:left;color:var(--muted);font-weight:600;font-size:12px;padding:0 6px 6px 0}
.fl-names td{border-top:1px solid var(--line);padding:6px 6px 6px 0;font-variant-numeric:tabular-nums}
.fl-link{border:none;background:none;padding:0;color:var(--ink);font-weight:600;text-decoration:underline;cursor:pointer}
.fl-onb{color:var(--muted);font-size:11px}
.fl-x{border:none;background:none;color:var(--muted);padding:2px 6px;font-size:12.5px;text-decoration:underline}
@media (max-width:520px){.fl-tile b{font-size:20px}.fl-ladder{gap:0 6px}.fl-amt{font-size:12px}.fl-strike{font-size:13px;padding:5px 6px!important}}`;
  document.head.appendChild(style);

  function money(v) {
    const a = Math.abs(v), sign = v < 0 ? "−" : "";
    if (a >= 1e6) return sign + "$" + (a / 1e6).toFixed(2) + "M";
    if (a >= 1e4) return sign + "$" + (a / 1e3).toFixed(1) + "K";
    return sign + "$" + Math.round(a).toLocaleString("en-US");
  }
  const tone = (v) => v > 0 ? "fl-up" : v < 0 ? "fl-down" : "fl-flat";
  function clock(hms) {
    if (!hms) return "–";
    const [h, m, s] = hms.split(":").map(Number);
    return `${h % 12 || 12}:${String(m).padStart(2, "0")}:${String(s || 0).padStart(2, "0")} ${h < 12 ? "AM" : "PM"} ET`;
  }
  const expDate = (unix) => new Date(unix * 1000).toISOString().slice(0, 10);
  const todayNY = () => new Intl.DateTimeFormat("en-CA", {timeZone: "America/New_York"}).format(new Date());
  /** Quick expiry picks: the first expiration at least n calendar days out (0 = the nearest one, which is the default). */
  function expOut(stamps, n) {
    const t0 = Date.parse(todayNY() + "T00:00:00Z");
    const later = (stamps || []).filter((x) => Date.parse(expDate(x) + "T00:00:00Z") >= t0).sort((a, b) => a - b);
    if (!later.length) return null;
    if (!n) return later[0];
    return later.find((x) => (Date.parse(expDate(x) + "T00:00:00Z") - t0) / 864e5 >= n) || later[later.length - 1];
  }

  function namesTable(n, boardOnly, known, basis) {
    if (!n || !n.count) return "";
    const pick = (rs) => boardOnly ? rs.filter((r) => r.board) : rs;
    const row = (r) => `<tr><td>${known.has(r.symbol) ? `<button class="fl-link" data-sym="${esc(r.symbol)}">${esc(r.symbol)}</button>` : esc(r.symbol)}${r.board ? ' <small class="fl-onb">board</small>' : ""}</td>` +
      `<td class="${tone(r.lean)}">${money(r.lean)}</td><td>${money(r.call_net)}</td><td>${money(r.put_net)}</td><td>${r.reads}</td></tr>`;
    const side = (title, x) => {
      const rs = pick(x.rows);
      const foot = boardOnly ? "" : x.share_pct != null ? `<p class="fl-note">Top ${x.rows.length} · ${x.share_pct}% of all lean${x.more ? ` · +${x.more} more · ${money(x.more_lean)}` : ""}</p>` : "";
      return `<div><h3>${title}</h3>${rs.length ? `<table class="fl-names"><thead><tr><th>Ticker</th><th>Lean</th><th>Calls net</th><th>Puts net</th><th>Reads</th></tr></thead><tbody>${rs.map(row).join("")}</tbody></table>` : `<p class="fl-note">${boardOnly ? "None on your board." : "None."}</p>`}${foot}</div>`;
    };
    return `<div class="fl-box"><div class="fl-nhead"><h3>Names today</h3><label class="fl-chk"><input type="checkbox" id="flBoard" ${boardOnly ? "checked" : ""}> Only my board</label></div>
      <p class="fl-basis">${esc(basis ? basis.names : "")}</p>
      <div class="fl-ngrid">${side("Bullish names", n.bullish)}${side("Bearish names", n.bearish)}</div>
      <p class="fl-note">${esc(n.rule)} Each read is one row per contract per minute from the option chain, so trades aren't grouped into fills.</p></div>`;
  }

  function load() {
    try { return JSON.parse(localStorage.getItem(STORE_KEY)) || {}; } catch (e) { return {}; }
  }
  function save(view) {
    try { localStorage.setItem(STORE_KEY, JSON.stringify({symbol: view.symbol, window: view.window, strikes: view.strikes})); } catch (e) { /* private window: the page still works */ }
  }

  function tiles(v) {
    const t = v.totals, ratio = (x) => x.ratio == null ? "–" : x.ratio.toFixed(2);
    const tile = (label, value, cls, hint) => `<div class="fl-tile"><span>${label}</span><b class="${cls}">${value}</b><small>${hint}</small></div>`;
    const rt = (x) => x.ratio == null ? "fl-flat" : x.ratio >= 1 ? "fl-up" : "fl-down";
    return tile("Call ratio", ratio(t.call), rt(t.call), "bought ÷ sold") + tile("Put ratio", ratio(t.put), rt(t.put), "bought ÷ sold")
      + tile("Call premium", money(t.call.net), tone(t.call.net), `${money(t.call.buy)} bought − ${money(t.call.sell)} sold`)
      + tile("Put premium", money(t.put.net), tone(t.put.net), `${money(t.put.buy)} bought − ${money(t.put.sell)} sold`);
  }

  function ladder(v) {
    if (!v.rows.length) return '<p class="fl-empty">No trades recorded in this window.</p>';
    const top = Math.max(1, ...v.rows.map((r) => Math.max(r.call[0] + r.call[1], r.put[0] + r.put[1])));
    const bar = ([buy, sell], side) => {
      const seg = (cls, amt) => amt ? `<i class="${cls}" style="width:${(amt / top * 100).toFixed(2)}%"></i>` : "";
      const inner = side === "call" ? seg("sell", sell) + seg("buy", buy) : seg("buy", buy) + seg("sell", sell);
      return `<div class="fl-barcell ${side}"><div class="fl-bar" style="width:100%;justify-content:${side === "call" ? "flex-end" : "flex-start"}" title="${money(buy)} bought, ${money(sell)} sold">${inner}</div></div>`;
    };
    const amt = ([buy, sell], side) => `<div class="fl-amt ${side} ${buy + sell ? tone(buy - sell || 1) : "fl-flat"}">${money(buy + sell)}</div>`;
    let out = "", marked = false;
    for (const r of v.rows) {
      if (!marked && v.spot != null && r.strike <= v.spot) {
        out += `<div class="fl-spot">${esc(v.symbol)} at $${Number(v.spot).toFixed(2)}</div>`;
        marked = true;
      }
      out += bar(r.call, "call") + amt(r.call, "call") + `<div class="fl-strike">${esc(r.strike)}</div>` + amt(r.put, "put") + bar(r.put, "put");
    }
    return `<div class="fl-ladder">${out}</div>`;
  }

  function chart(series) {
    if (series.length < 2) return '<p class="fl-note">The running total draws here after a few minutes of trades.</p>';
    const {w, h, left, right, top, bottom} = CHART;
    const all = series.flatMap((p) => [p.call, p.put]).concat(0);
    const lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1;
    const x = (i) => left + i / (series.length - 1) * (w - left - right);
    const y = (val) => top + (hi - val) / span * (h - top - bottom);
    const path = (k) => series.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[k]).toFixed(1)}`).join("");
    const last = series[series.length - 1];
    let yc = y(last.call), yp = y(last.put);
    if (Math.abs(yc - yp) < 13) { const mid = (yc + yp) / 2, up = yc <= yp ? -7 : 7; yc = mid + up; yp = mid - up; }
    return `<svg class="fl-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="Running net premium for calls and puts today">
      <line class="zero" x1="${left}" x2="${w - right}" y1="${y(0)}" y2="${y(0)}"/>
      <path class="call" d="${path("call")}"/><path class="put" d="${path("put")}"/>
      <text class="tc" x="${w - right + 5}" y="${yc + 4}">${money(last.call)}</text><text class="tp" x="${w - right + 5}" y="${yp + 4}">${money(last.put)}</text>
      <text x="${left}" y="${h - 4}">${esc(clock(series[0].t).replace(/:\d\d /, " "))}</text>
      <text x="${w - right}" y="${h - 4}" text-anchor="end">${esc(clock(last.t).replace(/:\d\d /, " "))}</text></svg>
      <p class="fl-note"><span class="fl-sw" style="background:var(--accent)"></span>Calls <b>${money(last.call)}</b> <span class="fl-sw" style="background:var(--put);margin-left:10px"></span>Puts <b>${money(last.put)}</b>.
      Above the line: more bought than sold since tracking started today.</p>`;
  }

  function mount(root, token) {
    const view = {symbol: null, window: 3, strikes: 7, at: null, date: null, ...load()};
    let boardOnly = false;
    let data = null, timer = null, busy = false, notice = "", asked = 0, said = null;   // said: {text, bad, undo}

    root.innerHTML = `<div class="fl">
      <div class="fl-box" id="flSyms"></div>
      <div id="flBody"></div></div>`;
    const symsEl = root.querySelector("#flSyms"), bodyEl = root.querySelector("#flBody");

    async function read() {
      const q = new URLSearchParams({window: view.window, strikes: view.strikes});
      if (view.symbol) q.set("symbol", view.symbol);
      if (view.at) q.set("at", view.at);
      if (view.date) q.set("date", view.date);
      const res = await fetch("/api/flow?" + q);
      const body = await res.json();
      if (!res.ok && view.symbol && /not on your flow list/.test(body.error || "")) {   // removed in another tab
        view.symbol = null; view.at = null; view.date = null;
        return read();
      }
      if (!res.ok) throw new Error(body.error || "flow unavailable");
      return body;
    }

    async function refresh(keepNotice) {
      const mine = ++asked;
      let fresh = null, failed = "";
      try { fresh = await read(); } catch (e) { failed = "Couldn't read the flow: " + e.message; }
      if (mine !== asked) return;   // a newer request is on its way; don't draw this older answer over it
      if (fresh) { data = fresh; if (data.view) view.symbol = data.view.symbol; }
      if (failed || !keepNotice) notice = failed;
      save(view);
      draw();
      clearTimeout(timer);
      if (!view.at && !view.date) timer = setTimeout(refresh, REFRESH_MS);
    }

    async function change(op, symbol, extra) {
      if (busy) return;
      busy = true; draw();
      try {
        const res = await fetch("/api/flow", {method: "POST", headers: {"Content-Type": "application/json", "X-Token": token},
          body: JSON.stringify({op, symbol, ...extra})});
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || "that didn't work");
        if (op === "add") {
          said = addedSaid(body);
          if (body.added.length) view.symbol = body.added[0];
        }
        if (op === "remove") {
          said = {text: `Stopped tracking <b>${esc(symbol)}</b>. Its saved flow stays on disk.`, undo: symbol};
          if (view.symbol === symbol) view.symbol = null;
        }
        view.at = null; view.date = null;
        notice = "";
      } catch (e) {
        said = {text: esc(e.message), bad: true};
      }
      busy = false;
      await refresh(true);
    }

    function addedSaid(body) {
      const parts = [];
      if (body.added.length) parts.push(`Added <b>${body.added.map(esc).join(", ")}</b>.`);
      const why = {};
      body.skipped.forEach((k) => { (why[k.why] = why[k.why] || []).push(k.symbol); });
      Object.entries(why).forEach(([w, syms]) => parts.push(`Skipped ${syms.map(esc).join(", ")} (${esc(w)}).`));
      return {text: parts.join(" ") || "Nothing to add.", bad: !body.added.length};
    }

    function drawSymbols() {
      const typed = (symsEl.querySelector("input") || {}).value || "";
      const items = (data && data.symbols) || [], max = (data && data.max_symbols) || 12;
      const full = items.length >= max, room = max - items.length;
      const sugg = ((data && data.suggest) || []);
      const chips = items.map((i) => `<span class="fl-pill"><button class="fl-chip" data-sym="${esc(i.symbol)}" aria-pressed="${i.symbol === view.symbol}">${esc(i.symbol)}</button>`
        + `<button class="fl-chip-x" data-remove="${esc(i.symbol)}" aria-label="Stop tracking ${esc(i.symbol)}" title="Stop tracking ${esc(i.symbol)}" ${busy ? "disabled" : ""}>×</button></span>`).join("");
      const suggRow = sugg.length && !full ? `<div class="fl-sugg"><span>From your watchlist:</span>${sugg.map((x) =>
          `<button data-add="${esc(x)}" ${busy ? "disabled" : ""} title="Track ${esc(x)}">+ ${esc(x)}</button>`).join("")}
          ${sugg.length > 1 ? `<button class="fl-all" data-add="${esc(sugg.slice(0, room).join(" "))}" ${busy ? "disabled" : ""}>Add ${sugg.length > room ? room : "all " + sugg.length}</button>` : ""}</div>` : "";
      const saidRow = said ? `<p class="fl-said ${said.bad ? "bad" : ""}" role="status"><span>${said.text}</span>
          ${said.undo ? `<button class="fl-x" data-add="${esc(said.undo)}">Undo</button>` : ""}</p>` : "";
      const SRC = {index: "index fund", held: "you hold it", plan: "today's plan", focus: "morning focus", watch: "watchlist", callout: "callout"};
      const auto = (data && data.auto) || [], skippedAuto = (data && data.auto_skipped) || [];
      const autoChips = auto.map((i) => `<span class="fl-pill fl-auto"><button class="fl-chip" data-sym="${esc(i.symbol)}" aria-pressed="${i.symbol === view.symbol}" title="Read automatically: ${esc(SRC[i.source] || i.source)}">${esc(i.symbol)}<small>${esc(SRC[i.source] || i.source)}</small></button>`
        + `<button class="fl-chip-x" data-remove="${esc(i.symbol)}" aria-label="Stop reading ${esc(i.symbol)}" title="Stop reading ${esc(i.symbol)} (it won't come back unless you add it)" ${busy ? "disabled" : ""}>×</button></span>`).join("");
      const autoRow = auto.length || skippedAuto.length ? `<div class="fl-listhead"><b>Also read automatically</b><span class="fl-lbl">Index funds and your board, up to ${(data && data.auto_max) || 12} tickers in all.</span></div>
        <div class="fl-chips">${autoChips}</div>${skippedAuto.length ? `<p class="fl-lbl">Not read: ${skippedAuto.map((x) => esc(x.symbol)).join(", ")} (${esc(skippedAuto[0].why)}).</p>` : ""}` : "";
      symsEl.innerHTML = `<div class="fl-list">
        <div class="fl-listhead"><b>Tracking ${items.length} of ${max}</b><span class="fl-lbl">Click a ticker to view it, × to stop tracking it.</span></div>
        <div class="fl-chips">${chips || `<span class="fl-lbl">No tickers yet.</span>`}</div>${autoRow}
        <form class="fl-add"><input name="symbol" placeholder="${full ? "List full: remove one with ×" : "Add tickers, e.g. NVDA, TSLA, SPY"}" maxlength="200"
            aria-label="Tickers to track, separated by commas or spaces" autocomplete="off" value="${esc(typed)}" ${full ? "disabled" : ""}>
          <button ${busy || full ? "disabled" : ""}>Add</button></form>
        ${suggRow}${saidRow}</div>`;
    }

    function drawBody() {
      const warn = notice ? `<p class="fl-warn">${esc(notice)}</p>` : "";
      if (!data || !data.view) {
        bodyEl.innerHTML = warn + `<div class="fl-box fl-empty"><b>Add a ticker to start.</b><br>Type one or several above (NVDA, TSLA, SPY) and press Add, or pick from your watchlist.
          While this app is open it reads that ticker's calls and puts every minute from 9:30 AM to 4:20 PM New York time.</div>`;
        return;
      }
      const v = data.view, err = (data.errors || {})[v.symbol];
      const errLine = err ? `<p class="fl-warn">Last read of ${esc(v.symbol)} failed: ${esc(err)}. It retries every minute.</p>` : "";
      if (!v.date) {
        bodyEl.innerHTML = warn + errLine + `<div class="fl-box fl-empty"><b>Nothing recorded for ${esc(v.symbol)} yet.</b><br>
          ${data.market_open ? "The first numbers appear within a minute." : "The market is closed. Tracking starts by itself at 9:30 AM New York time if this app is open."}
          <br><button class="fl-x" data-remove="${esc(v.symbol)}">Stop tracking ${esc(v.symbol)}</button></div>`;
        return;
      }
      const live = !view.at && !view.date, today = v.date === v.dates[0];
      const idx = view.at ? Math.max(0, v.times.indexOf(v.updated)) : v.times.length - 1;
      const exps = (v.expirations || []).map((x) => `<option value="${x}" ${x === v.expiry ? "selected" : ""}>${expDate(x)}</option>`).join("");
      bodyEl.innerHTML = warn + errLine + `<div class="fl" style="margin-top:12px">
        <div class="fl-box fl-row">
          <div class="fl-seg" role="group" aria-label="Time window">${data.windows.map((w) =>
            `<button data-window="${w}" aria-pressed="${w === view.window}">${WINDOW_LABELS[w]}</button>`).join("")}</div>
          <label class="fl-lbl">Strikes <input class="fl-strikes" id="flStrikes" type="number" min="1" max="30" value="${view.strikes}"></label>
          <button class="fl-live ${live && data.market_open && today ? "on" : ""}" id="flLive" aria-pressed="${live}"><i></i>Live</button>
          <div class="fl-hist"><span class="fl-lbl">History</span>
            <select id="flDate" aria-label="Day">${v.dates.map((d) => `<option ${d === v.date ? "selected" : ""}>${d}</option>`).join("")}</select>
            <input id="flTime" type="range" min="0" max="${Math.max(0, v.times.length - 1)}" value="${idx}" aria-label="Time of day" ${v.times.length < 2 ? "disabled" : ""}></div>
        </div>
        <div class="fl-meta"><span>Exp: ${exps ? `<select id="flExp" aria-label="Expiration">${exps}</select>` : `<b>${v.expiry ? expDate(v.expiry) : "–"}</b>`}</span>
          ${exps ? `<span class="fl-seg fl-out" role="group" aria-label="Jump to an expiration">${[[0, "Nearest"], [3, "3d+"], [7, "7d+"]].map(([n, t]) =>
            `<button data-fexp="${n}" aria-pressed="${expOut(v.expirations, n) === v.expiry}">${t}</button>`).join("")}</span>` : ""}
          <span>Updated: <b>${esc(clock(v.updated))}</b></span><span>Showing: <b>${WINDOW_WORDS[view.window]}</b></span><span>Tracking since: <b>${esc(clock(v.since))}</b></span>
          <span>Data: <b>Yahoo, ~15 min behind</b></span>
          <button class="fl-x" data-remove="${esc(v.symbol)}">Stop tracking ${esc(v.symbol)}</button></div>
        ${coverage(v)}
        ${v.basis ? `<p class="fl-basis">Totals: <b>${esc(v.basis.tiles)}</b></p>` : ""}
        <div class="fl-tiles">${tiles(v)}</div>
        <div class="fl-legend"><span><i class="fl-sw buy"></i>Buy</span><b>CALLS ← → PUTS</b><span><i class="fl-sw sell"></i>Sell</span></div>
        <div class="fl-box">${ladder(v)}</div>
        <div class="fl-box"><h3>Running net premium today</h3>${v.basis ? `<p class="fl-basis">${esc(v.basis.chart)}</p>` : ""}${chart(v.series)}
          ${v.coverage_line ? `<p class="fl-note">${esc(v.coverage_line)}</p>` : ""}</div>
        ${namesTable(data.names, boardOnly, new Set([...(data.symbols || []), ...(data.auto || [])].map((i) => i.symbol)), v.basis)}
        <p class="fl-note">Yahoo's free option data runs about 15 minutes behind, so "Updated" is the time of the newest trade it has shown.
          Buy means the trade printed near the ask, sell near the bid; that split is an estimate from quotes, not the exchange tape.
          Totals run from when tracking started that day (${esc(clock(v.since))}); keep the app open from 9:30 to catch the open.
          Read-only: nothing here places orders.</p></div>`;
    }

    function coverage(v) {
      const a = v.audit;
      if (!a || a.state === "none") return "";
      const c = a.counts || {}, n = c.traded || 0;
      const quoted = n ? Math.round((c.by_quote || 0) / n * 100) : null;
      const guessed = (c.no_quote || 0) + (c.crossed || 0);
      const gaps = (a.gaps || []).map((g) => `${esc(g[0])}–${esc(g[1])}`).join(", ");
      const f = v.freshness || {};
      return `<p class="fl-cov" title="${esc(a.reason || "")}"><span>Coverage: <b class="${a.state === "complete" ? "ok" : "part"}">${esc(a.state)}</b></span>` +
        `<span>Read ${esc(a.from)}–${esc(a.to)}</span>${gaps ? `<span>Gaps: <b>${gaps}</b></span>` : ""}` +
        (a.polls_failed ? `<span>${a.polls_failed} failed read${a.polls_failed > 1 ? "s" : ""}</span>` : "") +
        (a.resets ? `<span>Totals restarted ${a.resets}×</span>` : "") +
        (quoted != null ? `<span>Side from quotes: <b>${quoted}%</b> of ${n} rows${guessed ? ` · ${guessed} by price change` : ""}${c.wide ? ` · ${c.wide} wide spread` : ""}</span>` : "") +
        (f.state && f.state !== "fresh" && f.reason ? `<span>${esc(f.reason)}</span>` : "") +
        `<span>Rules: ${esc(a.policy || "")}</span></p>`;
    }

    function draw() {
      const typing = document.activeElement, id = typing && typing.id;
      const inBox = typing && symsEl.contains(typing) && typing.tagName === "INPUT";
      if (inBox && typing.value && !busy) {   // mid-typing: only move the highlight
        symsEl.querySelectorAll("[data-sym]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.sym === view.symbol));
      } else {
        drawSymbols();
        const box = symsEl.querySelector("input");
        if (inBox && box && !box.disabled) box.focus();   // keep the cursor there to add more
      }
      if (id !== "flStrikes") drawBody();   // don't pull the box out from under someone typing a number
    }

    symsEl.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const input = symsEl.querySelector("input"), value = input.value.trim();
      if (!value) return;
      input.value = "";
      change("add", value);
    });
    root.addEventListener("click", (ev) => {
      const el = ev.target.closest("[data-sym],[data-window],[data-remove],[data-add],[data-fexp],#flLive");
      if (!el) return;
      if (el.dataset.fexp != null) {
        const v = data && data.view, n = Number(el.dataset.fexp), x = v && expOut(v.expirations, n);
        if (!x || x === v.expiry) return;
        return void change("expiry", v.symbol, {expiry: n ? x : null});   // "Nearest" goes back to following the nearest one
      }
      if (el.dataset.add) return void change("add", el.dataset.add);
      if (el.dataset.sym) { view.symbol = el.dataset.sym; view.at = null; view.date = null; }
      else if (el.dataset.window != null) view.window = Number(el.dataset.window);
      else if (el.dataset.remove) return void change("remove", el.dataset.remove);
      else { view.at = null; view.date = null; }
      refresh();
    });
    root.addEventListener("change", (ev) => {
      const el = ev.target, v = data && data.view;
      if (el.id === "flStrikes") view.strikes = Math.min(30, Math.max(1, Math.round(Number(el.value)) || 7));
      else if (el.id === "flDate") { view.date = el.value === v.dates[0] ? null : el.value; view.at = null; }
      else if (el.id === "flTime") { const i = Number(el.value); view.at = i >= v.times.length - 1 ? null : v.times[i]; }
      else if (el.id === "flExp") return void change("expiry", v.symbol, {expiry: Number(el.value)});
      else if (el.id === "flBoard") { boardOnly = el.checked; }
      else return;
      refresh();
    });

    refresh();
    return {refresh};
  }

  window.Flow = {mount};
})();
