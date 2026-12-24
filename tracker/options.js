// Options view of the trade card: calls or puts, weekly or LEAPS, as Robinhood steps with copy buttons.
// Pure rendering of /api/options data plus its own styles; the page script owns fetching and state.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const money = (v, d = 2) => v == null ? "–" : (v < 0 ? "−$" : "$") + Math.abs(Number(v)).toLocaleString("en-US", {minimumFractionDigits: d, maximumFractionDigits: d});
  const signed = (v, d = 0) => v == null ? "–" : (v >= 0 ? "+" : "") + money(v, d);
  const dateText = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", {weekday: "short", month: "short", day: "numeric", year: "numeric"});

  const style = document.createElement("style");
  style.textContent = `
.om-bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:10px}
.om-lbl{font-size:12px;color:var(--muted);margin-left:6px}
.om-seg{display:inline-flex;border:1px solid var(--line);border-radius:9px;overflow:hidden}
.om-seg button{border:none;border-radius:0;padding:5px 11px;font-size:12.5px;background:var(--card)}
.om-seg button.on{background:var(--accent);color:var(--accent-ink);font-weight:650}
.om-sym{font-size:12px;color:var(--muted)}
.oc-warn{background:color-mix(in srgb,var(--warn) 16%,transparent);border:1px solid var(--warn);border-radius:10px;padding:7px 10px;font-size:12.5px}
.iv-t{width:100%;border-collapse:collapse;font-size:12.5px;margin:6px 0}.iv-t th{text-align:left;font-weight:600;color:var(--muted);padding:2px 6px 4px 0}
.iv-t td{border-top:1px solid var(--line);padding:4px 6px 4px 0;font-variant-numeric:tabular-nums}.iv-t .iv-n{text-align:right}.iv-t tr.iv-today td{color:var(--warn)}
.oc-tags{display:flex;flex-wrap:wrap;gap:6px}
.oc-tag{font-size:11.5px;font-weight:700;letter-spacing:.02em;padding:2px 9px;border-radius:999px;border:1px solid var(--line);background:var(--bg);color:var(--muted)}
.oc-tag.warn{color:var(--warn);border-color:var(--warn)}.oc-tag.good{color:var(--buy);border-color:color-mix(in srgb,var(--buy) 55%,transparent)}.oc-tag.info{color:var(--hold);border-color:color-mix(in srgb,var(--hold) 50%,transparent)}
.oc-pick{display:flex;flex-direction:column;gap:5px}
.oc-row{display:grid;grid-template-columns:auto 1fr auto;gap:2px 10px;align-items:center;text-align:left;padding:7px 10px;border-radius:10px;background:var(--bg);border:2px solid transparent}
.oc-row.on{border-color:var(--accent)}.oc-row .k{font-weight:750;font-size:14px}
.oc-row .meta{font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.oc-row .pl{font-size:11.5px;text-align:right;font-variant-numeric:tabular-nums;line-height:1.35}
.oc-row .flag{grid-column:1/-1;font-size:11px;color:var(--warn)}
.oc-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.oc-stats div{background:var(--bg);border-radius:8px;padding:5px 8px}.oc-stats span{display:block;font-size:10.5px;color:var(--muted)}
.oc-stats b{font-size:13px;font-variant-numeric:tabular-nums}`;
  document.head.appendChild(style);

  const field = (label, value, copy = String(value).replace(/^\$/, "")) =>
    `<span class="tc-f"><span>${esc(label)}</span><b>${esc(value)}</b>${copy !== null ? `<button type="button" data-copy="${esc(copy)}" aria-label="Copy ${esc(label)}">Copy</button>` : ""}</span>`;

  function modeBar(mode, optStyle, symbol, daysOut) {
    const seg = (attr, cur, opts) => `<span class="om-seg" role="group">${opts.map(([v, label]) =>
      `<button type="button" data-${attr}="${v}" class="${v === cur ? "on" : ""}" aria-pressed="${v === cur}">${label}</button>`).join("")}</span>`;
    return `<div class="om-bar">${seg("tmode", mode, [["stock", "Stock"], ["call", "Calls"], ["put", "Puts"]])}
      ${mode === "stock" ? "" : seg("tstyle", optStyle, [["weekly", "Weekly"], ["leaps", "LEAPS"]])}
      ${mode === "stock" || optStyle !== "weekly" ? "" : `<span class="om-lbl">Expiry</span>` + seg("tout", daysOut || "0", [["0", "Next"], ["3", "3+ days"], ["7", "7+ days"]])}
      ${mode === "stock" || !symbol ? "" : `<span class="om-sym">for <b>${esc(symbol)}</b> · pick a tile to switch</span>`}</div>`;
  }

  function banner(d) {
    if (d.verdict === "GO") return `<div class="tc-verdict go"><b>GO: buy the ${esc(d.kind)}</b><span>Passed every rule. Robinhood steps below, or paper-trade it on Alpaca.</span></div>`;
    const title = d.verdict === "NO DATA" ? "No options data" : "DON'T PLACE";
    return `<div class="tc-verdict ${d.verdict === "NO DATA" ? "none" : "no"}"><b>${title}</b>
      <ul>${(d.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>`;
  }

  function row(o, i, sel, d) {
    const lv = d.levels || {};
    const exact = o.exit_mode === "option";
    const pl = exact ? `<span class="down">${signed(-o.loss_each, 2)}</span> at stop ${money(o.stop_px)}<br><span class="up">${signed(o.gain_each, 2)}</span> at take profit ${money(o.target_px)}`
      : lv.stop != null ? `<span class="down">${signed(-o.loss_each)}</span> at stop<br><span class="up">${signed(o.gain_each)}</span> at target`
      : `<span class="down">${signed(-o.premium)}</span> if it expires worthless`;
    return `<button type="button" class="oc-row ${i === sel ? "on" : ""}" data-ocpick="${i}">
      <span class="k">$${esc(o.strike)} ${d.kind === "call" ? "C" : "P"}</span>
      <span class="meta">${money(o.cost_each != null ? o.cost_each : o.premium, 2)} each · delta ${o.delta.toFixed(2)} · ${i === d.pick ? "suggested" : Math.abs(o.delta) >= 0.55 ? "in the money" : "cheaper, needs a bigger move"}</span>
      <span class="pl">${pl}</span>
      ${o.issues.length ? `<span class="flag">⚠ ${esc(o.issues[0])}</span>` : ""}</button>`;
  }

  function steps(d, o) {
    const lv = d.levels || {}, call = d.kind === "call", sym = esc(d.symbol), weekly = d.style === "weekly";
    const qty = o.qty || 0, side = call ? "Call" : "Put";
    const exit = (lvl, word) => call ? (word === "stop" ? `${sym} trades at or below` : `${sym} reaches`) : (word === "stop" ? `${sym} trades at or above` : `${sym} falls to`);
    const list = [
      {cls: "buy", title: `1 · Buy to open ${qty || 0} × ${sym} $${o.strike} ${side}`,
       path: `Robinhood › ${d.symbol} › Trade › Trade Options › Buy · ${side} · ${dateText(d.expiry)} › $${o.strike}`,
       fields: field("Limit price", money(o.limit)) + field("Contracts", String(qty), qty ? String(qty) : null) + field("Expires", "Good for day", null),
       note: `Limit at the middle of bid ${money(o.bid)} / ask ${money(o.ask)}. Not filled in 5 min? Cancel it. Don't jump to the ask.`},
    ];
    if (o.exit_mode === "option") {
      const n = qty || 1, ex = d.exits || {}, many = n > 1 ? ` (${n} contracts: ${signed(-o.loss_each * n, 2)})` : "";
      list.push({cls: "stop", title: `2 · Stop loss: sell if the option drops to ${money(o.stop_px)} (−${ex.stop_pct}%)`,
        path: `Positions › ${d.symbol} $${o.strike} ${side} › Sell › Stop limit`,
        fields: field("Stop price", money(o.stop_px)) + field("Limit price", money(Math.max(0.01, o.stop_px - 0.05))),
        note: `Loses exactly ${money(o.loss_each, 2)} a contract at ${money(o.stop_px)}${many}. On a fast drop the fill can be a few cents under.`});
      const pr = o.press;
      if (pr) list.push({cls: "tp", title: pr.sell_qty
          ? `3 · Press the winner: at ${money(pr.at_px)} (+${ex.take_profit_pct}%) sell ${pr.sell_qty}, let ${pr.runner_qty} ride`
          : `3 · Press the winner: at ${money(pr.at_px)} (+${ex.take_profit_pct}%) move the stop to ${money(pr.runner_stop_px)}, let it ride`,
        path: `Positions › ${d.symbol} $${o.strike} ${side} › Sell${pr.sell_qty ? ` ${pr.sell_qty} › Limit` : ""} › then edit the stop to breakeven`,
        fields: (pr.sell_qty ? field("Sell limit", money(pr.at_px)) + field("Contracts", String(pr.sell_qty)) : "")
          + field("Runner stop (breakeven)", money(pr.runner_stop_px)) + field("Trail", `${pr.trail_pct}% under the high`, null),
        note: `${pr.sell_qty ? `Locks ${signed(o.gain_each * pr.sell_qty, 2)}. ` : ""}The runner can't lose money now (stop at your entry). Each new high, raise the stop to ${pr.trail_pct}% under it (first one ${money(pr.first_trail_px)}). Set an alert at ${money(pr.at_px)}: Robinhood holds one sell order at a time.`});
      const more = pr && pr.ladder ? pr.ladder.slice(1) : [];
      if (more.length) list.push({cls: "tp", title: `4 · Sell more every +${pr.step_pct}%: ${more.map((r) => `${money(r.at_px)} (+${r.pct}%)`).join(", ")}`,
        path: `Positions › ${d.symbol} $${o.strike} ${side} › Sell › Limit, at each price`,
        fields: more.map((r) => field(`+${r.pct}%`, money(r.at_px) + (r.sell_qty ? ` · sell ${r.sell_qty}` : ""), null)).join(""),
        note: `Each step sells ${Math.round(pr.step_share * 100)}% of the contracts you started with, until none are left. The trailing stop (${pr.trail_pct}% under the high) still guards what you hold between steps. Set an alert at the next price.`});
      if (!pr) list.push({cls: "tp", title: `3 · Take profit: sell at ${money(o.target_px)} (+${ex.take_profit_pct}%)`,
        path: `Positions › ${d.symbol} $${o.strike} ${side} › Sell › Limit · Good till canceled`,
        fields: field("Limit price", money(o.target_px)),
        note: `Makes exactly ${money(o.gain_each, 2)} a contract${n > 1 ? ` (${n} contracts: ${signed(o.gain_each * n, 2)})` : ""}. Robinhood holds one sell order at a time: place the stop, set an alert at ${money(o.target_px)}, swap to this limit when it's close.`});
    } else if (lv.stop != null) {
      list.push({cls: "stop", title: `2 · Sell if ${exit(lv.stop, "stop")} ${money(lv.stop)}`,
        path: `Positions › ${d.symbol} $${o.strike} ${side} › Sell › Limit near the bid`,
        fields: field(`${d.symbol} stop`, money(lv.stop)),
        note: `Est. worth ${money(o.at_stop, 0)} each then (${signed(-o.loss_each)}). Exits follow the stock: an option stop order on a wide spread fires on noise.`});
      list.push({cls: "tp", title: `3 · Take profit when ${exit(lv.target, "target")} ${money(lv.target)}`,
        path: `Positions › ${d.symbol} $${o.strike} ${side} › Sell › Limit`,
        fields: field(`${d.symbol} target`, money(lv.target)),
        note: `Est. worth ${money(o.at_target, 0)} each (${signed(o.gain_each)}).`});
    }
    list.push(weekly
      ? {cls: "out", title: `${list.length + 1} · Out by ${d.flat_by}`, path: "Still holding? Sell to close.",
         fields: "", note: `A weekly loses about ${money(-o.theta_day, 0)} a day per contract to time decay, more each day closer to ${dateText(d.expiry)}.`}
      : {cls: "out", title: `${list.length + 1} · LEAPS: a longer hold`, path: "Your same-day flat-by rule doesn't fit a LEAPS. Decide your exit on the stock before you buy.",
         fields: "", note: `Time decay is about ${money(-o.theta_day)} a day per contract. The most you can lose is what you paid: ${money(o.premium * (qty || 1), 0)}.`});
    return `<ol class="tc-steps">${list.map((s) => `<li class="tc-step ${s.cls}"><div class="tc-head"><span class="tc-title">${s.title}</span></div>
      <div class="tc-path">${esc(s.path)}</div>${s.fields ? `<div class="tc-fields">${s.fields}</div>` : ""}<div class="tc-note">${esc(s.note)}</div></li>`).join("")}</ol>`;
  }

  function stats(o) {
    const cell = (k, v) => `<div><span>${k}</span><b>${v}</b></div>`;
    return `<div class="oc-stats">${cell("Cost each", money(o.cost_each != null ? o.cost_each : o.premium, 2))}${cell("Breakeven at expiry", money(o.breakeven))}
      ${cell("Delta", `${o.delta.toFixed(2)} ≈ ${o.shares_like} sh`)}${cell("Theta / day", money(o.theta_day))}
      ${cell("IV", o.iv + "%")}${cell("Spread · OI", `${o.spread_pct == null ? "–" : o.spread_pct + "%"} · ${o.oi.toLocaleString()}`)}</div>`;
  }

  function paper(d, o, i) {
    const n = o.qty || 0;
    return `<div class="tc-box"><h4>Paper trade on Alpaca</h4>
      <div class="tc-record"><button class="primary" type="button" data-oporder="${i}" ${n ? "" : "disabled"}>
        Propose paper order: ${n} × $${esc(o.strike)} ${esc(d.kind)}</button></div>
      <div class="tc-note">${n ? `Runs your risk check, shows the ticket and sets alerts at ${esc(d.symbol)}'s stop and target. Then say <b>place order 1</b> in Claude: you reply yes and click Allow once. Fake money.`
        : `No contracts of this one fit your ${d.exits ? money(d.max_order, 0) + " max for an option trade" : "max loss a trade"}.`}</div></div>`;
  }

  /** Context tags (room to the wall, stretched, against the index lean, expires today). Info only. */
  function badges(d) {
    const tags = d.badges || [];
    const lean = d.index_lean && d.index_lean.lean
      ? `<span class="oc-tag info" title="${esc(d.index_lean.rule)}">Index lean: ${esc(d.index_lean.lean)}${d.index_lean.posture === "sit_aside" ? " · sit aside" : ""}</span>` : "";
    if (!tags.length && !lean) return "";
    return `<div class="oc-tags">${tags.map((t) => `<span class="oc-tag ${esc(t.tone)}" title="${esc(t.why)}">${esc(t.tag)}</span>`).join("")}${lean}</div>` +
      tags.filter((t) => t.tone !== "good").map((t) => `<div class="tc-note"><b>${esc(t.tag)}</b>: ${esc(t.why)}</div>`).join("");
  }

  function render(d, sel) {
    const head = banner(d);
    if (!d.contracts || !d.contracts.length) return `<div class="tc">${head}</div>`;
    const i = sel != null && sel < d.contracts.length ? sel : d.pick, o = d.contracts[i], lv = d.levels || {};
    const warn = (d.warnings || []).map((w) => `<div class="oc-warn">⚠ ${esc(w)}</div>`).join("") + badges(d);
    return `<div class="tc">${head}${warn}
      <div class="tc-sym"><b>${esc(d.symbol)}</b><span class="muted">${d.style === "weekly" ? "Weekly" : "LEAPS"} ${esc(d.kind)}s · expires ${esc(dateText(d.expiry))} (${d.dte} days) · stock ${money(d.price)}</span></div>
      <div class="tc-note">${d.exits ? `Exits on the option's own price: stop −${d.exits.stop_pct}%, take profit +${d.exits.take_profit_pct}% off your limit. Max ${money(d.max_order, 0)} a trade. Entry still needs ${esc(d.symbol)}'s ${d.kind === "call" ? "breakout" : "breakdown"}.` : `Exits follow the stock: ${lv.stop != null ? `stop ${money(lv.stop)}, target ${money(lv.target)}` : "no stop level yet"} (${esc(lv.why)}).`}</div>
      <div class="oc-pick">${d.contracts.map((c, n) => row(c, n, i, d)).join("")}</div>
      ${window.Habits ? Habits.dealers(d.dealers) + Habits.gate(`opt:${d.symbol}:${d.kind}:${d.expiry}`,
          Habits.forRisk(d.checklist, o.loss_each == null ? null : o.loss_each * Math.max(1, o.qty || 0)),
          paper(d, o, i) + steps(d, o)) : paper(d, o, i) + steps(d, o)}
      ${stats(o)}
      <div class="tc-note">Estimates from Black-Scholes on Yahoo's delayed quotes, if the stock reaches those levels today${d.style === "weekly" ? " and you sell by " + esc(d.flat_by) : ""}. Robinhood's live prices are what count. Record option fills in Log trade.</div></div>`;
  }

  function ivTerm(d) {
    if (!d || d.error) return `<div class="tc"><p class="muted">${esc((d && d.error) || "IV by expiration unavailable.")}</p></div>`;
    const rows = d.rows.map((r) => `<tr class="${r.today ? "iv-today" : ""}"><td>${esc(dateText(r.expiry))}${r.today ? " · today" : ""}</td>` +
      `<td class="iv-n">${r.days}</td><td class="iv-n">${r.iv.toFixed(1)}%</td><td class="iv-n">±${r.move_pct.toFixed(1)}%</td></tr>`).join("");
    return `<div class="tc"><div class="tc-sym"><b>IV by expiration</b><span class="muted">${esc(d.symbol)} · at-the-money · ${esc(d.source || "")}</span></div>` +
      `<p class="tc-note">${esc(d.note)}</p>${d.flag ? `<div class="oc-warn">⚠ ${esc(d.flag)}</div>` : ""}` +
      (rows ? `<table class="iv-t"><thead><tr><th>Expires</th><th class="iv-n">Days</th><th class="iv-n">IV</th><th class="iv-n">Move priced in</th></tr></thead><tbody>${rows}</tbody></table>` : "") +
      `<p class="tc-note">The move is the at-the-money straddle for that expiration. The nearest 8 expirations within 60 days.</p></div>`;
  }

  window.Options = {render, modeBar, ivTerm};
})();
