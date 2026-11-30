"""Answer a Yahoo chart request from London Strategic Edge, in Yahoo's own JSON shape.

The trader-* skills all read Yahoo's v8 chart format. They ask Yahoo first (its highs and lows match
what brokers show) and call fetch_with_lse() so LSE answers when Yahoo fails, and chart_for_day()
for days older than Yahoo keeps. chart_text returns None when it can't help: no key,
TRADER_DATA=yahoo, a request it can't serve (spark batches, indices, 60m bars, odd ranges) or an
LSE refusal.

Bars are regular session only (9:30-16:00 New York); daily bars are built from 30-minute bars
so the close is the 4 pm close, not the after-hours price.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.parse
from typing import Callable, Optional

from tracker import lse

CHART_RE = re.compile(r"/v8/finance/chart/([^/?]+)")
SYMBOL_RE = re.compile(r"[A-Z]{1,5}")
INTERVAL_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1d": 86400}
SESSION_RANGES = {"1d": 1, "5d": 5, "60d": 60}           # trading sessions
CALENDAR_RANGES = {"1mo": 31, "3mo": 92, "6mo": 183, "1y": 366}  # calendar days
MAX_LOOKBACK_DAYS = {"1m": 8}  # LSE keeps more, but stay close to what Yahoo would allow


def chart_request(url: str) -> Optional[tuple[str, str, str]]:
    """(SYMBOL, range, interval) for a Yahoo chart URL or path this module can serve, else None."""
    m = CHART_RE.search(url)
    if not m:
        return None
    sym = urllib.parse.unquote(m.group(1)).upper()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    rng = (q.get("range") or ["1d"])[0]
    interval = (q.get("interval") or ["1d"])[0]
    if not SYMBOL_RE.fullmatch(sym) or interval not in INTERVAL_SECONDS:
        return None
    if rng not in SESSION_RANGES and rng not in CALENDAR_RANGES:
        return None
    return sym, rng, interval


def lookback_days(rng: str) -> int:
    if rng in SESSION_RANGES:
        return int(SESSION_RANGES[rng] * 1.6) + 7  # weekends, holidays, and one session before
    return CALENDAR_RANGES[rng] + 7


def select_sessions(sessions: list[str], rng: str, today: dt.date) -> list[str]:
    if rng in SESSION_RANGES:
        return sessions[-SESSION_RANGES[rng]:]
    cut = (today - dt.timedelta(days=CALENDAR_RANGES[rng])).isoformat()
    return [d for d in sessions if d > cut]


def _epoch(bar: dict) -> int:
    return int(dt.datetime.fromisoformat(bar["t"]).timestamp())


def _last_close(bars: list[dict], date: Optional[str]) -> Optional[float]:
    if date is None:
        return None
    day = [b for b in bars if b["date"] == date]
    return day[-1]["close"] if day else None


def build_chart(sym: str, rng: str, interval: str, bars: list[dict], now: float, today: dt.date) -> Optional[dict]:
    """Yahoo v8 chart JSON from regular-session bars (lse.to_intraday shape, oldest first).
    Sessions after `today` are left out, so a past day replays as if it were today."""
    if interval == "1d":
        bars = lse.daily_from_intraday(bars)
    bars = [b for b in bars if b["date"] <= today.isoformat()]
    sessions = sorted({b["date"] for b in bars})
    keep = select_sessions(sessions, rng, today)
    if not keep:
        return None
    before = [d for d in sessions if d < keep[0]]
    shown = [b for b in bars if b["date"] in set(keep)]
    last_day = [b for b in shown if b["date"] == keep[-1]]
    last = shown[-1]
    step = INTERVAL_SECONDS[interval]
    close_epoch = int(dt.datetime.combine(dt.date.fromisoformat(last["date"]), lse.SESSION_CLOSE, lse.NY).timestamp())
    bar_end = close_epoch if interval == "1d" else _epoch(last) + step
    prev_session = sessions[sessions.index(keep[-1]) - 1] if sessions.index(keep[-1]) > 0 else None
    meta = {
        "currency": "USD", "symbol": sym, "exchangeTimezoneName": "America/New_York", "timezone": "EDT",
        "instrumentType": "EQUITY", "dataGranularity": interval, "range": rng, "source": "lse",
        "regularMarketPrice": last["close"], "regularMarketTime": int(min(now, bar_end, close_epoch)),
        "regularMarketDayHigh": max(b["high"] for b in last_day),
        "regularMarketDayLow": min(b["low"] for b in last_day),
        "regularMarketVolume": sum(b["volume"] for b in last_day),
        "chartPreviousClose": _last_close(bars, before[-1] if before else None),
        "previousClose": _last_close(bars, prev_session),
    }
    quote = {k: [b[k] for b in shown] for k in ("open", "high", "low", "close", "volume")}
    return {"chart": {"result": [{"meta": meta, "timestamp": [_epoch(b) for b in shown],
                                  "indicators": {"quote": [quote]}}], "error": None}}


def chart_text(url: str) -> Optional[str]:
    """Yahoo-shaped chart JSON text from LSE, or None to let the caller ask Yahoo."""
    if not _usable():
        return None
    req = chart_request(url)
    if req is None:
        return None
    sym, rng, interval = req
    today = dt.datetime.now(lse.NY).date()
    days = min(lookback_days(rng), MAX_LOOKBACK_DAYS.get(interval, 10 ** 6))
    timeframe = "30m" if interval == "1d" else interval
    try:
        raw = lse.candles(sym, timeframe, today - dt.timedelta(days=days), today)
    except lse.LSEError:
        return None
    doc = build_chart(sym, rng, interval, lse.to_intraday(raw), time.time(), today)
    return json.dumps(doc) if doc else None


def _usable() -> bool:
    return os.environ.get("TRADER_DATA", "").lower() != "yahoo" and lse.enabled()


def chart_for_day(sym: str, interval: str, day: dt.date, sessions: int = 5) -> Optional[str]:
    """Yahoo-shaped chart JSON ending on `day` (that session plus the ones before it), for dates
    older than Yahoo keeps. None when LSE can't answer."""
    sym = sym.upper().replace("-", ".")
    if not _usable() or not SYMBOL_RE.fullmatch(sym) or interval not in INTERVAL_SECONDS or interval == "1d":
        return None
    start = day - dt.timedelta(days=int(sessions * 1.6) + 7)
    try:
        raw = lse.candles(sym, interval, start, day)
    except lse.LSEError:
        return None
    end_of_day = dt.datetime.combine(day, lse.SESSION_CLOSE, lse.NY).timestamp()
    doc = build_chart(sym, "%dd" % sessions if sessions in (1, 5) else "5d", interval,
                      lse.to_intraday(raw), end_of_day, day)
    return json.dumps(doc) if doc else None


def fetch_with_lse(url: str, yahoo: Callable[[], str]) -> str:
    """Yahoo first; if it raises, LSE answers the same chart request when it can, else Yahoo's error stands."""
    try:
        return yahoo()
    except Exception:
        backup = chart_text(url)
        if backup is None:
            raise
        return backup
