// Morning brief view (for 9:00): today's guardrails and early-close flag, catalysts (next release, earnings on
// your board with the implied move), SPY / QQQ / IWM levels with the week's expected-move band, pre-market gaps
// on your board, and where each number came from. Data: /api/brief, /api/catalysts, /api/levels.
"use strict";
(function () {
  const {esc, money, px, time12} = window.WsUtil;
  const INDEXES = ["SPY", "QQQ", "IWM"];
  const nice = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", {timeZone: "UTC", weekday: "short", month: "short", day: "numeric"});
  const sgn = (v, d = 1) => v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const when = (n) => n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`;

  async function get(url) {
    try {
      const r = await fetch(url, {cache: "no-store"});
      const d = await r.json();
      return r.ok ? d : {error: d.error || "Unavailable."};
    } catch (e) { return {error: "Tracker not responding."}; }
  }
  const card = (title, meta, body) => `<section class="card"><div class="chead"><h2>${title}</h2><span class="spacer"></span><span class="meta">${meta}</span></div>${body}</section>`;
  const failed = (d) => `<p class="err">${esc(d.error)} <button class="btn" type="button" data-bretry>Retry</button></p>`;

  function rails(b, c) {
    if (b.error) return card("Today's rules", "", failed(b));
    const r = b.rules, early = c && !c.error && c.early_close;
    const ev = (b.events_today || []).map((e) => `<li><b>${esc(e.label)}</b>${e.impact && e.impact !== "market" ? ` <span class="small">· ${esc(e.impact)} impact</span>` : ""} <span class="meta">${esc(e.why || "")}</span></li>`).join("");
    return card("Today's rules", nice(b.date), (early ? `<p class="br-flag">⚑ ${esc(early)} · flat by ${esc(time12(r.flat_by))}</p>` : "") +
      `<div class="br-rules"><span><b>Entries</b> ${time12(r.entries[0])}–${time12(r.entries[1])} ET</span><span><b>Flat by</b> ${time12(r.flat_by)}</span>` +
      `<span><b>Max trades</b> ${r.max_trades ?? "–"}</span><span><b>Day loss lock</b> ${money(r.max_loss)}</span>` +
      `<span><b>Max a trade</b> ${money(r.max_option_order)} · ${money(r.max_option_loss)} loss</span>` +
      `<span><b>Stop</b> −${r.stop_pct}% · <b>first sell</b> +${r.take_profit_pct}%</span></div>` +
      (ev ? `<ul class="br-list">${ev}</ul>` : `<p class="meta">No scheduled releases today.</p>`));
  }

  function catalysts(c, b) {
    if (c.error) return card("Catalysts", "", failed(c));
    const rel = c.next_release;
    const relHtml = rel ? `<li><b>${esc(rel.label)}</b> · ${esc(nice(rel.date))} (${when(rel.days)})<br><span class="meta">${esc(rel.why || "")}</span></li>`
      : `<li class="meta">No high-impact release (Fed, CPI, jobs, PCE, GDP, PPI) in the next month on the calendar.</li>`;
    const imp = (e) => e.impact && e.impact !== "market" ? ` <span class="small">· ${esc(e.impact)} impact</span>` : "";
    const up = (b && !b.error ? b.upcoming : []).filter((e) => e.impact !== "high" && e.in_days > 0)
      .map((e) => `<li><b>${esc(e.label)}</b> · ${esc(nice(e.date))} (${when(e.in_days)})${imp(e)}</li>`).join("");
    const earn = c.earnings.length ? `<table class="tbl"><thead><tr><th>Stock</th><th>Reports</th><th class="num">Implied move</th><th>Range it implies</th></tr></thead><tbody>` +
      c.earnings.map((e) => `<tr><td><b>${esc(e.symbol)}</b></td><td>${esc(nice(e.date))} ${e.timing ? "· " + esc(e.timing) : e.estimate ? `<span class="small">· date estimated</span>` : ""}</td>` +
        (e.move ? `<td class="num">±${px(e.move.move)} (${e.move.pct}%)</td><td>${px(e.move.low)} – ${px(e.move.high)} <span class="small">by ${esc(nice(e.move.expiry))}</span></td>`
          : `<td class="num">–</td><td class="small">${esc(e.move_note || "Unavailable.")}</td>`) + `</tr>`).join("") + `</tbody></table>`
      : `<p class="meta">${c.checked.length ? `No earnings in the next 7 days for ${esc(c.checked.join(", "))}.` : (c.funds || []).length ? `Your board has only index funds (${esc(c.funds.join(", "))}), which don't report earnings. Stocks you add are checked here.` : "Your board is empty right now, so no stocks were checked for earnings."}</p>`;
    const miss = c.failed.length ? `<p class="meta">Couldn't read options for ${esc(c.failed.join(", "))}.</p>` : "";
    return card("Catalysts", "calendar + option chains", `<ul class="br-list">${relHtml}${up}</ul><h3 class="br-h3">Earnings on your board</h3>${earn}${miss}` +
      `<p class="meta">Implied move: the at-the-money straddle on the first expiry after the report.</p>`);
  }

  function levels(cards) {
    const rows = cards.map((k) => {
      if (k.error) return `<tr><td><b>${esc(k.symbol)}</b></td><td colspan="5" class="small">${esc(k.error)}</td></tr>`;
      const em = k.expected_move, f = k.freshness || {};
      return `<tr><td><b>${esc(k.symbol)}</b> <span class="small">${px(k.spot)}</span></td><td class="num">${px(k.flip)}</td><td class="num up">${px(k.call_wall)}</td>` +
        `<td class="num down">${px(k.put_wall)}</td><td>${em ? `${px(em.low)} – ${px(em.high)} <span class="small">±${em.pct}% by ${esc(nice(em.expiry))}</span>` : "–"}</td>` +
        `<td><i class="dot ${f.state === "fresh" ? "open" : f.state === "stale" ? "warn" : ""}"></i> <span class="small" title="${esc(f.reason || "")}">${esc(f.state || "unavailable")}${f.state !== "fresh" && f.reason ? " · " + esc(f.reason) : ""}</span></td></tr>`;
    }).join("");
    return card("Index levels", "estimated from open interest", `<div class="scroller"><table class="tbl"><thead><tr><th>Index</th><th class="num">Gamma flip</th>` +
      `<th class="num">Call wall</th><th class="num">Put wall</th><th>Week's expected move</th><th>Data</th></tr></thead><tbody>${rows}</tbody></table></div>`);
  }

  function gaps(b) {
    if (b.error) return card("Pre-market gaps", "", failed(b));
    const have = b.stocks.filter((s) => s.pre && s.pre.gap_pct != null);
    if (!b.stocks.length) return card("Pre-market gaps", "your board", `<p class="meta">Your board is empty right now. Gaps show here once the morning scan picks stocks.</p>`);
    return card("Pre-market gaps", "your board · biggest first", `<div class="scroller"><table class="tbl"><thead><tr><th>Stock</th><th class="num">Gap</th>` +
      `<th class="num">Pre high</th><th class="num">Pre low</th><th class="num">Yesterday H / L / C</th></tr></thead><tbody>` +
      b.stocks.map((s) => `<tr><td><b>${esc(s.symbol)}</b></td>` + (s.pre && s.pre.gap_pct != null
        ? `<td class="num ${s.pre.gap_pct > 0 ? "up" : s.pre.gap_pct < 0 ? "down" : ""}">${sgn(s.pre.gap_pct)}%</td><td class="num">${px(s.pre.high)}</td><td class="num">${px(s.pre.low)}</td>`
        : `<td colspan="3" class="small">no pre-market trades yet</td>`) +
        `<td class="num">${s.yesterday ? `${px(s.yesterday.high)} / ${px(s.yesterday.low)} / ${px(s.yesterday.close)}` : "–"}</td></tr>`).join("") +
      `</tbody></table></div>${have.length ? "" : `<p class="meta">No pre-market prices yet (they start at 4:00 AM ET).</p>`}`);
  }

  function preRow(b) {
    const row = (state, note) => `<li><i class="dot ${state === "fresh" ? "open" : state === "stale" ? "warn" : ""}"></i><b>Pre-market gaps</b><span class="meta">${esc(note)}</span></li>`;
    if (b.error) return row("unavailable", "unavailable");
    const c = (b.coverage || {}).premarket;
    if (!c) return row(b.stocks.some((s) => s.pre) ? "fresh" : "unavailable", "Yahoo 1-minute bars, delayed");
    const dot = !c.of ? "none" : c.state === "observed" ? "fresh" : c.state === "partial" || c.state === "pending" ? "stale" : "unavailable";
    const counts = c.of ? ` · ${c.have} of ${c.of} stocks` : "";
    return row(dot, `Yahoo 1-minute bars, delayed · ${c.state}${counts}${c.reason ? " · " + c.reason : ""}`);
  }

  function sources(b, c, cards) {
    const row = (name, state, note) => `<li><i class="dot ${state === "fresh" ? "open" : state === "stale" ? "warn" : ""}"></i><b>${esc(name)}</b><span class="meta">${esc(note)}</span></li>`;
    const lv = cards.map((k) => row(`${k.symbol} levels`, k.error ? "unavailable" : (k.freshness || {}).state, k.error ? "unavailable" : ((k.freshness || {}).state || "") + " · Yahoo option chains, delayed")).join("");
    return card("Where the brief's numbers come from", "", `<ul class="br-src">` +
      row("Calendar", "fresh", "built into the tracker plus your own events") +
      row("Earnings + implied moves", c.error ? "unavailable" : c.market_open ? "fresh" : "stale", c.error ? "unavailable" : `Yahoo, delayed · checked ${new Date(c.as_of).toLocaleTimeString("en-US", {timeZone: "America/New_York", hour: "numeric", minute: "2-digit"})} ET${c.market_open ? "" : " · market closed: last session's prices"}`) +
      preRow(b) +
      lv + `</ul>`);
  }

  function mount(box) {
    let token = 0;
    async function load() {
      const my = ++token;
      box.innerHTML = `<div class="chead"><h2 class="br-title">Morning brief</h2><span class="spacer"></span><span class="meta">Information only · times ET</span></div>` +
        `<section class="card"><span class="skel" style="width:50%"></span></section>`;
      const [b, c, cal, src, ...cards] = await Promise.all([get("/api/brief"), get("/api/catalysts"), get("/api/calendar"), get("/api/sources"),
        ...INDEXES.map((s) => get("/api/levels?symbol=" + s).then((d) => ({symbol: s, ...d})))]);
      if (my !== token) return;
      last = {b, c, cal, src, cards};
      draw();
    }
    let last = null;
    function draw() {
      const {b, c, cal, src, cards} = last;
      box.innerHTML = box.firstElementChild.outerHTML + rails(b, c) + `<div class="br-grid">${catalysts(c, b)}${gaps(b)}</div>` +
        `<div id="brCal">${window.WsCal.calendar(cal)}</div>` + levels(cards) + sources(b, c, cards) + window.WsCal.sources(src);
    }
    box.addEventListener("click", (e) => {
      if (e.target.closest("[data-bretry]")) { load(); return; }
      if (last) window.WsCal.onClick(e, () => { box.querySelector("#brCal").innerHTML = window.WsCal.calendar(last.cal); });
    });
    return {load};
  }

  const STYLES = `
.br-rules{display:flex;flex-wrap:wrap;gap:8px 20px;font-size:13.5px}.br-rules b{color:var(--muted);font-weight:600;margin-right:4px}
.br-flag{border:1px solid var(--warn);color:var(--warn);border-radius:12px;padding:8px 12px;font-weight:600;margin:0 0 10px}
.br-list{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:8px;font-size:13.5px}
.br-h3{font-size:14px;margin:16px 0 6px}
.br-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
@media (max-width:1000px){.br-grid{grid-template-columns:1fr}}
.br-src{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;font-size:13px}
.br-src li{display:flex;align-items:center;gap:8px}.br-src .meta{margin-left:auto;text-align:right}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsBrief = {mount};
})();
