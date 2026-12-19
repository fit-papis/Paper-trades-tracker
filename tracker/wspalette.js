// Command palette for the new Desk: ⌘K / Ctrl+K or "/" (not while typing in a field). Go to a view or another
// screen, or open a ticker's chart. Arrow keys move, Enter picks, Esc closes and focus goes back where it was.
"use strict";
(function () {
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const TICKER_RE = /^[A-Z][A-Z.]{0,5}$/;
  const MAX_SHOWN = 12;

  function typing(el) {
    return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
  }

  /**
   * @param {{places: () => Array<{label: string, hint: string, go: () => void}>,
   *          tickers: () => string[], openTicker: (sym: string) => void}} opts
   */
  function mount(opts) {
    const root = document.createElement("div");
    root.className = "pal-back";
    root.hidden = true;
    root.innerHTML = `<div class="pal" role="dialog" aria-modal="true" aria-label="Go to">
        <input class="pal-in" type="text" role="combobox" aria-expanded="true" aria-controls="palList" aria-autocomplete="list"
               placeholder="Go to a screen or type a ticker…" autocomplete="off" spellcheck="false">
        <ul class="pal-list" id="palList" role="listbox"></ul>
        <p class="pal-foot meta">↑ ↓ to move · Enter to open · Esc to close</p></div>`;
    document.body.appendChild(root);
    const input = root.querySelector(".pal-in"), list = root.querySelector(".pal-list");
    let items = [], at = 0, opener = null;

    function build(q) {
      const words = q.trim().toLowerCase();
      const places = opts.places().filter((p) => !words || p.label.toLowerCase().includes(words));
      const syms = [...new Set(opts.tickers())];
      const up = q.trim().toUpperCase();
      let tick = syms.filter((s) => !words || s.toLowerCase().startsWith(words));
      if (TICKER_RE.test(up) && !syms.includes(up)) tick = tick.concat([up]);   // any ticker, not only the board's
      return places.map((p) => ({...p, kind: "Go to"}))
        .concat(tick.map((s) => ({label: s, hint: syms.includes(s) ? "chart" : "chart · not on your board", kind: "Ticker", go: () => opts.openTicker(s)})))
        .slice(0, MAX_SHOWN);
    }
    function paint() {
      list.innerHTML = items.length ? items.map((it, k) => `<li role="option" id="pal-${k}" aria-selected="${k === at}" data-k="${k}">
          <span class="pal-kind">${esc(it.kind)}</span><b>${esc(it.label)}</b><span class="meta">${esc(it.hint)}</span></li>`).join("")
        : `<li class="pal-none meta" role="option" aria-disabled="true">Nothing matches. Type a screen name or a ticker like NVDA.</li>`;
      input.setAttribute("aria-activedescendant", items.length ? "pal-" + at : "");
      const cur = list.querySelector(`[data-k="${at}"]`);
      if (cur) cur.scrollIntoView({block: "nearest"});
    }
    function refresh() { items = build(input.value); at = 0; paint(); }
    function open() {
      if (!root.hidden) return;
      opener = document.activeElement;
      root.hidden = false; input.value = ""; refresh(); input.focus();
    }
    function close() {
      if (root.hidden) return;
      root.hidden = true;
      if (opener && document.contains(opener)) opener.focus();
    }
    function pick(k) {
      const it = items[k];
      if (!it) return;
      close();
      it.go();
    }
    input.addEventListener("input", refresh);
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (items.length) { at = (at + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length; paint(); }
      } else if (e.key === "Enter") { e.preventDefault(); pick(at); }
      else if (e.key === "Escape") { e.preventDefault(); close(); }
      else if (e.key === "Tab") e.preventDefault();   // keep focus in the dialog
    });
    list.addEventListener("click", (e) => { const li = e.target.closest("[data-k]"); if (li) pick(Number(li.dataset.k)); });
    root.addEventListener("mousedown", (e) => { if (e.target === root) { e.preventDefault(); close(); } });
    document.addEventListener("keydown", (e) => {
      const combo = (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k";
      if (combo || (e.key === "/" && !typing(document.activeElement) && !e.metaKey && !e.ctrlKey && !e.altKey)) {
        e.preventDefault();
        if (root.hidden) open(); else close();
      }
    });
    return {open, close};
  }

  const CSS = `
.pal-back{position:fixed;inset:0;z-index:60;background:rgba(10,14,20,.45);display:flex;align-items:flex-start;justify-content:center;padding:12vh 16px 16px}
.pal-back[hidden]{display:none}
.pal{width:min(640px,100%);background:var(--card);border:1px solid var(--line);border-radius:20px;box-shadow:0 24px 60px rgba(0,0,0,.25);overflow:hidden}
.pal-in{width:100%;min-height:56px;border:0;border-bottom:1px solid var(--line);background:transparent;color:var(--ink);font-size:17px;padding:0 20px;outline:none}
.pal-in:focus-visible{box-shadow:inset 0 -2px 0 var(--accent)}
.pal-list{list-style:none;margin:0;padding:6px;max-height:min(420px,55vh);overflow:auto}
.pal-list li{display:flex;align-items:center;gap:12px;min-height:44px;padding:0 14px;border-radius:12px;cursor:pointer}
.pal-list li[aria-selected="true"]{background:color-mix(in srgb,var(--accent) 14%,transparent)}
.pal-list li .meta{margin-left:auto}
.pal-kind{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);width:52px}
.pal-none{cursor:default}
.pal-foot{margin:0;padding:8px 20px 12px;border-top:1px solid var(--line)}
@media (prefers-reduced-motion:no-preference){.pal{animation:pal-in .14s ease-out}@keyframes pal-in{from{opacity:0;transform:translateY(-6px)}}}`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  window.WsPalette = {mount};
})();
