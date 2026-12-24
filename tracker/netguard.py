"""Backing off when Yahoo pushes back. After a 429 (too many requests) or a server error, every part of the
tracker (the app and the helper commands it starts) waits before asking again: 30 s, doubling up to 5 minutes,
reset by the next good answer. Shared through a small file so separate processes agree.
"""
from __future__ import annotations

import time
from typing import Optional

from tracker.skills import TRADER, read_json, write_json

STATE = TRADER / "state" / "yahoo_backoff.json"
FIRST_WAIT_S, MAX_WAIT_S = 30, 300
PUSHBACK_CODES = (429, 500, 502, 503, 504)


class Cooling(RuntimeError):
    """Yahoo asked us to slow down; the message says for how long."""


def status(path=None, now: Optional[float] = None) -> dict:
    """{"cooling": bool, "seconds_left": n, "reason": str, "since": epoch}."""
    s = read_json(path or STATE) or {}
    left = max(0, int(s.get("until", 0) - (now or time.time())))
    return {"cooling": left > 0, "seconds_left": left, "reason": s.get("reason", ""), "since": s.get("since")}


def check(what: str, path=None) -> None:
    """Raise Cooling instead of calling Yahoo while it's pushing back."""
    st = status(path)
    if st["cooling"]:
        raise Cooling("Yahoo asked us to slow down (%s); trying %s again in %d s" % (st["reason"], what, st["seconds_left"]))


def pushed_back(code: int, path=None, now: Optional[float] = None) -> int:
    """Record a refusal; returns how long everything now waits."""
    path = path or STATE
    now = now or time.time()
    s = read_json(path) or {}
    wait = min(MAX_WAIT_S, int(s.get("wait", 0)) * 2 or FIRST_WAIT_S)
    write_json(path, {"until": now + wait, "wait": wait, "reason": "HTTP %s" % code, "since": s.get("since") or now})
    return wait


def ok(path=None) -> None:
    """A good answer: clear any back-off."""
    path = path or STATE
    if (read_json(path) or {}).get("wait"):
        write_json(path, {})
