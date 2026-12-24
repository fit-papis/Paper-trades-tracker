"""Sources & freshness: every feed the Desk uses, grouped by section, each with its own update time and state.

    fresh        updated within its expected gap
    stale        older than that while the market is open
    closed       the market is shut, so an older time is expected
    unavailable  no update time at all yet

collect() is pure over the readings it is handed; server.sources_page gathers them. Times are real update times
(a feed's own stamp, or the time its saved file was last written), never the time this page was asked for.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

SECTIONS = ("Market strip", "Index lean and tape", "Key levels", "Options flow and plays", "Headlines and earnings",
            "Calendar", "Alerts")
UNAVAILABLE = "Waiting for the source to report an update time."


def entry(section: str, name: str, as_of: Optional[float], now: float, stale_after_s: Optional[float],
          market_open: bool, note: str = "", market_hours_only: bool = False) -> dict:
    """One source line. as_of and now are epoch seconds; stale_after_s None = it never goes stale (fixed data).
    market_hours_only: a feed that only reports while the market is open (no time yet is expected when shut)."""
    if as_of is None and market_hours_only and not market_open:
        return {"section": section, "name": name, "state": "closed", "as_of": None, "age_s": None,
                "note": note or "Market closed: nothing expected until the open."}
    if as_of is None:
        return {"section": section, "name": name, "state": "unavailable", "as_of": None, "age_s": None,
                "note": note or UNAVAILABLE}
    age = max(0, int(now - as_of))
    if stale_after_s is None or age <= stale_after_s:
        state = "fresh"
    else:
        state = "stale" if market_open else "closed"
    return {"section": section, "name": name, "state": state, "age_s": age, "note": note,
            "as_of": dt.datetime.fromtimestamp(as_of, dt.timezone.utc).isoformat(timespec="seconds")}


def summary(rows: list[dict]) -> list[dict]:
    """Per section: the worst state among its sources and the newest time."""
    order = {"unavailable": 3, "stale": 2, "closed": 1, "fresh": 0}
    out = []
    for sec in SECTIONS:
        rs = [r for r in rows if r["section"] == sec]
        if not rs:
            continue
        worst = max(rs, key=lambda r: order[r["state"]])["state"]
        times = [r["as_of"] for r in rs if r["as_of"]]
        out.append({"section": sec, "state": worst, "newest": max(times) if times else None, "count": len(rs),
                    "sources": rs})
    return out


def collect(readings: list[tuple], now: float, market_open: bool) -> dict:
    """readings: (section, name, as_of epoch or None, stale_after_s, note[, market_hours_only])."""
    rows = [entry(*r[:2], r[2], now, r[3], market_open, r[4], *r[5:]) for r in readings]
    return {"market_open": market_open, "sections": summary(rows),
            "problems": sum(1 for r in rows if r["state"] in ("stale", "unavailable"))}
