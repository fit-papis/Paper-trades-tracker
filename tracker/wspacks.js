// Starter packs under the Desk watchlist: one click adds a group of tickers to the watchlist (kept until you
// remove them), and optionally to Options flow tracking. Nothing is added until you press Add. The server
// checks every ticker (POST /api/monitor paste, POST /api/flow add); this file only offers the groups.
"use strict";
(function () {
  const {esc} = window.WsUtil;
  const PACKS = [
    ["Core indexes", ["SPY", "QQQ", "IWM"]],
    ["Big tech", ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA"]],
    ["Chips and AI", ["NVDA", "AMD", "AVGO", "MU", "MRVL", "SMH"]],
    ["Rates, gold, oil, dollar", ["TLT", "GLD", "USO", "UUP", "HYG"]],
    ["Banks and energy", ["XLF", "JPM", "GS", "XLE", "XOM", "CVX"]],
    ["Health care", ["XLV", "UNH", "LLY", "MRK", "IBB"]]];

  async function post(url, body) {
    const r = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": window.TT_TOKEN}, body: JSON.stringify(body)});
    let d = {};
    try { d = await r.json(); } catch (e) { /* empty body */ }
    if (!r.ok || d.error) throw new Error(d.error || "Not added.");
    return d;
  }

  /** @param {HTMLElement} box @param {() => string[]} onBoard symbols already on the board */
  function mount(box, onBoard) {
    let pick = null, flow = false, note = "", busy = false;
    function draw() {
      const have = new Set(onBoard());
      const btns = PACKS.map(([name, syms], i) => `<button type="button" class="seg ${pick === i ? "on" : ""}" data-pack="${i}" aria-pressed="${pick === i}">${esc(name)} <small>${syms.length}</small></button>`).join("");
      let detail = "";
      if (pick != null) {
        const syms = PACKS[pick][1], fresh = syms.filter((s) => !have.has(s));
        detail = `<p class="small">Adds <b>${esc(fresh.join(", ") || "nothing new")}</b>${fresh.length < syms.length ? ` · already on the board: ${esc(syms.filter((s) => have.has(s)).join(", "))}` : ""}</p>` +
          `<label class="pk-chk"><input type="checkbox" data-pflow ${flow ? "checked" : ""}> Also track these on Options flow</label>` +
          `<div class="pk-act"><button class="btn" type="button" data-pcancel>Cancel</button><button class="btn primary" type="button" data-padd ${busy || !fresh.length ? "disabled" : ""}>Add ${fresh.length}</button></div>`;
      }
      box.innerHTML = `<details class="pk" ${pick != null || note ? "open" : ""}><summary>Starter packs</summary><div class="al-segs pk-list">${btns}</div>${detail}` +
        `${note ? `<p class="small pk-note" role="status">${esc(note)}</p>` : ""}</details>`;
    }
    box.addEventListener("click", async (e) => {
      const p = e.target.closest("[data-pack]");
      if (p) { pick = Number(p.dataset.pack); note = ""; draw(); return; }
      if (e.target.closest("[data-pcancel]")) { pick = null; draw(); return; }
      if (!e.target.closest("[data-padd]") || pick == null) return;
      const syms = PACKS[pick][1].filter((s) => !new Set(onBoard()).has(s)), text = syms.join(" ");
      busy = true; draw();
      try {
        await post("/api/monitor", {op: "paste", text, for: "keep"});
        note = `Added ${syms.length} to your watchlist (kept until you remove them). They show on the board at the next refresh.`;
        if (flow) {
          const f = await post("/api/flow", {op: "add", symbol: text});
          const added = (f.added || []).length;
          const why = (f.skipped || []).map((x) => `${x.symbol} ${x.why}`).join("; ");
          note += ` Options flow: ${added} added${why ? ` (${why})` : ""}.`;
        }
        pick = null;
      } catch (er) { note = er.message; }
      busy = false; draw();
    });
    box.addEventListener("change", (e) => { if (e.target.matches("[data-pflow]")) flow = e.target.checked; });
    draw();
    return {draw};
  }

  const STYLES = `
.pk{margin-top:10px;border-top:1px solid var(--line);padding-top:8px;font-size:13px}.pk summary{cursor:pointer;font-weight:600}
.pk-list{flex-wrap:wrap;margin:8px 0}.pk-list .seg small{color:inherit;opacity:.7;margin-left:2px}
.pk-chk{display:flex;gap:6px;align-items:center;margin:4px 0}.pk-act{display:flex;justify-content:flex-end;gap:8px;margin-top:6px}
.pk-note{margin-top:6px}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsPacks = {mount};
})();
