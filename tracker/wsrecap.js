// Session recap view (from 4:05 PM; any past day with ‹ ›): stat tiles, your trades grouped by how far they ran
// with their path at the bid, the SPY levels price touched, and the index lean for the latest session.
"use strict";
(function () {
  const {esc, money, pct, time12, spark, dots} = window.WsUtil;

  function shiftDay(iso, by) {
    const d = new Date(iso + "T12:00:00Z");
    do { d.setUTCDate(d.getUTCDate() + by); } while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
    return d.toISOString().slice(0, 10);
  }
  const nice = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", {timeZone: "UTC", weekday: "short", month: "short", day: "numeric"});

  function render(box, d, latest) {
    if (!d) { box.querySelector(".rc-body").innerHTML = `<section class="card"><span class="skel" style="width:40%"></span></section>`; return; }
    const head = box.querySelector(".rc-day");
    if (d.error) { box.querySelector(".rc-body").innerHTML = `<section class="card err">${esc(d.error)} <button class="btn" type="button" data-cretry>Retry</button></section>`; return; }
    head.textContent = `${nice(d.day)}${d.final ? " · through 4:00 PM ET" : " · session still open"}`;
    box.querySelector("[data-cday='1']").disabled = d.day >= latest;
    const t = d.tiles, steps = (d.ladder || []).map((r) => r.step);
    const tiles = `<div class="tiles"><div class="card tile"><span>Trades</span><b>${t.trades}</b><small>${t.closed} with sells</small></div>` +
      `<div class="card tile"><span>Won</span><b>${t.wins}/${t.closed}</b><small>trades with a profit on what you sold</small></div>` +
      `<div class="card tile"><span>P&amp;L</span><b class="${t.pnl > 0 ? "up" : t.pnl < 0 ? "down" : ""}">${money(t.pnl)}</b><small>realised, x100 a contract</small></div>` +
      `<div class="card tile"><span>Rules broken</span><b class="${t.rules_broken ? "down" : ""}">${t.rules_broken}</b><small>trades with a ✗ in the rules check</small></div></div>`;
    const ladder = d.ladder && d.ladder.length ? `<p class="meta">${d.ladder.map((r) => `+${r.step}%: ${r.k}/${r.n}`).join(" · ")} (priced trades, at the bid)</p>` : "";
    const groups = d.groups.length ? `<section class="card"><div class="chead"><h2>Your trades</h2><span class="spacer"></span><span class="meta">Grouped by how far each ran while you held it</span></div>${ladder}` +
      `<div class="scroller"><table class="tbl">` + d.groups.map((g) => `<tbody><tr class="rc-band"><th colspan="7">${esc(g.band)} <span class="meta">${g.trades.length}</span></th></tr>` +
        g.trades.map((x) => `<tr class="click" tabindex="0" data-trade="${esc(x.id)}"><td>${time12(x.entry_time)}</td><td><b>${esc(x.label)}</b></td>` +
          `<td class="num">$${Number(x.entry).toFixed(2)}</td><td class="num ${x.outcome && x.outcome.peak_pct > 0 ? "up" : ""}">${x.outcome ? pct(x.outcome.peak_pct) : "–"}</td>` +
          `<td>${x.outcome ? spark(x.outcome.spark, x.entry) + dots(x.outcome, steps.length ? steps : [30, 55, 80]) : `<span class="small">unpriced</span>`}</td>` +
          `<td class="num ${x.outcome && x.outcome.low_pct < 0 ? "down" : ""}">${x.outcome ? "low " + pct(x.outcome.low_pct) : ""}</td>` +
          `<td class="num ${x.pnl > 0 ? "up" : x.pnl < 0 ? "down" : ""}">${money(x.pnl)}</td></tr>`).join("") + `</tbody>`).join("") + `</table></div></section>`
      : `<div class="empty"><b>No option trades on ${esc(nice(d.day))}.</b> Trades you mark taken on the Desk show here after the close, grouped by how far they ran.</div>`;
    const spy = d.spy ? `<section class="card"><div class="chead"><h2>SPY levels touched</h2><span class="spacer"></span><span class="meta">Levels estimated · ${esc(d.spy.levels_state)}</span></div>` +
      `<ul class="touch">${d.spy.touched.map((l) => `<li class="${l.at ? "hit" : ""}"><span>${esc(l.level)}</span><b>${Number(l.price).toFixed(2)}</b><span>${l.at ? "touched " + time12(l.at) : "not touched"}</span></li>`).join("")}</ul></section>`
      : `<section class="card"><h2>SPY levels touched</h2><p class="meta">${esc(d.spy_note || "Unavailable.")}</p></section>`;
    const reps = d.repeats && d.repeats.length ? `<p class="meta">Repeats of the same contract within 15 minutes (in the tiles, not the groups): ${d.repeats.map((r) => esc(r.label) + " " + time12(r.entry_time)).join(", ")}</p>` : "";
    box.querySelector(".rc-body").innerHTML = tiles + groups + reps + spy;
    box.querySelector(".rc-lean").hidden = d.day !== latest;
  }

  function mount(box, onOpen) {
    box.innerHTML = `<div class="chead rc-head"><h2 class="rc-title">Session recap</h2><button class="iconbtn" type="button" data-cday="-1" aria-label="Earlier day">‹</button>` +
      `<span class="rc-day meta">…</span><button class="iconbtn" type="button" data-cday="1" aria-label="Later day">›</button></div>` +
      `<div class="rc-body"></div><section class="card rc-lean" id="recapLean" aria-label="Index lean"></section>`;
    let day = null, latest = null, leanOn = false, token = 0;
    async function load() {
      const my = ++token;
      render(box, null, latest);
      let d;
      try {
        const r = await fetch("/api/recap" + (day ? "?day=" + day : ""), {cache: "no-store"});
        d = await r.json();
        if (!r.ok) d = {error: d.error || "Recap unavailable."};
      } catch (e) { d = {error: "Tracker not responding."}; }
      if (my !== token) return;
      if (!d.error) { day = d.day; latest = latest || d.day; }
      render(box, d, latest);
      if (!leanOn && window.LeanLine && !d.error) { LeanLine.mount(box.querySelector("#recapLean")); leanOn = true; }
    }
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-cday]");
      if (b && day) { day = shiftDay(day, Number(b.dataset.cday)); load(); return; }
      if (e.target.closest("[data-cretry]")) { load(); return; }
      const row = e.target.closest("[data-trade]");
      if (row) onOpen(row.dataset.trade, row);
    });
    box.addEventListener("keydown", (e) => {
      const row = e.target.closest("[data-trade]");
      if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onOpen(row.dataset.trade, row); }
    });
    return {load};
  }

  const STYLES = `
.rc-head{gap:8px}.rc-title{margin-right:8px}.rc-head .iconbtn:disabled{opacity:.35;cursor:default}
.tbl .rc-band th{font-size:13.5px;color:var(--ink);padding-top:16px;border-bottom:1px solid var(--line)}
.touch{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px}
.touch li{border:1px solid var(--line);border-radius:12px;padding:8px 12px;display:grid;grid-template-columns:1fr auto;gap:2px 8px;font-size:13px;color:var(--muted)}
.touch li b{color:var(--ink)}.touch li span:last-child{grid-column:1/-1;font-size:12px}.touch li.hit{border-color:var(--accent)}
.touch li.hit span:last-child{color:var(--accent)}
.rc-lean{display:flex;flex-direction:column;gap:6px}
.rc-body{display:flex;flex-direction:column;gap:16px}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsRecap = {mount};
})();
