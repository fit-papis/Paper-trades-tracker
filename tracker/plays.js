// Plays tab: option alerts (from your flow list, or typed in) and what each did afterwards.
// Reads GET /api/plays (tracker/playspage.py); adds/removes with POST /api/plays; "I bought it" goes to
// POST /api/held-option like the desk. Everything shown is escaped. Information only: nothing here trades.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const REFRESH_MS = 15000;
  const STORE_KEY = "plays.view";
  const READS = [["flow", "Flow"], ["chart", "Chart"], ["market", "Market"], ["strength", "Strength"]];

  const style = document.createElement("style");
  style.textContent = `
.pl{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:14px;align-items:start}
.pl-main,.pl-side{display:flex;flex-direction:column;gap:10px;min-width:0}
.pl-box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.pl-h4{font-size:14px;margin:14px 0 6px}.pl-span{text-align:center!important;border-bottom:1px solid var(--line)}.pl-box .pl-t+.pl-t,.pl-box .small+.pl-t{margin-top:10px}.pl-mine td{font-weight:650}
.pl-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.pl-seg{display:inline-flex;border:1px solid var(--line);border-radius:10px;overflow:hidden}
.pl-seg button{border:none;border-radius:0;padding:6px 11px;background:none;font-size:13px}
.pl-seg button[aria-pressed="true"]{background:var(--accent);color:var(--accent-ink);font-weight:650}
.pl-tog{border-radius:999px;padding:5px 12px;font-size:13px}
.pl-tog[aria-pressed="true"]{background:var(--soft);border-color:var(--accent);color:var(--accent);font-weight:650}
.pl-add{display:flex;gap:6px;flex:1;min-width:240px}.pl-add input{flex:1}
.pl-stats{font-size:12.5px;color:var(--muted);display:flex;flex-wrap:wrap;gap:4px 14px}.pl-stats b{color:var(--ink);font-variant-numeric:tabular-nums}
.pl-err{color:var(--sell);font-size:12.5px;margin:0}
table.pl-t{width:100%;border-collapse:collapse;font-size:13px}
.pl-t th{font-size:11.5px;font-weight:600;color:var(--muted);text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}
.pl-t td{padding:8px;border-bottom:1px solid var(--line);vertical-align:middle;font-variant-numeric:tabular-nums}
.pl-t tr.r{cursor:pointer}.pl-t tr.r:hover{background:var(--soft)}
.pl-t tr.on{background:var(--soft);box-shadow:inset 3px 0 0 var(--accent)}
.pl-t tr.prime td:first-child{box-shadow:inset 3px 0 0 var(--warn)}
.pl-t tr.on.prime td:first-child{box-shadow:inset 3px 0 0 var(--accent)}
.pl-c b{font-weight:700;margin-right:4px}
.pl-badges{display:flex;flex-wrap:wrap;gap:4px;margin-top:3px}
.pl-b{display:inline-block;font-size:11px;padding:1px 7px;border-radius:999px;border:1px solid var(--line);color:var(--muted);white-space:nowrap}
.pl-b.prime{border-color:var(--warn);color:var(--warn);font-weight:650}
.pl-b.put{border-color:var(--put);color:var(--put)}
.pl-b.ms{border-color:var(--buy);color:var(--buy);font-weight:650}
.pl-b.stopf{border-color:var(--sell);color:var(--sell)}
.pl-b.open{border-color:var(--hold);color:var(--hold)}.pl-b.hot{border-color:var(--chase);color:var(--chase)}
.pl-b.side-ask{color:var(--buy)}.pl-b.side-bid{color:var(--sell)}
.pl-b.bad{border-color:var(--sell);color:var(--sell);font-weight:650}.pl-b.warn{border-color:var(--warn);color:var(--warn)}.pl-b.good{border-color:var(--buy);color:var(--buy)}
.pl-checks{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:4px 10px;font-size:12.5px;margin-top:8px}
.pl-checks .y{color:var(--buy)}.pl-checks .n{color:var(--muted)}
.pl-scan{font-size:12.5px;color:var(--muted)}.pl-scan b{color:var(--ink)}
.pl-scan.pl-gap{color:var(--warn);margin-bottom:4px}
.pl-num{text-align:right;white-space:nowrap}
.pl-pk{font-weight:700}
.pl-spark{width:96px;height:26px;display:block}
.pl-more{width:100%;text-align:left;border:1px dashed var(--line);border-radius:10px;padding:10px 12px;background:none;color:var(--muted);font-size:13px}
.pl-empty{color:var(--muted);font-size:13px;padding:10px 4px}
.pl-head{display:flex;align-items:flex-start;gap:10px}
.pl-head h2{margin:0;font-size:18px}.pl-head .spacer{flex:1}
.pl-sub{display:flex;gap:8px;align-items:center;font-size:12.5px;color:var(--muted);margin-top:4px;flex-wrap:wrap}
.pl-nav button{padding:3px 9px}
.pl-k{font-size:11.5px;color:var(--muted);font-weight:600;letter-spacing:.02em}
.pl-trio{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:6px 0 12px}
.pl-big{font-size:28px;font-weight:750;font-variant-numeric:tabular-nums;line-height:1.1}
.pl-mid{font-size:18px;font-weight:700;font-variant-numeric:tabular-nums}
.pl-px{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted)}
.pl-ladder{position:relative;height:10px;border-radius:5px;background:var(--line);margin:22px 6px 6px}
.pl-ladder i{position:absolute;top:0;bottom:0;border-radius:5px}
.pl-mk{position:absolute;top:50%;transform:translate(-50%,-50%)}
.pl-mk.now{width:14px;height:14px;border-radius:50%;background:var(--card);border:2px solid var(--ink)}
.pl-mk.peak{width:10px;height:10px;background:var(--buy);transform:translate(-50%,-50%) rotate(45deg)}
.pl-mk.low{width:8px;height:8px;border-radius:50%;background:var(--sell)}
.pl-mk-l{position:absolute;bottom:14px;transform:translateX(-50%);font-size:11px;font-weight:650;white-space:nowrap}
.pl-stones{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;text-align:center;font-size:12px;margin-top:8px}
.pl-stones b{display:block;font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace;font-weight:650}
.pl-stones .hit{color:var(--buy)}.pl-stones .late{color:var(--warn)}
.pl-pb{list-style:none;margin:8px 0 0;padding:0;font-size:13px}
.pl-pb li{display:grid;grid-template-columns:62px 14px 1fr auto;gap:8px;align-items:center;padding:5px 0}
.pl-pb .af{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted)}
.pl-pb .tm{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted)}
.pl-dot{width:9px;height:9px;border-radius:50%;background:var(--mid)}
.pl-dot.low,.pl-dot.stop{background:var(--sell)}.pl-dot.peak{background:var(--buy);border-radius:2px;transform:rotate(45deg)}.pl-dot.stone{background:color-mix(in srgb,var(--buy) 55%,var(--card))}
.pl-kv{display:grid;grid-template-columns:150px 1fr;gap:8px 12px;font-size:13px;align-items:baseline}
.pl-kv dt{font-size:11.5px;font-weight:650;color:var(--muted);letter-spacing:.04em;text-transform:uppercase}
.pl-kv dd{margin:0}
.pl-st{font-size:11.5px;padding:1px 8px;border-radius:999px;margin-left:6px;border:1px solid var(--line);color:var(--muted)}
.pl-st.confirmed{border-color:var(--buy);color:var(--buy)}
.pl-reads{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.pl-read{font-size:12px;padding:3px 9px;border-radius:8px;background:var(--bg);color:var(--muted)}
.pl-read.y{color:var(--buy)}.pl-read.n{color:var(--sell)}
.pl-mom{display:flex;gap:10px;align-items:center;background:var(--bg);border-radius:10px;padding:9px 12px;margin-top:10px;font-size:13px}
.pl-tag{font-weight:700;white-space:nowrap;padding:2px 8px;border-radius:7px}
.pl-tag.good{color:var(--buy);background:color-mix(in srgb,var(--buy) 14%,transparent)}
.pl-tag.warn{color:var(--warn);background:color-mix(in srgb,var(--warn) 14%,transparent)}
.pl-tag.bad{color:var(--sell);background:color-mix(in srgb,var(--sell) 14%,transparent)}
.pl-tag.muted{color:var(--muted);background:var(--card)}
.pl-tiles{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
.pl-tile{background:var(--bg);border-radius:10px;padding:9px 12px}
.pl-tile b{display:block;font:650 17px ui-monospace,SFMono-Regular,Menlo,monospace;margin-top:3px}
.pl-rbar{height:5px;border-radius:3px;background:var(--buy);margin-top:8px;overflow:hidden}.pl-rbar i{display:block;height:100%;background:var(--sell)}
.pl-chart{width:100%;height:170px;display:block}
.pl-ln{fill:none;stroke-width:1.8}.pl-ln.call{stroke:var(--buy)}.pl-ln.put{stroke:var(--put)}
.pl-gl{stroke:var(--line)}.pl-gt{font-size:10px;fill:var(--muted)}
.pl-entry{stroke:var(--hold);stroke-dasharray:4 3}.pl-stop{stroke:var(--sell);stroke-dasharray:4 3}.pl-ms{stroke:var(--buy);stroke-dasharray:2 4;opacity:.7}
.pl-or{fill:color-mix(in srgb,var(--hold) 10%,transparent)}.pl-vw{stroke:var(--vwap);stroke-dasharray:3 3;fill:none}
.pl-cu{fill:var(--buy);stroke:var(--buy)}.pl-cd{fill:var(--sell);stroke:var(--sell)}.pl-al{stroke:var(--warn);stroke-dasharray:3 3}
.pl-acts{display:flex;flex-wrap:wrap;gap:8px}
.pl-acts button.on{background:var(--soft);border-color:var(--accent);color:var(--accent)}
.pl-sec{font-size:13px}.pl-sec table{font-size:12.5px}.pl-sec td{padding:4px 10px 4px 0}
.pl-buy{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:13px}.pl-buy input{width:80px}
@media (max-width:1000px){.pl{grid-template-columns:1fr}}
`;
  document.head.appendChild(style);

  // a milestone is only shown once reached: 24.96 shows as 24.9, never 25 (same rule as tracker/pctfmt.py)
  const MARKS = [15, 25, 30, 50, 55, 80, 100];
  const honest = (v, d) => { const a = Math.abs(v), k = 10 ** d; let r = Math.floor(a * k + 0.5) / k;
    if (MARKS.some((m) => a < m && m <= r)) r = Math.floor(a * 10) / 10; return r; };
  const pct = (v, d = 0) => { if (v == null) return "–"; const r = honest(v, d);
    return (v > 0 && r ? "+" : v < 0 && r ? "-" : "") + (r === Math.round(r * 10 ** d) / 10 ** d ? r.toFixed(d) : r.toFixed(1)) + "%"; };
  const usd = (x, d) => x == null ? "—" : "$" + Number(x).toFixed(d == null ? (x < 1 ? 4 : 2) : d);
  const cls = (x) => x > 0 ? "up" : x < 0 ? "down" : "";
  const dur = (m) => m == null ? "—" : m >= 1440 ? Math.floor(m / 1440) + "d " + Math.floor(m % 1440 / 60) + "h" : m >= 60 ? Math.floor(m / 60) + "h " + (m % 60) + "m" : m + "m";
  const k = (x) => x >= 1e6 ? "$" + (x / 1e6).toFixed(1) + "M" : "$" + Math.round(x / 1000) + "K";

  function spark(vals, entry, kind) {
    if (!vals || vals.length < 2) return "";
    const lo = Math.min(entry, ...vals), hi = Math.max(entry, ...vals), span = hi - lo || 1;
    const x = (i) => (i / (vals.length - 1) * 94 + 1).toFixed(1), y = (v) => (24 - (v - lo) / span * 22).toFixed(1);
    const pts = vals.map((v, i) => x(i) + "," + y(v)).join(" ");
    return `<svg class="pl-spark" viewBox="0 0 96 26" aria-hidden="true"><line class="pl-gl" x1="0" x2="96" y1="${y(entry)}" y2="${y(entry)}" stroke-dasharray="2 2"/><polyline class="pl-ln ${kind}" points="${pts}"/></svg>`;
  }

  function badges(r) {
    if (r.badges) return r.badges.map((x) => `<span class="pl-b${x.tone ? " " + esc(x.tone) : ""}"${x.title ? ` title="${esc(x.title)}"` : ""}>${esc(x.text)}</span>`).join("");
    const b = [];
    if (r.prime) b.push('<span class="pl-b prime" title="Flow, chart, market and strength all agreed at the alert">✦ Prime</span>');
    b.push(`<span class="pl-b">${esc(r.style)}</span>`);
    if (r.kind === "put") b.push('<span class="pl-b put">Put</span>');
    if (r.alerts > 1) b.push(`<span class="pl-b${r.alerts >= 3 ? " hot" : ""}" title="More flow on this ticker and side within 15 minutes (${r.alerts >= 3 ? "high" : "elevated"})">◎ ${r.alerts} alerts</span>`);
    if (r.side) b.push(`<span class="pl-b side-${esc(r.side)}" title="Where the biggest burst traded">${esc(r.side)}-side</span>`);
    if (r.tide === "counter") b.push('<span class="pl-b stopf" title="Against the market lean">vs lean</span>');
    if (r.conviction) b.push(`<span class="pl-b" title="Conviction: ask-side, opening, repeat or stack, past the range, with the lean">${"●".repeat(r.conviction)}${"○".repeat(5 - r.conviction)}</span>`);
    if (r.source === "typed") b.push('<span class="pl-b">typed in</span>');
    return b.join("");
  }

  function rowHtml(r, on) {
    const ms = r.best ? `<span class="pl-b ms">+${r.best}%</span>` : "";
    const sf = r.stop_first ? '<span class="pl-b stopf" title="Crossed the stop before it peaked">stop first</span>' : "";
    const when = r.date === state.data.date ? r.time : r.date.slice(5).replace("-", "/") + " " + r.time;
    return `<tr class="r${on ? " on" : ""}${r.prime ? " prime" : ""}" data-id="${esc(r.id)}" tabindex="0">
      <td>${esc(when)}</td>
      <td class="pl-c"><b>${esc(r.symbol)} ${esc(r.strike)}${r.kind === "call" ? "C" : "P"}</b><div class="pl-badges">${badges(r)}</div></td>
      <td class="pl-num">${usd(r.entry, 2)}</td>
      <td class="pl-num pl-pk ${cls(r.peak_pct)}">${pct(r.peak_pct)}</td>
      <td>${spark(r.spark, r.entry, r.kind)}</td>
      <td>${ms}${sf}</td>
      <td class="pl-num">${usd(r.now, 2)} <span class="${cls(r.now_pct)}">${pct(r.now_pct)}</span></td></tr>`;
  }

  const state = {data: null, kind: "all", prime: false, swing: false, sort: "newest", pick: null, open: {}, err: "", section: null, buying: false};

  function load() { try { Object.assign(state, JSON.parse(localStorage.getItem(STORE_KEY)) || {}); } catch (e) { /* defaults */ } }
  function remember() { localStorage.setItem(STORE_KEY, JSON.stringify({kind: state.kind, prime: state.prime, swing: state.swing, sort: state.sort})); }

  function filtered(list) {
    return list.filter(r => (state.kind === "all" || r.kind === state.kind) && (!state.prime || r.prime) && (!state.swing || r.style.startsWith("Swing")));
  }

  function statsLine(s, word) {
    if (!s.plays) return "";
    const p = (n) => `<b>${n}</b>/${s.plays}`;
    return `<span>${esc(word)}: <b>${s.plays}</b> plays · +25% ${p(s.hit_25)} · +50% ${p(s.hit_50)} · +100% ${p(s.hit_100)} · stop crossed first <b>${s.stop_first}</b> · +25% before the stop ${p(s.clean_25)}</span>`;
  }

  function edgeHtml(e) {
    if (!e || !e.all || !e.all.n) return "";
    const head = `<button class="pl-more" data-fold="edge">What's working: hit rates from your ${e.all.n} tracked play${e.all.n === 1 ? "" : "s"} ${state.open.edge ? "▾" : "›"}</button>`;
    if (!state.open.edge) return head;
    const row = (g) => `<tr><td>${esc(g.value)}</td><td class="pl-num">${g.n}</td><td class="pl-num"><b>${g.shrunk_25}%</b> <span class="small">(${g.range_25[0]}–${g.range_25[1]}%)</span></td>
      <td class="pl-num">${g.clean_50}%</td><td class="pl-num">${g.clean_100}%</td><td class="pl-num">${g.stop_first}%</td><td class="pl-num">${g.avg_peak > 0 ? "+" : ""}${g.avg_peak}%</td><td>${g.trusted ? '<span class="ok">trusted</span>' : g.thin ? '<span class="small">too few</span>' : '<span class="small">early read</span>'}</td></tr>`;
    const block = (name, groups) => `<tr><th colspan="8" style="padding-top:12px">${esc(name)}</th></tr>${groups.map(row).join("")}`;
    return head + `<div class="pl-box" style="overflow-x:auto"><p class="small">+25% counts only when it came before your stop. Small groups are pulled toward the overall rate; the range shows how sure that is. Change a rule only when a group has ${e.min_sample}+ plays, and trust it at ${e.trust_sample}+.${e.data_gaps ? ` ${e.data_gaps} play${e.data_gaps === 1 ? "" : "s"} with a price gap over ${e.max_gap_min} min left out.` : ""} Prices after the close don't count.</p>
      <table class="pl-t"><thead><tr><th>Group</th><th class="pl-num">Plays</th><th class="pl-num">+25% first</th><th class="pl-num">+50%</th><th class="pl-num">+100%</th><th class="pl-num">Stop first</th><th class="pl-num">Avg peak</th><th></th></tr></thead>
      <tbody>${block("All plays", [{value: "everything", ...e.all}])}${e.features.map(f => block(f.name, f.groups)).join("")}${e.tags.length ? block("Tags", e.tags) : ""}</tbody></table></div>`;
  }

  function statsHtml(e) {
    const s = e && e.stats;
    if (!s || !s.horizons || !s.horizons.length) return "";
    const head = `<button class="pl-more" data-fold="stats">Behind the hit rates: how far winners fell, how long peaks took, other stops ${state.open.stats ? "▾" : "›"}</button>`;
    if (!state.open.stats) return head;
    const bars = (rows) => rows.map((b) => `<td class="pl-num">${b.n}</td>`).join("");
    const pc = (a, n) => n ? Math.round(a / n * 100) + "%" : "–";
    const block = (h) => {
      const swing = h.key === "swing";
      const cutRows = h.cuts.map((c) => `<tr><td>${esc(c.cut)}</td><td class="pl-num">${c.n}</td><td class="pl-num"><b>${c.target_first_pct == null ? "–" : c.target_first_pct + "%"}</b> <span class="small">${c.target_first}/${c.n}</span></td><td class="pl-num">${c.reached_25}</td>${bars(c.low_before_peak)}</tr>`).join("");
      const timeRows = h.cuts.map((c) => `<tr><td>${esc(c.cut)}</td><td class="pl-num">${c.reached_25}</td>${bars(c.time_to_peak)}${swing && c.held_to_peak ? bars(c.held_to_peak) : ""}</tr>`).join("");
      const holdHead = swing && h.cuts[0].held_to_peak ? h.cuts[0].held_to_peak.map((b) => `<th class="pl-num">${esc(b.label)}</th>`).join("") : "";
      const stopRows = h.stops.map((r) => `<tr${r.stop === s.stop_pct ? ' class="pl-mine"' : ""}><td>−${r.stop}%${r.stop === s.stop_pct ? " <span class=\"small\">(yours)</span>" : ""}</td><td class="pl-num">${r.n}</td>${r.hits.map((x) => `<td class="pl-num">${x} <span class="small">${pc(x, r.n)}</span></td>`).join("")}</tr>`).join("");
      return `<h4 class="pl-h4">${esc(h.label)}</h4>
        <table class="pl-t"><thead><tr><th></th><th></th><th></th><th></th><th class="pl-num pl-span" colspan="${s.low_buckets.length}">Fell this far (%) before the peak · plays that reached +25%</th></tr>
          <tr><th>Group</th><th class="pl-num">Plays</th><th class="pl-num">+${s.target_pct}% before<br>−${s.stop_pct}% stop</th><th class="pl-num">Reached<br>+25%</th>${["0 to −10", "−10 to −20", "−20 to −30", "−30 to −50", "−50+"].map((b) => `<th class="pl-num">${b}</th>`).join("")}</tr></thead><tbody>${cutRows}</tbody></table>
        <table class="pl-t"><thead><tr><th>Time to peak</th><th class="pl-num">Reached +25%</th>${s.peak_buckets.map((b) => `<th class="pl-num">${esc(b)}</th>`).join("")}${holdHead}</tr></thead><tbody>${timeRows}</tbody></table>
        <table class="pl-t"><thead><tr><th>Stop</th><th class="pl-num">Plays</th><th class="pl-num">+25% first</th><th class="pl-num">+50% first</th><th class="pl-num">+100% first</th></tr></thead><tbody>${stopRows}</tbody></table>`;
    };
    return head + `<div class="pl-box" style="overflow-x:auto"><p class="small">Measured ${s.measured} of ${s.total}${s.gaps ? ` · ${s.gaps} left out for a price gap` : ""}${s.not_settled ? ` · ${s.not_settled} too new` : ""}.${s.in_progress ? ` Outcomes in progress: ${s.open} play${s.open === 1 ? " is" : "s are"} still open, so peak rates can still rise.` : ""} Same-day plays and swings are never added together. The stop table re-scores the same plays with other stops.</p>
      ${s.horizons.map(block).join("")}</div>`;
  }

  function costHtml(e) {
    const c = e && e.costs;
    if (!c) return "";
    const b = c.baseline;
    const head = `<button class="pl-more" data-fold="costs">What the filters cost · random baseline ${state.open.costs ? "▾" : "›"}</button>`;
    if (!state.open.costs) return head;
    const pct = (s) => s.n ? `<b>${s.clean_25}%</b> <span class="small">(${s.range_25[0]}–${s.range_25[1]}%)</span>` : '<span class="small">–</span>';
    const otm = (v) => v == null ? "–" : (v > 0 ? "+" : "") + v.toFixed(1) + "%";
    const line = (label, s, o, note, others) => `<tr><td>${esc(label)}</td><td class="pl-num">${s.n}</td><td class="pl-num">${others == null ? "" : others}</td><td class="pl-num">${pct(s)}</td><td class="pl-num">${s.n ? s.stop_first + "%" : "–"}</td><td class="pl-num">${otm(o)}</td><td style="white-space:nowrap">${note}</td></tr>`;
    const tag = (v) => v === "costs you plays" ? '<span class="bad">costs you plays</span>' : v === "saves you losses" ? '<span class="ok">saves you losses</span>' : '<span class="small">too early to say</span>';
    const rows = c.filters.map(f => line(f.label, f.alone, f.otm_pct, tag(f.verdict), f.any.n - f.alone.n)).join("");
    const all = c.posted || {n: 0, clean_25: 0, range_25: [0, 0], stop_first: 0};
    return head + `<div class="pl-box" style="overflow-x:auto"><p class="small">Blocked bursts and at-the-money contracts are tracked in the background like plays (never shown or alerted), to measure whether the finder adds anything. "Alone" means no other filter would have stopped it. Kept: ${esc(c.pick)}, plus the at-the-money call and put each time a play posts. A filter is only judged past ${e.trust_sample} plays.${c.collecting_since ? ` Collecting since ${esc(c.collecting_since)}.` : " Nothing collected yet: it starts with the next session."}</p>
      <table class="pl-t"><thead><tr><th>Group</th><th class="pl-num">Plays (alone)</th><th class="pl-num">With other reasons</th><th class="pl-num">+25% before stop</th><th class="pl-num">Stop first</th><th class="pl-num">Out of the money</th><th></th></tr></thead>
      <tbody>${line("Posted plays (same days)", all, all.otm_pct, "")}${line("Random baseline (at the money)", b, b.otm_pct, '<span class="small">to beat</span>')}${rows}</tbody></table></div>`;
  }

  function listHtml() {
    const d = state.data, all = d.today.concat(d.earlier);
    const n = (f) => all.filter(f).length;
    const seg = [["all", "All " + all.length], ["call", "Calls " + n(r => r.kind === "call")], ["put", "Puts " + n(r => r.kind === "put")]]
      .map(([v, t]) => `<button data-kind="${v}" aria-pressed="${state.kind === v}">${esc(t)}</button>`).join("");
    const sorts = [["newest", "Newest"], ["peak", "Peak"], ["now", "Now"]]
      .map(([v, t]) => `<button data-sort="${v}" aria-pressed="${state.sort === v}">${t}</button>`).join("");
    const table = (rows) => rows.length ? `<table class="pl-t"><thead><tr><th>Time</th><th>Contract</th><th class="pl-num">Entry</th><th class="pl-num">Peak</th><th></th><th></th><th class="pl-num">Now</th></tr></thead>
      <tbody>${rows.map(r => rowHtml(r, r.id === state.pick)).join("")}</tbody></table>` : "";
    const todayAll = filtered(d.today), earlier = filtered(d.earlier), done = filtered(d.finished);
    const today = todayAll.filter(r => r.tide !== "counter"), counter = todayAll.filter(r => r.tide === "counter");
    const fold = (key, rows, words) => rows.length ? `<button class="pl-more" data-fold="${key}">${esc(words)} · ${rows.length} play${rows.length === 1 ? "" : "s"} ${state.open[key] ? "▾" : "›"}</button>${state.open[key] ? `<div class="pl-box">${table(rows)}</div>` : ""}` : "";
    const empty = d.flow_tickers.length
      ? `No plays yet today. A play posts when a contract on your flow list (${esc(d.flow_tickers.join(", "))}) trades ${k(d.settings.min_premium)}+ in one minute${d.settings.gate === "all" ? " and the chart, market and strength reads agree" : ""}, 9:45 to 3:45 ET. Or type one in above.`
      : "No plays yet. Plays are found in the tickers on your Options flow list (add some there), or type one in above, like an alert you saw elsewhere.";
    const sc = d.scan || {}, missing = ["SPY", "QQQ"].filter(x => !d.flow_tickers.includes(x));
    const rec = d.record || {};
    const record = rec.state === "partial" ? `<div class="pl-scan pl-gap" role="status">Price record missing ${rec.gaps.map(g => esc(g[0]) + "–" + esc(g[1])).join(", ")}: peaks, lows and stops in those minutes may be missed.</div>`
      : rec.state === "complete" ? `<div class="pl-scan">Price record complete ${esc(rec.from)}–${esc(rec.to)}.</div>` : "";
    const pr = sc.pair_rules || {}, cw = sc.chart_waits || {};
    const extra = (pr.old_straddle || cw.started) ? `<br><span class="small">Straddle check: old rule ${pr.old_straddle || 0} · new rule ${pr.new_straddle || 0} (dropped) · possible pair ${pr.possible_pair || 0} (tagged). Chart waits: ${cw.started || 0} started · ${cw.confirmed || 0} confirmed · ${cw.never || 0} never confirmed.</span>` : "";
    const scan = record + `<div class="pl-scan">Today the scanner looked at <b>${sc.looked || 0}</b> flow burst${sc.looked === 1 ? "" : "s"} and posted <b>${sc.posted || 0}</b>.${(sc.why_not || []).length ? " Not posted: " + sc.why_not.map(([w, n]) => esc(w) + " " + n).join(" · ") : ""}${extra}${missing.length ? ` <br>Add ${esc(missing.join(" and "))} to your Options flow list: they set the market lean and are where most plays come from.` : ""}</div>`;
    return `<div class="pl-box pl-bar">
        <div class="pl-seg" role="group" aria-label="Calls or puts">${seg}</div>
        <button class="pl-tog" data-tog="prime" aria-pressed="${state.prime}">✦ Prime ${n(r => r.prime)}</button>
        <button class="pl-tog" data-tog="swing" aria-pressed="${state.swing}">Swing ${n(r => r.style.startsWith("Swing"))}</button>
        <span style="flex:1"></span><span class="pl-k">Sort</span><div class="pl-seg" role="group" aria-label="Sort">${sorts}</div>
      </div>
      <div class="pl-box pl-bar">
        <form class="pl-add" id="plAdd"><input id="plText" maxlength="80" placeholder="Add a play: INTC 61C 12/4 @0.98" aria-label="Add a play" autocomplete="off"><button class="primary">Add</button></form>
        ${state.err ? `<p class="pl-err">${esc(state.err)}</p>` : ""}
        <div class="pl-stats">${statsLine(d.stats.today, "Today")}${statsLine(d.stats.week, "This week")}</div>
        ${scan}
      </div>
      <div class="pl-box">${table(today) || `<p class="pl-empty">${empty}</p>`}</div>
      ${fold("counter", counter, "Against the market lean")}
      ${fold("earlier", earlier, "Open swings from earlier sessions")}
      ${fold("finished", done, "Finished (expired)")}
      ${edgeHtml(d.edge)}
      ${statsHtml(d.edge)}
      ${costHtml(d.edge)}
      <p class="small">Times are New York. Prices are the bid-ask midpoint from Yahoo, about 15 minutes behind. Peak is the best price since the alert, not a trade result: nobody sells the top.</p>`;
  }

  function ladder(o) {
    const top = Math.max(o.peak_pct, o.now_pct, 100) * 1.06, bot = Math.min(o.low_pct, o.now_pct, 0) - 6, span = top - bot;
    const x = (p) => ((p - bot) / span * 100).toFixed(2) + "%";
    const fill = `<i style="left:${x(Math.min(o.low_pct, 0))};width:calc(${x(0)} - ${x(Math.min(o.low_pct, 0))});background:var(--sell)"></i><i style="left:${x(0)};width:calc(${x(Math.max(o.peak_pct, 0))} - ${x(0)});background:var(--buy)"></i>`;
    const mk = (cl, p, t) => `<span class="pl-mk ${cl}" style="left:${x(p)}"></span>` + (t ? `<span class="pl-mk-l" style="left:${x(p)}">${t}</span>` : "");
    return `<div class="pl-ladder">${fill}${o.low_pct < 0 ? mk("low", o.low_pct, "<span class='down'>Low</span>") : ""}${mk("peak", o.peak_pct, o.peak_pct > 0 ? "<span class='up'>Peak</span>" : "")}${mk("now", o.now_pct, Math.abs(o.now_pct - o.peak_pct) > 12 ? "Now" : "")}</div>
      <div class="pl-stones"><div>Entry<b>${usd(o.entry)}</b><span class="small">midpoint</span></div>${o.milestones.map(s =>
        `<div class="${s.reached ? (s.before_stop ? "hit" : "late") : "small"}">+${s.pct}%${s.reached ? " ✓" : ""}<b>${usd(s.price, 2)}</b>${s.reached ? (s.before_stop ? "Reached " + esc(s.at) : "after the stop") : "not yet"}</div>`).join("")}</div>`;
  }

  function optionChart(d) {
    const pts = d.path.filter(p => p[0] >= d.path[0][0]);
    if (pts.length < 2) return '<p class="small">The price line starts after the next minute\'s read.</p>';
    const W = 560, H = 170, L = 6, R = 52, T = 10, B = 18, o = d.outcome;
    const vals = pts.map(p => p[1]).concat([o.entry, o.stop_px]);
    const lo = Math.min(...vals) * 0.97, hi = Math.max(...vals) * 1.03;
    const t0 = pts[0][0], t1 = pts[pts.length - 1][0];
    const x = (t) => L + (t - t0) / ((t1 - t0) || 1) * (W - L - R), y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
    const hline = (v, c, t) => v > lo && v < hi ? `<line class="${c}" x1="${L}" x2="${W - R}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/><text class="pl-gt" x="${W - R + 4}" y="${(y(v) + 3).toFixed(1)}">${t}</text>` : "";
    const ms = o.milestones.map(s => hline(s.price, "pl-ms", "+" + s.pct + "%")).join("");
    const line = pts.map(p => x(p[0]).toFixed(1) + "," + y(p[1]).toFixed(1)).join(" ");
    return `<svg class="pl-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Option midpoint since the alert">${ms}${hline(o.entry, "pl-entry", "entry")}${hline(o.stop_px, "pl-stop", "stop")}
      <polyline class="pl-ln ${d.kind}" points="${line}"/><text class="pl-gt" x="${L}" y="${H - 4}">${esc(new Date(t0 * 1000).toLocaleString("en-US", {timeZone: "America/New_York", hour: "numeric", minute: "2-digit"}))}</text>
      <text class="pl-gt" x="${W - R}" y="${H - 4}" text-anchor="end">${esc(new Date(t1 * 1000).toLocaleString("en-US", {timeZone: "America/New_York", hour: "numeric", minute: "2-digit"}))}</text></svg>`;
  }

  function stockChart(d, bars) {
    if (!bars || bars.length < 2) return '<p class="small">No stock candles right now.</p>';
    const open = bars.filter(b => { const t = new Date(b[0] * 1000).toLocaleTimeString("en-GB", {timeZone: "America/New_York", hour12: false}); return t >= "09:30" && t < "16:00"; });
    const rows = open.length > 1 ? open : bars;
    const W = 560, H = 170, L = 6, R = 52, T = 10, B = 18, lv = d.levels || {};
    const lo = Math.min(...rows.map(b => b[3])) * 0.999, hi = Math.max(...rows.map(b => b[2])) * 1.001;
    const step = (W - L - R) / rows.length, y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
    const candles = rows.map((b, i) => { const cx = L + step * (i + 0.5), up = b[4] >= b[1], w = Math.max(1.5, step * 0.6);
      return `<g class="${up ? "pl-cu" : "pl-cd"}"><line x1="${cx.toFixed(1)}" x2="${cx.toFixed(1)}" y1="${y(b[2]).toFixed(1)}" y2="${y(b[3]).toFixed(1)}"/><rect x="${(cx - w / 2).toFixed(1)}" width="${w.toFixed(1)}" y="${y(Math.max(b[1], b[4])).toFixed(1)}" height="${Math.max(1, Math.abs(y(b[1]) - y(b[4]))).toFixed(1)}"/></g>`; }).join("");
    const orBand = lv.or_high && lv.or_low ? `<rect class="pl-or" x="${L}" width="${W - L - R}" y="${y(lv.or_high).toFixed(1)}" height="${(y(lv.or_low) - y(lv.or_high)).toFixed(1)}"/><text class="pl-gt" x="${W - R + 4}" y="${(y(lv.or_high) - 2).toFixed(1)}">OR ${Number(lv.or_high).toFixed(2)}</text>` : "";
    const vw = lv.vwap && lv.vwap > lo && lv.vwap < hi ? `<line class="pl-vw" x1="${L}" x2="${W - R}" y1="${y(lv.vwap).toFixed(1)}" y2="${y(lv.vwap).toFixed(1)}"/><text class="pl-gt" x="${W - R + 4}" y="${(y(lv.vwap) + 11).toFixed(1)}">VWAP</text>` : "";
    const [ah, am] = d.alert_at.split(":").map(Number);
    const ai = rows.findIndex(b => { const t = new Date(b[0] * 1000).toLocaleTimeString("en-GB", {timeZone: "America/New_York", hour12: false}).slice(0, 5).split(":").map(Number); return t[0] * 60 + t[1] + 5 > ah * 60 + am; });
    const al = ai >= 0 ? `<line class="pl-al" x1="${(L + step * (ai + 0.5)).toFixed(1)}" x2="${(L + step * (ai + 0.5)).toFixed(1)}" y1="${T}" y2="${H - B}"/><text class="pl-gt" x="${(L + step * (ai + 0.5) + 3).toFixed(1)}" y="${T + 8}">alert</text>` : "";
    return `<svg class="pl-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(d.symbol)} 5-minute candles today">${orBand}${vw}${al}${candles}</svg>`;
  }

  function sectionHtml(d) {
    if (state.section === "levels") {
      const lv = d.levels || {};
      if (lv.note) return `<p class="small">${esc(lv.note)}</p>`;
      const r = (t, v) => v == null ? "" : `<tr><td class="muted">${t}</td><td>${usd(v, 2)}</td></tr>`;
      return `<table>${r("Stock now", lv.price)}${r("15-min range high", lv.or_high)}${r("15-min range low", lv.or_low)}${r("VWAP", lv.vwap)}${r("Day high", lv.day_high)}${r("Day low", lv.day_low)}
        ${r("Option stop (-" + state.data.stop_pct + "% from the entry)", d.outcome.stop_px)}</table>
        ${lv.invalidation ? `<p>${esc(lv.invalidation)}</p>` : ""}`;
    }
    if (state.section === "risk") {
      const s = d.sizing;
      if (!s) return '<p class="small">This play has finished; sizing is for open plays.</p>';
      const lad = (s.ladder || []).map(x => `<li>sell ${x.sell_qty || "part"} at ${usd(x.at_px, 2)} (+${x.pct}%)</li>`).join("");
      return `<p>At the midpoint now (${usd(s.price, 2)}, ${usd(s.cost_each, 0)} a contract): <b>${s.qty} contract${s.qty === 1 ? "" : "s"}</b> fit your limits (${usd(s.cost, 0)}; limited by ${esc(s.limited_by)}).</p>
        <p>Stop ${usd(s.stop_px, 2)} (-${s.stop_pct}%) risks about ${usd(s.risk, 0)}. Max cost ${usd(s.max_order, 0)}${s.max_loss ? ", max loss " + usd(s.max_loss, 0) : ""}.</p>
        ${lad ? `<p class="small">Your sell plan:</p><ul>${lad}</ul>` : ""}
        ${d.swing_plan ? `<p class="small">A common swing plan, for comparison:</p><ul>${d.swing_plan.map(x => "<li>" + esc(x) + "</li>").join("")}</ul>` : ""}
        ${d.outcome.now_pct > 25 ? `<p class="small">It's already ${pct(d.outcome.now_pct)} from the alert. Buying now is a new trade at a worse price, not the alert's entry.</p>` : ""}`;
    }
    if (state.section === "flow") {
      const f = d.flow || {}, q = d.quote || {};
      const qrow = `<table><tr><td class="muted">Bid / ask</td><td>${usd(q.bid, 2)} / ${usd(q.ask, 2)}</td></tr><tr><td class="muted">Volume / open interest</td><td>${esc(q.volume ?? "—")} / ${esc(q.openInterest ?? "—")}</td></tr>
        <tr><td class="muted">Implied volatility</td><td>${q.impliedVolatility ? Math.round(q.impliedVolatility * 100) + "%" : "—"}</td></tr><tr><td class="muted">Stock at the alert</td><td>${usd(d.spot, 2)}</td></tr></table>`;
      const fl = f.empty ? `<p class="small">${f.tracked ? "No flow recorded for this expiration that day." : esc(d.symbol) + " isn't on your Options flow list, so there's no premium read. Add it there to see flow."}</p>`
        : `<table><tr><td class="muted">This contract</td><td>${k(f.contract_buy)} at the ask · ${k(f.contract_sell)} at the bid</td></tr>
           <tr><td class="muted">${esc(d.symbol)} calls (day)</td><td>${k(f.calls.buy)} ask · ${k(f.calls.sell)} bid</td></tr><tr><td class="muted">${esc(d.symbol)} puts (day)</td><td>${k(f.puts.buy)} ask · ${k(f.puts.sell)} bid</td></tr></table>`;
      const x = d.filters || {}, w = x.walls || {};
      const fx = Object.keys(x).length ? `<table><tr><td class="muted">Stock volume vs usual (RVOL)</td><td>${x.rvol == null ? "—" : esc(x.rvol) + "×"}</td></tr>
        <tr><td class="muted">Expected move to expiry</td><td>${x.em ? "±" + usd(x.em.move, 2) + " (" + esc(x.em.pct) + "%)" : "—"}</td></tr>
        <tr><td class="muted">Call wall / put wall (this expiry)</td><td>${esc(w.call_wall ?? "—")} / ${esc(w.put_wall ?? "—")}${w.regime ? " · " + esc(w.regime) + " gamma" : ""}</td></tr>
        <tr><td class="muted">SPY gamma</td><td>${esc(x.spy_gamma || "—")}</td></tr><tr><td class="muted">VIX today</td><td>${x.vix_change == null ? "—" : (x.vix_change > 0 ? "+" : "") + esc(x.vix_change) + "%"}</td></tr>
        <tr><td class="muted">Day type</td><td>${esc(x.day || "—")}</td></tr></table>` : "";
      return qrow + fl + fx;
    }
    return "";
  }

  function detailHtml(d, list) {
    const o = d.outcome, m = d.momentum, idx = list.findIndex(r => r.id === d.id);
    const reads = READS.map(([key, name]) => { const v = (d.reads || {})[key]; return `<span class="pl-read ${v === true ? "y" : v === false ? "n" : ""}">${v === true ? "✓" : v === false ? "✕" : "?"} ${name}</span>`; }).join("");
    const t = d.trigger;
    const tword = {confirmed: "Confirmed " + (t && t.at || ""), invalidated: "Invalidated " + (t && t.lost_at || ""), waiting: "Waiting"}[t && t.state] || "Pending";
    const trig = t ? `${esc(t.text)}<span class="pl-st ${esc(t.state)}">${esc(tword)}</span>${t.state === "invalidated" ? '<div class="small">Closed back inside the range after confirming: the setup is off.</div>' : ""}` : '<span class="muted">Not checked (alert from an earlier day)</span>';
    const fl = d.flags || {}, pc = d.prime_checks || {};
    const flagChips = d.source === "flow" ? `<div class="pl-reads">${[["ask", "Ask-side"], ["opening", "Opening (volume > open interest)"], ["repeat", "Repeat (3 in 5 min)"]].map(([key, name]) => `<span class="pl-read ${fl[key] ? "y" : ""}">${fl[key] ? "✓" : "–"} ${name}</span>`).join("")}
        <span class="pl-read">Score ${esc(k(d.score || 0))}</span><span class="pl-read">Conviction ${esc(d.conviction || "?")}/5</span></div>` : "";
    const primeList = Object.keys(pc).length ? `<div class="pl-checks" title="Prime needs all five">${Object.entries(pc).map(([name, ok]) => `<span class="${ok ? "y" : "n"}">${ok ? "✓" : "✕"} ${esc(name)}</span>`).join("")}</div>` : "";
    const lean = d.lean ? `Market leans ${esc(d.lean)} · this play is ${esc({with: "with the lean", counter: "against the lean", neutral: "neutral"}[d.tide] || "—")}` : "";
    const stacked = (d.contracts || []).length > 1 ? `<dt>Stacked</dt><dd>${esc(d.contracts.join(", "))} (${esc(d.stack || "")})</dd>` : "";
    const inv = d.invalidation;
    const invRow = inv ? `<dt>Invalidation</dt><dd>${esc(d.symbol)} ${esc(inv.why)}: $${Number(inv.level).toFixed(2)}${inv.state ? `<span class="pl-st ${inv.state === "crossed" ? "invalidated" : "confirmed"}">${inv.state === "crossed" ? "Crossed " + esc(inv.crossed_at) : "Holding"}</span>` : ""}${inv.away ? `<div class="small">${inv.away.usd >= 0 ? "$" + inv.away.usd.toFixed(2) + " away (" + inv.away.pct.toFixed(1) + "%)" : "$" + Math.abs(inv.away.usd).toFixed(2) + " past it"}</div>` : ""}</dd>` : "";
    const ev = d.evidence;
    const evRows = ev ? `<dt>Support</dt><dd>${ev.support.length ? ev.support.map(esc).join("<br>") : '<span class="muted">none</span>'}</dd><dt>Counterpoint</dt><dd>${ev.counterpoint.length ? ev.counterpoint.map(esc).join("<br>") : '<span class="muted">none</span>'}</dd>` : "";
    const evTimes = ev ? `<p class="small">Chart evidence: bar observed ${esc(ev.observed || "?")} · data received ${esc(ev.received || "?")} · written ${esc(ev.written || "?")} (Yahoo bars run about 15 minutes behind).</p>` : "";
    const sp = d.spread;
    const spreadBox = sp ? `<div class="pl-box"><div class="pl-k">Before you buy · spread and chase check</div><p>${esc(sp.text)}${sp.mid_text ? "<br>" + esc(sp.mid_text) : ""}</p>${sp.cue ? `<div class="pl-mom"><span class="pl-tag ${esc(sp.cue.tone)}">${esc(sp.cue.tag)}</span><span>${esc(sp.cue.text)}</span></div>` : ""}</div>` : "";
    const ratioBar = o.ratio ? `<div class="pl-rbar"><i style="width:${(100 / (1 + o.ratio)).toFixed(1)}%"></i></div>` : "";
    return `<div class="pl-box">
      <div class="pl-head"><div><h2>${esc(d.label)}</h2><div class="pl-sub"><span class="pl-b ${d.status === "open" ? "open" : ""}">${esc(d.status === "open" ? "● Open" : d.status === "final" ? "Final" : d.status)}</span>
        <span>Alert ${esc(d.date.slice(5).replace("-", "/"))} ${esc(d.alert_at)}${d.alert_premium ? " · " + esc(k(d.alert_premium)) + " premium" : ""}</span>${d.prime ? '<span class="pl-b prime">✦ Prime</span>' : ""}<span class="pl-b">${esc(d.style)}</span></div></div>
        <span class="spacer"></span><span class="pl-nav"><button data-step="-1" aria-label="Previous play" ${idx <= 0 ? "disabled" : ""}>↑</button> <span class="small">${idx + 1} / ${list.length}</span> <button data-step="1" aria-label="Next play" ${idx >= list.length - 1 ? "disabled" : ""}>↓</button></span>
        <button data-close aria-label="Close">✕</button></div></div>
    <div class="pl-box"><div class="pl-k">Peak milestones · bid-ask midpoint</div>
      <div class="pl-trio"><div><div class="pl-k">Now</div><div class="pl-big ${cls(o.now_pct)}">${pct(o.now_pct)}</div><div class="pl-px">${usd(o.now)}</div></div>
        <div><div class="pl-k">Peak</div><div class="pl-mid ${cls(o.peak_pct)}">${pct(o.peak_pct)}</div><div class="pl-px">${usd(o.peak)}</div></div>
        <div><div class="pl-k">Low before peak</div><div class="pl-mid ${cls(o.low_pct)}">${pct(o.low_pct)}</div><div class="pl-px">${usd(o.low)}</div></div></div>
      ${ladder(o)}</div>
    ${spreadBox}
    <div class="pl-box"><div class="pl-bar"><span class="pl-k">Playback</span><span style="flex:1"></span><span class="pl-k">Time to peak ${dur(o.to_peak_min)}</span></div>
      <ul class="pl-pb">${d.playback.map(e => `<li><span class="af">${e.after == null ? "" : "+" + dur(e.after)}</span><span class="pl-dot ${esc(e.kind)}"></span><span>${esc(e.text)}</span><span class="tm">${esc(e.at)}</span></li>`).join("")}</ul>
      ${d.best ? `<p class="small">${esc(d.best)}. Peak above is the bid-ask midpoint; the bid is what you could have sold at.</p>` : ""}
      ${optionChart(d)}</div>
    <div class="pl-box"><div class="pl-bar"><span class="pl-k">Setup read</span><span style="flex:1"></span><span class="pl-k">Snapshot at alert · ${esc(d.alert_at)}</span></div>
      <dl class="pl-kv"><dt>Setup thesis</dt><dd>${esc(d.thesis || "—")}</dd><dt>Confirmation trigger</dt><dd>${trig}</dd>${invRow}${evRows}<dt>Regime &amp; context</dt><dd>${esc(d.context || "—")}${lean ? "<div class='small'>" + lean + "</div>" : ""}</dd>${stacked}</dl>
      ${evTimes}
      ${d.lean_now ? `<div class="pl-mom"><span class="pl-tag ${esc(d.lean_now.tone)}">Lean ${esc(d.lean_now.now)}</span><span>${esc(d.lean_now.text)}</span></div>` : ""}
      ${flagChips}
      <div class="pl-reads" title="A play posts only when these four agree">${reads}</div>
      ${primeList ? `<div class="pl-k" style="margin-top:10px">${d.prime ? "✦ Prime: all five pass" : "Prime check"}</div>${primeList}` : ""}
      ${(d.tags || []).length || d.risk === "half" ? `<div class="pl-reads">${d.risk === "half" ? '<span class="pl-read n">Half risk: VIX spike or chop day</span>' : ""}${(d.tags || []).map(t => `<span class="pl-read">${esc(t)}</span>`).join("")}</div>` : ""}
      <div class="pl-mom"><span class="pl-tag ${esc(m.tone)}">${esc(m.tag)}</span><span>${esc(m.text)}${d.follow ? " " + esc(d.follow.text) : ""}</span></div>
      <div class="pl-tiles"><div class="pl-tile"><span class="pl-k">Peak ÷ drawdown so far</span><b>${o.ratio ? o.ratio + "×" : o.peak_pct > 0 ? "no dip" : "—"}</b>${ratioBar}</div>
        <div class="pl-tile"><span class="pl-k">Since entry</span><b>${dur(o.since_min)}</b></div></div></div>
    <div class="pl-box"><div class="pl-bar"><span class="pl-k">${esc(d.symbol)} stock · today, 5-minute</span></div><div id="plStock">${state.date === d.date ? "" : '<p class="small">Stock candles are shown for today\'s plays.</p>'}</div></div>
    <div class="pl-box pl-acts">${[["levels", "Key levels & invalidation"], ["risk", "Risk & sizing"], ["flow", "Price, flow & positioning"]].map(([v, t]) => `<button data-sec="${v}" class="${state.section === v ? "on" : ""}" aria-expanded="${state.section === v}">${t}</button>`).join("")}
      ${state.section ? `<div class="pl-sec" style="width:100%">${sectionHtml(d)}</div>` : ""}</div>
    <div class="pl-box pl-acts">${d.status === "open" ? `<button data-buy class="${state.buying ? "on" : ""}">＋ I bought it</button>` : ""}<button data-remove class="danger">Remove</button>
      ${state.buying ? `<form class="pl-buy" id="plBuy" style="width:100%"><label>Contracts <input id="plQty" type="number" min="1" max="99" value="${(d.sizing || {}).qty || 1}"></label><label>Price <input id="plPx" type="number" step="0.01" min="0.01" value="${o.now.toFixed(2)}"></label><button class="primary">Add to held options</button><span class="small">Goes to your Live Desk held-option card with the stop and sell plan.</span></form>` : ""}</div>`;
  }

  function mount(root, token) {
    load();
    let busy = false, timer = null, bars = null, barsFor = null;
    const post = (url, body) => fetch(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": token}, body: JSON.stringify(body)})
      .then(async r => { const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || "Couldn't save that"); return j; });

    function visible() {
      const d = state.data;
      if (!d) return [];
      const t = filtered(d.today);
      return t.filter(r => r.tide !== "counter").concat(state.open.counter ? t.filter(r => r.tide === "counter") : [],
        state.open.earlier ? filtered(d.earlier) : [], state.open.finished ? filtered(d.finished) : []);
    }

    function draw() {
      const d = state.data;
      if (!d) { root.innerHTML = '<p class="pl-empty">Loading plays…</p>'; return; }
      state.date = d.date;
      const det = d.detail && d.detail.id === state.pick ? d.detail : null;
      root.innerHTML = `<div class="pl"><div class="pl-main">${listHtml()}</div><div class="pl-side">${det ? detailHtml(det, visible()) : '<div class="pl-box"><p class="pl-empty">Pick a play to see its milestones, playback and setup.</p></div>'}</div></div>`;
      if (det && det.date === d.date) loadBars(det);
    }

    async function loadBars(det) {
      const box = root.querySelector("#plStock");
      if (!box) return;
      if (barsFor === det.symbol && bars) { box.innerHTML = stockChart(det, bars); return; }
      try { const j = await (await fetch("/api/candles?symbol=" + encodeURIComponent(det.symbol))).json(); bars = j.bars || []; barsFor = det.symbol; }
      catch (e) { bars = []; }
      const b2 = root.querySelector("#plStock");
      if (b2) b2.innerHTML = stockChart(det, bars);
    }

    async function refresh() {
      if (busy) return;
      busy = true;
      try {
        const q = new URLSearchParams({sort: state.sort});
        if (state.pick) q.set("id", state.pick);
        const r = await fetch("/api/plays?" + q, {cache: "no-store"});
        const j = await r.json();
        if (!r.ok) throw new Error(j.error || "Couldn't read plays");
        state.data = j;
        if (state.pick && !j.detail) state.pick = null;
        if (!state.pick && !state.closed && wide()) {   // open the newest play beside the list, like a mail app
          const first = filtered(j.today)[0];
          if (first) { state.pick = first.id; busy = false; return refresh(); }
        }
      } catch (e) { state.err = e.message; }
      busy = false;
      const focus = document.activeElement && document.activeElement.id;
      const typed = focus === "plText" ? root.querySelector("#plText").value : null;
      if (focus === "plQty" || focus === "plPx") return;   // don't redraw under someone typing a fill
      draw();
      if (typed != null) { const i = root.querySelector("#plText"); i.value = typed; i.focus(); }
    }

    const wide = () => window.matchMedia("(min-width: 1001px)").matches;
    function pick(id) { state.closed = false; state.pick = id; state.section = null; state.buying = false; refresh(); }

    root.addEventListener("click", async (ev) => {
      const t = ev.target.closest("button,tr.r");
      if (!t || !root.contains(t)) return;
      if (t.matches("tr.r")) return pick(t.dataset.id);
      if (t.dataset.kind) { state.kind = t.dataset.kind; remember(); return draw(); }
      if (t.dataset.tog) { state[t.dataset.tog] = !state[t.dataset.tog]; remember(); return draw(); }
      if (t.dataset.sort) { state.sort = t.dataset.sort; remember(); return refresh(); }
      if (t.dataset.fold) { state.open[t.dataset.fold] = !state.open[t.dataset.fold]; return draw(); }
      if (t.dataset.sec) { state.section = state.section === t.dataset.sec ? null : t.dataset.sec; return draw(); }
      if (t.hasAttribute("data-close")) { state.pick = null; state.closed = true; return draw(); }
      if (t.dataset.step) { const l = visible(), i = l.findIndex(r => r.id === state.pick) + Number(t.dataset.step); if (l[i]) pick(l[i].id); return; }
      if (t.hasAttribute("data-buy")) { state.buying = !state.buying; return draw(); }
      if (t.hasAttribute("data-remove")) {
        if (!confirm("Remove this play from the list?")) return;
        try { await post("/api/plays", {op: "remove", id: state.pick}); state.pick = null; refresh(); } catch (e) { state.err = e.message; draw(); }
      }
    });
    root.addEventListener("keydown", (ev) => { const tr = ev.target.closest && ev.target.closest("tr.r"); if (tr && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); pick(tr.dataset.id); } });
    root.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (ev.target.id === "plAdd") {
        const text = root.querySelector("#plText").value.trim();
        if (!text) return;
        state.err = "";
        try { const j = await post("/api/plays", {op: "add", text}); state.pick = j.id; } catch (e) { state.err = e.message; }
        refresh();
      }
      if (ev.target.id === "plBuy") {
        const d = state.data.detail;
        try {
          await post("/api/held-option", {op: "add", symbol: d.symbol, contract: d.contract, kind: d.kind, expiry: d.expiry, strike: d.strike,
            qty: root.querySelector("#plQty").value, price: root.querySelector("#plPx").value, label: d.label, why: "Play " + d.label + " alert " + d.alert_at,
            play_id: d.id, signal_entry: d.entry, signal_at: d.alert_iso});
          state.buying = false; state.err = ""; alert("Added to your held options. Its card is on the Live Desk.");
        } catch (e) { state.err = e.message; }
        draw();
      }
    });

    draw();
    refresh();
    timer = setInterval(() => { if (document.visibilityState === "visible" && root.offsetParent !== null) refresh(); }, REFRESH_MS);
    return {refresh, stop: () => clearInterval(timer)};
  }

  window.Plays = {mount};
})();
