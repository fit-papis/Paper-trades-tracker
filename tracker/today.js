// The Today strip under the header (your limits, how today is going, the lock, market events), the
// light/dark switch, keyboard shortcuts and the "My results" dialog. Information only.
(function () {
  "use strict";
  const POLL_MS = 60000;
  const THEMES = ["auto", "light", "dark"];
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const money = (v) => v == null ? "–" : (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(0);
  const store = {
    get(k, d) { try { const v = localStorage.getItem("tt-" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("tt-" + k, JSON.stringify(v)); } catch (e) { /* private window: fine */ } },
  };

  // ---------------------------------------------------------------- theme
  function applyTheme(t) {
    if (t === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", t);
  }
  function themeButton() {
    const b = document.createElement("button");
    b.className = "themebtn";
    const draw = () => { const t = store.get("theme", "auto"); b.textContent = {auto: "◐", light: "☀", dark: "☾"}[t]; b.title = "Colours: " + t + " (click to change; the Live Desk stays dark)"; b.setAttribute("aria-label", b.title); };
    b.onclick = () => { const t = THEMES[(THEMES.indexOf(store.get("theme", "auto")) + 1) % THEMES.length]; store.set("theme", t); applyTheme(t); draw(); };
    applyTheme(store.get("theme", "auto")); draw();
    return b;
  }

  // ---------------------------------------------------------------- the strip
  /** used and max are numbers; show(n) formats them. */
  function meter(label, used, max, bad, show) {
    const fmt = show || ((n) => n);
    const pct = max ? Math.min(100, Math.round(used / max * 100)) : 0;
    const cls = bad || pct >= 100 ? "bad" : pct >= 66 ? "warn" : "ok";
    return `<span class="ts-item ${cls}" title="${esc(label)}"><b>${esc(label)}</b> ${esc(fmt(used))}${max != null ? " / " + esc(fmt(max)) : ""}` +
           (max ? `<i class="ts-bar"><i style="width:${pct}%"></i></i>` : "") + `</span>`;
  }
  /** 4:00 to 10:59 ET: the brief button stands out. now is "YYYY-MM-DD HH:MM". */
  function morning(now) {
    const h = Number(String(now || "").slice(11, 13));
    return h >= 4 && h <= 10;
  }
  function eventLine(e) {
    const when = e.in_days === 0 ? "Today" : e.in_days === 1 ? "Tomorrow" : `In ${e.in_days} days`;
    return `${when}: ${esc(e.label)}`;
  }
  function render(el, t) {
    if (!t || t.error) { el.innerHTML = `<div class="ts-row"><span class="small">${esc((t && t.error) || "Today's numbers aren't available.")}</span><span class="spacer"></span></div>`; return; }
    const lock = t.lock || {};
    const loss = Math.round(t.loss || 0);
    const evToday = t.events_today || [];
    const next = (t.upcoming || []).find((e) => e.in_days > 0);
    const banner = evToday.length
      ? `<div class="ts-banner ${evToday.some((e) => e.kind === "holiday") ? "closed" : ""}" role="status">⚑ ${evToday.map((e) => `<b>${esc(e.label)}</b> ${esc(e.why)}`).join(" · ")}</div>` : "";
    el.innerHTML = banner + `<div class="ts-row">` +
      `<span class="ts-item"><b>Rules</b> entries ${esc(t.entries[0])}–${esc(t.entries[1])} · flat by ${esc(t.flat_by)} · max ${money(t.max_option_order)} an option</span>` +
      meter("Trades", t.trades, t.max_trades) +
      meter("Loss today", loss, t.max_loss, lock.locked, money) +
      `<span class="ts-item ${t.pnl < 0 ? "bad" : t.pnl > 0 ? "ok" : ""}"><b>P&amp;L</b> ${money(t.pnl)}</span>` +
      (t.losses_in_a_row >= 2 ? `<span class="ts-item warn"><b>Losses in a row</b> ${esc(t.losses_in_a_row)}</span>` : "") +
      (lock.locked ? `<span class="ts-item bad"><b>Locked</b> ${esc(lock.why)}</span>` : "") +
      (next ? `<span class="ts-item muted"><b>Next</b> ${eventLine(next)}</span>` : "") +
      `<span class="spacer"></span><button class="ts-btn${morning(t.now) ? " ts-hot" : ""}" data-brief title="Events, your rules, gaps and yesterday's levels">Morning brief</button>` +
      `<button class="ts-btn" data-insights>My results</button>` +
      `<button class="ts-btn${/^\d{4}-\d{2}-\d{2}/.test(t.now || "") && new Date(t.now.slice(0, 10) + "T12:00").getDay() === 5 ? " ts-hot" : ""}" data-review title="Best and worst trades, rules broken, skips that cost you">Week review</button>` +
      `<a class="ts-btn" href="/health" target="_blank" rel="noopener" title="Live prices, Yahoo, backups, privacy">Health</a>` +
      `</div>`;
  }

  // ---------------------------------------------------------------- my results (journal insights)
  function sliceTable(title, rows) {
    if (!rows || !rows.length) return "";
    return `<h3>${esc(title)}</h3><table class="ins"><thead><tr><th></th><th>Trades</th><th>Win %</th><th>Avg</th><th>Total</th></tr></thead><tbody>` +
      rows.map((r) => `<tr><td>${esc(r.slice)}</td><td>${esc(r.count)}</td><td>${r.win_rate == null ? "–" : esc(r.win_rate)}</td>` +
        `<td class="${r.avg < 0 ? "neg" : "pos"}">${money(r.avg)}</td><td class="${r.pnl < 0 ? "neg" : "pos"}">${money(r.pnl)}</td></tr>`).join("") + `</tbody></table>`;
  }
  function renderInsights(d) {
    if (!d || d.error) return `<p>${esc((d && d.error) || "Couldn't read your journal.")}</p>`;
    const o = d.overall || {};
    if (!o.count) return `<p>No trades in your journal yet. Log one with <code>python3 track.py journal add … --side call</code> and it shows up here.</p>`;
    const skips = (d.skips || []).slice(0, 12);
    return `<p class="ins-sum">${esc(o.count)} trades · win ${o.win_rate == null ? "–" : esc(o.win_rate) + "%"} · total ${money(o.pnl)} · ` +
      `worst losing streak <b>${esc(d.max_losses_in_a_row)}</b> in a row · deepest drawdown <b>${money(d.max_drawdown)}</b>${d.drawdown_low_on ? " (" + esc(d.drawdown_low_on) + ")" : ""}</p>` +
      sliceTable("Call vs put", d.by_side) + sliceTable("Time of day", d.by_time) + sliceTable("Which trade of the day", d.by_number) + sliceTable("By grade (how well you followed your plan)", d.by_grade) +
      (window.Results ? Results.charts(d) : "") +
      (skips.length ? `<h3>Signals you skipped</h3><ul class="skips">` + skips.map((s) => `<li><b>${esc(s.symbol)}</b> ${esc(s.side)} ${esc(s.date)} ${esc(s.time)} at $${esc(s.price)}` +
        ` · <i>${esc(s.reason)}</i> → ${s.outcome ? esc(s.outcome.verdict) + ` (best ${esc(s.outcome.best_pct)}%, close ${esc(s.outcome.close_pct)}%)` : "no bars yet"}</li>`).join("") + `</ul>` : "");
  }
  function dialog() {
    let d = document.getElementById("insDlg");
    if (d) return d;
    d = document.createElement("dialog");
    d.id = "insDlg";
    d.setAttribute("aria-labelledby", "insH");
    d.innerHTML = `<div class="dlg-head"><h2 id="insH">My results</h2><button data-close>Close</button></div><div class="ins-body">Loading…</div>`;
    d.addEventListener("click", (ev) => { if (ev.target.closest("[data-close]") || ev.target === d) d.close(); });
    document.body.appendChild(d);
    return d;
  }
  async function openInsights(nowQuery) {
    const d = dialog();
    d.querySelector(".ins-body").textContent = "Loading…";
    d.showModal();
    let data;
    try { data = await (await fetch("/api/insights" + nowQuery(), {cache: "no-store"})).json(); } catch (e) { data = {error: "Couldn't reach the tracker."}; }
    d.querySelector(".ins-body").innerHTML = renderInsights(data) + `<section class="ins-setups"></section>`;
    if (window.Results) Results.loadSetups(d.querySelector(".ins-setups"));
  }

  // ---------------------------------------------------------------- keyboard
  function keys(opts) {
    document.addEventListener("keydown", (ev) => {
      if (ev.metaKey || ev.ctrlKey || ev.altKey || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
      if (ev.key === "Escape") {
        const open = document.querySelector("dialog[open]");
        if (open) { open.close(); ev.preventDefault(); }
        opts.toDesk("Escape");
        return;
      }
      const go = {d: "desk", t: "tracker", f: "flow"}[ev.key.toLowerCase()];
      if (go) { location.hash = go; ev.preventDefault(); return; }
      if (["1", "5"].includes(ev.key) && opts.view() === "desk") { opts.toDesk(ev.key); ev.preventDefault(); return; }
      if (ev.key === "?") { opts.toast("Keys: D Live Desk · T Tracker · F Options flow · 1 / 5 chart 15-min / 5-min (desk) · Esc close"); }
    });
  }

  window.TodayStrip = {
    mount(el, opts) {
      const nowQuery = opts.nowQuery || (() => "");
      const tb = themeButton();
      el.addEventListener("ts-drawn", () => { const r = el.querySelector(".ts-row"); if (r && !r.contains(tb)) r.appendChild(tb); });
      el.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-insights]")) openInsights(nowQuery);
        if (ev.target.closest("[data-review]") && window.Results) Results.openReview(nowQuery);
        if (ev.target.closest("[data-brief]") && window.Results) Results.openBrief();
      });
      async function poll() {
        if (document.visibilityState !== "visible") return;
        try { render(el, await (await fetch("/api/today" + nowQuery(), {cache: "no-store"})).json()); }
        catch (e) { render(el, {error: "Can't reach the tracker right now."}); }
        el.dispatchEvent(new Event("ts-drawn"));
      }
      poll();
      setInterval(poll, POLL_MS);
      document.addEventListener("visibilitychange", poll);
      keys(opts);
      return {refresh: poll};
    },
  };
})();
