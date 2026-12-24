// Trade drawer: one trade in detail, opened from the Results list. Milestone track (low before peak, entry, peak,
// your sell-ladder steps), playback in time order, why you took it and your grade, the market at entry, and your
// rules checked at that moment. ‹ › page through the list; Esc or × closes and focus goes back to the row.
"use strict";
(function () {
  const {esc, px, pct, time12, spark} = window.WsUtil;

  function track(t, o) {
    if (!o) return `<div class="empty">No recorded price path for this trade, so there are no peak or step numbers. Trades marked taken on the Desk are recorded from then on.</div>`;
    const lo = Math.min(o.low_pct, 0), hi = Math.max(o.peak_pct, o.steps[o.steps.length - 1]) + 5;
    const at = (p) => ((p - lo) / (hi - lo) * 100).toFixed(1) + "%";
    return `<div class="mt" role="img" aria-label="Low before peak ${pct(o.low_pct)}, peak ${pct(o.peak_pct)}">` +
      `<i class="mt-fill" style="left:${at(o.low_pct)};width:calc(${at(o.peak_pct)} - ${at(o.low_pct)})"></i>` +
      `<i class="mt-mark low" style="left:${at(o.low_pct)}"><span>▾ Low ${pct(o.low_pct)}</span></i>` +
      `<i class="mt-mark entry" style="left:${at(0)}"><span>Entry</span></i>` +
      `<i class="mt-mark peak" style="left:${at(o.peak_pct)}"><span>◆ Peak ${pct(o.peak_pct)}</span></i>` +
      o.milestones.map((m) => `<i class="mt-step ${m.reached ? "hit" : ""}" style="left:${at(m.pct)}"></i>`).join("") + `</div>` +
      `<div class="mt-cols">${[{label: "Entry", price: t.entry, note: "what you paid"}].concat(o.milestones.map((m) =>
        ({label: "+" + m.pct + "%", price: m.price, note: m.reached ? "✓ " + time12(m.at) : "—", hit: m.reached}))).map((c) =>
        `<div class="${c.hit ? "hit" : ""}"><span>${esc(c.label)}</span><b>${px(c.price)}</b><small>${esc(c.note)}</small></div>`).join("")}</div>` +
      `<p class="meta">Peak ${pct(o.peak_pct)} (${px(o.peak)}) at ${time12(o.peak_at)} · ${o.to_peak_min} min after entry` +
      `${o.ratio ? ` · peak ÷ dip ${o.ratio}×` : ""}. After your exit it went to ${pct(o.day_peak_pct)} by ${time12(o.day_peak_at)}.` +
      `${o.stop_cut_winner ? ` <b class="warn-t">Your −${o.stop_pct}% stop cut a winner here.</b>` : ""}</p>` +
      `<div class="dr-spark">${spark(o.day_spark, t.entry, 420, 64)}<span class="meta">Bid from entry to 4:00 PM</span></div>`;
  }
  function context(c) {
    if (!c) return `<p class="meta">Not recorded (the trade came in before entry snapshots, or from outside the Desk).</p>`;
    const g = c.gamma, l = c.lean, r = c.range, w = c.walls;
    const rows = [
      ["Window", c.window],
      ["SPY gamma", g ? `${g.regime} · ${pct(g.to_flip_pct, 2)} to flip${g.state === "stale" ? " (last session)" : ""}` : null],
      ["Index lean", l ? `${l.lean}${l.weight === "half" ? " (half)" : ""}${l.posture === "sit_aside" ? " · sit aside" : ""} since ${l.time} · ${l.rule_id}` : null],
      ["Opening range", r ? `${r.low} – ${r.high} · chase ${r.chase_limit} / ${r.chase_limit_put}` : null],
      ["Nearest walls", w ? `${w.above ? w.above.replace("_", " ") + " " + pct(w.above_pct, 2) : "–"} · ${w.below ? w.below.replace("_", " ") + " " + pct(w.below_pct, 2) : "–"}` : null],
      ["Stock at entry", c.stock_at], ["Cost", "$" + Math.round(c.cost) + (c.max_order ? " of $" + c.max_order : "")],
    ];
    return `<dl class="kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v == null ? `<span class="small">not recorded</span>` : esc(v)}</dd>`).join("")}</dl>`;
  }
  function review(d) {
    const plan = window.WsUtil.planWord(d.grade);
    if (!plan && !d.went_right && !d.would_change) {
      return `<section><h3>Review</h3><p class="meta">${d.status === "open" ? "You can review it when you sell the last contracts." : "Not reviewed."}</p></section>`;
    }
    const rows = [["Followed plan", plan ? `${plan} (grade ${d.grade})` : null], ["Went right", d.went_right], ["Would change", d.would_change]];
    return `<section><h3>Review</h3><dl class="kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v ? esc(v) : `<span class="small">not answered</span>`}</dd>`).join("")}</dl></section>`;
  }
  function body(d) {
    const o = d.outcome;
    const status = d.status === "open" ? "Open" : o && o.stopped ? "Stopped" : "Closed";
    return `<header class="dr-h"><div><h2 id="drH">${esc(d.label)}</h2><p class="meta"><span class="pill ${status === "Stopped" ? "bad" : status === "Open" ? "info" : ""}">${status}</span>` +
      ` In ${px(d.entry)} at ${time12(d.entry_time)} ET · ${esc(d.date)} · ${d.qty || "?"} contracts</p></div><span class="spacer"></span>` +
      `<button class="iconbtn" type="button" data-dnav="${esc(d.prev || "")}" ${d.prev ? "" : "disabled"} aria-label="Newer trade">‹</button>` +
      `<span class="meta">${d.index}/${d.of}</span>` +
      `<button class="iconbtn" type="button" data-dnav="${esc(d.next || "")}" ${d.next ? "" : "disabled"} aria-label="Older trade">›</button>` +
      `<button class="iconbtn" type="button" data-dclose aria-label="Close">×</button></header><div class="dr-b">` +
      `<section><h3>Milestones <span class="meta">at the bid</span></h3>${track(d, o)}</section>` +
      `<section><h3>Playback</h3><ol class="pb">${d.playback.map((e) => `<li><span>${time12(e.at)}</span><b>${esc(e.what)}</b><span>${px(e.price)}</span><span class="${e.pct > 0 ? "up" : e.pct < 0 ? "down" : ""}">${pct(e.pct)}</span></li>`).join("")}</ol></section>` +
      `<section><h3>Why I took it</h3><p>${esc(d.why || "No reason saved.")}</p></section>` + review(d) +
      `<section><h3>Context at entry</h3>${context(d.context)}</section>` +
      `<section><h3>Rules check</h3><ul class="rc">${d.rules.map((r) => `<li class="${r.ok === true ? "ok" : r.ok === false ? "no" : ""}"><i>${r.ok === true ? "✓" : r.ok === false ? "✗" : "?"}</i>${esc(r.rule)}<span class="small">${esc(r.why || "")}</span></li>`).join("")}</ul></section>` +
      `</div>`;
  }

  function create() {
    const el = document.createElement("aside");
    el.className = "drawer";
    el.setAttribute("role", "dialog");
    el.setAttribute("aria-modal", "false");
    el.setAttribute("aria-labelledby", "drH");
    el.hidden = true;
    document.body.appendChild(el);
    let opener = null, openId = null, params = {};
    async function show(id) {
      openId = id;
      el.hidden = false;
      el.innerHTML = `<div class="dr-b"><span class="skel" style="width:60%"></span></div>`;
      try {
        const r = await fetch("/api/trade?" + new URLSearchParams({...params, id}), {cache: "no-store"});
        const d = await r.json();
        if (openId !== id) return;
        el.innerHTML = r.ok ? body(d) : `<div class="dr-b err">${esc(d.error || "Trade not found.")} <button class="btn" type="button" data-dclose>Close</button></div>`;
      } catch (e) { el.innerHTML = `<div class="dr-b err">Tracker not responding. <button class="btn" type="button" data-dclose>Close</button></div>`; }
      const first = el.querySelector("[data-dclose]");
      if (first) first.focus();
    }
    function close() {
      el.hidden = true; openId = null;
      const back = opener && (opener.isConnected ? opener : document.querySelector(`[data-trade="${CSS.escape(opener.dataset.trade || "")}"]`));
      if (back) back.focus();
    }
    el.addEventListener("click", (e) => {
      const nav = e.target.closest("[data-dnav]");
      if (nav && nav.dataset.dnav) show(nav.dataset.dnav);
      if (e.target.closest("[data-dclose]")) close();
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !el.hidden) close(); });
    return {open(id, from, filters) { opener = from || null; params = filters || {}; show(id); }, close};
  }

  const STYLES = `
.drawer{position:fixed;top:64px;right:0;bottom:0;width:min(560px,100vw);background:var(--card);border-left:1px solid var(--line);
  box-shadow:-12px 0 32px rgba(10,15,26,.18);z-index:40;display:flex;flex-direction:column}
.drawer[hidden]{display:none}
.dr-h{display:flex;align-items:center;gap:8px;padding:16px 18px;border-bottom:1px solid var(--line)}
.dr-h h2{margin:0;font-size:17px}.dr-h .meta{margin:4px 0 0;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.dr-h .iconbtn:disabled{opacity:.35;cursor:default}
.dr-b{overflow:auto;padding:16px 18px 40px;display:flex;flex-direction:column;gap:18px}
.dr-b h3{margin:0 0 8px;font-size:14px}.dr-b section p{margin:4px 0;font-size:13.5px}
.mt{position:relative;height:44px;margin:28px 6px 8px;border-radius:999px;background:var(--soft)}
.mt-fill{position:absolute;top:18px;height:8px;border-radius:999px;background:color-mix(in srgb,var(--buy) 45%,transparent)}
.mt-mark,.mt-step{position:absolute;top:8px;bottom:8px;width:2px;margin-left:-1px;font-style:normal}
.mt-mark.entry{background:var(--ink)}.mt-mark.low{background:var(--sell)}.mt-mark.peak{background:var(--buy)}
.mt-mark span{position:absolute;top:-24px;left:50%;transform:translateX(-50%);font:600 11px var(--mono);white-space:nowrap;color:var(--muted)}
.mt-mark.low span{color:var(--sell);top:auto;bottom:-24px}.mt-mark.peak span{color:var(--buy)}
.mt-step{background:var(--line);width:3px}.mt-step.hit{background:var(--buy)}
.mt-cols{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-top:22px}
.mt-cols div{border:1px solid var(--line);border-radius:12px;padding:8px 10px;display:flex;flex-direction:column;font-size:12px;color:var(--muted)}
.mt-cols b{font-size:14px;color:var(--ink)}.mt-cols .hit{border-color:var(--buy)}.mt-cols .hit small{color:var(--buy)}
.dr-spark{display:flex;flex-direction:column;gap:4px;margin-top:8px}.dr-spark .spk{width:100%;height:auto}
.warn-t{color:var(--warn)}
.pb{list-style:none;margin:0;padding:0;border-left:2px solid var(--line)}
.pb li{display:grid;grid-template-columns:76px 1fr 64px 56px;gap:8px;padding:6px 0 6px 12px;font-size:13px;position:relative}
.pb li::before{content:"";position:absolute;left:-5px;top:11px;width:8px;height:8px;border-radius:50%;background:var(--mid)}
.kv{display:grid;grid-template-columns:130px 1fr;gap:6px 12px;margin:0;font-size:13px}.kv dt{color:var(--muted)}.kv dd{margin:0}
.rc{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;font-size:13.5px}
.rc li{display:grid;grid-template-columns:22px 1fr;gap:2px 6px}.rc li span{grid-column:2}
.rc i{font-style:normal;font-weight:700;color:var(--muted)}.rc .ok i{color:var(--buy)}.rc .no i{color:var(--sell)}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsDrawer = {create};
})();
