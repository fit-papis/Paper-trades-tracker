// Small helpers shared by the workspace's Results, trade drawer and Recap views.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const money = (v, d = 0) => v == null || !isFinite(v) ? "–" : (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(d);
  const px = (v) => v == null ? "–" : "$" + Number(v).toFixed(2);
  // a milestone is only shown once reached: 24.96 shows as 24.9, never 25 (same rule as tracker/pctfmt.py)
  const MARKS = [15, 25, 30, 50, 55, 80, 100];
  const honest = (v, d) => { const a = Math.abs(v), k = 10 ** d; let r = Math.floor(a * k + 0.5) / k;
    if (MARKS.some((m) => a < m && m <= r)) r = Math.floor(a * 10) / 10; return r; };
  const pct = (v, d = 0) => { if (v == null) return "–"; const r = honest(v, d);
    return (v > 0 && r ? "+" : v < 0 && r ? "−" : "") + (r === Math.round(r * 10 ** d) / 10 ** d ? r.toFixed(d) : r.toFixed(1)) + "%"; };
  const time12 = (hhmm) => {
    if (!hhmm) return "–";
    const [h, m] = hhmm.split(":").map(Number);
    return `${h > 12 ? h - 12 : h}:${String(m).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
  };

  /** The option's path at the bid as a small line: green above the entry, red below, dotted entry line, peak dot. */
  function spark(values, entry, w = 120, h = 28) {
    if (!values || values.length < 2 || !entry) return `<span class="small">no path</span>`;
    const lo = Math.min(entry, ...values), hi = Math.max(entry, ...values), span = hi - lo || 1;
    const X = (k) => (k / (values.length - 1) * (w - 4) + 2).toFixed(1), Y = (v) => (h - 3 - (v - lo) / span * (h - 6)).toFixed(1);
    const pts = values.map((v, k) => `${X(k)},${Y(v)}`).join(" ");
    const top = values.indexOf(Math.max(...values));
    const up = values[values.length - 1] >= entry;
    return `<svg class="spk" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">` +
      `<line x1="2" x2="${w - 2}" y1="${Y(entry)}" y2="${Y(entry)}" class="spk-e"/>` +
      `<polyline points="${pts}" class="spk-l ${up ? "up" : "down"}"/>` +
      `<circle cx="${X(top)}" cy="${Y(values[top])}" r="2.6" class="spk-p"/></svg>`;
  }
  /** One dot per sell-ladder step, filled when the trade reached it. */
  function dots(o, steps) {
    if (!o) return "";
    return `<span class="sdots" aria-label="Steps reached: ${o.best_step ? "+" + o.best_step + "%" : "none"}">` +
      steps.map((s) => `<i class="${o.best_step != null && o.best_step >= s ? "on" : ""}" title="+${s}%"></i>`).join("") + `</span>`;
  }

  const STYLES = `
.spk{display:block}.spk-e{stroke:var(--mid);stroke-dasharray:2 3;stroke-width:1}
.spk-l{fill:none;stroke-width:1.6}.spk-l.up{stroke:var(--buy)}.spk-l.down{stroke:var(--sell)}.spk-p{fill:var(--ink)}
.sdots{display:inline-flex;gap:3px;vertical-align:middle}.sdots i{width:7px;height:7px;border-radius:50%;border:1.5px solid var(--mid)}
.sdots i.on{background:var(--buy);border-color:var(--buy)}
.tbl{width:100%;border-collapse:collapse;font-size:13px}
.tbl th{text-align:left;font-weight:600;font-size:12px;color:var(--muted);padding:8px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
.tbl td{padding:8px 8px;border-bottom:1px solid var(--line);vertical-align:middle}
.tbl tr:last-child td{border-bottom:none}.tbl .num{text-align:right;font-variant-numeric:tabular-nums}
.tbl tbody tr.click{cursor:pointer}.tbl tbody tr.click:hover{background:var(--soft)}
.tbl tbody tr.click:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.scroller{overflow-x:auto}
.empty{padding:18px;border:1px dashed var(--line);border-radius:16px;color:var(--muted);font-size:13.5px}
.empty b{color:var(--ink)}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  // Display choices for this browser only (nothing is sent to the tracker): calm motion and local time.
  const DISPLAY_KEY = "tt-display";
  function display() {
    try { return {calm: false, localTime: false, ...JSON.parse(localStorage.getItem(DISPLAY_KEY) || "{}")}; } catch (e) { return {calm: false, localTime: false}; }
  }
  function setDisplay(next) {
    const d = {...display(), ...next};
    try { localStorage.setItem(DISPLAY_KEY, JSON.stringify(d)); } catch (e) { /* private window: applies until reload */ }
    applyDisplay(d);
    return d;
  }
  function applyDisplay(d) { document.documentElement.dataset.motion = d.calm ? "calm" : ""; }
  const calmCss = document.createElement("style");
  calmCss.textContent = `html[data-motion="calm"] *,html[data-motion="calm"] *::before,html[data-motion="calm"] *::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}`;
  document.head.appendChild(calmCss);
  applyDisplay(display());

  // One live connection (Server-Sent Events). Retries at 2, 5, 15, 30, then every 60 s; after two failures in a row
  // the page goes back to checking on its timers until the connection comes back.
  const BACKOFF_MS = [2000, 5000, 15000, 30000, 60000];
  const STALL_MS = 40000;   // the server pings every 15 s; this long with nothing means the line is dead
  function streamPlan(failures) {
    return {delay: BACKOFF_MS[Math.min(Math.max(failures, 1), BACKOFF_MS.length) - 1], poll: failures >= 2};
  }
  function stream(url, topics, onData, onState) {
    let es = null, failures = 0, last = "", retry = null, seen = 0, watch = null, stopped = true;
    const fail = () => {
      if (es) { es.close(); es = null; }
      failures += 1;
      const plan = streamPlan(failures);
      onState(plan.poll ? "polling" : "reconnecting");
      clearTimeout(retry);
      retry = setTimeout(open, plan.delay);
    };
    function open() {
      if (stopped || es) return;
      es = new EventSource(url + "?topics=" + topics.join(",") + (last ? "&last=" + encodeURIComponent(last) : ""));
      seen = Date.now();
      es.onopen = () => { failures = 0; seen = Date.now(); onState("live"); };
      es.onerror = fail;
      es.addEventListener("ping", () => { seen = Date.now(); });
      topics.forEach((t) => es.addEventListener(t, (e) => {
        seen = Date.now();
        if (e.lastEventId) last = e.lastEventId;
        let msg;
        try { msg = JSON.parse(e.data); } catch (err) { return; }
        onData(t, msg.data, msg.op);
      }));
    }
    return {
      start() {
        if (!stopped) return;
        stopped = false;
        open();
        watch = setInterval(() => { if (es && Date.now() - seen > STALL_MS) fail(); }, 5000);
      },
      stop() {
        stopped = true;
        clearTimeout(retry); clearInterval(watch);
        if (es) { es.close(); es = null; }
      },
    };
  }

  // "TSLA 400C 12/24" (from the Desk) reads like typed trades: "TSLA 400C · Dec 24"
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const niceLabel = (l) => String(l || "").replace(/\s(\d{1,2})\/(\d{1,2})$/, (m, mo, d) => MON[+mo - 1] ? ` · ${MON[+mo - 1]} ${+d}` : m);

  /**
   * How many contracts fit your rules at an option price (per share): the most whose total cost stays within
   * max_order and whose loss at the stop (stop_pct off the price) stays within max_loss. A max_loss of 0 or null
   * means no dollar cap on the loss. Worked in whole cents so $0.07 with a $700 cap is 100, not 99.
   * Returns {qty, cost, loss, each, lossEach, limit: "cost" | "loss" | null, broken: [...]} or {error}.
   */
  // Mirrors options.py (premium_exits + the card's qty) step for step, floats included, so the box and the card's
  // own count always agree: the price rounds to the option tick, the stop rounds to the tick, a penny option's stop
  // sits one cent under the entry. tests/test_ws_pure.py checks every price from $0.01 to $15 against the Python.
  const pyRound = (x) => { const r = Math.round(x); return Math.abs(x % 1) === 0.5 && r % 2 ? r - 1 : r; };   // Python round(): halves to even
  const round2 = (x) => Number(x.toFixed(2));
  const tick = (v) => { const step = v >= 3 ? 0.05 : 0.01; return round2(pyRound(v / step) * step); };
  function sizeFor(price, limits) {
    const p = Number(String(price == null ? "" : price).trim().replace(/^\$/, ""));
    if (!isFinite(p) || p <= 0) return {error: "Enter the option price per share, like 1.25."};
    if (p > 10000) return {error: "That price looks too high."};
    const L = limits || {}, stop = Number(L.stop_pct), maxOrder = Number(L.max_order), maxLoss = Number(L.max_loss);
    if (!(maxOrder > 0) || !(stop > 0 && stop < 100)) return {error: "Your max a trade or stop isn't set."};
    const limit = tick(p);
    if (!(limit > 0)) return {error: "Enter the option price per share, like 1.25."};
    let stopPx = tick(limit * (1 - stop / 100));
    if (stopPx >= limit) stopPx = round2(limit - 0.01);
    const each = round2(limit * 100), lossEach = round2((limit - stopPx) * 100);
    const byLoss = maxLoss > 0 && lossEach > 0 ? Math.floor((maxLoss + 0.005) / lossEach) : Infinity;
    const byCost = each > 0 ? Math.floor((maxOrder + 0.005) / each) : 0;
    const qty = Math.max(0, Math.min(byCost, byLoss));
    const broken = [];
    if (byCost < 1) broken.push("cost");
    if (byLoss < 1) broken.push("loss");
    return {qty, price: limit, stopPx, each, lossEach, cost: round2(qty * each), loss: round2(qty * lossEach),
      limit: byCost === byLoss ? "both" : byCost < byLoss ? "cost" : "loss", broken};
  }

  // Your grade read as the review's "Followed my plan?"
  const PLAN_WORD = {A: "yes", B: "partly", C: "no"};
  const planWord = (g) => PLAN_WORD[g] || "";

  // ---------------------------------------------------------------- CSV (journal download)
  const PLAIN_NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)$/;
  /** One CSV cell. A text cell a spreadsheet could run as a formula (starts with = + - @, also after spaces, or a tab or CR) gets a leading
   *  single quote; plain numbers (like -12.5) are left as numbers. Quoted when it holds a comma, quote or line break. */
  function csvCell(v) {
    if (v == null || (typeof v === "number" && !isFinite(v))) return "";
    let s = String(v);
    if (!(typeof v === "number" || PLAIN_NUMBER.test(s)) && /^[\t\r]|^\s*[=+\-@]/.test(s)) s = "'" + s;
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }
  const JOURNAL_COLUMNS = ["date", "time", "symbol", "contract", "side", "qty", "entry", "exit", "pnl", "pct_move",
    "source", "grade", "followed_plan", "went_right", "would_change", "note"];
  /** The journal rows (as /api/journal sends them, in the order shown) as CSV text, header first, CRLF lines. */
  function journalCsv(rows) {
    const line = (t) => [t.date, t.time, t.symbol, t.kind === "option" ? niceLabel(t.label) : "", t.kind === "option" ? t.side : "stock",
      t.qty, t.entry, t.exit, t.pnl, t.since_taken_pct, t.source, t.grade, planWord(t.grade), t.went_right, t.would_change, t.why];
    return [JOURNAL_COLUMNS].concat((rows || []).map(line)).map((r) => r.map(csvCell).join(",")).join("\r\n") + "\r\n";
  }
  /** Save text as a file from the browser (nothing leaves your Mac). */
  function download(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], {type: type || "text/csv"}));
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  window.WsUtil = {esc, money, px, pct, time12, spark, dots, display, setDisplay, stream, streamPlan, niceLabel, sizeFor, planWord,
    csvCell, journalCsv, download};
})();
