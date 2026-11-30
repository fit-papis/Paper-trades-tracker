// Pre-trade checklist and dealer levels, shared by the stock and options trade cards.
// The order steps stay hidden until every auto check passes and you tick the four habits.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const ticks = {};  // card key -> {item: true}; kept across the card's auto-refresh

  const style = document.createElement("style");
  style.textContent = `
.hb-check{background:var(--bg);border-radius:10px;padding:9px 11px;display:flex;flex-direction:column;gap:4px}
.hb-check h4{margin:0 0 2px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.hb-auto{font-size:12.5px}.hb-auto.ok::before{content:"✓ ";color:var(--buy);font-weight:700}
.hb-auto.no{color:var(--sell)}.hb-auto.no::before{content:"✗ ";font-weight:700}
.hb-check label{display:flex;gap:7px;align-items:flex-start;font-size:12.5px;cursor:pointer}
.hb-check input{margin-top:2px;width:15px;height:15px}
.hb-gate.closed{display:none}
.hb-wait{font-size:12px;color:var(--muted)}
.hb-dealers .hb-lv{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0}
.hb-dealers .hb-lv span{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:2px 8px;font-size:12px;font-variant-numeric:tabular-nums}
.hb-dealers ul{margin:4px 0 0;padding-left:18px;font-size:12px}`;
  document.head.appendChild(style);

  function ready(key, list) {
    const done = ticks[key] || {};
    return list.passed && list.manual.every((m) => done[m.key]);
  }

  // checklist + the gated body; key identifies the card (symbol, kind, day)
  function gate(key, list, body) {
    if (!list) return body;
    const done = ticks[key] || {};
    const auto = list.auto.map((a) => `<div class="hb-auto ${a.ok ? "ok" : "no"}">${esc(a.label)}</div>`).join("");
    const manual = list.manual.map((m) => `<label><input type="checkbox" data-hbkey="${esc(key)}" data-hbitem="${esc(m.key)}"
      ${done[m.key] ? "checked" : ""} ${list.passed ? "" : "disabled"}> ${esc(m.label)}</label>`).join("");
    const open = ready(key, list);
    const wait = list.passed ? "Tick all four to show the order steps." : "A check above failed: no order steps for this one.";
    return `<div class="hb-check"><h4>Before you buy</h4>${auto}${manual}
      <div class="hb-wait" data-hbwait="${esc(key)}" ${open ? "hidden" : ""}>${wait}</div></div>
      <div class="hb-gate ${open ? "" : "closed"}" data-hbgate="${esc(key)}">${body}</div>`;
  }

  function dealers(g) {
    if (!g) return "";
    if (g.error) return `<div class="tc-box hb-dealers"><h4>Dealer levels</h4><div class="tc-note">${esc(g.error)}</div></div>`;
    const lv = (k, v) => v == null ? "" : `<span>${k} <b>$${esc(v)}</b></span>`;
    return `<div class="tc-box hb-dealers"><h4>Dealer levels · ${esc(g.regime)} gamma</h4>
      <div class="hb-lv">${lv("Call wall", g.call_wall)}${lv("Put wall", g.put_wall)}${lv("Flip", g.flip)}</div>
      <ul>${(g.read || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      <div class="tc-note">Estimate from open interest (updates once a day); the dealer side is assumed. Info only.</div></div>`;
  }

  document.addEventListener("change", (ev) => {
    const d = ev.target.dataset || {};
    if (!d.hbkey) return;
    ticks[d.hbkey] = {...(ticks[d.hbkey] || {}), [d.hbitem]: ev.target.checked};
    const scope = ev.target.closest(".tc") || document;
    const boxes = [...scope.querySelectorAll(`[data-hbkey="${CSS.escape(d.hbkey)}"]`)];
    const open = boxes.length > 0 && boxes.every((b) => b.checked && !b.disabled);
    const g = scope.querySelector(`[data-hbgate="${CSS.escape(d.hbkey)}"]`);
    const w = scope.querySelector(`[data-hbwait="${CSS.escape(d.hbkey)}"]`);
    if (g) g.classList.toggle("closed", !open);
    if (w) w.hidden = open;
  });

  // the checklist re-checked for the contract you picked (the server checked the suggested one)
  function forRisk(list, risk) {
    if (!list || risk == null) return list;
    const cap = list.cap, ok = cap == null || risk <= cap + 0.01;
    const auto = list.auto.map((a) => a.key !== "risk" ? a
      : {...a, ok, label: `Risk $${risk.toFixed(2)} ≤ your $${cap == null ? "–" : Math.round(cap)} cap`});
    return {...list, auto, passed: auto.every((a) => a.ok)};
  }

  window.Habits = {gate, dealers, forRisk};
})();
