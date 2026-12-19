// Day strip for Results and Session recap: the last 10 weekdays with your trade count on each, ‹ › to page back a
// week at a time. Market holidays are shown but can't be picked. Data from /api/days.
"use strict";
(function () {
  const {esc} = window.WsUtil;
  const PAGE_DAYS = 7;   // ‹ › move the strip one calendar week
  const label = (iso) => {
    const d = new Date(iso + "T12:00:00Z");
    return {wd: d.toLocaleDateString("en-US", {timeZone: "UTC", weekday: "short"}), md: d.toLocaleDateString("en-US", {timeZone: "UTC", month: "short", day: "numeric"})};
  };
  const shift = (iso, days) => { const d = new Date(iso + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + days); return d.toISOString().slice(0, 10); };

  /**
   * @param {HTMLElement} box
   * @param {{onPick: (day: string|null) => void, clearable?: boolean, name: string}} opts
   * @returns {{select: (day: string|null) => void, reload: () => void}}
   */
  function mount(box, opts) {
    let end = null, today = null, days = null, selected = null, error = null, token = 0;
    function paint() {
      if (error) { box.innerHTML = `<span class="err meta">${esc(error)} <button class="btn" type="button" data-dretry>Retry</button></span>`; return; }
      if (!days) { box.innerHTML = `<span class="skel" style="width:60%"></span>`; return; }
      const latest = end >= today;
      box.innerHTML = `<div class="ds" role="group" aria-label="${esc(opts.name)}">` +
        `<button class="iconbtn" type="button" data-dpage="-1" aria-label="Earlier week">‹</button><div class="ds-days">` +
        days.map((d) => {
          const l = label(d.day);
          return `<button type="button" class="ds-day" data-day="${d.day}" aria-pressed="${d.day === selected}" ${d.closed ? "disabled" : ""}` +
            ` aria-label="${esc(l.wd + " " + l.md)}: ${d.closed ? "market closed" : d.trades + " trade" + (d.trades === 1 ? "" : "s")}">` +
            `<span>${esc(l.wd)}</span><b>${esc(l.md)}</b><small>${d.closed ? "closed" : d.trades ? d.trades + " trade" + (d.trades === 1 ? "" : "s") : "–"}</small></button>`;
        }).join("") + `</div><button class="iconbtn" type="button" data-dpage="1" aria-label="Later week" ${latest ? "disabled" : ""}>›</button>` +
        (opts.clearable && selected ? `<button class="btn ds-clear" type="button" data-dclear>All days</button>` : "") + `</div>`;
    }
    async function load() {
      const my = ++token;
      error = null;
      try {
        const r = await fetch("/api/days" + (end ? "?end=" + end : ""), {cache: "no-store"});
        const d = await r.json();
        if (my !== token) return;
        if (!r.ok) { error = d.error || "Days unavailable."; } else { days = d.days; today = d.today; end = end || d.today; }
      } catch (e) { if (my === token) error = "Tracker not responding."; }
      if (my === token) paint();
    }
    box.addEventListener("click", (e) => {
      const day = e.target.closest("[data-day]"), pg = e.target.closest("[data-dpage]");
      if (day && !day.disabled) {
        selected = opts.clearable && selected === day.dataset.day ? null : day.dataset.day;
        paint(); opts.onPick(selected);
        const again = box.querySelector(`[data-day="${selected || day.dataset.day}"]`);
        if (again) again.focus();
      } else if (pg && !pg.disabled && end) {
        const next = shift(end, Number(pg.dataset.dpage) * PAGE_DAYS);
        end = next > today ? today : next;
        load();
      } else if (e.target.closest("[data-dclear]")) { selected = null; paint(); opts.onPick(null); }
      else if (e.target.closest("[data-dretry]")) load();
    });
    paint(); load();
    return {
      select(day) {   // the view picked a day itself (the recap's default day): show it, paging back if needed
        selected = day;
        if (day && end && (day > end || (days && day < days[0].day))) { end = day; load(); } else paint();
      },
      reload: load,
    };
  }

  const STYLES = `
.ds{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ds-days{display:flex;gap:6px;overflow-x:auto;flex:1 1 auto;min-width:0;padding:2px}
.ds-day{min-width:72px;min-height:56px;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:14px;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px;padding:4px 8px;cursor:pointer;flex:0 0 auto}
.ds-day span,.ds-day small{font-size:11px;color:var(--muted)}.ds-day b{font-size:13px}
.ds-day[aria-pressed="true"]{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent);background:color-mix(in srgb,var(--accent) 10%,var(--card))}
.ds-day:disabled{opacity:.45;cursor:default}
.ds .iconbtn:disabled{opacity:.35;cursor:default}
.ds-clear{min-height:44px}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsDays = {mount};
})();
