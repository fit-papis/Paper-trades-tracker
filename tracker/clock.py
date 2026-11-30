"""New York time and the entry window. NYSE holidays are left to the skills (trader-alerts knows them)."""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
OPEN, CLOSE = "09:30", "16:00"


def now_ny(pinned: Optional[str] = None) -> dt.datetime:
    if pinned:
        return dt.datetime.strptime(pinned, "%Y-%m-%d %H:%M").replace(tzinfo=NY)
    return dt.datetime.now(NY)


def _minutes(hhmm: str) -> int:
    hh, mm = hhmm.split(":")
    return int(hh) * 60 + int(mm)


def window_state(now: dt.datetime, config: dict) -> tuple[str, str]:
    """(state, sentence). States: weekend, pre-open, no-trade, open, closing, closed."""
    if now.weekday() >= 5:
        return "weekend", "Weekend: the market is closed."
    m = now.hour * 60 + now.minute
    start = config.get("no_entries_before") or OPEN
    end = config.get("no_entries_after") or CLOSE
    flat = config.get("flat_by") or CLOSE
    if m < _minutes(OPEN):
        return "pre-open", "Before the open. Entries allowed from %s." % start
    if m < _minutes(start):
        left = _minutes(start) - m
        return "no-trade", ("Opening hour: your rules allow new entries from %s (%d more minute(s)). "
                            "Plans before then are analysis only." % (start, left))
    if m < _minutes(end):
        return "open", "Entry window open until %s. Flat by %s." % (end, flat)
    if m < _minutes(CLOSE):
        return "closing", "No new entries after %s. Close anything open by %s." % (end, flat)
    return "closed", "After the close."


def market_line(alerts_clock_output: str) -> str:
    """First line of trader-alerts' clock (it knows holidays and early closes)."""
    for line in alerts_clock_output.splitlines():
        if re.search(r"NYSE", line):
            return line.strip()
    return alerts_clock_output.strip().splitlines()[0] if alerts_clock_output.strip() else ""
