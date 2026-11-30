// Live Desk extras: per-stock context chips (relative volume, strength vs SPY/QQQ, expected move, IV rank),
// the live card for each option you hold (profit now, progress to the next sell step, stop, time left),
// the "I bought this" / "Sold" / "Skip it" forms, and keyboard shortcuts. Information only: no orders.
"use strict";
(function () {
  const CONTEXT_MS = 60000, HELD_MS = 15000;
  const TOKEN = window.TT_TOKEN || "";
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const money = (v) => v == null || !isFinite(v) ? "–" : (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(2);
  const signed = (v, d = 1) => v == null ? "–" : (v > 0 ? "+" : "") + Number(v).toFixed(d);
  let ctx = {}, ctxAt = 0, ctxBusy = false, held = [], heldErr = "", onChange = () => {};

  async function post(path, body) {
    const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": TOKEN}, body: JSON.stringify(body)});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "Not saved");
    return d;
  }

  // ---------------------------------------------------------------- context chips
  async function loadContext(symbols) {
    if (ctxBusy || !symbols.length || Date.now() - ctxAt < CONTEXT_MS) return;
    ctxBusy = true;
    try {
      const r = await fetch("/api/desk-context?symbols=" + encodeURIComponent(symbols.join(",")), {cache: "no-store"});
      if (r.ok) { ctx = (await r.json()).stocks || {}; ctxAt = Date.now(); onChange(); }
    } catch (e) { /* the chips just stay as they were */ } finally { ctxBusy = false; }
  }
  function chips(sym) {
    const c = ctx[sym];
    if (!c) return "";
    const out = [];
    if (c.rvol) out.push(`<span class="cx cx-${c.rvol.rvol >= 1.5 ? "hot" : c.rvol.rvol <= 0.7 ? "cold" : ""}" title="Volume so far today vs the last ${c.rvol.days} sessions at this time">RVOL ${c.rvol.rvol.toFixed(1)}× ${esc(c.rvol.word)}</span>`);
    if (c.rs) out.push(`<span class="cx ${c.rs.vs_spy > 0.3 ? "cx-up" : c.rs.vs_spy < -0.3 ? "cx-down" : ""}" title="Today's % change minus SPY's and QQQ's">vs SPY ${signed(c.rs.vs_spy, 2)} · QQQ ${signed(c.rs.vs_qqq, 2)}</span>`);
    const em = c.expected_move;
    const stale = c.live === false ? " · last quotes" : "";
    if (em) out.push(`<span class="cx${stale ? " cx-cold" : ""}" title="At-the-money straddle for the ${esc(c.expiry)} expiry: the move the options price in">±${money(em.move)} (${em.pct}%) by ${esc((c.expiry || "").slice(5).replace("-", "/"))} · ${money(em.low)}–${money(em.high)}${stale}</span>`);
    const ir = c.iv_rank;
    if (ir && ir.iv != null) out.push(`<span class="cx ${ir.rank >= 60 ? "cx-warn" : ""}" title="Where today's at-the-money IV sits in its own history">IV ${ir.iv}%${ir.rank == null ? " · rank " + esc(ir.word) : " · rank " + ir.rank + " (" + esc(ir.word) + ")"}</span>`);
    return out.length ? `<div class="cxs">${out.join("")}</div>` : "";
  }

  // ---------------------------------------------------------------- the options you hold
  async function loadHeld() {
    try {
      const r = await fetch("/api/held-options", {cache: "no-store"});
      const d = await r.json();
      held = d.held || []; heldErr = r.ok ? "" : d.error || "";
    } catch (e) { heldErr = "Tracker not responding"; }
    drawHeld();
  }
  function mins(n) { return n >= 60 ? Math.floor(n / 60) + "h " + (n % 60) + "m" : n + "m"; }
  function heldCard(p) {
    const up = (p.pnl_pct || 0) >= 0, nxt = p.next;
    const prog = p.progress == null ? null : Math.round(p.progress * 100);
    const warn = p.hit_stop ? `<div class="hd-alert">At or under your stop (${money(p.stop_px)}): sell it.</div>`
      : p.minutes_left <= 10 ? `<div class="hd-alert">${p.minutes_left ? mins(p.minutes_left) + " to flat-by: get out." : "Past flat-by: sell what's left."}</div>`
      : nxt && p.mark != null && p.mark >= nxt.at_px ? `<div class="hd-alert ok">Sell ${nxt.sell_qty || "some"} now: it reached ${money(nxt.at_px)} (+${nxt.pct}%).</div>` : "";
    return `<article class="hd ${p.hit_stop ? "hd-stop" : up ? "hd-up" : "hd-down"}">
      <div class="hd-h"><b>${esc(p.label)}</b><span class="ag-role">HOLDING ${p.qty_left} of ${p.qty_start}</span>
        <span class="hd-pnl num ${up ? "up" : "down"}">${p.pnl_pct == null ? "no price" : signed(p.pnl_pct) + "% · " + money(p.pnl_usd)}</span></div>
      <div class="hd-row num"><span>paid ${money(p.entry)}</span><span>now ${p.mark == null ? "–" : money(p.mark)}</span>
        <span>stop <b class="down">${money(p.stop_px)}</b> <i>${esc(p.stop_why)}</i></span><span>⏱ ${mins(p.minutes_left)} to flat-by</span></div>
      ${nxt ? `<div class="hd-bar" title="From what you paid to the next sell step"><i style="width:${prog || 0}%"></i></div>
        <div class="hd-next">Next: sell ${nxt.sell_qty || "some"} at <b class="num">${money(nxt.at_px)}</b> (+${nxt.pct}%) · ${prog == null ? "" : prog + "% of the way"}</div>`
        : `<div class="hd-next">All sell steps done: trail the rest under the stop.</div>`}
      ${p.realized ? `<div class="hd-next">Banked so far: <b class="num ${p.realized >= 0 ? "up" : "down"}">${money(p.realized)}</b></div>` : ""}
      ${warn}
      <div class="hd-act"><button data-sold="${esc(p.id)}" data-next="${nxt ? nxt.sell_qty || "" : ""}" data-px="${p.mark || ""}">I sold some</button>
        <button data-remove="${esc(p.id)}" class="ghost">Remove (entered by mistake)</button></div></article>`;
  }
  function drawHeld() {
    const box = document.getElementById("held");
    if (!box) return;
    box.hidden = !held.length && !heldErr;
    box.innerHTML = heldErr ? `<div class="banner">${esc(heldErr)}</div>` : held.map(heldCard).join("");
  }

  // ---------------------------------------------------------------- forms (in a dialog, so the 1-second redraw can't wipe them)
  function form(title, fields, submit) {
    const d = document.getElementById("dxForm");
    d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${fields}
      <p class="dx-err" role="alert"></p><div class="dx-btns"><button value="cancel" type="button" data-cancel>Cancel</button><button class="primary" value="ok">Save</button></div></form>`;
    const f = d.querySelector("form");
    f.querySelector("[data-cancel]").onclick = () => d.close();
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      try { await submit(new FormData(f)); d.close(); loadHeld(); }
      catch (e) { f.querySelector(".dx-err").textContent = e.message; }
    };
    d.showModal();
    const first = f.querySelector("input");
    if (first) first.focus();
  }
  const field = (name, label, value, attrs) => `<label>${esc(label)} <input name="${name}" value="${esc(value == null ? "" : value)}" ${attrs || ""}></label>`;

  function bought(o, sym, stockAt) {
    form(`I bought ${o.label}`, field("qty", "Contracts", o.qty || 1, 'type="number" min="1" max="99" step="1" required') +
      field("price", "Price paid per share", o.price, 'type="number" min="0.01" step="0.01" required') +
      `<p class="small">From your Robinhood fill. The desk then shows profit, the next sell step, the stop and time left.</p>`,
      (fd) => post("/api/held-option", {op: "add", symbol: sym, contract: o.contract, kind: o.kind, expiry: o.expiry,
        strike: o.strike, label: o.label, qty: fd.get("qty"), price: fd.get("price"), stock_at: stockAt}));
  }
  function sold(id, qty, px) {
    form("I sold some", field("qty", "Contracts sold", qty, 'type="number" min="1" max="99" step="1" required') +
      field("price", "Price per share", px, 'type="number" min="0.01" step="0.01" required'),
      (fd) => post("/api/held-option", {op: "sell", id, qty: fd.get("qty"), price: fd.get("price")}));
  }
  function skip(sym, side, price, level) {
    form(`Skip ${sym} ${side.toUpperCase()}`, field("reason", "Why are you skipping it?", "", 'maxlength="120" placeholder="e.g. too late, spread too wide, news"') +
      `<p class="small">Saved with the price now. "My results" in the tracker later shows what the stock did after.</p>`,
      (fd) => post("/api/skip", {symbol: sym, side, price, level, reason: fd.get("reason")}));
  }

  document.addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-bought],[data-sold],[data-remove],[data-skip]");
    if (!b) return;
    if (b.dataset.bought) bought(JSON.parse(b.dataset.bought), b.dataset.sym, b.dataset.stock ? +b.dataset.stock : null);
    else if (b.dataset.sold) sold(b.dataset.sold, b.dataset.next, b.dataset.px);
    else if (b.dataset.skip) skip(b.dataset.skip, b.dataset.side, +b.dataset.price, b.dataset.level ? +b.dataset.level : null);
    else if (b.dataset.remove && window.confirm("Remove this position from the desk? (Your Robinhood account is not touched.)")) {
      try { await post("/api/held-option", {op: "remove", id: b.dataset.remove}); } catch (e) { window.alert(e.message); }
      loadHeld();
    }
  });

  /** The "I bought this" button under an option row. */
  function boughtButton(sym, o, buyPx, stockNow, label) {
    if (!o || !o.contract) return "";
    const data = {contract: o.contract, kind: o.kind, expiry: o.expiry, strike: o.strike, label, qty: o.qty, price: buyPx};
    return `<button class="ox-bought" data-bought="${esc(JSON.stringify(data))}" data-sym="${esc(sym)}" data-stock="${stockNow == null ? "" : stockNow}">I bought this</button>`;
  }
  /** "Skip it" on a card that says BUY CALL or BUY PUT. */
  function skipButton(a, shown) {
    const side = shown === "BUY PUT" ? "put" : shown === "BUY" ? "call" : null;
    if (!side || a.price == null) return "";
    const lvl = side === "put" ? a.put_level : a.level;
    return `<button class="ag-skip" data-skip="${esc(a.symbol)}" data-side="${side}" data-price="${a.price}" data-level="${lvl == null ? "" : lvl}">Skip it</button>`;
  }

  window.DeskExtra = {
    start(redraw) { onChange = redraw; loadHeld(); setInterval(loadHeld, HELD_MS); },
    context: loadContext, chips, boughtButton, skipButton,
  };
})();
