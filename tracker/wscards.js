// Workspace cards: signal cards (one per board stock at a trigger, with the picked contract, cost, max loss and
// context tags), the held-option cards (priced at the bid, with the sell ladder) and the watchlist rail.
// "Mark as taken" and "Skip" only record what YOU did; nothing here places an order.
"use strict";
(function () {
  const TOKEN = window.TT_TOKEN || "";
  const OPT_MS = 60000;
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const money = (v, d = 2) => v == null || !isFinite(v) ? "–" : (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(d);
  const px = (v) => v == null ? "–" : Number(v).toFixed(2);
  const signed = (v, d = 1) => v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const mins = (n) => n >= 60 ? Math.floor(n / 60) + "h " + (n % 60) + "m" : n + "m";
  // Same reading as the old Live Desk: the put side lives in put_state. Only BUY / BUY PUT can be marked taken;
  // CHASE is past the chase limit (skip it); CROSSING / BREAKING haven't closed the bar yet, so they stay listed.
  const CARD = {BUY: "call", "BUY PUT": "put", CHASE: "call"};
  function shown(a) {
    if (a.put_state === "BUY PUT") return "BUY PUT";
    if (a.state === "BUY" || a.state === "CHASE") return a.state;
    if (a.put_state === "BREAKING") return "BREAKING";
    return a.state;
  }
  function watchNote(a, st) {
    if (st === "CROSSING") return `over ${px(a.level)} right now: calls only on the 5-min close`;
    if (st === "BREAKING") return `under ${px(a.put_level)} right now: puts only on the 5-min close`;
    return (a.level != null ? `call over ${px(a.level)}` : "range building") + (a.put_level != null ? ` · put under ${px(a.put_level)}` : "");
  }
  const opts = {};   // symbol -> {at, data}
  /** The expiry switch (shared with the old Desk): "0" next expiry, "3" / "7" the first at least that many days out. */
  function daysOut() { try { const v = JSON.parse(localStorage.getItem("tt-daysOut")); return ["0", "3", "7"].includes(v) ? v : "0"; } catch (e) { return "0"; } }

  async function post(path, body) {
    const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": TOKEN}, body: JSON.stringify(body)});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "Not saved");
    return d;
  }
  async function loadOpts(sym, redraw) {
    const c = opts[sym];
    if (c && (c.busy || Date.now() - c.at < OPT_MS)) return;
    opts[sym] = {...(c || {}), busy: true, at: Date.now()};
    const want = daysOut();
    let got;
    try { got = {at: Date.now(), data: await (await fetch("/api/desk-options?symbol=" + encodeURIComponent(sym) + "&out=" + want, {cache: "no-store"})).json()}; }
    catch (e) { got = {at: Date.now(), data: {error: "Couldn't read option prices."}}; }
    if (want !== daysOut()) return;   // the switch moved while this was loading; the newer read wins
    opts[sym] = got;
    redraw();
  }

  // ---------------------------------------------------------------- a small form dialog (Esc closes; focus returns)
  function dialog(title, fields, onSubmit) {
    const opener = document.activeElement;
    const key = opener && ["data-take", "data-skip", "data-sold"].find((k) => opener.hasAttribute && opener.hasAttribute(k));
    const sel = key ? `[${key}="${CSS.escape(opener.getAttribute(key))}"]` : null;
    const d = document.createElement("dialog");
    d.className = "wsdlg";
    d.innerHTML = `<form method="dialog"><h2>${esc(title)}</h2>${fields}<p class="small" data-msg role="status"></p>
      <div class="wsdlg-act"><button class="btn" value="cancel" type="submit" formnovalidate>Cancel</button><button class="btn primary" value="ok" type="submit">Save</button></div></form>`;
    document.body.appendChild(d);
    d.addEventListener("close", () => {
      d.remove();
      const back = opener && opener.isConnected ? opener : sel && document.querySelector(sel);   // cards redraw while it's open
      if (back) back.focus();
    });
    d.querySelector("form").addEventListener("submit", async (e) => {
      if (e.submitter && e.submitter.value === "cancel") return;
      e.preventDefault();
      try { await onSubmit(new FormData(e.target)); d.close(); }
      catch (err) { d.querySelector("[data-msg]").textContent = err.message; }
    });
    d.showModal();
    return d;
  }
  const field = (name, label, value, attrs) =>
    `<label class="wsf"><span>${esc(label)}</span><input name="${name}" value="${esc(value == null ? "" : value)}" ${attrs}></label>`;

  // The review after a trade closes: "Followed my plan?" is your A / B / C grade (yes / partly / no).
  const REVIEW_FIELDS = `<fieldset class="wsf rv-plan"><legend>Followed my plan?</legend>` +
    [["A", "Yes"], ["B", "Partly"], ["C", "No"]].map(([v, t]) => `<label><input type="radio" name="grade" value="${v}"> ${t}</label>`).join(" ") + `</fieldset>` +
    field("went_right", "What went right?", "", 'maxlength="200" autocomplete="off"') +
    field("would_change", "What would I change?", "", 'maxlength="200" autocomplete="off"');

  // ---------------------------------------------------------------- signal cards
  function contractLabel(sym, o, kind) {
    return o && o.strike != null ? `${sym} ${o.strike}${kind === "call" ? "C" : "P"} ${String(o.expiry || "").slice(5).replace("-", "/")}` : "";
  }
  function tagPills(o) {
    const lean = o.index_lean && o.index_lean.lean ? [{tag: "Lean: " + o.index_lean.lean + (o.index_lean.weight === "half" ? " (half)" : ""), tone: "info", why: o.index_lean.rule}] : [];
    return (o.badges || []).concat(lean).map((t) => `<span class="pill ${esc(t.tone)}" title="${esc(t.why)}">${esc(t.tag)}</span>`).join(" ");
  }
  // ---------------------------------------------------------------- size calculator (your rules, information only)
  const sizes = {};   // "SYM|call" -> the price you typed, kept while the cards redraw
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
  function sizeText(price, lim) {
    const r = WsUtil.sizeFor(price, lim);
    if (r.error) return esc(r.error);
    const cost = `costs ${money(r.each, 0)} (over your ${money(lim.max_order, 0)} a trade)`;
    const loss = `loses ${money(r.lossEach, 0)} at the −${lim.stop_pct}% stop (over your ${money(lim.max_loss, 0)} max loss)`;
    if (!r.qty) return `<b class="down">Even 1 contract breaks your rules:</b> it ${r.broken.map((k) => k === "cost" ? cost : loss).join(" and ")}.`;
    const cap = r.limit === "cost" ? "your max a trade" : r.limit === "loss" ? "your max loss" : "both limits";
    return `<b>${plural(r.qty, "contract")}</b> · cost ${money(r.cost, 0)} · loss at the −${lim.stop_pct}% stop ($${px(r.stopPx)}) ${money(r.loss, 0)}` +
      ` <span class="small">(capped by ${cap})</span>`;
  }
  function sizeBox(sym, kind, o, lim) {
    if (!lim) return "";
    const key = `${sym}|${kind}`, typed = sizes[key];
    const val = typed != null ? typed : o && (o.limit != null ? o.limit : o.ask) != null ? Number(o.limit != null ? o.limit : o.ask).toFixed(2) : "";
    return `<div class="sz"><label class="sz-in"><span>Option price</span><input type="text" inputmode="decimal" autocomplete="off" maxlength="9" ` +
      `data-size="${esc(key)}" value="${esc(val)}" aria-describedby="sz-${esc(sym)}-${kind}"></label>` +
      `<span class="sz-out" id="sz-${esc(sym)}-${kind}" data-size-out aria-live="polite">${sizeText(val, lim)}</span></div>`;
  }
  function signalCard(a, gate, redraw) {
    const st = shown(a), kind = CARD[st];
    const c = opts[a.symbol];
    if (!c) loadOpts(a.symbol, redraw);
    const o = c && c.data && !c.data.error ? c.data[kind] : null;
    const trig = kind === "call"
      ? `5-min close ${px(a.price)} over range high ${px(a.level)} and VWAP ${px(a.vwap)}`
      : `5-min close ${px(a.price)} under range low ${px(a.put_level)} and VWAP ${px(a.vwap)}`;
    const qty = o && o.qty, loss = o && o.limit != null && o.stop_px != null && qty ? (o.limit - o.stop_px) * 100 * qty : null;
    const fits = !!(o && o.contract && qty > 0);
    const why = o && o.contract && !qty ? `${contractLabel(a.symbol, o, kind)} costs ${money(o.cost_each, 0)} a contract: more than your ${money(c.data.limits && c.data.limits.max_order, 0)} a trade.`
      : (o && (o.reasons || [])[0]) || (c && c.data && c.data.error) || "No contract fits your limits.";
    const contract = st === "CHASE" ? `<span class="small">Past the ${money(a.chase_limit)} chase limit. Don't buy it up here.</span>`
      : !c || c.busy ? `<span class="skel" style="width:60%"></span>`
      : !fits ? `<span class="small">${esc(why)}</span>`
      : `<div class="sc-row"><b>${esc(contractLabel(a.symbol, o, kind))}</b><span>ask ${money(o.ask)}</span><span>${qty || 0} contracts = ${money(o.cost_each != null ? o.cost_each * (qty || 0) : null, 0)}</span>` +
        `<span>max loss ${loss == null ? "–" : money(-loss, 0)}</span></div><div class="sc-tags">${tagPills(o)}</div>`;
    const side = kind === "call" ? "call" : "put";
    const sizer = st === "CHASE" || !c || c.busy || !c.data || c.data.error ? "" : sizeBox(a.symbol, side, o, c.data.limits);
    const canTake = gate.ok && fits && st !== "CHASE";
    const actions = (gate.ok ? "" : `<span class="pill ${gate.locked ? "bad" : "warn"}">${esc(gate.why)}</span>`) +
        (st === "CHASE" ? "" : `<button class="btn primary" type="button" data-take="${esc(a.symbol)}" data-kind="${side}" ${canTake ? "" : "disabled"}>Mark as taken</button>`) +
        `<button class="btn" type="button" data-skip="${esc(a.symbol)}" data-kind="${side}" data-price="${a.price}" data-level="${kind === "call" ? a.level : a.put_level}">Skip + reason</button>`;
    return `<article class="sc ${side}"><div class="sc-head"><b class="sc-sym">${esc(a.symbol)}</b><span class="pill ${st === "CHASE" ? "warn" : side === "call" ? "good" : "bad"}">${esc(st)}</span>` +
      `<span class="small">${esc(trig)}</span></div>${contract}${sizer}<div class="sc-act">${actions}</div></article>`;
  }
  // Outside market hours a "range building" row says why nothing is happening instead.
  const SHUT = {closed: "market closed", weekend: "weekend", "pre-open": "before the open"};
  // The last session's close, labelled as such and drawn quiet (never like a live price): "$680.56 close · −0.4%".
  const closeTitle = (c) => `Last session's close (${c.date}), not a live price`;
  function closeHtml(c) {
    return `<span class="sc-close" title="${esc(closeTitle(c))}">$${px(c.close)} close${c.change_pct == null ? "" : " · " + signed(c.change_pct) + "%"}</span>`;
  }
  function watchRow(a, shut, close) {
    const st = shown(a);
    const note = shut && a.level == null && a.put_level == null ? shut : `${st} · ${watchNote(a, st)}`;
    return `<li class="sc-watch"><b>${esc(a.symbol)}</b><span class="small">${esc(note)}</span>${close ? closeHtml(close) : `<span class="num">${px(a.price)}</span>`}</li>`;
  }
  /** Whether a new trade may be marked now: inside the entry window and not locked. */
  function entryGate(today) {
    const t = today || {}, lock = t.lock || {};
    if (lock.locked) return {ok: false, locked: true, why: "LOCKED · no new trades today"};
    if (t.window !== "open") return {ok: false, why: t.window ? "Outside your entry window" : "Entry window unknown"};
    return {ok: true};
  }
  function renderSignals(box, meta, live, today, redraw, closes) {
    const gate = entryGate(today);
    const agents = (live && live.agents) || [];
    if (live && live.error && !agents.length) { box.innerHTML = `<div class="err">${esc(live.error)}</div>`; return; }
    if (!agents.length) { box.innerHTML = `<p class="small">No stocks on the board yet. Run morning prep on the old Tracker screen, or add tickers to your watchlist.</p>`; meta.textContent = ""; return; }
    const hot = agents.filter((a) => CARD[shown(a)]), rest = agents.filter((a) => !CARD[shown(a)] && a.state !== "HOLDING" && a.state !== "SELL");
    meta.textContent = `${hot.length} at a trigger · ${rest.length} watching`;
    const shut = SHUT[(today && today.window) || ""];
    const idle = shut ? `<p class="small">${shut === "before the open" ? "Before the open: signals start once the opening range is set." : "The market is closed: signals start again after the next opening range."}</p>` : `<p class="small">No stock is at a trigger right now.</p>`;
    const ae = document.activeElement, typing = ae && box.contains(ae) && ae.matches("[data-size]") ? [ae.dataset.size, ae.selectionStart] : null;
    box.innerHTML = (hot.length ? hot.map((a) => signalCard(a, gate, redraw)).join("") : idle) +
      (rest.length ? `<ul class="sc-list">${rest.map((a) => watchRow(a, shut, closes && closes[a.symbol])).join("")}</ul>` : "");
    const back = typing && box.querySelector(`[data-size="${CSS.escape(typing[0])}"]`);   // keep your place while prices update
    if (back) { back.focus(); if (typing[1] != null) back.setSelectionRange(typing[1], typing[1]); }
  }

  // ---------------------------------------------------------------- held cards
  function ladderBar(p) {
    const top = Math.max(85, (p.best_pct || 0) + 5, (p.pnl_pct || 0) + 5), lo = -20;
    const at = (pct) => ((pct - lo) / (top - lo) * 100).toFixed(1) + "%";
    const stopPct = p.entry ? (p.stop_px / p.entry - 1) * 100 : -15;
    const ticks = (p.milestones || []).map((m) => `<i class="lb-tick ${m.hit ? "hit" : ""}" style="left:${at(m.pct)}"><span>+${m.pct}%</span></i>`).join("");
    return `<div class="lb" role="img" aria-label="Now ${signed(p.pnl_pct)}%, stop ${money(p.stop_px)}, steps at +30, +55 and +80 percent">` +
      `<i class="lb-zero" style="left:${at(0)}"></i><i class="lb-stop" style="left:${at(stopPct)}"><span>stop ${money(p.stop_px)}</span></i>${ticks}` +
      (p.pnl_pct != null ? `<i class="lb-now ${p.pnl_pct >= 0 ? "up" : "down"}" style="left:${at(Math.max(lo, Math.min(top, p.pnl_pct)))}"></i>` : "") + `</div>`;
  }
  function heldCard(p) {
    const up = (p.pnl_pct || 0) >= 0;
    const alert = p.hit_stop ? `<div class="pill bad">At or under your stop ${money(p.stop_px)}: sell it.</div>`
      : p.minutes_left <= 10 ? `<div class="pill bad">${p.minutes_left ? mins(p.minutes_left) + " to flat-by" : "Past flat-by: sell what's left"}</div>` : "";
    return `<article class="hc ${p.hit_stop ? "stop" : ""}"><div class="sc-head"><b class="sc-sym">${esc(p.label)}</b>` +
      `<span class="small">${p.qty_left} of ${p.qty_start} left · in ${money(p.entry)} · now bid ${money(p.mark)}</span><span class="spacer"></span>` +
      `<b class="hc-pnl ${up ? "up" : "down"}">${p.pnl_pct == null ? "No quotes" : WsUtil.pct(p.pnl_pct, 1) + " · " + money(p.pnl_usd, 0)}</b></div>` +
      ladderBar(p) +
      `<div class="hc-row"><span>best ${signed(p.best_pct)}%</span><span>in trade ${p.held_min == null ? "–" : mins(p.held_min)}</span>` +
      `<span>stop ${money(p.stop_px)} · ${esc(p.stop_why)}</span>${p.next ? `<span>next: sell ${p.next.sell_qty || "some"} at ${money(p.next.at_px)} (+${p.next.pct}%)</span>` : "<span>all steps done: trail the rest</span>"}</div>` +
      (p.pace ? `<div class="hc-pace ${esc(p.pace.tone)}"><b>${esc(p.pace.tag)}</b> ${esc(p.pace.text)}</div>` : "") + alert +
      `<div class="sc-act"><button class="btn" type="button" data-sold="${esc(p.id)}" data-next="${p.next ? p.next.sell_qty || "" : ""}" data-left="${p.qty_left}" data-px="${p.mark || ""}">I sold some</button></div></article>`;
  }

  // ---------------------------------------------------------------- watchlist rail
  function renderWatchlist(ul, meta, live, onPick, closes) {
    if (closes) return closedWatchlist(ul, meta, live, onPick, closes);
    const rows = ((live && live.agents) || []).filter((a) => a.price != null);
    meta.textContent = rows.length ? String(rows.length) : "";
    const waiting = ((live && live.agents) || []).filter((a) => a.price == null).map((a) => a.symbol);
    if (!rows.length) { ul.innerHTML = `<li class="small">${waiting.length ? `${esc(waiting.join(", "))}: prices show once live prices come in.` : "Nothing on the board yet."}</li>`; return; }
    ul.innerHTML = rows.map((a) => {
      const chg = a.prev_close ? (a.price / a.prev_close - 1) * 100 : null;
      return `<li><button type="button" class="wl-pick" data-pick="${esc(a.symbol)}">${esc(a.symbol)}</button><span>${px(a.price)}</span>` +
        `<span class="${chg == null ? "" : chg >= 0 ? "up" : "down"}">${chg == null ? "–" : signed(chg, 2) + "%"}</span></li>`;
    }).join("");
    ul.onclick = (e) => { const b = e.target.closest("[data-pick]"); if (b) onPick(b.dataset.pick); };
  }

  /** Outside market hours: each ticker at the last session's close, labelled as the close. */
  function closedWatchlist(ul, meta, live, onPick, closes) {
    const syms = ((live && live.agents) || []).map((a) => a.symbol);
    const rows = syms.filter((s) => closes[s]), missing = syms.filter((s) => !closes[s]);
    meta.textContent = rows.length ? "last close" : "";
    ul.innerHTML = rows.map((s) => {
      const c = closes[s];
      return `<li class="wl-shut"><button type="button" class="wl-pick" data-pick="${esc(s)}">${esc(s)}</button>` +
        `<span class="sc-close" title="${esc(closeTitle(c))}">$${px(c.close)} close</span>` +
        `<span class="sc-close">${c.change_pct == null ? "–" : signed(c.change_pct, 2) + "%"}</span></li>`;
    }).join("") + (missing.length ? `<li class="small">${esc(missing.join(", "))}: no close to show yet.</li>` : "") +
      (!syms.length ? `<li class="small">Nothing on the board yet.</li>` : "");
    ul.onclick = (e) => { const b = e.target.closest("[data-pick]"); if (b) onPick(b.dataset.pick); };
  }

  // ---------------------------------------------------------------- actions
  function wireActions(root, getState, refresh) {
    const outPressed = () => root.querySelectorAll("[data-dout]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.dout === daysOut())));
    outPressed();
    root.addEventListener("input", (e) => {
      const inp = e.target.closest && e.target.closest("[data-size]");
      if (!inp) return;
      sizes[inp.dataset.size] = inp.value;
      const lim = ((opts[inp.dataset.size.split("|")[0]] || {}).data || {}).limits;
      const out = inp.closest(".sz").querySelector("[data-size-out]");
      if (lim && out) out.innerHTML = sizeText(inp.value, lim);
    });
    root.addEventListener("click", (e) => {
      const out = e.target.closest("[data-dout]");
      if (out) {
        try { localStorage.setItem("tt-daysOut", JSON.stringify(out.dataset.dout)); } catch (err) { /* private window */ }
        Object.keys(opts).forEach((k) => delete opts[k]);
        outPressed(); refresh(); return;
      }
      const take = e.target.closest("[data-take]"), skip = e.target.closest("[data-skip]"), sold = e.target.closest("[data-sold]");
      if (take) {
        const sym = take.dataset.take, kind = take.dataset.kind, o = ((opts[sym] || {}).data || {})[kind] || {};
        const a = (getState().live.agents || []).find((x) => x.symbol === sym) || {};
        dialog(`Taken: ${contractLabel(sym, o, kind)}`, field("qty", "Contracts", o.qty || 1, 'type="number" min="1" max="99" step="1" required') +
          field("price", "Price you paid (per share, from your fill)", o.ask, 'type="number" min="0.01" step="0.01" required') +
          field("why", "Why this trade? (one line)", "", 'maxlength="120" required'),
          (fd) => post("/api/held-option", {op: "add", symbol: sym, contract: o.contract, kind, expiry: o.expiry, strike: o.strike,
            label: contractLabel(sym, o, kind), qty: fd.get("qty"), price: fd.get("price"), stock_at: a.price, why: fd.get("why")}).then(refresh));
      }
      if (skip) {
        dialog(`Skip ${skip.dataset.skip} ${skip.dataset.kind}`, field("reason", "Why are you skipping it?", "", 'maxlength="120" required'),
          (fd) => post("/api/skip", {symbol: skip.dataset.skip, side: skip.dataset.kind, price: Number(skip.dataset.price),
            level: skip.dataset.level === "undefined" ? null : Number(skip.dataset.level), reason: fd.get("reason")}).then(refresh));
      }
      if (sold) {
        const left = Number(sold.dataset.left) || 0;
        const d = dialog("I sold some", field("qty", "Contracts sold", sold.dataset.next || 1, 'type="number" min="1" max="99" step="1" required') +
          field("price", "Price per share (your fill)", sold.dataset.px, 'type="number" min="0.01" step="0.01" required') +
          `<div class="rv" data-review><p class="rv-h">That closes the trade. A short review (optional):</p>` + REVIEW_FIELDS + `</div>`,
          (fd) => post("/api/held-option", {op: "sell", id: sold.dataset.sold, qty: fd.get("qty"), price: fd.get("price"), grade: fd.get("grade") || "",
            went_right: fd.get("went_right") || "", would_change: fd.get("would_change") || ""}).then(refresh));
        // the review shows once the contracts sold would close the trade
        const box = d.querySelector("[data-review]"), qty = d.querySelector('[name="qty"]');
        const sync = () => {   // hidden answers aren't sent with a partial sell
          box.hidden = left > 0 && Number(qty.value) < left;
          box.querySelectorAll("input").forEach((i) => { i.disabled = box.hidden; });
        };
        qty.addEventListener("input", sync); sync();
      }
    });
  }

  const STYLES = `
.sc,.hc{border:1px solid var(--line);border-left:3px solid var(--mid);border-radius:16px;padding:14px 16px;display:flex;flex-direction:column;gap:10px;margin-bottom:10px}
.sc.call{border-left-color:var(--buy)}.sc.put{border-left-color:var(--sell)}.hc.stop{border-color:var(--sell)}
.sc-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}.sc-sym{font-size:16px}
.sc-row,.hc-row{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--muted)}.sc-row b{color:var(--ink)}
.sc-tags{display:flex;flex-wrap:wrap;gap:6px}.sc-act{display:flex;gap:8px;flex-wrap:wrap}
.sz{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;font-size:13px;color:var(--muted);padding:8px 10px;border-radius:12px;background:var(--soft)}
.sz-in{display:flex;align-items:center;gap:8px;font-weight:600;font-size:12.5px}
.sz-in input{width:84px;min-height:36px;border:1px solid var(--line);border-radius:10px;padding:0 10px;background:var(--card);color:var(--ink);font:inherit;font-variant-numeric:tabular-nums}
.sz-in input:focus-visible{outline:2px solid var(--accent);outline-offset:1px}.sz-out{flex:1 1 220px;min-width:0}.sz-out b{color:var(--ink)}.sz-out b.down{color:var(--sell)}
.sc-close{color:var(--muted);font-size:12.5px;font-variant-numeric:tabular-nums;white-space:nowrap}
.sc-list{list-style:none;margin:6px 0 0;padding:0}.sc-watch{display:grid;grid-template-columns:70px 1fr auto;gap:10px;padding:8px 4px;border-top:1px solid var(--line);font-size:13px}
.hc-pnl{font-size:16px}.hc-pace{font-size:13px;border-left:3px solid var(--mid);padding:2px 10px;color:var(--muted)}.hc-pace b{color:var(--ink)}
.hc-pace.good{border-color:var(--buy)}.hc-pace.warn{border-color:var(--warn)}.hc-pace.bad{border-color:var(--sell)}
.lb{position:relative;height:30px;margin:14px 4px 20px;border-radius:999px;background:linear-gradient(90deg,color-mix(in srgb,var(--sell) 18%,transparent),var(--soft) 20%,color-mix(in srgb,var(--buy) 16%,transparent))}
.lb i{position:absolute;top:0;bottom:0;width:2px;font-style:normal}
.lb-zero{background:var(--mid)}.lb-stop{background:var(--sell)}.lb-tick{background:var(--line)}.lb-tick.hit{background:var(--buy)}
.lb i span{position:absolute;top:-16px;left:50%;transform:translateX(-50%);font:600 10.5px var(--mono);color:var(--muted);white-space:nowrap}
.lb-tick.hit span{color:var(--buy)}.lb .lb-stop span{top:auto;bottom:-16px;color:var(--sell)}
.lb-now{width:12px!important;height:12px;top:9px!important;border-radius:50%;margin-left:-6px;background:var(--ink);border:2px solid var(--card)}
.lb-now.up{background:var(--buy)}.lb-now.down{background:var(--sell)}
.wsdlg{border:1px solid var(--line);border-radius:24px;background:var(--card);color:var(--ink);padding:22px;width:min(420px,92vw)}
.wsdlg::backdrop{background:rgba(5,8,15,.5)}
.wsdlg h2{margin:0 0 12px;font-size:17px}
.wsf{display:flex;flex-direction:column;gap:4px;margin-bottom:10px;font-size:13px;color:var(--muted);border:none;padding:0}
.wsf input[type=number],.wsf input:not([type]){min-height:44px;border:1px solid var(--line);border-radius:12px;padding:0 12px;background:var(--bg)}
.wsdlg-act{display:flex;justify-content:flex-end;gap:8px}
.rv{border-top:1px solid var(--line);padding-top:10px;margin-top:2px}.rv[hidden]{display:none}.rv-h{margin:0 0 8px;font-size:13px;font-weight:600;color:var(--ink)}
.rv-plan{flex-direction:row;flex-wrap:wrap;align-items:center;gap:6px}.rv-plan legend{width:100%;margin-bottom:4px;padding:0}
.rv-plan label{display:inline-flex;align-items:center;gap:6px;min-height:40px;border:1px solid var(--line);border-radius:12px;padding:0 14px;color:var(--ink);cursor:pointer}
.rv-plan label:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsCards = {renderSignals, heldCard, renderWatchlist, wireActions};
})();
