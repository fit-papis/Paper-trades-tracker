// The Health page: live prices, Yahoo back-off, caches, recent warnings, privacy and backups.
"use strict";
(function () {
  const REFRESH_MS = 10000;
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  /** Requests the app refused since it started (another website, wrong token). */
  function blocked(r) {
    const n = Object.values(r).reduce((a, b) => a + b, 0);
    return card("Blocked requests", n ? "warn" : "ok", n ? n + " since the app started" : "None",
      n ? Object.entries(r).map(([k, v]) => esc(k) + ": " + v).join(" · ") : "Other websites and pages without the token are refused");
  }
  try { const t = JSON.parse(localStorage.getItem("tt-theme") || '"auto"'); if (t !== "auto") document.documentElement.setAttribute("data-theme", t); } catch (e) { /* default colours */ }
  const ago = (s) => s == null ? "–" : s < 90 ? s + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : Math.round(s / 3600) + " h ago";

  function card(title, level, head, line, extra) {
    return `<section class="card ${level}"><h2>${esc(title)}</h2><div class="st"><span class="dot"></span>${esc(head)}</div>` +
      (line ? `<p class="line">${line}</p>` : "") + (extra || "") + `</section>`;
  }
  function render(d) {
    const s = d.stream || {}, y = d.yahoo || {}, c = d.cache || {}, sec = d.security || {}, pa = sec.package_audit || {};
    const streamLevel = {ok: "ok", idle: "", starting: "warn", stale: "bad", down: "bad"}[s.level] || "";
    const parts = [
      card("Live prices", streamLevel, s.line || "–", s.symbols ? `${s.symbols} stocks streaming` : ""),
      card("Yahoo", y.cooling ? "warn" : "ok", y.cooling ? `Backing off ${y.seconds_left} s` : "Answering normally",
        y.cooling ? `Yahoo said ${esc(y.reason)}. Cached prices are shown meanwhile ("data delayed").` : ""),
      card("Saved data", c.newest_s != null && c.newest_s > 600 ? "warn" : "ok", `${c.files || 0} cached files`, "newest " + ago(c.newest_s)),
      card("Disk encryption", sec.filevault ? "ok" : sec.filevault === false ? "bad" : "warn",
        sec.filevault ? "FileVault is on" : sec.filevault === false ? "FileVault is OFF" : "Unknown",
        sec.filevault === false ? "System Settings › Privacy &amp; Security › FileVault › Turn On" : ""),
      card("Private folders", sec.private_folders_ok ? "ok" : "bad", sec.private_folders_ok ? "Only you can read them" : "Readable by other Mac users",
        sec.private_folders_ok ? "" : "Run <code>python3 track.py lockdown</code>"),
      card("LSE key", sec.lse_key_in_keychain ? "ok" : sec.lse_key_file ? "warn" : "", sec.lse_key_in_keychain ? "In the macOS Keychain" : sec.lse_key_file ? "In a plain file" : "Not set (Yahoo only)",
        sec.lse_key_in_keychain ? "" : sec.lse_key_file ? "Run <code>python3 track.py keychain import</code>" : "Optional backup data source: <code>python3 track.py lse key</code>"),
      card("Backup", sec.last_backup ? "ok" : "warn", sec.last_backup ? "Last: " + sec.last_backup : "None yet",
        "Daily at 9:00, kept 14 days in ~/Library/Application Support/trader-tracker/backups"),
      card("Package check", pa.date ? (pa.ok ? "ok" : "bad") : "warn", pa.date ? (pa.ok ? "No known problems" : "Problems found") : "Not run yet",
        pa.date ? "Checked " + esc(pa.date) + " (monthly, osv.dev)" : "Run <code>python3 track.py health --audit</code>"),
      card("Commit guard", sec.commit_check_on ? "ok" : "warn", sec.commit_check_on ? "On" : "Off",
        sec.commit_check_on ? "Blocks your data and keys from GitHub" : "Run <code>git config core.hooksPath .githooks</code>"),
      blocked(d.refused || {}),
    ];
    const errs = d.errors || [];
    parts.push(`<section class="card wide"><h2>Recent warnings (${errs.length})</h2>` + (errs.length
      ? `<table>${errs.map((e) => `<tr><td>${esc(e.at)}</td><td>${esc(e.where)}</td><td>${esc(e.what)}</td></tr>`).join("")}</table>`
      : `<p class="line">None since the app started.</p>`) + `</section>`);
    const log = d.audit_log || [];
    parts.push(`<section class="card wide"><h2>Change log (latest ${log.length})</h2>` + (log.length
      ? `<table>${log.map((e) => `<tr><td>${esc(e.at.replace("T", " "))}</td><td>${esc(e.action)}</td><td>${esc(Object.entries(e.detail || {}).map(([k, v]) => k + "=" + v).join(" · "))}</td></tr>`).join("")}</table>`
      : `<p class="line">No changes made through the app yet.</p>`) + `<p class="line">Full log: trader/audit.jsonl</p></section>`);
    document.getElementById("grid").innerHTML = parts.join("");
  }
  async function load() {
    try { render(await (await fetch("/api/health", {cache: "no-store"})).json()); }
    catch (e) { document.getElementById("grid").innerHTML = `<section class="card bad"><div class="st"><span class="dot"></span>The tracker isn't answering.</div></section>`; }
  }
  load();
  setInterval(load, REFRESH_MS);
})();
