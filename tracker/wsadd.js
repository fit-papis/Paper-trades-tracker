// "Add a trade" dialog: one closed option trade by hand, or a CSV of them, into your journal. For trades the Desk
// didn't see (placed in the broker app, or from before the tracker). Long calls and puts only. It records what
// you did; it never places an order.
"use strict";
(function () {
  const {esc} = window.WsUtil;
  const FIELDS = [
    ["symbol", "Ticker", "text", {placeholder: "NVDA", autocapitalize: "characters", maxlength: 6}],
    ["strike", "Strike", "number", {step: "0.5", min: "0"}],
    ["expiry", "Expiry", "date", {}],
    ["contracts", "Contracts", "number", {step: "1", min: "1", value: "1"}],
    ["entry", "Paid (per share)", "number", {step: "0.01", min: "0"}],
    ["exit", "Sold at (per share)", "number", {step: "0.01", min: "0"}],
    ["date", "Day", "date", {}],
    ["entry_time", "Bought at (ET)", "time", {value: "10:00"}],
    ["exit_time", "Sold at (ET, optional)", "time", {}],
  ];
  const today = () => new Intl.DateTimeFormat("en-CA", {timeZone: "America/New_York"}).format(new Date());
  const attrs = (o) => Object.entries(o).map(([k, v]) => `${k}="${esc(v)}"`).join(" ");

  async function post(url, body) {
    const r = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": window.TT_TOKEN}, body: JSON.stringify(body)});
    let d = {};
    try { d = await r.json(); } catch (e) { /* empty body */ }
    if (!r.ok) throw new Error(d.error || (r.status === 413 ? "That file is too big (128 KB at most)." : "Not saved."));
    return d;
  }

  /** @param {{onSaved: () => void}} opts */
  function mount(opts) {
    const dlg = document.createElement("dialog");
    dlg.className = "add-dlg";
    dlg.setAttribute("aria-labelledby", "addH");
    dlg.innerHTML = `<form method="dialog" class="add-form" novalidate>
      <div class="chead"><h2 id="addH">Add a trade</h2><span class="spacer"></span><button class="iconbtn" type="button" data-xclose aria-label="Close">×</button></div>
      <p class="meta">A closed option trade the Desk didn't see. It goes in your journal and Results (as "unpriced": no recorded bid path).</p>
      <div class="add-seg" role="radiogroup" aria-label="Type"><label><input type="radio" name="side" value="call" checked> Call</label><label><input type="radio" name="side" value="put"> Put</label><span class="meta">Long only</span></div>
      <div class="add-grid">${FIELDS.map(([k, l, t, a]) => `<label>${l}<input name="${k}" type="${t}" ${attrs(a)} ${k === "exit_time" ? "" : "required"}></label>`).join("")}</div>
      <label class="add-wide">Why you took it <input name="why" type="text" maxlength="120" placeholder="Optional"></label>
      <fieldset class="add-review"><legend>Review <span class="meta">optional</span></legend>
        <div class="add-seg" role="radiogroup" aria-label="Followed my plan?"><span class="meta">Followed my plan?</span>${[["", "Skip"], ["A", "Yes"], ["B", "Partly"], ["C", "No"]].map(([g, t]) => `<label><input type="radio" name="grade" value="${g}" ${g ? "" : "checked"}> ${t}</label>`).join("")}</div>
        <div class="add-two"><label>What went right? <input name="went_right" type="text" maxlength="200" autocomplete="off"></label>
        <label>What would I change? <input name="would_change" type="text" maxlength="200" autocomplete="off"></label></div></fieldset>
      <p class="add-msg" role="status" aria-live="polite"></p>
      <div class="add-actions"><button class="btn" type="button" data-xclose>Cancel</button><button class="btn primary" type="submit">Add trade</button></div>
      <details class="add-csv"><summary>Import a CSV instead</summary>
        <p class="meta">One trade a row with these columns (header row first): <code>date, entry_time, symbol, side, strike, expiry, contracts, entry, exit, exit_time, why, grade</code>.
          Times are 24-hour ET. Up to 500 rows. Optional review columns: <code>went_right, would_change</code> (grade A, B or C reads as followed my plan: yes, partly, no). Trades already in your journal are skipped, so importing the same file twice is safe.</p>
        <div class="add-actions"><button class="btn" type="button" data-template>Download the template</button><label class="btn">Choose a CSV<input type="file" accept=".csv,text/csv" data-file hidden></label></div>
        <div class="add-report" role="status" aria-live="polite"></div></details></form>`;
    document.body.appendChild(dlg);
    const form = dlg.querySelector("form"), msg = dlg.querySelector(".add-msg"), report = dlg.querySelector(".add-report");
    let opener = null;

    function open(from) {
      opener = from || document.activeElement;
      form.reset();
      form.elements.date.value = today();
      msg.textContent = ""; msg.className = "add-msg"; report.innerHTML = "";
      dlg.showModal();
      form.elements.symbol.focus();
    }
    function close() { if (dlg.open) dlg.close(); }
    dlg.addEventListener("close", () => { if (opener && document.contains(opener)) opener.focus(); });
    dlg.addEventListener("click", (e) => { if (e.target.closest("[data-xclose]")) close(); });

    // Check here first, in the form's own words, and point at the field; the server still checks everything.
    const label = (k) => (FIELDS.find((f) => f[0] === k) || [k, k])[1];
    function problem(t) {
      const empty = FIELDS.map((f) => f[0]).find((k) => k !== "exit_time" && !String(t[k] || "").trim());
      if (empty) return [empty, `Fill in ${label(empty)}.`];
      if (!/^[A-Za-z][A-Za-z.]{0,5}$/.test(t.symbol.trim())) return ["symbol", "Ticker: letters only, like NVDA."];
      for (const k of ["strike", "entry", "exit"]) if (!(Number(t[k]) > 0)) return [k, `${label(k)}: enter a price above 0.`];
      if (!(Number.isInteger(Number(t.contracts)) && Number(t.contracts) >= 1)) return ["contracts", "Contracts: a whole number, 1 or more."];
      if (t.expiry < t.date) return ["expiry", "Expiry can't be before the day you bought it."];
      if (t.exit_time && t.exit_time < t.entry_time) return ["exit_time", "Sold at time can't be before Bought at (ET)."];
      return null;
    }
    form.addEventListener("input", (e) => { if (e.target.name) e.target.removeAttribute("aria-invalid"); });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const trade = Object.fromEntries(new FormData(form).entries());
      form.querySelectorAll("[aria-invalid]").forEach((el) => el.removeAttribute("aria-invalid"));
      const bad = problem(trade);
      if (bad) {
        const el = form.elements[bad[0]];
        el.setAttribute("aria-invalid", "true");
        el.focus();
        msg.className = "add-msg down"; msg.textContent = bad[1];
        return;
      }
      const btn = form.querySelector("[type=submit]");
      btn.disabled = true; msg.className = "add-msg"; msg.textContent = "Saving…";
      try {
        const d = await post("/api/trade-add", {trade});
        msg.className = "add-msg " + (d.added ? "up" : "");
        msg.textContent = d.added ? `Added ${d.trade.label} on ${d.trade.date}.` : d.note;
        if (d.added) { opts.onSaved(); form.reset(); form.elements.date.value = today(); form.elements.symbol.focus(); }
      } catch (err) { msg.className = "add-msg down"; msg.textContent = err.message; }
      btn.disabled = false;
    });

    dlg.querySelector("[data-template]").addEventListener("click", async () => {
      try {
        const t = await (await fetch("/api/trade-template", {cache: "no-store"})).json();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([t.csv], {type: "text/csv"}));
        a.download = "trades-template.csv";
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      } catch (e) { report.innerHTML = `<p class="down">Template unavailable: tracker not responding.</p>`; }
    });
    dlg.querySelector("[data-file]").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      if (file.size > 128 * 1024) { report.innerHTML = `<p class="down">That file is too big (128 KB at most).</p>`; return; }
      report.innerHTML = `<p class="meta">Importing ${esc(file.name)}…</p>`;
      try {
        const d = await post("/api/trade-import", {csv: await file.text()});
        report.innerHTML = `<p><b class="${d.added ? "up" : ""}">${d.added} added</b> · ${d.skipped} already in your journal · ${d.rejected.length} not added</p>` +
          (d.rejected.length ? `<ul class="add-bad">${d.rejected.slice(0, 50).map((r) => `<li>Line ${r.line}: ${esc(r.why)}</li>`).join("")}</ul>` : "");
        if (d.added) opts.onSaved();
      } catch (err) { report.innerHTML = `<p class="down">${esc(err.message)}</p>`; }
    });
    return {open, close};
  }

  const STYLES = `
.add-dlg{border:1px solid var(--line);border-radius:22px;padding:0;width:min(600px,calc(100vw - 24px));background:var(--card);color:var(--ink)}
.add-dlg::backdrop{background:rgba(10,14,20,.45)}
.add-form{display:flex;flex-direction:column;gap:12px;padding:18px 22px 20px;max-height:calc(100vh - 40px);overflow:auto}
.add-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
@media (max-width:560px){.add-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.add-form label{display:flex;flex-direction:column;gap:4px;font-size:12.5px;color:var(--muted);font-weight:600}
.add-form input:not([type=radio]):not([type=file]){min-height:44px;border:1px solid var(--line);border-radius:12px;padding:0 10px;background:var(--bg);color:var(--ink);font-size:14px}
.add-form input:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.add-seg{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.add-seg label{flex-direction:row;align-items:center;gap:6px;min-height:44px;border:1px solid var(--line);border-radius:12px;padding:0 14px;color:var(--ink);cursor:pointer}
.add-seg label:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.add-actions{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap}.add-actions .btn{min-height:44px;display:inline-flex;align-items:center}
.add-msg{margin:0;min-height:18px;font-size:13px}
.add-form [aria-invalid="true"],.add-form [aria-invalid="true"]:focus,.add-form [aria-invalid="true"]:focus-visible{outline:2px solid var(--down,#c0392b);outline-offset:1px;border-color:var(--down,#c0392b)}
.add-form .chead{margin:0}.add-form .chead h2{margin:0}.add-form > .meta{margin:0}
.add-csv summary{cursor:pointer;min-height:44px;display:flex;align-items:center;font-weight:600}
.add-csv label.btn{flex-direction:row;align-items:center;justify-content:center;color:var(--ink);font-size:14px;cursor:pointer}
.add-csv label.btn:focus-within{outline:2px solid var(--accent);outline-offset:1px}
.add-review{border:1px solid var(--line);border-radius:14px;padding:8px 12px 12px;margin:0;display:flex;flex-direction:column;gap:8px}
.add-review legend{font-size:12.5px;font-weight:600;color:var(--muted);padding:0 4px}
.add-two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}@media (max-width:560px){.add-two{grid-template-columns:1fr}}
.add-csv code{font-size:12px}.add-bad{margin:6px 0 0;padding-left:18px;font-size:12.5px;color:var(--sell)}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsAdd = {mount};
})();
