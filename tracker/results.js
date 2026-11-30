// "My results" charts (a month-by-month P&L calendar and the running total with drawdowns shaded) and the
// Friday "Week review" dialog. Drawn as inline SVG from the journal; information only.
(function () {
  "use strict";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const money = (v) => v == null ? "–" : (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(0);
  const MONTHS_SHOWN = 2, W = 560, H = 170, PAD = 34;

  /** A calendar per month: weekdays only, each day tinted by its P&L (stronger = bigger). */
  function calendar(daily) {
    if (!daily || !daily.length) return "";
    const by = Object.fromEntries(daily.map((d) => [d.date, d]));
    const big = Math.max(...daily.map((d) => Math.abs(d.pnl)), 1);
    const months = [...new Set(daily.map((d) => d.date.slice(0, 7)))].slice(-MONTHS_SHOWN);
    return `<div class="cal-wrap">` + months.map((ym) => {
      const [y, m] = ym.split("-").map(Number), first = new Date(y, m - 1, 1), days = new Date(y, m, 0).getDate();
      let cells = "", lead = (first.getDay() + 6) % 7;
      if (lead < 5) cells += `<i></i>`.repeat(lead);
      for (let d = 1; d <= days; d++) {
        const wd = new Date(y, m - 1, d).getDay();
        if (wd === 0 || wd === 6) continue;
        const key = `${ym}-${String(d).padStart(2, "0")}`, r = by[key];
        const a = r ? (0.18 + 0.62 * Math.abs(r.pnl) / big).toFixed(2) : 0;
        const cls = !r ? "" : r.pnl > 0 ? "cal-up" : r.pnl < 0 ? "cal-down" : "cal-flat";
        cells += `<span class="cal-d ${cls}" style="--a:${a}" title="${key}${r ? ": " + money(r.pnl) + " · " + r.trades + " trade(s)" : ": no trades"}">${d}${r ? `<b>${money(r.pnl)}</b>` : ""}</span>`;
      }
      const name = first.toLocaleString("en-US", {month: "long", year: "numeric"});
      return `<div class="cal"><h4>${esc(name)}</h4><div class="cal-g"><em>Mon</em><em>Tue</em><em>Wed</em><em>Thu</em><em>Fri</em>${cells}</div></div>`;
    }).join("") + `</div>`;
  }

  /** Running total line with each drawdown (total under its best so far) shaded. */
  function equity(daily) {
    if (!daily || daily.length < 2) return "";
    const vals = daily.map((d) => d.total), peaks = [];
    let best = 0;
    vals.forEach((v) => { best = Math.max(best, v); peaks.push(best); });
    const lo = Math.min(0, ...vals), hi = Math.max(0, ...peaks), span = hi - lo || 1;
    const x = (i) => PAD + i * (W - PAD - 8) / (daily.length - 1), y = (v) => 10 + (hi - v) / span * (H - 34);
    const line = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const shade = peaks.map((p, i) => `${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ") + " " +
      vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse().join(" ");
    const last = vals[vals.length - 1], worst = Math.min(...daily.map((d) => d.drawdown));
    return `<figure class="eq"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Running P&L with drawdowns shaded">
      <line x1="${PAD}" x2="${W - 8}" y1="${y(0)}" y2="${y(0)}" class="eq-zero"/>
      <text x="${PAD - 6}" y="${y(hi) + 4}" text-anchor="end">${money(hi)}</text>
      <text x="${PAD - 6}" y="${y(0) + 4}" text-anchor="end">$0</text>
      ${lo < 0 ? `<text x="${PAD - 6}" y="${y(lo) + 4}" text-anchor="end">${money(lo)}</text>` : ""}
      <polygon points="${shade}" class="eq-dd"/><polyline points="${line}" class="eq-line"/>
      <circle cx="${x(vals.length - 1)}" cy="${y(last)}" r="3.5" class="eq-end"/>
      <text x="${PAD}" y="${H - 6}">${esc(daily[0].date)}</text><text x="${W - 8}" y="${H - 6}" text-anchor="end">${esc(daily[daily.length - 1].date)}</text>
    </svg><figcaption>Running total ${money(last)} · shaded = below your best so far · deepest ${money(worst)}</figcaption></figure>`;
  }

  function charts(d) {
    return d && d.daily && d.daily.length ? `<h3>P&amp;L by day</h3>${calendar(d.daily)}<h3>Running total</h3>${equity(d.daily)}` : "";
  }

  // ---------------------------------------------------------------- week review
  function tradeLine(t) {
    return `<li><b>${esc(t.symbol)}</b> ${esc(t.side || "")} ${esc(t.date)} <span class="${t.pnl < 0 ? "neg" : "pos"}">${money(t.pnl)}</span>` +
      `${t.grade ? ` · grade ${esc(t.grade)}` : ""}${t.why ? ` · <i>${esc(t.why)}</i>` : ""}</li>`;
  }
  function renderReview(r) {
    if (!r || r.error) return `<p>${esc((r && r.error) || "Couldn't build the review.")}</p>`;
    const s = r.summary || {};
    const list = (title, items, fn) => items && items.length ? `<h3>${title}</h3><ul class="skips">${items.map(fn).join("")}</ul>` : "";
    return `<p class="ins-sum">${esc(r.from)} to ${esc(r.to)} · ${esc(s.count)} trades · win ${s.win_rate == null ? "–" : esc(s.win_rate) + "%"} · ` +
      `P&amp;L <b class="${s.pnl < 0 ? "neg" : "pos"}">${money(s.pnl)}</b></p>` +
      `<p class="rv-repeat"><b>Repeat next week:</b> ${esc(r.repeat)}</p>` +
      list("Best trades", r.best, tradeLine) + list("Worst trades", r.worst, tradeLine) +
      (r.rules_broken && r.rules_broken.length ? list("Rules broken", r.rules_broken, (b) => `<li>${esc(b.rule)} <span class="small">${esc(b.trade)}</span></li>`)
        : `<h3>Rules broken</h3><p>None this week.</p>`) +
      list("Skips that cost you", r.costly_skips, (k) => `<li><b>${esc(k.symbol)}</b> ${esc(k.side)} ${esc(k.date)} ${esc(k.time)} · ran ${esc(k.outcome.best_pct)}% · <i>${esc(k.reason)}</i></li>`);
  }
  function reviewDialog() {
    let d = document.getElementById("rvDlg");
    if (d) return d;
    d = document.createElement("dialog");
    d.id = "rvDlg"; d.className = "insdlg";
    d.setAttribute("aria-labelledby", "rvH");
    d.innerHTML = `<div class="dlg-head"><h2 id="rvH">Week review</h2><button data-close>Close</button></div><div class="ins-body">Loading…</div>`;
    d.addEventListener("click", (ev) => { if (ev.target.closest("[data-close]") || ev.target === d) d.close(); });
    document.body.appendChild(d);
    return d;
  }
  async function openReview(nowQuery) {
    const d = reviewDialog();
    d.querySelector("h2").textContent = "Week review";
    d.querySelector(".ins-body").textContent = "Loading…";
    d.showModal();
    let data;
    try { data = await (await fetch("/api/review" + (nowQuery ? nowQuery() : ""), {cache: "no-store"})).json(); } catch (e) { data = {error: "Couldn't reach the tracker."}; }
    d.querySelector(".ins-body").innerHTML = renderReview(data);
  }

  // ---------------------------------------------------------------- morning brief
  const pctTxt = (v) => v == null ? "–" : (v > 0 ? "+" : "") + Number(v).toFixed(2) + "%";
  const usd = (v) => v == null ? "–" : "$" + v;
  function briefRow(s) {
    const p = s.pre || {}, y = s.yesterday || {};
    return `<tr><td><b>${esc(s.symbol)}</b></td><td class="${p.gap_pct == null ? "" : p.gap_pct < 0 ? "neg" : "pos"}">${pctTxt(p.gap_pct)}</td>` +
      `<td>${p.low == null ? "–" : usd(p.low) + "–" + usd(p.high)}</td><td>${usd(y.high)}</td><td>${usd(y.low)}</td><td>${usd(y.close)}</td></tr>`;
  }
  function renderBrief(b) {
    if (!b || b.error) return `<p>${esc((b && b.error) || "Couldn't build the brief.")}</p>`;
    const r = b.rules || {}, ent = r.entries || [];
    const ev = (b.events_today || []).length
      ? `<p class="rv-repeat">⚑ ${b.events_today.map((e) => `<b>${esc(e.label)}</b> ${esc(e.why)}`).join(" · ")}</p>` : "<p>No market events today.</p>";
    const rows = (b.stocks || []).map(briefRow).join("");
    const coming = (b.upcoming || []).filter((e) => e.in_days > 0).map((e) => `<p class="small">Coming: ${esc(e.date)} ${esc(e.label)}</p>`).join("");
    return `<p class="ins-sum">${esc(b.date)} · read at ${esc(b.now)} ET</p>${ev}` +
      `<h3>Your rules today</h3><p>Entries ${esc(ent[0])}–${esc(ent[1])} after the 30-min opening range · flat by <b>${esc(r.flat_by)}</b> · ` +
      `${esc(r.max_trades)} trades · stop the day at −$${esc(r.max_loss)} · up to $${esc(r.max_option_order)} and −$${esc(r.max_option_loss)} an option · ` +
      `stop −${esc(r.stop_pct)}%, sell half at +${esc(r.take_profit_pct)}%</p>` +
      (rows ? `<h3>Stocks to watch (biggest gap first)</h3><table class="ins"><thead><tr><th></th><th>Gap</th><th>Pre-market range</th>` +
        `<th>Yest. high</th><th>Yest. low</th><th>Yest. close</th></tr></thead><tbody>${rows}</tbody></table>` : "<p>No stocks on your board yet.</p>") + coming;
  }
  async function openBrief() {
    const d = reviewDialog();
    d.querySelector("h2").textContent = "Morning brief";
    d.querySelector(".ins-body").textContent = "Loading…";
    d.showModal();
    let data;
    try { data = await (await fetch("/api/brief", {cache: "no-store"})).json(); } catch (e) { data = {error: "Couldn't reach the tracker."}; }
    d.querySelector(".ins-body").innerHTML = renderBrief(data);
  }

  // ---------------------------------------------------------------- setups tested
  function renderSetups(r) {
    if (!r || r.error) return `<p>${esc((r && r.error) || "Couldn't run the test.")}</p>`;
    const rows = Object.values(r.setups || {}).map((s) => s.trades
      ? `<tr><td><b>${esc(s.name)}</b></td><td>${s.trades}</td><td>${s.win_rate}%</td><td class="${s.avg_pct < 0 ? "neg" : "pos"}">${s.avg_pct > 0 ? "+" : ""}${s.avg_pct}%</td>` +
        `<td>+${s.best_pct}% / ${s.worst_pct}%</td><td class="${s.usd < 0 ? "neg" : "pos"}">${money(s.usd)}</td></tr>`
      : `<tr><td><b>${esc(s.name)}</b></td><td colspan="5">no trades</td></tr>`).join("");
    const better = `<p class="rv-repeat">${r.better ? `Better so far: <b>${esc(r.setups[r.better].name)}</b>` : "No clear winner yet: the two are within 1% a trade (or too few trades). Trade the one you follow best."}</p>`;
    return `<p class="ins-sum">${esc((r.symbols || []).join(", "))} · ${esc(r.days)} days of 5-minute bars · your exits</p>${better}` +
      `<table class="ins"><thead><tr><th>Setup</th><th>Trades</th><th>Win</th><th>Avg</th><th>Best / worst</th><th>On $${esc(r.order_usd)} orders</th></tr></thead><tbody>${rows}</tbody></table>` +
      `<p class="small">Estimate: option % = stock % × ${esc(r.leverage)}. Real options also lose value over time and to spreads. Use it to compare the two setups, not as a promise.</p>`;
  }
  async function loadSetups(box) {
    box.innerHTML = `<h3>Setups tested</h3><p class="small">Testing on ~60 days of bars…</p>`;
    let data;
    try { data = await (await fetch("/api/setups", {cache: "no-store"})).json(); } catch (e) { data = {error: "Couldn't reach the tracker."}; }
    box.innerHTML = `<h3>Setups tested</h3>` + renderSetups(data);
  }

  window.Results = {charts, openReview, openBrief, loadSetups, calendar, equity};
})();
