// Results view: your option trades priced the way you could trade them (in at what you paid, out at the bid).
// Sell-ladder steps reached with Wilson 95% ranges, outcome mix, breakdowns, and the trade list (click a row for
// the trade drawer). Data from /api/results-stats.
"use strict";
(function () {
  const {esc, money, pct, time12, spark, dots} = window.WsUtil;
  const FILTERS = [
    ["sessions", "Range", [["1", "Latest session"], ["5", "5 sessions"], ["20", "20 sessions"], ["all", "All"]]],
    ["side", "Side", [["all", "All"], ["call", "Calls"], ["put", "Puts"]]],
    ["scope", "What", [["all", "All"], ["index", "Index"], ["single", "Single names"]]],
    ["grade", "Grade", [["all", "All"], ["A", "A"], ["B", "B"], ["C", "C"]]],
  ];
  const BREAKDOWNS = [["by_time", "Time of day (entry, ET)"], ["by_side", "Side"], ["by_scope", "Index or single name"],
    ["by_ticker", "Ticker"], ["by_number", "Trade number of the day"], ["by_grade", "Grade (how well you followed the plan)"]];
  const MIX_COLOR = {stopped: "var(--sell)", unpriced: "var(--line)"};
  const store = {
    get(k, d) { try { const v = localStorage.getItem("tt-" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("tt-" + k, JSON.stringify(v)); } catch (e) { /* private window */ } },
  };

  function rateRow(label, r, extra, bad) {
    const w = r.pct == null ? 0 : r.pct;
    return `<div class="rr${bad ? " bad" : ""}"><span class="rr-l">${label}</span><b class="rr-p">${r.pct == null ? "–" : r.pct.toFixed(1) + "%"}</b>` +
      `<span class="rr-k">${r.k}/${r.n}</span><span class="rr-bar" aria-hidden="true"><i style="width:${w}%"></i>` +
      (r.ci ? `<u style="left:${r.ci[0]}%;width:${(r.ci[1] - r.ci[0]).toFixed(1)}%"></u>` : "") + `</span>` +
      `<span class="rr-ci">${r.ci ? `95% range ${r.ci[0]}–${r.ci[1]}%` : "no priced trades"}</span>${extra || ""}</div>`;
  }
  function donut(mix, total) {
    const R = 42, C = 2 * Math.PI * R;
    let off = 0;
    const segs = mix.map((m, k) => {
      const len = total ? m.count / total * C : 0, col = MIX_COLOR[m.band] || (m.band.startsWith("under") ? "var(--mid)" : `color-mix(in srgb,var(--buy) ${40 + k * 15}%,var(--card))`);
      const s = `<circle r="${R}" cx="60" cy="60" fill="none" stroke="${col}" stroke-width="16" stroke-dasharray="${len.toFixed(2)} ${(C - len).toFixed(2)}" stroke-dashoffset="${(-off).toFixed(2)}"/>`;
      off += len;
      return {s, col, m};
    });
    return `<svg viewBox="0 0 120 120" width="132" height="132" role="img" aria-label="${mix.map((m) => m.band + " " + m.count).join(", ")}">` +
      `<g transform="rotate(-90 60 60)">${segs.map((x) => x.s).join("")}</g></svg>` +
      `<ul class="mix">${segs.map((x) => `<li><i style="background:${x.col}"></i>${esc(x.m.band)}<b>${x.m.count}</b></li>`).join("")}</ul>`;
  }
  function breakdown(rows, title) {
    if (!rows || !rows.length) return "";
    return `<section class="card"><h2>${esc(title)}</h2><div class="scroller"><table class="tbl rs-slice"><thead><tr><th>Slice</th><th class="num">Trades</th>` +
      `<th class="num">Priced</th><th>Reached first step</th><th class="num">Won / closed</th><th class="num">P&amp;L</th></tr></thead><tbody>` +
      rows.map((r) => `<tr><td>${esc(r.slice)}</td><td class="num">${r.n}</td><td class="num">${r.measured}</td>` +
        `<td>${r.first_step.pct == null ? "–" : `${r.first_step.pct.toFixed(0)}% <span class="small">${r.first_step.k}/${r.first_step.n}${r.first_step.ci ? " · " + r.first_step.ci[0] + "–" + r.first_step.ci[1] + "%" : ""}</span>`}</td>` +
        `<td class="num">${r.wins}/${r.closed}</td><td class="num ${r.pnl > 0 ? "up" : r.pnl < 0 ? "down" : ""}">${money(r.pnl)}</td></tr>`).join("") +
      `</tbody></table></div></section>`;
  }
  function tradeRows(trades, steps) {
    if (!trades.length) return "";
    return `<section class="card"><div class="chead"><h2>Trades</h2><span class="spacer"></span><span class="meta">Newest first · click a row for the detail</span></div>` +
      `<div class="scroller"><table class="tbl" id="resTrades"><thead><tr><th>Day · time ET</th><th>Contract</th><th class="num">In</th>` +
      `<th class="num">Peak</th><th>Path at the bid</th><th class="num">Low before peak</th><th>Status</th><th class="num">P&amp;L</th></tr></thead><tbody>` +
      trades.map((t) => {
        const o = t.outcome;
        return `<tr class="click" tabindex="0" data-trade="${esc(t.id)}"><td>${esc(t.date.slice(5))} · ${time12(t.entry_time)}</td>` +
          `<td><b>${esc(window.WsUtil.niceLabel(t.label))}</b>${t.repeat_of ? ` <span class="small" title="Same contract again within 15 minutes: in the list and P&amp;L, left out of hit rates">repeat</span>` : ""}</td>` +
          `<td class="num">$${Number(t.entry).toFixed(2)}</td><td class="num ${o && o.peak_pct > 0 ? "up" : ""}">${o ? pct(o.peak_pct) : "–"}</td>` +
          `<td>${o ? spark(o.spark, t.entry) + dots(o, steps) : `<span class="small">unpriced</span>`}</td>` +
          `<td class="num ${o && o.low_pct < 0 ? "down" : ""}">${o ? pct(o.low_pct) : "–"}</td>` +
          `<td>${esc(t.status === "open" ? "Open" : o && o.stopped ? "Stopped" : "Closed")}</td>` +
          `<td class="num ${t.pnl > 0 ? "up" : t.pnl < 0 ? "down" : ""}">${money(t.pnl)}</td></tr>`;
      }).join("") + `</tbody></table></div></section>`;
  }

  /** Running P&L, biggest drop from a high and losing streaks: closed trades in this view, oldest first. */
  function moneyTiles(m) {
    if (!m) return "";
    const tone = (v) => v > 0 ? "up" : v < 0 ? "down" : "";
    const day = m.drop_low_on ? new Date(m.drop_low_on + "T12:00:00Z").toLocaleDateString("en-US", {timeZone: "UTC", month: "short", day: "numeric"}) : "";
    return `<div class="tiles" aria-label="Running P&amp;L for the trades in this view">` +

      `<div class="card tile"><span>Biggest drop from a high</span><b class="${tone(m.max_drop)}">${money(m.max_drop)}</b><small>${day ? "running P&amp;L bottomed " + esc(day) : "no drop yet in this view"}</small></div>` +
      `<div class="card tile"><span>Below your high now</span><b class="${tone(m.below_high)}">${money(m.below_high)}</b><small>${m.below_high < 0 ? "still climbing back" : "at your high"}</small></div>` +
      `<div class="card tile"><span>Losses in a row now</span><b class="${m.losses_now >= 2 ? "down" : ""}">${m.losses_now}</b><small>closed trades, newest back</small></div>` +
      `<div class="card tile"><span>Longest losing run</span><b>${m.losses_most}</b><small>in this view</small></div></div>`;
  }

  /** Reviews by week: how many closed trades you reviewed, how often you followed your plan, and what it paid. */
  function reviewsCard(weeks) {
    if (!weeks || !weeks.length) return "";
    const tone = (v) => v > 0 ? "up" : v < 0 ? "down" : "";
    const day = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", {timeZone: "UTC", month: "short", day: "numeric"});
    const cash = (v) => v == null ? `<span class="small">–</span>` : `<span class="${tone(v)}">${money(v)}</span>`;
    return `<section class="card"><div class="chead"><h2>Reviews by week</h2><span class="spacer"></span><span class="meta">closed trades in this view · followed = grade A</span></div>` +
      `<div class="scroller"><table class="tbl rs-rv"><thead><tr><th>Week of</th><th class="num">Closed</th><th class="num">Reviewed</th><th class="num">Followed plan</th>` +
      `<th class="num">P&amp;L followed</th><th class="num">P&amp;L partly / not</th></tr></thead><tbody>` +
      weeks.map((w) => `<tr><td>${esc(day(w.week))}</td><td class="num">${w.closed}</td><td class="num">${w.reviewed}</td>` +
        `<td class="num">${w.followed_pct == null ? `<span class="small">no grades</span>` : `${w.followed_pct}% <span class="small">${w.followed}/${w.graded}</span>`}</td>` +
        `<td class="num">${cash(w.pnl_followed)}</td><td class="num">${cash(w.pnl_not)}</td></tr>`).join("") +
      `</tbody></table></div><p class="meta">Review a trade when you sell the last contracts on the Desk, or when you add it by hand.</p></section>`;
  }
  function render(box, d, f) {
    const filt = `<div class="rf">${FILTERS.map(([key, label, opts]) =>
      `<div class="seg" role="group" aria-label="${label}">${opts.map(([v, t]) => `<button type="button" data-f="${key}" data-v="${v}" aria-pressed="${f[key] === v && !(key === "sessions" && f.day)}">${t}</button>`).join("")}</div>`).join("")}` +
      `<span class="spacer"></span><button class="btn rf-add" type="button" data-addtrade>+ Add a trade</button></div>`;
    if (!d) { box.innerHTML = filt + `<section class="card"><span class="skel" style="width:50%"></span></section>`; return; }
    if (d.error) { box.innerHTML = filt + `<section class="card err">${esc(d.error)} <button class="btn" type="button" data-rretry>Retry</button></section>`; return; }
    const s = d.stats;
    if (!s.trades) {
      box.innerHTML = filt + `<div class="empty"><b>${f.day ? "No option trades on " + esc(new Date(f.day + "T12:00:00Z").toLocaleDateString("en-US", {timeZone: "UTC", weekday: "short", month: "short", day: "numeric"})) + "." : "No option trades in this range yet."}</b> Results start with the next trade you
        mark taken on the Desk: from then the tracker records the option's bid once a minute until 4:00 PM, so it can show the peak,
        the low before the peak and which sell steps it reached. Trades added another way show here as "unpriced".</div>`;
      return;
    }
    const small = s.small ? `<span class="pill warn">Small sample: under 10 priced trades</span>` : "";
    box.innerHTML = filt +
      `<div class="rgrid"><section class="card"><div class="chead"><h2>Sell-ladder steps reached</h2>${small}<span class="spacer"></span>` +
      `<span class="meta">${esc(d.basis)}</span></div><p class="meta">Counted ${s.measured} of ${s.trades} · unpriced ${s.unpriced} (no recorded path)${s.gaps ? ` · ${s.gaps} with a price gap over 10 min left out` : ""}${s.repeats ? ` · ${s.repeats} repeat${s.repeats > 1 ? "s" : ""} of the same contract within 15 min left out` : ""}</p>` +
      s.ladder.map((r) => rateRow(`+${r.step}%`, r)).join("") + rateRow(`Stopped −${s.stop_pct}%`, s.stopped, "", true) +
      `<p class="meta">A step counts when the bid reached it while you held. Peaks are price moves after your entry, not what you sold for.</p></section>` +
      `<section class="card"><h2>Outcome mix</h2><div class="donut">${donut(s.mix, s.trades)}</div></section></div>` +
      `<div class="tiles"><div class="card tile"><span>Stop cut a winner</span><b>${s.stop_cut_winner}</b><small>dipped to −${s.stop_pct}% first, then ran to +${s.steps[0]}% by 4:00 PM</small></div>` +
      `<div class="card tile"><span>Median time to peak</span><b>${s.median_to_peak_min == null ? "–" : s.median_to_peak_min + " min"}</b><small>priced trades that went up</small></div>` +
      `<div class="card tile"><span>Median peak ÷ dip</span><b>${s.median_ratio == null ? "–" : s.median_ratio + "×"}</b><small>gain to the peak over the dip before it</small></div>` +
      `<div class="card tile"><span>P&amp;L</span><b class="${s.overall.pnl > 0 ? "up" : s.overall.pnl < 0 ? "down" : ""}">${money(s.overall.pnl)}</b><small>${s.overall.wins} won of ${s.overall.closed} with sells</small></div></div>` +
      moneyTiles(s.money) + reviewsCard(s.reviews) + tradeRows(d.trades, s.steps) + BREAKDOWNS.map(([k, t]) => breakdown(s[k], t)).join("");
  }

  function mount(box, onOpen) {
    let refocus = null;   // the filter button that was pressed, so focus stays on it after the redraw
    let f = {...store.get("resFilters", {sessions: "20", side: "all", scope: "all", grade: "all"}), day: ""}, data = null, token = 0;
    const keep = ({day, ...rest}) => rest;   // the picked day isn't remembered between visits
    box.innerHTML = `<div class="rs-strip"></div><div class="rs-body"></div><div class="rs-engines"></div>`;
    const body = box.querySelector(".rs-body");
    const engines = window.WsEngines ? WsEngines.mount(box.querySelector(".rs-engines")) : null;
    const strip = WsDays.mount(box.querySelector(".rs-strip"), {name: "Show one session", clearable: true, onPick(d) { f = {...f, day: d || ""}; load(); }});
    async function load() {
      const my = ++token;
      data = null; render(body, data, f);
      try {
        const r = await fetch("/api/results-stats?" + new URLSearchParams(f.day ? f : keep(f)), {cache: "no-store"});
        const d = await r.json();
        if (my === token) data = r.ok ? d : {error: d.error || "Results unavailable."};
      } catch (e) { if (my === token) data = {error: "Tracker not responding."}; }
      if (my === token) render(body, data, f);
      if (my === token && refocus) { const b = body.querySelector(`[data-f="${refocus[0]}"][data-v="${refocus[1]}"]`); if (b) b.focus(); refocus = null; }
    }
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-f]");
      if (b) {
        if (b.dataset.f === "sessions" && f.day) strip.select(null);
        refocus = [b.dataset.f, b.dataset.v];
        f = {...f, [b.dataset.f]: b.dataset.v, day: b.dataset.f === "sessions" ? "" : f.day};
        store.set("resFilters", keep(f)); load(); return;
      }
      if (e.target.closest("[data-rretry]")) { load(); return; }
      const row = e.target.closest("[data-trade]");
      if (row) onOpen(row.dataset.trade, row, f.day ? f : keep(f));
    });
    box.addEventListener("keydown", (e) => {
      const row = e.target.closest("[data-trade]");
      if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onOpen(row.dataset.trade, row, f.day ? f : keep(f)); }
    });
    return {load, refresh() { strip.reload(); load(); if (engines) engines.load(); }};
  }

  const STYLES = `
.rf{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.rf .spacer{flex:1}.rf-add{min-height:44px}.rs-body{display:flex;flex-direction:column;gap:16px}.rs-engines{margin-top:16px}
.rgrid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:16px}
@media (max-width:900px){.rgrid{grid-template-columns:1fr}}
.rr{display:grid;grid-template-columns:110px 64px 56px minmax(80px,1fr) 170px;gap:10px;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);font-size:13.5px}
@media (max-width:760px){.rr{grid-template-columns:90px 56px 50px 1fr}.rr-ci{grid-column:1/-1;font-size:12px}}
.rr-p{font-size:15px}.rr-k,.rr-ci{color:var(--muted);font-size:12.5px}
.rr-bar{position:relative;height:10px;border-radius:999px;background:var(--soft);overflow:hidden}
.rr-bar i{position:absolute;inset:0 auto 0 0;background:var(--buy);border-radius:999px}.rr.bad .rr-bar i{background:var(--sell)}
.rr-bar u{position:absolute;top:3px;bottom:3px;border:1.5px solid var(--ink);border-width:0 1.5px;opacity:.55}
.donut{display:flex;align-items:center;gap:18px;flex-wrap:wrap}
.mix{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;font-size:13px}
.mix li{display:grid;grid-template-columns:12px 1fr auto;gap:8px;align-items:center}.mix i{width:10px;height:10px;border-radius:3px}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px}
@media (max-width:1000px){.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
.tile{display:flex;flex-direction:column;gap:4px;padding:16px 18px}.tile span{font-size:12.5px;color:var(--muted);font-weight:600}
.tile b{font-size:24px;letter-spacing:-.01em}.tile small{font-size:12px;color:var(--muted)}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsResults = {mount};
})();
