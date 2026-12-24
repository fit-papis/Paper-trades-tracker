"""The alerts list for the new Desk's bell: every alert the live watcher sent on a day, newest first, with what
happened to it (banner taken by macOS, spoken out loud), and whether the price feed was healthy. Read only: this
never sends, changes or re-sends an alert."""

import datetime as dt
from typing import Any, Optional

from tracker import clock
from tracker.skills import read_jsonl

MAX_SHOWN = 200
ACTION_KINDS = ("GO", "PUTGO", "SELL", "CHASE")   # the alerts that ask you to do something now
LABELS = {"GO": "BUY CALL", "PUTGO": "BUY PUT", "SELL": "SELL", "CHASE": "CHASE", "HEALTH": "Feed", "PLAY": "Play",
          "PREMARKET": "Pre-market", "RELEASE": "Release", "EARNINGS": "Earnings", "HELD_UP": "Up from entry",
          "KEY_LEVEL": "Key level", "LEAN": "Lean"}


def _row(r: dict) -> dict:
    kind = str(r.get("kind") or "")
    return {"at": str(r.get("at") or "")[:8], "symbol": str(r.get("symbol") or ""), "kind": kind,
            "label": LABELS.get(kind, kind.title() or "Alert"), "title": str(r.get("title") or ""),
            "body": str(r.get("body") or ""), "action": kind in ACTION_KINDS,
            "banner": r.get("banner") if isinstance(r.get("banner"), bool) else None,
            "spoken": r.get("spoken") if isinstance(r.get("spoken"), bool) else None}


def degraded(rows: list[dict]) -> Optional[str]:
    """The feed's last word that day, when it was a problem that never came back ('Live prices stopped' with no
    'are back' after it)."""
    feed = [r for r in rows if r["kind"] == "HEALTH" and "Live prices" in r["title"]]
    if feed and "stopped" in feed[-1]["title"]:
        return "Live prices stopped at %s and haven't come back: alerts after that may be late or missing." % feed[-1]["at"][:5]
    return None


def page(day: Optional[str], path: Any, stream: Optional[dict] = None, now: Optional[dt.datetime] = None) -> dict:
    now = now or clock.now_ny()
    day = day or now.date().isoformat()
    rows = [_row(r) for r in read_jsonl(path) if r.get("date") == day]
    rows.sort(key=lambda r: r["at"])
    return {"day": day, "alerts": rows[::-1][:MAX_SHOWN], "count": len(rows),
            "actions": sum(1 for r in rows if r["action"]), "degraded": degraded(rows), "stream": stream}
