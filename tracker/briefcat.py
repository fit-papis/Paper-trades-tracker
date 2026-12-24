"""Catalysts for the 9:00 brief on the new Desk: the next scheduled release (from the events calendar only), and
earnings this week for the stocks on your board with the move the options price in for the report.

The implied move is the at-the-money straddle on the first expiry on or after the report day (the one that holds
the report), not the nearest expiry. Read only; cached for the day so Yahoo is asked a handful of times at most."""

import datetime as dt
import logging
import time
from typing import Callable, Optional

from tracker import clock, events, indicators, optchain
from tracker.newsfeed import next_earnings

log = logging.getLogger(__name__)

EARN_DAYS = 7          # reports within this many calendar days
MAX_NAMES = 8          # board stocks checked for earnings (each is one or two option-chain reads)
CACHE_S = 30 * 60
RELEASE_KINDS = events.HIGH_IMPACT      # the "next release" line: high-impact ones only
OPEN_T, CLOSE_T = dt.time(9, 30), dt.time(16, 0)
_cache: dict = {}


def timing(when: dt.datetime, estimate: bool) -> Optional[str]:
    """'before the open' / 'after the close' from Yahoo's time, only when the date is confirmed (estimated dates
    carry a placeholder time)."""
    if estimate:
        return None
    t = when.astimezone(clock.NY).time()
    if t < OPEN_T:
        return "before the open"
    if t >= CLOSE_T:
        return "after the close"
    return "during the session"


def report_expiry(expirations: list, report_day: dt.date, timing_: Optional[str]) -> Optional[int]:
    """The first expiry that holds the report's move. The report day's own expiry counts only when the report is
    confirmed before the open or during the session; after the close, or when the time isn't known (estimated
    dates), it's the first expiry after the report day."""
    same_day_ok = timing_ in ("before the open", "during the session")
    for unix in sorted(expirations):
        day = dt.datetime.fromtimestamp(unix, dt.timezone.utc).date()
        if day > report_day or (day == report_day and same_day_ok):
            return unix
    return None


def _spot(quote: dict) -> Optional[float]:
    v = quote.get("regularMarketPrice")
    return float(v) if isinstance(v, (int, float)) and v > 0 else None


def one(symbol: str, now: dt.datetime, chain: Callable = optchain.chain) -> Optional[dict]:
    """The symbol's next report if it's within EARN_DAYS, with the implied move (None when the chain can't price it)."""
    first = chain(symbol)
    quote = first.get("quote") or {}
    when = next_earnings(quote, now)
    if not when:
        return None
    days = (when.date() - now.date()).days
    if not 0 <= days <= EARN_DAYS:
        return None
    estimate = bool(quote.get("isEarningsDateEstimate"))
    tm = timing(when, estimate)
    out = {"symbol": symbol, "date": when.date().isoformat(), "days": days, "estimate": estimate, "timing": tm,
           "spot": _spot(quote), "move": None, "move_note": None}
    exp = report_expiry(first.get("expirations") or [], when.date(), tm)
    if exp is None:
        out["move_note"] = "No listed expiry after the report."
        return out
    try:
        ch = first if first.get("expiry") == exp else chain(symbol, exp)
    except optchain.ChainError as e:
        out["move_note"] = "Option prices unavailable (%s)." % e
        return out
    if not _priced(ch):
        out["move_note"] = "No bid/ask on the options right now: implied move unavailable."
        return out
    em = indicators.expected_move(ch, out["spot"])
    if em:
        out["move"] = {**em, "expiry": dt.datetime.fromtimestamp(exp, dt.timezone.utc).date().isoformat()}
    else:
        out["move_note"] = "Implied move unavailable."
    return out


def _priced(ch: dict) -> bool:
    """At least some at-the-money-ish options have a real bid and ask (weekend chains often show 0 / 0)."""
    quotes = (ch.get("calls") or []) + (ch.get("puts") or [])
    return sum(1 for c in quotes if (c.get("bid") or 0) > 0 and (c.get("ask") or 0) > 0) >= 2


def next_release(today: str, now_hm: Optional[str] = None) -> Optional[dict]:
    """The next high-impact release (Fed, CPI, jobs, PCE, GDP, PPI) from the events calendar: today's included
    until its time has passed (now_hm "HH:MM")."""
    for e in events.upcoming(today, days=31):
        if e["date"] == today and now_hm and e["time"] < now_hm:
            continue
        if e["kind"] in RELEASE_KINDS:
            return {**e, "why": events.WHY.get(e["kind"]), "days": (dt.date.fromisoformat(e["date"]) - dt.date.fromisoformat(today)).days}
    return None


def page(symbols: list, now: Optional[dt.datetime] = None, chain: Callable = optchain.chain) -> dict:
    now = now or clock.now_ny()
    today = now.date().isoformat()
    names = [s for s in dict.fromkeys(symbols) if s not in ("SPY", "QQQ", "IWM", "DIA")][:MAX_NAMES]
    key = (today, tuple(names))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    earn, failed = [], []
    for sym in names:
        try:
            row = one(sym, now, chain)
        except optchain.ChainError as e:
            log.warning("brief: earnings %s: %s", sym, e)
            failed.append(sym)
            continue
        if row:
            earn.append(row)
    early = [e for e in events.on_day(today) if e["kind"] == "early_close"]
    funds = [s for s in dict.fromkeys(symbols) if s in ("SPY", "QQQ", "IWM", "DIA")]
    out = {"date": today, "checked": names, "funds": funds, "failed": failed, "earnings": sorted(earn, key=lambda r: r["date"]),
           "next_release": next_release(today, now.strftime("%H:%M")), "early_close": early[0]["label"] if early else None,
           "as_of": now.isoformat(timespec="seconds"),
           "market_open": now.weekday() < 5 and OPEN_T <= now.time() < CLOSE_T and not events.closed_all_day(today)}
    _cache.clear()
    _cache[key] = (time.time(), out)
    return out
