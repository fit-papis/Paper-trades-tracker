"""Chart confirmation: a burst that passes everything but the chart read waits for the chart instead of being
dropped.

A burst whose ONLY failing read is the chart becomes a candidate for WAIT_MIN minutes (a new chart-blocked burst on
the same contract starts the wait again). Each collector pass re-reads the chart from completed 5-minute bars; when
a close turns supportive the burst goes through the normal checks again and, if it passes, posts with the
contract's price AT CONFIRMATION as entry (what you could actually have paid then, not the price at the first
burst). A candidate that runs out of time is logged as "chart never confirmed".

State: trader/state/chart_wait.json, a small list. Pure helpers plus load/save; playscan does the reading and posting.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from pathlib import Path
from typing import Optional

from tracker import skills

log = logging.getLogger("tracker.plays")

WAIT_MIN = 20
MAX_WAITING = 40            # candidates kept at once (oldest dropped first)
_lock = threading.Lock()


def path() -> Path:
    return skills.TRADER / "state" / "chart_wait.json"


def load() -> list[dict]:
    data = skills.read_json(path()) or []
    return [x for x in data if isinstance(x, dict) and x.get("symbol") and x.get("burst")] if isinstance(data, list) else []


def save(items: list[dict]) -> None:
    skills.write_json(path(), items[-MAX_WAITING:])


def wait_min(cfg: Optional[dict]) -> int:
    try:
        return max(1, min(120, int((cfg or {}).get("chart_wait_min", WAIT_MIN))))
    except (TypeError, ValueError):
        return WAIT_MIN


def add(sym: str, expiry: str, b: dict, flags: dict, now: dt.datetime, cfg: Optional[dict] = None,
        chart: Optional[dict] = None) -> dict:
    """Start (or restart) the wait for this contract. Returns the candidate."""
    ts = now.timestamp()
    until = ts + wait_min(cfg) * 60
    with _lock:
        items = load()
        old = next((x for x in items if (x["symbol"], x["expiry"], x["burst"]["key"]) == (sym, expiry, b["key"])), None)
        rec = {**(old or {"symbol": sym, "expiry": expiry, "first_ts": ts, "first_at": now.strftime("%H:%M"),
                          "bursts": 0}),
               "burst": {k: b[k] for k in ("key", "kind", "strike", "premium", "buy", "sell", "side")},
               "flags": flags, "last_ts": ts, "until_ts": until, "bursts": int((old or {}).get("bursts", 0)) + 1,
               "chart_at_first": (old or {}).get("chart_at_first") or (chart or {}).get("word")}
        save([x for x in items if x is not old] + [rec])
    return rec


def due(now: dt.datetime) -> tuple[list[dict], list[dict]]:
    """(still waiting, run out of time) as of now; today's only."""
    day0 = dt.datetime.combine(now.date(), dt.time(), now.tzinfo).timestamp()
    items = [x for x in load() if x["first_ts"] >= day0]
    ts = now.timestamp()
    return [x for x in items if x["until_ts"] >= ts], [x for x in items if x["until_ts"] < ts]


def drop(done: list[dict]) -> None:
    """Remove candidates that posted or ran out (matched by contract and first time)."""
    keys = {(x["symbol"], x["expiry"], x["burst"]["key"], x["first_ts"]) for x in done}
    with _lock:
        save([x for x in load() if (x["symbol"], x["expiry"], x["burst"]["key"], x["first_ts"]) not in keys])
