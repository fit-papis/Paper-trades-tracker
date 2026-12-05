"""Is the tracker healthy? Live-price freshness (the desk's red/green dot), the 9:00 self-test, the monthly
check of the one outside package for known security problems, and one report for the Health page.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.request
from collections import deque
from importlib import metadata
from typing import Callable, Optional

from tracker import netguard, safeurl, secure
from tracker.skills import ROOT, TRADER, read_json, write_json

STALE_S = 30          # no live price for this long while the market is open: the dot turns red
ALARM_S = 60          # ... and for this long: a notification
AUDIT_FILE = TRADER / "state" / "package_audit.json"
AUDIT_EVERY_DAYS = 30
OSV_URL = "https://api.osv.dev/v1/query"
OSV_TIMEOUT_S = 15
PACKAGES = ("websockets",)            # the only outside package (requirements.txt)
ERRORS_KEPT = 50
CACHE_DIR = TRADER / "cache"

RECENT_ERRORS: deque = deque(maxlen=ERRORS_KEPT)


class _Keep(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        RECENT_ERRORS.append({"at": time.strftime("%H:%M:%S", time.localtime(record.created)),
                              "where": record.name, "what": record.getMessage()[:200]})


def capture_warnings() -> None:
    """Keep the last warnings and errors in memory for the Health page."""
    root = logging.getLogger()
    if not any(isinstance(h, _Keep) for h in root.handlers):
        h = _Keep(level=logging.WARNING)
        root.addHandler(h)


def stream_health(status: dict, market_open: bool, now: Optional[float] = None) -> dict:
    """The desk's dot. ok = prices arriving; stale = none for STALE_S while open; down = the stream dropped;
    idle = market closed (nothing expected)."""
    now = now or time.time()
    if not market_open:
        return {"level": "idle", "age_s": None, "line": "Market closed: no live prices expected"}
    state, last = status.get("state"), status.get("last_tick")
    if state == "down":
        return {"level": "down", "age_s": None, "line": "Price stream dropped: reconnecting (%s)" % (status.get("error") or "no reason given")}
    if not last:
        return {"level": "stale" if state == "live" else "starting", "age_s": None, "line": "No live prices yet"}
    age = int(now - last)
    if age > STALE_S:
        return {"level": "stale", "age_s": age, "line": "No live price for %d s: alerts may be late" % age}
    return {"level": "ok", "age_s": age, "line": "Live: last price %d s ago" % age}


# ---------------------------------------------------------------- 9:00 self-test
def self_test(checks: dict[str, Callable[[], object]]) -> list[str]:
    """Runs each check; returns a plain line for every one that failed (empty list = all good)."""
    problems = []
    for name, fn in checks.items():
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - every failure becomes a line in the morning note
            problems.append("%s: %s" % (name, str(e)[:120] or type(e).__name__))
    return problems


def default_checks() -> dict[str, Callable[[], object]]:
    from tracker import bars, optchain

    def chart() -> None:
        if not bars.session_5m("SPY"):
            raise RuntimeError("Yahoo sent no SPY candles")

    def options() -> None:
        if not optchain.chain("SPY", max_age_s=0).get("calls"):
            raise RuntimeError("Yahoo sent no SPY options")

    def config() -> None:
        if not read_json(TRADER / "config.json"):
            raise RuntimeError("trader/config.json is missing or unreadable")
    return {"Candles": chart, "Option prices": options, "Your settings": config}


# ---------------------------------------------------------------- package security check
def installed(pkg: str) -> Optional[str]:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return None


def osv_query(pkg: str, version: str, opener: Optional[Callable] = None) -> list[dict]:
    """Known security problems for one PyPI package version (osv.dev, free, sends only the name and version)."""
    body = json.dumps({"package": {"name": pkg, "ecosystem": "PyPI"}, "version": version}).encode()
    req = urllib.request.Request(safeurl.check(OSV_URL), data=body, headers={"Content-Type": "application/json"})
    with (opener or safeurl.urlopen)(req, timeout=OSV_TIMEOUT_S) as resp:
        vulns = json.load(resp).get("vulns") or []
    return [{"id": v.get("id"), "summary": (v.get("summary") or "")[:160]} for v in vulns]


def package_audit(force: bool = False, path=AUDIT_FILE, query: Callable = osv_query) -> dict:
    """Checks each outside package at most every AUDIT_EVERY_DAYS days (or now with force)."""
    last = read_json(path) or {}
    if not force and time.time() - last.get("at", 0) < AUDIT_EVERY_DAYS * 86400:
        return last
    results = []
    for pkg in PACKAGES:
        ver = installed(pkg)
        if not ver:
            results.append({"package": pkg, "version": None, "problems": [], "note": "not installed"})
            continue
        try:
            results.append({"package": pkg, "version": ver, "problems": query(pkg, ver)})
        except Exception as e:  # noqa: BLE001 - a failed lookup is reported, not fatal
            results.append({"package": pkg, "version": ver, "problems": [], "note": "check failed: %s" % e})
    out = {"at": time.time(), "date": time.strftime("%Y-%m-%d"), "results": results,
           "ok": all(not r["problems"] for r in results)}
    write_json(path, out)
    return out


# ---------------------------------------------------------------- the Health page
def cache_ages(now: Optional[float] = None) -> dict:
    now = now or time.time()
    files = list(CACHE_DIR.glob("*.json")) if CACHE_DIR.exists() else []
    if not files:
        return {"files": 0, "newest_s": None}
    return {"files": len(files), "newest_s": int(now - max(f.stat().st_mtime for f in files))}


def report(stream: dict, market_open: bool) -> dict:
    """Everything on the Health page, as plain JSON."""
    open_files = secure.open_to_others()
    audit = read_json(AUDIT_FILE) or {}
    return {
        "stream": {**stream_health(stream, market_open), "symbols": len(stream.get("symbols") or [])},
        "yahoo": netguard.status(),
        "cache": cache_ages(),
        "errors": list(RECENT_ERRORS)[-15:][::-1],
        "security": {
            "filevault": secure.filevault_on(),
            "private_folders_ok": not open_files, "open_files": open_files[:5],
            "lse_key_in_keychain": bool(secure.keychain_get("lse_key")),
            "lse_key_file": (secure.CONFIG_DIR / "lse_key").exists(),
            "last_backup": secure.last_backup(),
            "commit_check_on": (ROOT / ".git").exists() and _hooks_on(),
            "package_audit": {"date": audit.get("date"), "ok": audit.get("ok"), "results": audit.get("results")},
        },
    }


def _hooks_on() -> bool:
    cfg = ROOT / ".git" / "config"
    return cfg.exists() and "hookspath = .githooks" in cfg.read_text().lower()
