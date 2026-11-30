// Trade card: today's plan as the Robinhood order, step by step, with copy buttons.
// Pure rendering of /api/ticket data plus its own styles; the page script owns fetching and actions.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const money = (v) => v == null ? "–" : "$" + Number(v).toFixed(2);
  const plain = (v) => Number(v).toFixed(2);

  const CSS = `
.tc{display:flex;flex-direction:column;gap:10px}
.tc-verdict{border-radius:12px;padding:10px 14px;color:var(--on-solid);display:flex;flex-direction:column;gap:2px}
.tc-verdict.go{background:var(--buy)}.tc-verdict.no{background:var(--sell)}.tc-verdict.none{background:var(--wait)}
.tc-verdict b{font-size:20px;letter-spacing:-.01em}.tc-verdict span{font-size:12.5px;opacity:.95}
.tc-verdict ul{margin:4px 0 0;padding-left:18px;font-size:12.5px}
.tc-sym{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}.tc-sym b{font-size:22px}
.tc-ladder{position:relative;height:44px;margin:2px 0 6px}
.tc-ladder .seg{position:absolute;top:4px;height:10px}.tc-ladder .loss{background:var(--sell);border-radius:5px 0 0 5px}
.tc-ladder .gain{background:var(--buy);border-radius:0 5px 5px 0}
.tc-ladder .tick{position:absolute;top:0;width:3px;height:18px;margin-left:-1px;background:var(--ink);border-radius:2px}
.tc-ladder .pin{position:absolute;top:19px;font-size:11px;color:var(--muted);white-space:nowrap;font-variant-numeric:tabular-nums;line-height:1.2}
.tc-ladder .pin b{display:block;font-size:12.5px;color:var(--ink)}
.tc-ladder .pin.mid{transform:translateX(-50%);text-align:center}.tc-ladder .pin.end{right:0;text-align:right}
.tc-pnl{display:flex;justify-content:space-between;font-size:12.5px;font-variant-numeric:tabular-nums}
.tc-steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.tc-step{background:var(--bg);border-radius:10px;padding:9px 11px;border-left:4px solid var(--line)}
.tc-step.buy{border-left-color:var(--buy)}.tc-step.stop{border-left-color:var(--sell)}.tc-step.tp{border-left-color:var(--hold)}.tc-step.out{border-left-color:var(--warn)}
.tc-step.done{opacity:.55}.tc-step.done .tc-title{text-decoration:line-through}
.tc-head{display:flex;align-items:center;gap:8px}.tc-head input{width:16px;height:16px;margin:0}
.tc-title{font-weight:700}.tc-path{font-size:11.5px;color:var(--muted);margin:3px 0 6px}
.tc-fields{display:flex;flex-wrap:wrap;gap:6px}
.tc-f{display:flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:3px 4px 3px 8px}
.tc-f span{font-size:11px;color:var(--muted)}.tc-f b{font-variant-numeric:tabular-nums}
.tc-f button{padding:2px 7px;font-size:11px;border-radius:6px}
.tc-note{font-size:11.5px;color:var(--muted);margin-top:6px}
.tc-odds{display:flex;height:12px;border-radius:6px;overflow:hidden;margin:4px 0}
.tc-odds .t{background:var(--buy)}.tc-odds .n{background:var(--mid)}.tc-odds .s{background:var(--sell)}
.tc-oddkey{display:flex;gap:12px;flex-wrap:wrap;font-size:11.5px}
.tc-box{background:var(--bg);border-radius:10px;padding:9px 11px}
.tc-box h4{margin:0 0 4px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.tc-record{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.tc-record input{width:90px}
.tc-earlier{border:1px dashed var(--line, #8884);border-radius:10px;padding:6px 10px}
.tc-earlier>summary{cursor:pointer;font-size:12.5px;color:var(--muted);padding:2px 0}
.tc-earlier[open]>summary{margin-bottom:8px}.tc-earlier[open]{display:flex;flex-direction:column;gap:10px}
.tc-sess{margin:0;padding-left:16px;font-size:12px}.tc-sess li{margin:2px 0}`;
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.appendChild(style);

  const field = (label, value, copy = true) =>
    `<span class="tc-f"><span>${esc(label)}</span><b>${esc(value)}</b>${copy ? `<button type="button" data-copy="${esc(value.replace(/^\$/, ""))}" aria-label="Copy ${esc(label)}">Copy</button>` : ""}</span>`;

  function steps(c) {
    return [
      {id: "buy", cls: "buy", title: `1 · Buy ${c.shares} ${c.symbol}`,
       path: `Robinhood › ${c.symbol} › Trade › Buy › Order type: Limit order`,
       fields: [field("Limit price", money(c.entry)), field("Shares", String(c.shares)), field("Expires", "Good for day", false)],
       note: `Skip it if ${c.symbol} is already above ${money(c.max_entry)}. Not filled in ${c.fill_wait_min} min? Cancel it. Don't raise the price.`},
      {id: "stop", cls: "stop", title: "2 · Stop loss, right after it fills",
       path: `Trade › Sell › Order type: Stop loss order`,
       fields: [field("Stop price", money(c.stop)), field("Shares", String(c.shares)), field("Expires", "Good for day", false)],
       note: `${c.stop_why ? "At the " + c.stop_why + ". " : ""}Never move it lower.`},
      {id: "tp", cls: "tp", title: `3 · Take profit at ${money(c.target)}`,
       path: `When the target alert rings: cancel the stop order, then Sell ${c.shares}`,
       fields: [field("Target", money(c.target)), field("Shares", String(c.shares))],
       note: "Robinhood ties your shares to the stop order, so the target is an alert here, not a second order."},
      {id: "out", cls: "out", title: `4 · Out by ${c.flat_by}`,
       path: "Still holding? Cancel the stop order, then Sell at market",
       fields: [], note: "No overnight holds."},
    ];
  }

  function ladder(c) {
    const lo = c.stop, hi = c.target, span = hi - lo || 1;
    const at = (v) => ((v - lo) / span * 100).toFixed(1) + "%";
    return `<div class="tc-ladder" aria-hidden="true">
        <div class="seg loss" style="left:0;width:${at(c.entry)}"></div>
        <div class="seg gain" style="left:${at(c.entry)};right:0"></div>
        <div class="tick" style="left:${at(c.entry)}"></div>
        <div class="pin" style="left:0">stop<b>${money(c.stop)}</b></div>
        <div class="pin mid" style="left:${at(c.entry)}">buy<b>${money(c.entry)}</b></div>
        <div class="pin end">target<b>${money(c.target)}</b></div>
      </div>
      <div class="tc-pnl"><span class="down">Lose ${money(c.max_loss)} at the stop</span>
        <span class="muted">${esc(c.reward_risk)} : 1</span><span class="up">Make ${money(c.max_gain)} at the target</span></div>`;
  }

  function odds(c) {
    const o = c.odds;
    if (!o) return "";
    return `<div class="tc-box"><h4>How this setup played out in ${Number(o.replays || 0).toLocaleString()} replays</h4>
      <div class="tc-odds" role="img" aria-label="Target first ${o.target}%, neither ${o.neither}%, stop first ${o.stop}%">
        <div class="t" style="width:${o.target}%"></div><div class="n" style="width:${o.neither}%"></div><div class="s" style="width:${o.stop}%"></div></div>
      <div class="tc-oddkey"><span class="up">● Target first ${o.target}%</span><span class="muted">● Neither by ${esc(c.flat_by)} ${o.neither}%</span>
        <span class="down">● Stop first ${o.stop}%</span></div>
      <div class="tc-note">${esc(o.verdict)}</div></div>`;
  }

  function banner(c, practice) {
    if (c.verdict === "NO PLAN")
      return `<div class="tc-verdict none"><b>No trade planned</b><span>${esc(c.reasons[0])}</span></div>`;
    if (c.verdict === "GO")
      return `<div class="tc-verdict go"><b>GO: place it in Robinhood</b><span>Passed every rule.${practice ? " Practice mode: this is a replay, don't place it." : ""}</span></div>`;
    return `<div class="tc-verdict no"><b>DON'T PLACE</b><span>The risk check blocked it:</span>
      <ul>${c.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>`;
  }

  function session(s) {
    if (!s) return "";
    return `<div class="tc-box"><h4>${esc(s.label)} · ${esc(s.span)} · ${esc(s.setup)}</h4>
      <ul class="tc-sess">${(s.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
      ${s.timeframes ? `<h4 style="margin-top:8px">5-min and 15-min</h4><ul class="tc-sess">${["5m", "15m"].filter((k) => s.timeframes[k])
        .map((k) => `<li>${esc(s.timeframes[k])}</li>`).join("")}<li class="${s.timeframes.agree === true ? "up" : s.timeframes.agree === false ? "down" : ""}"><b>${esc(s.timeframes.summary)}</b></li></ul>` : ""}</div>`;
  }

  function tried(c) {
    const t = c.last_try;
    if (!t) return "";
    const wait = t.status === "waiting";
    return `<div class="tc-verdict ${wait ? "none" : "no"}"><b>${wait ? "WAIT" : "NO TRADE"} on ${esc(t.symbol)}</b><span>${t.at ? `Plan it at ${esc(t.at)}: ` : ""}${esc(t.why)}</span></div>`;
  }

  function render(c, opts = {}) {
    if (c.verdict === "NO PLAN") return `<div class="tc">${tried(c)}${banner(c)}</div>`;
    const go = c.verdict === "GO", done = opts.done || {};
    const list = steps(c).map((s) => `<li class="tc-step ${s.cls}${done[s.id] ? " done" : ""}">
        <label class="tc-head"><input type="checkbox" data-tick="${s.id}" ${done[s.id] ? "checked" : ""} ${go ? "" : "disabled"}>
          <span class="tc-title">${esc(s.title)}</span></label>
        <div class="tc-path">${esc(s.path)}</div>
        ${s.fields.length ? `<div class="tc-fields">${s.fields.join("")}</div>` : ""}
        <div class="tc-note">${esc(s.note)}</div></li>`).join("");
    const warn = (c.warnings || []).map((w) => `<div class="tc-note">⚠ ${esc(w)}</div>`).join("");
    const body = `${banner(c, opts.practice)}
      <div class="tc-sym"><b>${esc(c.symbol)}</b><span class="muted">${esc((c.setup || "").toUpperCase())} signal at ${esc(c.signal_time)} · ${c.shares} share(s) ≈ ${money(c.cost)}</span></div>
      ${session(c.session)}${ladder(c)}${warn}
      ${window.Habits ? Habits.gate(`stk:${c.symbol}:${c.signal_time}`, c.checklist, `<ol class="tc-steps">${list}</ol>`) : `<ol class="tc-steps">${list}</ol>`}
      <div class="tc-box"><h4>5 · Record your fill here</h4>
        <div class="tc-record"><input id="tcPrice" inputmode="decimal" placeholder="fill $" value="${go ? plain(c.entry) : ""}" aria-label="Fill price">
          <input id="tcQty" inputmode="decimal" placeholder="shares" value="${go ? c.shares : ""}" aria-label="Shares">
          <button class="primary" type="button" id="tcBought" ${go ? "" : "disabled"}>I bought it</button></div>
        <div class="tc-note">Counts it toward today's trade and loss limits. Change the price to what Robinhood actually filled.</div></div>
      ${odds(c)}`;
    if (!c.last_try) return `<div class="tc">${body}</div>`;
    return `<div class="tc">${tried(c)}<details class="tc-earlier"><summary>Show your earlier ${esc(c.symbol)} plan (${esc(c.verdict)})</summary>
      ${body}</details></div>`;
  }

  window.Ticket = {render};
})();
