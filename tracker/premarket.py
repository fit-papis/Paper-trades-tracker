"""Pre-market (4:00-9:30 ET) for your board stocks: gap from yesterday's close, pre-market high and low.

Yahoo's chart data with pre/post bars; free, no account. Its pre-market bars carry no volume, so
there is no pre-market volume here. Info and levels only: your entries still wait for 10:00.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from typing import Optional

from tracker import bars

log = logging.getLogger("premarket")

PRE_START, OPEN_MIN, CLOSE_MIN = 4 * 60, 9 * 60 + 30, 16 * 60
TTL_S = 55            # re-read once a minute before the open; after 9:30 the numbers are final
SUMMARY_SHOW = 5      # stocks named in the 9:00 notification (the rest are on the board)
_cache: dict = {}
_lock = threading.Lock()


def _minute(row: dict) -> int:
    t = dt.datetime.fromisoformat(row["t"])
    return t.hour * 60 + t.minute


def summarize(rows: list[dict], date: Optional[str] = None) -> Optional[dict]:
    """Pre-market numbers for `date` (default: the latest day that has pre-market bars), or None."""
    pre_days = sorted({r["date"] for r in rows if PRE_START <= _minute(r) < OPEN_MIN})
    if date is None:
        if not pre_days:
            return None
        date = pre_days[-1]
    pre = [r for r in rows if r["date"] == date and PRE_START <= _minute(r) < OPEN_MIN]
    if not pre:
        return None
    regular_before = [r for r in rows if r["date"] < date and OPEN_MIN <= _minute(r) < CLOSE_MIN]
    prev = regular_before[-1]["close"] if regular_before else None
    last = pre[-1]["close"]
    return {"date": date, "high": round(max(r["high"] for r in pre), 2), "low": round(min(r["low"] for r in pre), 2),
            "last": round(last, 2), "prev_close": round(prev, 2) if prev else None,
            "gap_pct": round((last - prev) / prev * 100, 2) if prev else None,
            "as_of": dt.datetime.fromisoformat(pre[-1]["t"]).strftime("%H:%M")}


def fetch_rows(symbol: str) -> list[dict]:
    return bars._rows(bars._fetch(symbol, "5d", "5m", prepost=True))


def for_symbol(symbol: str, today: str, now: dt.datetime) -> Optional[dict]:
    """Today's pre-market for one stock (cached), or None before 4:00 / on a day with none."""
    key = (symbol, today)
    after_open = now.hour * 60 + now.minute >= OPEN_MIN
    with _lock:
        hit = _cache.get(key)
    if hit and (after_open and hit[1] is not None or time.time() - hit[0] < TTL_S):
        return hit[1]
    try:
        pm = summarize(fetch_rows(symbol), today)
    except bars.BarsError as e:
        log.warning("premarket: %s: %s", symbol, e)
        return hit[1] if hit else None
    with _lock:
        _cache[key] = (time.time(), pm)
    return pm


def summary(items: list[tuple[str, dict]]) -> Optional[tuple[str, str]]:
    """(title, body) for the morning notification: biggest gaps first."""
    have = [(s, p) for s, p in items if p and p.get("gap_pct") is not None]
    if not have:
        return None
    have.sort(key=lambda sp: abs(sp[1]["gap_pct"]), reverse=True)
    top = have[0]
    parts = ["%s %+.1f%% (high $%.2f)" % (s, p["gap_pct"], p["high"]) for s, p in have[:SUMMARY_SHOW]]
    more = len(have) - SUMMARY_SHOW
    title = "Pre-market: %s %+.1f%% leads" % (top[0], top[1]["gap_pct"])
    return title, " · ".join(parts) + (" · +%d more on the board" % more if more > 0 else "")
