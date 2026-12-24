// Alerts panel under the bell: what the live watcher sent today (BUY / SELL / stop / feed), newest first, whether
// macOS took the banner and whether it was spoken, and a note when the price feed was down. Read only.
"use strict";
(function () {
  const {esc} = window.WsUtil;
  const POLL_MS = 30000;
  const time12 = (hms) => {
    const [h, m] = String(hms).split(":").map(Number);
    return isFinite(h) ? `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}` : "–";
  };
  const TONE = {GO: "up", PUTGO: "down", SELL: "down", CHASE: "warn", HEALTH: "muted", HELD_UP: "up", KEY_LEVEL: "warn", RELEASE: "warn", EARNINGS: "warn"};
  const SWITCHES = [
    ["plays_notify", "New plays", "The moment one posts (at most one per ticker every 15 minutes)."],
    ["alert_board_only", "Only tickers on my board", "New-play banners only for stocks on your board."],
    ["alert_held_up", "Held option up 30%", "The first time one of your held options gets to +30% from entry, then +50% and +100%."],
    ["alert_key_level", "Near a key level", "SPY, QQQ or IWM within 0.2% of a wall, the gamma flip or max pain. Once per level a day."],
    ["alert_lean_flip", "Market lean changes", "When the index lean changes side (from delayed 5-minute bars)."],
    ["alert_earnings", "Earnings on my board", "A stock on your board reports within the lead time."],
    ["alert_release", "Major economic releases", "CPI, jobs, Fed, PCE, GDP, PPI, retail sales and ISM, within the lead time."],
    ["speak_alerts", "Say BUY and SELL out loud", "The Mac's voice reads action alerts."],
    ["notify_privacy", "Hide tickers on the lock screen", "Banners say \"Open the app\" instead of the ticker and prices."]];
  const post = async (url, body) => {
    const r = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Token": window.TT_TOKEN}, body: JSON.stringify(body || {})});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Not saved.");
    return d;
  };

  function delivery(a) {
    const b = a.banner === true ? "banner ✓" : a.banner === false ? "banner failed" : "banner not recorded";
    const s = a.spoken === true ? " · spoken ✓" : a.spoken === false ? " · voice failed" : "";
    return `<span class="${a.banner === false || a.spoken === false ? "down" : ""}">${b}${s}</span>`;
  }

  /** @param {HTMLButtonElement} btn the bell */
  function mount(btn) {
    const panel = document.createElement("div");
    panel.className = "al-panel";
    panel.id = "alertsPanel";
    panel.hidden = true;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Today's alerts");
    document.body.appendChild(panel);
    btn.setAttribute("aria-controls", panel.id);
    btn.setAttribute("aria-expanded", "false");
    // how many of a day's alerts you've seen, kept per day so a tab left open overnight starts again at 0
    const seenKey = (day) => "tt-alertsSeen-" + day;
    let data = null, error = null, seen = 0, view = "list", draft = null, choices = [1, 4, 12, 24], note = "";

    function badge() {
      const n = data ? data.count : 0, fresh = Math.max(0, n - seen);
      btn.innerHTML = `🔔${fresh ? `<span class="al-badge">${fresh > 99 ? "99+" : fresh}</span>` : ""}`;
      btn.setAttribute("aria-label", `Alerts today: ${n}${fresh ? ", " + fresh + " new" : ""}`);
      btn.classList.toggle("al-bad", !!(data && (data.degraded || (data.stream && ["down", "stale"].includes(data.stream.level)))));
    }
    function settingsHtml() {
      if (!draft) return `<span class="skel" style="width:70%"></span>`;
      const rows = SWITCHES.map(([k, name, help]) => `<label class="al-sw"><input type="checkbox" data-akey="${k}" ${draft[k] ? "checked" : ""}>` +
        `<span><b>${esc(name)}</b><small>${esc(help)}</small></span></label>`).join("");
      const lead = choices.map((h) => `<button type="button" class="seg ${draft.alert_lead_hours === h ? "on" : ""}" data-alead="${h}" aria-pressed="${draft.alert_lead_hours === h}">${h} h</button>`).join("");
      return `<div class="chead"><h2>Settings</h2><span class="spacer"></span><button class="iconbtn" type="button" data-aclose aria-label="Close alerts">×</button></div>` +
        `<div class="al-test"><button class="btn" type="button" data-atest>Play test sound</button><small>Banners come from macOS. If you see them without sound, check System Settings › Notifications and Focus.</small></div>` +
        `<div class="al-sws">${rows}</div><div class="al-lead"><b>Calendar lead time</b><div class="al-segs" role="group" aria-label="Lead time">${lead}</div>` +
        `<small>How long before a release or an earnings report you hear about it.</small></div>` +
        `<p class="meta al-note" aria-live="polite">${esc(note || "Changes aren't saved until you choose Save.")}</p>` +
        `<div class="al-actions"><button class="btn" type="button" data-acancel>Cancel</button><button class="btn primary" type="button" data-asave>Save</button></div>` +
        `<div class="al-sws al-disp"><b class="al-sub">Display (this browser only, applies at once)</b>` +
        `<label class="al-sw"><input type="checkbox" data-disp="calm" ${window.WsUtil.display().calm ? "checked" : ""}><span><b>Calm motion</b><small>Turns off moving and fading effects, even when the Mac allows them.</small></span></label>` +
        `<label class="al-sw"><input type="checkbox" data-disp="localTime" ${window.WsUtil.display().localTime ? "checked" : ""}><span><b>Show my time beside ET</b><small>Adds your Mac's time to the clock when it isn't New York time. Every other time stays ET, like the market and your rules.</small></span></label></div>`;
    }
    async function openSettings() {
      view = "settings"; draft = null; note = ""; paint();
      try {
        const r = await fetch("/api/alert-settings", {cache: "no-store"});
        const d = await r.json();
        draft = {...d.settings}; choices = d.lead_choices || choices;
      } catch (e) { note = "Couldn't read your settings."; draft = {}; }
      paint();
    }
    function paint() {
      if (view === "settings") { panel.innerHTML = settingsHtml(); return; }
      if (error) { panel.innerHTML = `<p class="err">${esc(error)} <button class="btn" type="button" data-aretry>Retry</button></p>`; return; }
      if (!data) { panel.innerHTML = `<span class="skel" style="width:70%"></span>`; return; }
      const st = data.stream || {};
      const feed = `<p class="al-feed ${["down", "stale"].includes(st.level) ? "warn" : ""}"><i class="dot ${st.level === "ok" ? "open" : ["down", "stale"].includes(st.level) ? "warn" : ""}"></i>${esc(st.line || "Feed state unknown")}</p>`;
      const deg = data.degraded ? `<p class="al-deg">${esc(data.degraded)}</p>` : "";
      const list = data.alerts.length ? `<ol class="al-list">${data.alerts.map((a) => `<li class="${a.action ? "act" : ""}">` +
          `<span class="al-time">${time12(a.at)}</span><div class="al-main"><div class="al-top"><span class="al-kind ${TONE[a.kind] || ""}">${esc(a.label)}</span>` +
          `<b>${esc(a.title)}</b></div><small>${esc(a.body)}</small><small class="al-del">${delivery(a)}</small></div></li>`).join("")}</ol>`
        : `<p class="meta">No alerts sent today. BUY, SELL and stop alerts from the live watcher show here as they go out.</p>`;
      panel.innerHTML = `<div class="chead"><h2>Alerts today</h2><span class="spacer"></span><span class="meta">${data.actions} to act on · ${data.count} in all</span>` +
        `<button class="btn al-set" type="button" data-asettings>Settings</button>` +
        `<button class="iconbtn" type="button" data-aclose aria-label="Close alerts">×</button></div>${feed}${deg}${list}`;
    }
    async function load() {
      try {
        const r = await fetch("/api/alerts", {cache: "no-store"});
        const d = await r.json();
        if (r.ok) { data = d; error = null; } else error = d.error || "Alerts unavailable.";
      } catch (e) { error = "Tracker not responding."; }
      if (data) seen = Number(sessionStorage.getItem(seenKey(data.day)) || 0);
      if (!panel.hidden && data) { seen = data.count; sessionStorage.setItem(seenKey(data.day), String(seen)); }
      if (!panel.hidden) paint();
      badge();
    }
    function close() {
      if (panel.hidden) return;
      panel.hidden = true; btn.setAttribute("aria-expanded", "false"); btn.focus();
    }
    function open() {
      panel.hidden = false; btn.setAttribute("aria-expanded", "true");
      paint(); load();
      const x = panel.querySelector("[data-aclose]");
      if (x) x.focus();
    }
    btn.addEventListener("click", () => (panel.hidden ? open() : close()));
    panel.addEventListener("click", (e) => {
      const t = e.target;
      if (t.closest("[data-aclose]")) close();
      else if (t.closest("[data-aretry]")) load();
      else if (t.closest("[data-asettings]")) openSettings();
      else if (t.closest("[data-acancel]")) { view = "list"; draft = null; paint(); }
      else if (t.closest("[data-alead]")) { draft.alert_lead_hours = Number(t.closest("[data-alead]").dataset.alead); paint(); }
      else if (t.closest("[data-atest]")) post("/api/test-sound").then(() => { note = "Played the test sound. Didn't hear it? Check the Mac's volume."; paint(); }, (er) => { note = er.message; paint(); });
      else if (t.closest("[data-asave]")) post("/api/alert-settings", {settings: draft}).then((d) => { draft = {...d.settings}; note = "Saved."; view = "list"; paint(); }, (er) => { note = er.message; paint(); });
    });
    panel.addEventListener("change", (e) => {
      const disp = e.target.dataset && e.target.dataset.disp;
      if (disp) { window.WsUtil.setDisplay({[disp]: e.target.checked}); return; }
      const k = e.target.dataset && e.target.dataset.akey;
      if (k && draft) draft[k] = e.target.checked;
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) { e.preventDefault(); close(); } });
    document.addEventListener("mousedown", (e) => { if (!panel.hidden && !panel.contains(e.target) && !btn.contains(e.target)) close(); });
    badge(); load();
    setInterval(() => document.visibilityState === "visible" && load(), POLL_MS);
    return {open, close};
  }

  const STYLES = `
.al-panel{position:fixed;top:64px;right:16px;z-index:55;width:min(380px,calc(100vw - 32px));max-height:min(560px,calc(100vh - 88px));overflow:auto;
  background:var(--card);border:1px solid var(--line);border-radius:20px;box-shadow:0 18px 48px rgba(0,0,0,.22);padding:14px 16px}
.al-panel[hidden]{display:none}
.al-badge{position:absolute;top:4px;right:4px;min-width:18px;height:18px;border-radius:999px;background:var(--sell);color:#fff;font:600 11px/18px var(--mono);padding:0 4px}
#alertsBtn{position:relative}#alertsBtn.al-bad{border-color:var(--warn)}
.al-feed{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--muted);margin:4px 0 8px}.al-feed.warn{color:var(--warn)}
.al-deg{font-size:13px;border:1px solid var(--warn);border-radius:12px;padding:8px 10px;margin:0 0 8px}
.al-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.al-list li{display:grid;grid-template-columns:64px minmax(0,1fr);gap:8px;padding:10px 0;border-top:1px solid var(--line);font-size:13px}
.al-main{display:flex;flex-direction:column;gap:3px;min-width:0}.al-top{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}
.al-main b{font-weight:600}.al-main small{color:var(--muted);font-size:12px}
.al-time{font:12px var(--mono);color:var(--muted);padding-top:2px}
.al-kind{font:600 10.5px var(--mono);text-transform:uppercase;padding:2px 6px;border-radius:6px;border:1px solid var(--line);align-self:start;width:max-content}
.al-kind.up{color:var(--buy);border-color:var(--buy)}.al-kind.down{color:var(--sell);border-color:var(--sell)}.al-kind.warn{color:var(--warn);border-color:var(--warn)}
.al-set{margin-left:8px;padding:4px 10px;font-size:12px}
.al-test{display:flex;flex-direction:column;gap:6px;margin:6px 0 10px}.al-test small,.al-sw small,.al-lead small{color:var(--muted);font-size:12px}
.al-sws{display:flex;flex-direction:column;border-top:1px solid var(--line)}
.al-sw{display:grid;grid-template-columns:20px minmax(0,1fr);gap:10px;align-items:start;padding:9px 0;border-bottom:1px solid var(--line);font-size:13px;cursor:pointer}
.al-sw input{margin-top:3px;accent-color:var(--buy)}.al-sw span{display:flex;flex-direction:column;gap:2px}.al-sw b{font-weight:600}
.al-lead{display:flex;flex-direction:column;gap:6px;margin:12px 0 4px;font-size:13px}.al-segs{display:flex;gap:6px}
.al-segs .seg{border:1px solid var(--line);background:transparent;color:var(--ink);border-radius:10px;padding:5px 12px;font:600 12px var(--mono);cursor:pointer}
.al-segs .seg.on{background:var(--ink);color:var(--card);border-color:var(--ink)}
.al-disp{margin-top:12px}.al-sub{display:block;font-size:13px;padding:8px 0 2px}
.al-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:6px}
@media (prefers-reduced-motion:no-preference){.al-panel{animation:al-in .14s ease-out}@keyframes al-in{from{opacity:0;transform:translateY(-4px)}}}`;
  const st = document.createElement("style");
  st.textContent = STYLES;
  document.head.appendChild(st);

  window.WsAlerts = {mount};
})();
