// The Key levels card on the Tracker page: gamma regime, distance to the flip, the put-wall to call-wall
// corridor, a ladder of levels around the price and the 7-day expected-move band, for SPY / QQQ / IWM.
// Everything is an estimate from delayed option chains, worked out once each morning. Information only.
(function () {
  "use strict";
  const SYMBOLS = ["SPY", "QQQ", "IWM"];
  const POLL_MS = 10 * 60 * 1000;
  const NAMES = {spot: "Price", call_wall: "Call wall", put_wall: "Put wall", flip: "Gamma flip", max_pain: "Max pain"};
  const ICONS = {spot: "◆", call_wall: "⊤", put_wall: "⊥", flip: "⋮", max_pain: "○"};
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const px = (v) => v == null ? "unavailable" : Number(v).toFixed(2);
  const signed = (v, d) => v == null ? "–" : (v < 0 ? "−" : "+") + Math.abs(v).toFixed(d);
  const pct = (v) => v == null ? "–" : signed(v, 2) + "%";
  const store = {
    get(k, d) { try { const v = localStorage.getItem("tt-" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("tt-" + k, JSON.stringify(v)); } catch (e) { /* private window: fine */ } },
  };

  const CSS = `
.kl-head{display:flex;align-items:center;gap:6px}.kl-head h2{margin:0;white-space:nowrap}
.kl-seg{padding:2px;gap:2px}
.kl-seg button,.kl-refresh{border:none;background:none;padding:4px 7px;border-radius:7px;font-size:12px;font-weight:650;color:var(--muted);cursor:pointer;min-height:28px}
.kl-seg button[aria-pressed="true"]{background:var(--card);color:var(--ink);outline:1px solid var(--line)}
.kl-refresh{border:1px solid var(--line)}
.kl-seg button:focus-visible,.kl-refresh:focus-visible{outline:2px solid var(--accent)}
.kl-body{display:flex;flex-direction:column;gap:8px;font-variant-numeric:tabular-nums}
.kl-fresh{font-size:11.5px;color:var(--muted);display:flex;align-items:center;gap:6px}
.kl-dot{width:7px;height:7px;border-radius:50%;background:var(--mid)}.kl-dot.fresh{background:var(--ok)}.kl-dot.stale{background:var(--warn)}.kl-dot.unavailable{background:var(--bad)}
.kl-regime{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.kl-pill{font-size:12px;font-weight:650;padding:2px 9px;border-radius:999px;background:var(--soft);color:var(--muted)}
.kl-pill.up{color:var(--buy);background:color-mix(in srgb,var(--buy) 14%,transparent)}.kl-pill.down{color:var(--sell);background:color-mix(in srgb,var(--sell) 14%,transparent)}
.kl-say{margin:0}
.kl-sec{display:flex;flex-direction:column;gap:4px}
.kl-row{display:flex;justify-content:space-between;align-items:center;gap:6px}
.kl-chip{font-size:11px;font-weight:650;padding:1px 7px;border-radius:999px;background:var(--soft);color:var(--muted)}.kl-chip.warn{color:var(--warn);background:color-mix(in srgb,var(--warn) 16%,transparent)}
.kl-corr,.kl-band{position:relative;height:16px;border-radius:999px;background:var(--bg);border:1px solid var(--line)}
.kl-span{position:absolute;top:3px;bottom:3px;border-radius:999px;background:color-mix(in srgb,var(--accent) 35%,transparent)}
.kl-spot,.kl-mk{position:absolute;top:50%;transform:translate(-50%,-50%);font-size:11px;font-style:normal;line-height:1;color:var(--ink)}
.kl-mk.call_wall{color:var(--buy)}.kl-mk.put_wall{color:var(--sell)}.kl-mk.flip{color:var(--warn)}.kl-mk.max_pain{color:var(--muted)}
.kl-ladder{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:2px}
.kl-lv{display:grid;grid-template-columns:14px 1fr auto 52px;grid-template-rows:auto 5px;gap:0 6px;align-items:center;font-size:12px;padding:3px 6px;border-radius:7px}
.kl-lv.spot{background:var(--soft);font-weight:650}
.kl-num{text-align:right}
.kl-ic.call_wall{color:var(--buy)}.kl-ic.put_wall{color:var(--sell)}.kl-ic.flip{color:var(--warn)}.kl-ic.max_pain{color:var(--muted)}
.kl-track{grid-column:1/-1;position:relative;height:3px;background:var(--line);border-radius:2px}
.kl-bar{position:absolute;top:0;height:3px;border-radius:2px;background:var(--muted)}
.kl-bar.right{left:50%}.kl-bar.left{right:50%}
.kl-bar.call_wall{background:var(--buy)}.kl-bar.put_wall{background:var(--sell)}.kl-bar.flip{background:var(--warn)}
.kl-bar.beyond{--c:var(--muted);background:repeating-linear-gradient(90deg,var(--c) 0 5px,transparent 5px 9px)}
.kl-bar.beyond.call_wall{--c:var(--buy)}.kl-bar.beyond.put_wall{--c:var(--sell)}.kl-bar.beyond.flip{--c:var(--warn)}
.kl-meta{margin-top:2px}
.kl-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.kl-last{font-size:11.5px;font-weight:650;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
.kl-err{display:flex;align-items:center;justify-content:space-between;gap:8px}
.kl-retry{border:1px solid var(--line);background:var(--bg);border-radius:8px;padding:4px 10px;cursor:pointer;min-height:28px}
.kl-skel{display:flex;flex-direction:column;gap:8px}.kl-skel i{display:block;height:12px;border-radius:6px;background:var(--soft)}
.kl-skel i:nth-child(odd){width:70%}
@media (prefers-reduced-motion:no-preference){.kl-skel i{animation:klpulse 1.2s ease-in-out infinite alternate}}
@keyframes klpulse{to{opacity:.45}}`;
  function addStyles() {
    if (document.getElementById("kl-styles")) return;
    const st = document.createElement("style");
    st.id = "kl-styles";
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  function asOf(f) {
    if (!f || !f.as_of) return "unavailable";
    const d = new Date(f.as_of);
    return d.toLocaleString("en-US", {timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}) + " ET";
  }
  function freshLine(L) {
    const f = L.freshness || {};
    const state = f.state || "unavailable";
    const p = L.price_freshness;
    const why = (x) => x && x.state !== "fresh" && x.reason ? ` · ${esc(x.reason)}` : "";
    return `<div class="kl-fresh" title="${esc(f.source || "")}"><i class="kl-dot ${esc(state)}"></i>Levels ${esc(state)} · ${esc(asOf(f))} · estimated${f.delayed ? ", delayed" : ""}${why(f)}</div>` +
      (p ? `<div class="kl-fresh" title="${esc(p.source)}"><i class="kl-dot ${esc(p.state)}"></i>Price ${esc(p.state)} · ${esc(asOf(p))}${why(p)}</div>` : "");
  }
  function regime(L) {
    if (!L.regime) return `<div class="kl-regime"><span class="kl-pill">Gamma regime unavailable</span></div>`;
    const pos = L.regime === "positive";
    const flip = L.to_flip ? `${signed(L.to_flip.usd, 2).replace(/^([−+])/, "$1$")} · ${pct(L.to_flip.pct)} to flip` : "flip not found within ±12%";
    return `<div class="kl-regime"><span class="kl-pill ${pos ? "up" : "down"}">● ${pos ? "Positive" : "Negative"} gamma</span><span class="small">${esc(flip)}</span></div>` +
      `<p class="small kl-say">${pos ? "Price is above the flip: dealer hedging tends to slow moves and pin price." : "Price is below the flip: dealer hedging tends to make moves run further."}</p>`;
  }
  function corridor(L) {
    const c = L.corridor;
    if (!c || L.spot == null) return `<div class="kl-sec small">Wall corridor unavailable</div>`;
    const span = Math.max(c.high - c.low, 1e-9);
    const lo = Math.min(c.low, L.spot), hi = Math.max(c.high, L.spot), w = Math.max(hi - lo, 1e-9);
    const at = (p) => ((p - lo) / w * 100).toFixed(1) + "%";
    const warn = c.status !== "inside";
    return `<div class="kl-sec"><div class="kl-row"><b>Wall corridor</b><span class="kl-chip ${warn ? "warn" : ""}">${esc(c.status)}</span></div>` +
      `<div class="kl-corr" role="img" aria-label="Put wall ${px(c.low)}, call wall ${px(c.high)}, price ${px(L.spot)}, ${esc(c.status)}">` +
      `<i class="kl-span" style="left:${at(c.low)};width:${(span / w * 100).toFixed(1)}%"></i><i class="kl-spot" style="left:${at(L.spot)}">◆</i></div>` +
      `<div class="kl-row small"><span>${L.put_wall <= L.call_wall ? "Put" : "Call"} ${px(c.low)}</span><span>$${c.width.toFixed(2)} · ${c.width_pct.toFixed(2)}%</span>` +
      `<span>${L.put_wall <= L.call_wall ? "Call" : "Put"} ${px(c.high)}</span></div>` +
      (L.put_wall > L.call_wall ? `<div class="small">The put wall is above the call wall today.</div>` : "") + `</div>`;
  }
  function nearest(L) {
    const n = L.nearest || {};
    const one = (r) => r ? `${NAMES[r.key]} ${pct(r.pct)}` : "none";
    return `<div class="kl-sec small">↑ above: ${esc(one(n.above))} · ↓ below: ${esc(one(n.below))}</div>`;
  }
  function ladder(L) {
    const rows = (L.ladder || []).map((r) => {
      const side = r.key === "spot" ? "" : r.pct >= 0 ? "right" : "left";
      const bar = r.key === "spot" ? "" : `<i class="kl-bar ${side} ${r.beyond ? "beyond" : ""} ${esc(r.key)}" style="width:${(r.bar * 50).toFixed(1)}%"></i>`;
      return `<li class="kl-lv ${r.key === "spot" ? "spot" : ""}"><span class="kl-ic ${esc(r.key)}" aria-hidden="true">${ICONS[r.key]}</span>` +
        `<span>${esc(NAMES[r.key])}</span><span class="kl-num">${px(r.price)}</span><span class="kl-num small">${r.key === "spot" ? "" : pct(r.pct)}</span>` +
        `<span class="kl-track" aria-hidden="true">${bar}</span></li>`;
    }).join("");
    const missing = ["call_wall", "put_wall", "flip", "max_pain"].filter((k) => !(L.ladder || []).some((r) => r.key === k));
    return `<ol class="kl-ladder" aria-label="Levels, highest first">${rows}</ol>` +
      (missing.length ? `<div class="small">Unavailable: ${missing.map((k) => esc(NAMES[k])).join(", ")}</div>` : "") +
      `<div class="small kl-meta">${L.max_pain ? "Max pain for " + esc(L.max_pain.expiry) + " · " : ""}bars to ±${L.scale_pct}% · dashed: beyond scale</div>`;
  }
  function band(L) {
    const em = L.expected_move;
    if (!em) return `<div class="kl-sec small">7-day expected move unavailable</div>`;
    const marks = (L.ladder || []).filter((r) => r.price >= em.low && r.price <= em.high);
    const off = (L.ladder || []).filter((r) => r.key !== "spot" && (r.price < em.low || r.price > em.high));
    const at = (p) => ((p - em.low) / Math.max(em.high - em.low, 1e-9) * 100).toFixed(1) + "%";
    return `<div class="kl-sec"><div class="kl-row"><b>${esc(em.days)}-day expected move</b>` +
      `<span class="small">${em.atm_iv != null ? "IV " + esc(em.atm_iv) + "% · " : ""}±${esc(em.pct)}%</span></div>` +
      `<div class="kl-band" role="img" aria-label="Expected range ${px(em.low)} to ${px(em.high)} by ${esc(em.expiry)}">` +
      marks.map((r) => `<i class="kl-mk ${esc(r.key)}" style="left:${at(r.price)}" title="${esc(NAMES[r.key])} ${px(r.price)}">${ICONS[r.key]}</i>`).join("") + `</div>` +
      `<div class="kl-row small"><span>${px(em.low)}</span><span>by ${esc(em.expiry)} (straddle)</span><span>${px(em.high)}</span></div>` +
      (off.length ? `<div class="small">Outside the band: ${off.map((r) => esc(NAMES[r.key]) + " " + px(r.price)).join(" · ")}</div>` : "") + `</div>`;
  }
  /** One sentence for screen readers (and the card's title): the regime and the nearest levels. */
  function summary(L) {
    const n = L.nearest || {}, lv = (L.ladder || []).filter((r) => r.key !== "spot").length;
    const one = (r) => r ? `${NAMES[r.key]} ${px(r.price)}, ${pct(r.pct)}` : "none";
    return `${L.symbol} ${px(L.spot)}. ${L.regime ? L.regime + " gamma. " : ""}${lv} levels. Nearest above: ${one(n.above)}. Nearest below: ${one(n.below)}.`;
  }
  function lastSession(L) {
    const f = L.freshness || {};
    if (f.state !== "stale" || !f.as_of) return "";
    const day = new Date(f.as_of).toLocaleDateString("en-US", {timeZone: "America/New_York", weekday: "short", month: "short", day: "numeric"});
    return `<div class="kl-last">Last session · ${esc(day)}</div>`;
  }
  const SKELETON = `<div class="kl-skel" aria-busy="true" aria-label="Loading key levels">${"<i></i>".repeat(7)}</div>`;
  function render(body, L) {
    if (!L || L.error) {
      body.innerHTML = (L && L.freshness ? freshLine(L) : "") +
        `<div class="kl-err"><span class="small">${esc((L && L.error) || "Levels unavailable.")}</span><button type="button" class="kl-retry">Retry</button></div>`;
      return;
    }
    body.innerHTML = `<p class="kl-sr">${esc(summary(L))}</p>` + lastSession(L) + freshLine(L) + regime(L) + corridor(L) + nearest(L) + ladder(L) + band(L);
  }

  function mount(card) {
    addStyles();
    let sym = store.get("levelsSym", "SPY");
    if (!SYMBOLS.includes(sym)) sym = "SPY";
    card.innerHTML = `<div class="kl-head"><h2 id="klH">Key levels</h2><span class="spacer"></span>` +
      `<div class="views kl-seg" role="group" aria-label="Index">${SYMBOLS.map((s) => `<button data-sym="${s}">${s}</button>`).join("")}</div>` +
      `<button class="kl-refresh" title="Read the option chains again" aria-label="Refresh key levels">↻</button></div><div class="kl-body" aria-live="polite"></div>`;
    const body = card.querySelector(".kl-body");
    const load = (refresh) => {
      card.querySelectorAll("[data-sym]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.sym === sym)));
      if (refresh || !body.children.length) body.innerHTML = SKELETON;
      fetch(`/api/levels?symbol=${encodeURIComponent(sym)}${refresh ? "&refresh=1" : ""}`)
        .then((r) => r.json()).then((L) => render(body, L))
        .catch(() => render(body, {error: "Couldn't reach the tracker for levels."}));
    };
    card.querySelectorAll("[data-sym]").forEach((b) => b.addEventListener("click", () => { sym = b.dataset.sym; store.set("levelsSym", sym); load(false); }));
    card.querySelector(".kl-refresh").addEventListener("click", () => load(true));
    body.addEventListener("click", (e) => { if (e.target.closest(".kl-retry")) load(true); });
    load(false);
    setInterval(() => { if (document.visibilityState === "visible") load(false); }, POLL_MS);
  }

  window.KeyLevels = {mount};
})();
