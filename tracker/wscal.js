// Calendar block and Sources & freshness panel for the Morning brief. Data: /api/calendar, /api/sources.
// The calendar: a five-trading-day strip with counts, the NEXT release with a countdown, the chosen day's
// releases (Released / Upcoming, impact) and earnings on your board. Sources: every feed with its own time.
"use strict";
(function () {
  const {esc, time12} = window.WsUtil;
  const ui = {day: null, tab: "all"};
  const inTime = (m) => m == null ? "" : m < 60 ? `${m}m` : m < 1440 ? `${Math.floor(m / 60)}h ${m % 60}m`
    : `${Math.floor(m / 1440)} day${m >= 2880 ? "s" : ""} ${Math.floor((m % 1440) / 60)}h`;
  const card = (title, meta, body) => `<section class="card"><div class="chead"><h2>${title}</h2><span class="spacer"></span><span class="meta">${meta}</span></div>${body}</section>`;
  const IMPACT = {high: "High", medium: "Medium", low: "Low", market: "Market hours"};

  function calendar(d) {
    if (!d || d.error) return card("Calendar", "", `<p class="err">${esc((d && d.error) || "Calendar unavailable.")} <button class="btn" type="button" data-bretry>Retry</button></p>`);
    const day = ui.day && d.days[ui.day] ? ui.day : d.strip[0].date;
    const strip = d.strip.map((s) => `<button type="button" class="cal-day ${s.date === day ? "on" : ""}" data-cday="${esc(s.date)}" aria-pressed="${s.date === day}">` +
      `<b>${esc(s.label)}${s.today ? " · Today" : ""}</b><small>${s.quiet ? "Quiet" : `${s.events} event${s.events === 1 ? "" : "s"}${s.high ? ` (${s.high} high impact)` : ""}${s.earnings ? ` · ${s.earnings} earnings` : ""}`}</small></button>`).join("");
    const tabs = [["all", "All"], ["economic", "Economic"], ["earnings", "Earnings"]].map(([k, n]) =>
      `<button type="button" class="seg ${ui.tab === k ? "on" : ""}" data-ctab="${k}" aria-pressed="${ui.tab === k}">${n}</button>`).join("");
    const nx = d.next;
    const next = nx ? `<p class="cal-next"><span class="cal-tag">Next</span><b>${esc(nx.label)}</b> · <span class="cal-imp ${esc(nx.impact)}">${esc(IMPACT[nx.impact] || nx.impact)}</span> · in ${inTime(nx.in_min)}</p>` : `<p class="meta">No scheduled releases ahead in the calendar.</p>`;
    const sel = d.days[day];
    const rel = ui.tab === "earnings" ? "" : sel.releases.length ? `<table class="cal-t"><thead><tr><th>Time</th><th>Status</th><th>Impact</th><th>Release</th></tr></thead><tbody>` +
      sel.releases.map((r) => `<tr class="${r.status}"><td>${time12(r.time)}</td><td>${r.status === "released" ? "Released" : "Upcoming" + (r.in_min != null ? " · " + inTime(r.in_min) : "")}</td>` +
        `<td><span class="cal-imp ${esc(r.impact)}">${esc(IMPACT[r.impact] || r.impact)}</span></td><td><b>${esc(r.label)}</b><small>${esc(r.why)}</small></td></tr>`).join("") + `</tbody></table>`
      : `<p class="meta">No economic releases this day.</p>`;
    const earn = ui.tab === "economic" ? "" : `<h3 class="br-h3">Earnings on your board · ${sel.earnings.length} this day</h3>` + (sel.earnings.length
      ? `<ul class="br-list">${sel.earnings.map((e) => `<li><b>${esc(e.symbol)}</b> <span class="meta">${esc(e.date.slice(0, 10))}${e.estimate ? " · date estimated" : ""}</span></li>`).join("")}</ul>`
      : `<p class="meta">No reports from stocks on your board.</p>`);
    return card("Calendar", `<span class="al-segs" role="group" aria-label="Show">${tabs}</span>`,
      next + `<div class="cal-strip">${strip}</div>${rel}${earn}<p class="meta cal-note">${esc(d.note)}</p>`);
  }

  function ago(s) {
    if (s == null) return "";
    return s < 90 ? `${s}s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 172800 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
  }
  const WORD = {fresh: "Fresh", stale: "Stale", closed: "Market closed", unavailable: "Unavailable"};
  const dot = (st) => `<i class="dot ${st === "fresh" ? "open" : st === "stale" || st === "unavailable" ? "warn" : ""}"></i>`;
  const etTime = (iso) => new Date(iso).toLocaleTimeString("en-US", {timeZone: "America/New_York", hour: "numeric", minute: "2-digit"});

  function sources(d) {
    if (!d || d.error) return card("Sources &amp; freshness", "", `<p class="err">${esc((d && d.error) || "Sources unavailable.")}</p>`);
    const secs = d.sections.map((s) => `<details class="src-sec"><summary>${dot(s.state)}<b>${esc(s.section)}</b>` +
      `<span class="meta">${esc(WORD[s.state])}${s.newest ? " · newest " + etTime(s.newest) + " ET" : ""} · ${s.count} source${s.count === 1 ? "" : "s"}</span></summary><ul class="br-src">` +
      s.sources.map((r) => `<li>${dot(r.state)}<span>${esc(r.name)}${r.note ? `<small>${esc(r.note)}</small>` : ""}</span>` +
        `<span class="meta">${esc(WORD[r.state])}${r.as_of ? " · " + etTime(r.as_of) + " ET · " + ago(r.age_s) : ""}</span></li>`).join("") + `</ul></details>`).join("");
    return card("Sources &amp; freshness", d.problems ? `${d.problems} need a look` : "all reporting", `<div class="src-list">${secs}</div>` +
      `<p class="meta">Each time is when that source last updated, not when this page loaded.</p>`);
  }

  function onClick(e, redraw) {
    const dayBtn = e.target.closest("[data-cday]"), tab = e.target.closest("[data-ctab]");
    if (dayBtn) { ui.day = dayBtn.dataset.cday; redraw(); return true; }
    if (tab) { ui.tab = tab.dataset.ctab; redraw(); return true; }
    return false;
  }

  const STYLES = `
.cal-next{display:flex;flex-wrap:wrap;gap:6px;align-items:baseline;font-size:13.5px;margin:0 0 10px}
.cal-tag{font:600 10.5px var(--mono);text-transform:uppercase;border:1px solid var(--line);border-radius:6px;padding:2px 6px}
.cal-strip{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;margin:0 0 12px}
@media (max-width:760px){.cal-strip{grid-template-columns:repeat(2,minmax(0,1fr))}}
.cal-day{display:flex;flex-direction:column;gap:2px;text-align:left;border:1px solid var(--line);border-radius:12px;padding:8px 10px;background:transparent;color:var(--ink);cursor:pointer;font-size:13px}
.cal-day small{color:var(--muted);font-size:12px}.cal-day.on{border-color:var(--ink)}
.cal-t{width:100%;border-collapse:collapse;font-size:13px}.cal-t th{text-align:left;color:var(--muted);font-weight:600;font-size:12px;padding:4px 8px 6px 0}
.cal-t td{border-top:1px solid var(--line);padding:8px 8px 8px 0;vertical-align:top}.cal-t td small{display:block;color:var(--muted);font-size:12px}
.cal-t tr.released td{color:var(--muted)}.cal-t tr.released td b{font-weight:500}
.cal-imp{font:600 11px var(--mono);border:1px solid var(--line);border-radius:6px;padding:1px 6px;white-space:nowrap}
.cal-imp.high{color:var(--sell);border-color:var(--sell)}.cal-imp.medium{color:var(--warn);border-color:var(--warn)}
.cal-note{margin-top:10px}
.src-list{display:flex;flex-direction:column}
.src-sec{border-top:1px solid var(--line);padding:8px 0}.src-sec summary{display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13.5px}
.src-sec summary .meta{margin-left:auto;text-align:right}.src-sec .br-src{margin:8px 0 2px 16px}
.src-sec .br-src li span small{display:block;color:var(--muted);font-size:12px}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsCal = {calendar, sources, onClick};
})();
