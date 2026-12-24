// The Journal view on the new Desk: every trade in your journal (stock and option) plus option positions still
// open, newest first, grouped by day with each day's P&L. Search and a kind filter; option trades open the trade
// drawer; a trade you added by hand or from a CSV can be removed (two clicks). Data from /api/journal.
(function () {
  "use strict";
  const {esc, money, px} = window.WsUtil;
  const KINDS = [["all", "All"], ["option", "Options"], ["stock", "Stock"]];
  const SOURCE = {manual: "typed in", csv: "CSV", tracker: "marked on the Desk", desk: "marked on the Desk", fill: "broker fill"};

  async function post(url, body) {
    const r = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": window.TT_TOKEN}, body: JSON.stringify(body)});
    let d = {};
    try { d = await r.json(); } catch (e) { /* empty body */ }
    if (!r.ok) throw new Error(d.error || "Not removed.");
    return d;
  }
  const dayName = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", {timeZone: "UTC", weekday: "short", month: "short", day: "numeric", year: "numeric"});
  const tone = (v) => v > 0 ? "up" : v < 0 ? "down" : "";
  const SORTS = [["new", "Newest first"], ["old", "Oldest first"], ["win", "Biggest win"], ["loss", "Biggest loss"],
    ["open", "Open first"], ["az", "Ticker A–Z"], ["za", "Ticker Z–A"]];
  const pnlOf = (t) => t.pnl == null ? null : Number(t.pnl);
  const SORTERS = {
    old: (a, b) => (a.date + (a.time || "")).localeCompare(b.date + (b.time || "")),
    win: (a, b) => (pnlOf(b) ?? -Infinity) - (pnlOf(a) ?? -Infinity),
    loss: (a, b) => (pnlOf(a) ?? Infinity) - (pnlOf(b) ?? Infinity),
    open: (a, b) => (a.status === "open" ? 0 : 1) - (b.status === "open" ? 0 : 1),
    az: (a, b) => String(a.symbol).localeCompare(String(b.symbol)),
    za: (a, b) => String(b.symbol).localeCompare(String(a.symbol))};
  const pctTxt = (v) => v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(1) + "%";

  function activityHtml(a) {
    if (!a) return "";
    const start = new Date(a.start + "T12:00:00Z"), cells = [];
    let active = 0;
    for (let w = 0; w < a.weeks; w++) {
      for (let d = 0; d < 7; d++) {
        const day = new Date(start.getTime() + (w * 7 + d) * 864e5).toISOString().slice(0, 10);
        if (day > a.end) { cells.push(`<i class="jn-cell none" style="grid-row:${d + 1};grid-column:${w + 1}"></i>`); continue; }
        const x = a.days[day], n = x ? x.opened + x.closed : 0;
        if (n) active++;
        cells.push(`<i class="jn-cell l${Math.min(3, n)}" style="grid-row:${d + 1};grid-column:${w + 1}" title="${esc(dayName(day))}: ${x ? `${x.opened} opened, ${x.closed} closed` : "nothing"}"></i>`);
      }
    }
    return `<section class="card"><div class="chead"><h2>Activity</h2><span class="spacer"></span><span class="meta">last 12 weeks · ${active} active day${active === 1 ? "" : "s"}</span></div>` +
      `<div class="jn-grid" role="img" aria-label="Days you opened or closed a trade in the last 12 weeks: ${active} days">${cells.join("")}</div>` +
      `<p class="meta">Each square is a day (Monday at the top); darker means more trades opened or closed.</p></section>`;
  }

  const niceLabel = window.WsUtil.niceLabel;

  /** The trade's review: followed the plan (the grade), what went right, what you'd change. */
  function reviewHtml(t) {
    const plan = window.WsUtil.planWord(t.grade);
    if (!plan && !t.went_right && !t.would_change) return "";
    return `<span class="jn-rv">${plan ? `<b class="rv-${esc(t.grade)}" title="Followed my plan? ${esc(plan)} (grade ${esc(t.grade)})">Plan: ${esc(plan)} · ${esc(t.grade)}</b>` : ""}` +
      `${t.went_right ? `<span><b>Right:</b> ${esc(t.went_right)}</span>` : ""}${t.would_change ? `<span><b>Change:</b> ${esc(t.would_change)}</span>` : ""}</span>`;
  }
  function rowHtml(t, confirming, grouped) {
    const name = t.kind === "option" ? esc(niceLabel(t.label)) : `${esc(t.symbol)} <span class="small">stock</span>`;
    const what = t.drawer ? `<button class="jn-link" type="button" data-trade="${esc(t.drawer)}" title="Open in detail">${name}</button>` : name;
    const open = t.drawer ? ` data-rowtrade="${esc(t.drawer)}"` : "";
    const rm = !t.removable ? "" : confirming === t.id
      ? `<span class="jn-ask">Remove it? <button class="btn danger" type="button" data-rm-yes="${esc(t.id)}">Remove</button> <button class="btn" type="button" data-rm-no>Keep</button></span>`
      : `<button class="btn ghost" type="button" data-rm="${esc(t.id)}" aria-label="Remove ${esc(t.label)} on ${esc(t.date)}">Remove</button>`;
    return `<tr class="${t.drawer ? "jn-open" : ""}"${open}><td>${esc(t.time || "–")}</td><td>${what}${t.status === "open" ? ` <span class="pill">open</span>` : ""}</td>` +
      `<td class="num">${t.qty == null ? "–" : esc(t.qty)}</td><td class="num">${t.entry == null ? "–" : px(t.entry)}</td>` +
      `<td class="num">${t.exit == null ? "–" : px(t.exit)}</td><td class="num ${tone(t.pnl)}">${t.pnl == null ? "–" : money(t.pnl)}${t.since_taken_pct != null ? `<br><span class="meta jn-mv" title="Exit against your entry${t.since_signal_pct != null ? ", and against the play's alert price" : ""}">${pctTxt(t.since_taken_pct)}</span>${t.since_signal_pct != null ? `<br><span class="meta jn-mv">alert ${pctTxt(t.since_signal_pct)}</span>` : ""}` : ""}</td>` +
      `<td class="small">${esc(SOURCE[t.source] || t.source)}${grouped ? "" : " · " + esc(t.date)}${t.why ? `<br>${esc(t.why)}` : ""}${reviewHtml(t)}</td><td class="jn-act">${rm}</td></tr>`;
  }

  /** The trades shown for the search, kind and sort: the table and the CSV download both use this. */
  function shownRows(d, f) {
    const q = f.q.trim().toLowerCase();
    const picked = d.trades.filter((t) => (f.kind === "all" || t.kind === f.kind) &&
      (!q || [t.symbol, t.label, t.why, t.went_right, t.would_change].some((v) => String(v || "").toLowerCase().includes(q))));
    return SORTERS[f.sort] ? [...picked].sort(SORTERS[f.sort]) : picked;
  }
  function render(box, d, f, confirming, note) {
    const rows = d && !d.error ? shownRows(d, f) : [];
    const bar = `<div class="rf"><label class="jn-q"><span class="sr">Search</span><input type="search" data-jq placeholder="Search ticker or note" value="${esc(f.q)}" autocomplete="off"></label>` +
      `<div class="seg" role="group" aria-label="Kind">${KINDS.map(([v, t]) => `<button type="button" data-jk="${v}" aria-pressed="${f.kind === v}">${t}</button>`).join("")}</div>` +
      `<label class="jn-sort"><span class="small">Sort</span><select data-js>${SORTS.map(([v, t]) => `<option value="${v}" ${f.sort === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>` +
      `<span class="spacer"></span><button class="btn rf-add" type="button" data-jcsv ${rows.length ? "" : "disabled"} title="The ${rows.length} trade${rows.length === 1 ? "" : "s"} shown, as a spreadsheet file">Download CSV</button>` +
      `<button class="btn rf-add" type="button" data-addtrade>+ Add a trade</button></div>` +
      (note ? `<p class="jn-note" role="status">${esc(note)}</p>` : "");
    if (!d) return bar + `<section class="card"><span class="skel" style="width:50%"></span></section>`;
    if (d.error) return bar + `<section class="card err">${esc(d.error)} <button class="btn" type="button" data-jretry>Retry</button></section>`;
    const grouped = f.sort === "new" || f.sort === "old";
    if (!d.trades.length) return bar + activityHtml(d.activity) + `<div class="empty"><b>Your journal is empty.</b> Trades you mark taken on the Desk land here after you sell, and you can add past trades with “+ Add a trade”.</div>`;
    if (!rows.length) return bar + `<div class="empty"><b>No trades match.</b> Clear the search or pick “All”.</div>`;
    const days = [];
    if (grouped) rows.forEach((t) => { const last = days[days.length - 1]; if (last && last.date === t.date) last.rows.push(t); else days.push({date: t.date, rows: [t]}); });
    else days.push({date: null, rows});
    const more = d.total > d.shown ? `<p class="meta">Showing the newest ${d.shown} of ${d.total}.</p>` : "";
    return bar + activityHtml(d.activity) + `<p class="meta">${rows.length} trade${rows.length > 1 ? "s" : ""} · P&amp;L in dollars (x100 a contract) · times ET · option rows open in detail</p>` +
      days.map((g) => {
        const vals = g.rows.map((t) => t.pnl).filter((v) => v != null), sum = vals.reduce((a, b) => a + b, 0);
        return `<section class="card jn-day"><div class="chead"><h2>${g.date ? esc(dayName(g.date)) : esc((SORTS.find((x) => x[0] === f.sort) || [, ""])[1])}</h2><span class="spacer"></span>` +
          `<b class="${tone(sum)}">${vals.length ? money(sum) : "–"}</b></div><div class="scroller"><table class="tbl"><thead><tr><th>Time</th><th>Trade</th>` +
          `<th class="num">Qty</th><th class="num">In</th><th class="num">Out</th><th class="num">P&amp;L</th><th>From</th><th><span class="sr">Actions</span></th></tr></thead>` +
          `<tbody>${g.rows.map((t) => rowHtml(t, confirming, grouped)).join("")}</tbody></table></div></section>`;
      }).join("") + more;
  }

  function mount(box, onOpen) {
    let f = {q: "", kind: "all", sort: "new"}, data = null, confirming = null, note = "", token = 0;
    const draw = (focusSel) => {
      const had = document.activeElement && document.activeElement.matches("[data-jq]") ? document.activeElement.selectionStart : null;
      box.innerHTML = render(box, data, f, confirming, note);
      const el = focusSel ? box.querySelector(focusSel) : had != null ? box.querySelector("[data-jq]") : null;
      if (el) { el.focus(); if (had != null && el.setSelectionRange) el.setSelectionRange(had, had); }
    };
    async function load() {
      const my = ++token;
      data = null; draw();
      try {
        const r = await fetch("/api/journal", {cache: "no-store"});
        const d = await r.json();
        if (my === token) data = r.ok ? d : {error: d.error || "Journal unavailable."};
      } catch (e) { if (my === token) data = {error: "Tracker not responding."}; }
      if (my === token) draw();
    }
    box.addEventListener("input", (e) => { if (e.target.matches("[data-jq]")) { f = {...f, q: e.target.value}; note = ""; draw(); } });
    box.addEventListener("change", (e) => { if (e.target.matches("[data-js]")) { f = {...f, sort: e.target.value}; note = ""; draw("[data-js]"); } });
    box.addEventListener("click", async (e) => {
      const k = e.target.closest("[data-jk]");
      if (k) { f = {...f, kind: k.dataset.jk}; note = ""; draw(`[data-jk="${k.dataset.jk}"]`); return; }
      if (e.target.closest("[data-jretry]")) { load(); return; }
      if (e.target.closest("[data-jcsv]") && data && !data.error) {
        const rows = shownRows(data, f), day = new Intl.DateTimeFormat("en-CA", {timeZone: "America/New_York"}).format(new Date());
        window.WsUtil.download(`journal-${day}.csv`, "\ufeff" + window.WsUtil.journalCsv(rows), "text/csv;charset=utf-8");
        note = `Downloaded ${rows.length} trade${rows.length === 1 ? "" : "s"} as journal-${day}.csv.`;
        draw("[data-jcsv]"); return;
      }
      const rm = e.target.closest("[data-rm]");
      if (rm) { confirming = rm.dataset.rm; note = ""; draw("[data-rm-no]"); return; }
      if (e.target.closest("[data-rm-no]")) { const id = confirming; confirming = null; draw(`[data-rm="${CSS.escape(id)}"]`); return; }
      const yes = e.target.closest("[data-rm-yes]");
      if (yes) {
        yes.disabled = true;
        try {
          const d = await post("/api/trade-remove", {id: yes.dataset.rmYes});
          note = `Removed ${d.label} on ${d.date}.`;
        } catch (err) { note = err.message; }
        confirming = null; await load(); draw(".jn-note"); return;
      }
      const link = e.target.closest("[data-trade]");
      if (link) { onOpen(link.dataset.trade, link, {sessions: "all"}); return; }
      const row = e.target.closest("[data-rowtrade]");   // a click anywhere else on an option row opens it too
      if (row && !e.target.closest("button")) onOpen(row.dataset.rowtrade, row.querySelector("[data-trade]"), {sessions: "all"});
    });
    return {load};
  }

  const STYLES = `
.jn-mv{white-space:nowrap}
.jn-rv{display:flex;flex-direction:column;gap:2px;margin-top:4px}.jn-rv b{font-weight:600;color:var(--ink)}
.jn-rv .rv-A{color:var(--buy)}.jn-rv .rv-C{color:var(--sell)}
.jn-sort{display:flex;align-items:center;gap:6px}.jn-sort select{font:inherit;font-size:13px;padding:5px 8px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
.jn-grid{display:grid;grid-template-rows:repeat(7,12px);grid-auto-flow:column;grid-auto-columns:12px;gap:3px;margin:4px 0 8px}
.jn-cell{width:12px;height:12px;border-radius:3px;background:var(--line)}.jn-cell.none{visibility:hidden}
.jn-cell.l1{background:color-mix(in srgb,var(--buy) 40%,var(--line))}.jn-cell.l2{background:color-mix(in srgb,var(--buy) 70%,var(--line))}.jn-cell.l3{background:var(--buy)}
@media (forced-colors:active){.jn-cell{border:1px solid CanvasText}.jn-cell.l1,.jn-cell.l2,.jn-cell.l3{background:Highlight}}
.jn-q input{min-height:44px;padding:0 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font:inherit;width:min(260px,60vw)}
.jn-day .chead b{font-size:15px}.jn-day .tbl{table-layout:fixed;min-width:720px}
.jn-day th:nth-child(1){width:64px}.jn-day th:nth-child(3){width:52px}.jn-day th:nth-child(4),.jn-day th:nth-child(5),.jn-day th:nth-child(6){width:84px}
.jn-day th:nth-child(7){width:20%}.jn-day th:nth-child(8){width:215px}.jn-day td:nth-child(2){overflow-wrap:normal}.jn-act{text-align:right}
.jn-act .btn{min-height:34px;padding:0 12px;font-size:13px}.jn-ask{display:inline-flex;flex-wrap:wrap;gap:6px;justify-content:flex-end;align-items:center;font-size:13px}.jn-open{cursor:pointer}.jn-open:hover td{background:var(--soft)}
.jn-link{all:unset;cursor:pointer;font-weight:600;border-radius:4px}.jn-link:hover{text-decoration:underline}
.jn-link:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.jn-act{text-align:right;white-space:nowrap}
@media (max-width:760px){
.jn-day .tbl{table-layout:auto;min-width:0}.jn-day thead{display:none}.jn-day tbody{display:block}
.jn-day tr{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:4px 10px;padding:10px 0;border-bottom:1px solid var(--line)}
.jn-day tr:last-child{border-bottom:none}.jn-day td,.jn-day td.num{display:block;padding:0;border:none;text-align:left}
.jn-day td:nth-child(1){grid-column:1;grid-row:1}.jn-day td:nth-child(2){grid-column:2;grid-row:1}.jn-day td.num:nth-child(6){grid-column:3;grid-row:1;text-align:right}
.jn-day td:nth-child(3),.jn-day td:nth-child(4),.jn-day td:nth-child(5){grid-row:2;font-size:12.5px;color:var(--muted)}
.jn-day td:nth-child(3){grid-column:1}.jn-day td:nth-child(4){grid-column:2}.jn-day td.num:nth-child(5){grid-column:3;text-align:right}
.jn-day td:nth-child(3)::before{content:"Qty "}.jn-day td:nth-child(4)::before{content:"In "}.jn-day td:nth-child(5)::before{content:"Out "}
.jn-day td:nth-child(7){grid-column:1/-1;grid-row:3}.jn-day td.jn-act{grid-column:1/-1;grid-row:4;text-align:left;white-space:normal}
.jn-day td.jn-act:empty{display:none}}.jn-ask{font-size:12.5px;color:var(--muted)}
.btn.danger{background:var(--sell);color:#fff;border-color:transparent}.btn.ghost{background:transparent}
.jn-note{margin:0;font-size:13px;color:var(--muted)}.jn-note:focus{outline:none}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsJournal = {mount};
})();
