"""Where a number came from, when, and whether it can still be trusted: fresh, stale or unavailable.

Every module that shows market data attaches one of these, so the page can say "unavailable" (never 0) when a
source is down and "stale" when the last good read is too old.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

FRESH, STALE, UNAVAILABLE = "fresh", "stale", "unavailable"


def stamp(source: str, as_of: Optional[dt.datetime], now: dt.datetime, stale_after_s: float) -> dict:
    """{"source", "as_of" (ISO, New York time), "state"}. No as_of means the source gave nothing."""
    if as_of is None:
        return {"source": source, "as_of": None, "state": UNAVAILABLE}
    age = (now - as_of).total_seconds()
    return {"source": source, "as_of": as_of.isoformat(timespec="seconds"),
            "state": STALE if age > stale_after_s else FRESH}


def same_day(source: str, as_of: Optional[dt.datetime], now: dt.datetime) -> dict:
    """For once-a-day numbers (open interest updates overnight): fresh only on the day they were worked out."""
    if as_of is None:
        return stamp(source, None, now, 0)
    return {**stamp(source, as_of, now, float("inf")), "state": FRESH if as_of.date() == now.date() else STALE}
