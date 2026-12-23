"""The price path of each option you hold, for results: the bid once a minute from when you mark it taken until
4:00 PM on the day of your last sell (the part after your exit shows what the trade did without you). One small
file per trade in trader/trade_paths/. Bid = what you could have sold for, so peaks are fill-realistic.
"""
from __future__ import annotations

import datetime as dt
import re
import threading
from pathlib import Path
from tracker import clock, events
from tracker.skills import TRADER, read_json, write_json

DIR = TRADER / "trade_paths"
ID_RE = re.compile(r"^[0-9a-f]{8}$")
MAX_POINTS = 2400            # about six sessions of one point a minute
KEEP_DAYS = 45               # past this the journal's saved outcome is what results use
_LOCK = threading.Lock()     # the Desk's held poll and the live watcher both add points


def _file(pid: str, root: Path = DIR) -> Path:
    if not ID_RE.fullmatch(str(pid)):
        raise ValueError("unknown position")
    return root / ("%s.json" % pid)


def load(pid: str, root: Path = DIR) -> list:
    """[[epoch_s, bid], ...] oldest first; [] when nothing was recorded."""
    try:
        return list((read_json(_file(pid, root)) or {}).get("path") or [])
    except ValueError:
        return []


def add_point(pid: str, epoch_s: float, px: float, root: Path = DIR) -> bool:
    """One more point. A newer price in the same minute replaces the last one; no write when nothing changed."""
    _file(pid, root)      # refuse a bad id first
    if not px or px <= 0 or not events.tradable_points([[epoch_s, px]]):
        return False      # no price outside the regular session
    point = [round(epoch_s), round(float(px), 4)]
    with _LOCK:
        path = load(pid, root)
        if path and int(path[-1][0] // 60) == int(epoch_s // 60):
            if path[-1][1] == point[1]:
                return False
            path = path[:-1]
        root.mkdir(parents=True, exist_ok=True)
        write_json(_file(pid, root), {"id": pid, "path": (path + [point])[-MAX_POINTS:]})
    return True


def recording(rec: dict, now: dt.datetime, closed: bool) -> bool:
    """Open positions always; a closed one until the session ends on the day of its last sell."""
    if not closed:
        return True
    sells = rec.get("sells") or []
    return bool(sells) and sells[-1]["at"][:10] == now.date().isoformat() and events.tradable(now)


def held_part(path: list, rec: dict) -> list:
    """The points up to your last sell (the trade as you held it); all of them while still open."""
    if rec.get("qty_left", 1) > 0 or not rec.get("sells"):
        return path
    end = epoch(rec["sells"][-1]["at"]) + 59
    return [p for p in path if p[0] <= end]


def prune(today: dt.date, root: Path = DIR) -> int:
    """Remove path files untouched for KEEP_DAYS."""
    if not root.exists():
        return 0
    cut = dt.datetime.combine(today - dt.timedelta(days=KEEP_DAYS), dt.time()).timestamp()
    gone = 0
    for f in root.glob("*.json"):
        if f.stat().st_mtime < cut:
            f.unlink()
            gone += 1
    return gone


def epoch(iso: str) -> float:
    """Seconds for a stored time ("2026-12-18T10:31-05:00"; New York assumed when it carries no zone)."""
    t = dt.datetime.fromisoformat(iso)
    return (t if t.tzinfo else t.replace(tzinfo=clock.NY)).timestamp()
