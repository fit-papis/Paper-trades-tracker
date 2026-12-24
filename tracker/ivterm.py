"""IV by expiration (the term structure) for one ticker: days, at-the-money IV and the ± move each expiration
prices in, plus one sentence comparing the front expiration with the 30-day IV. An expiration that ends today
has extreme IV (little time left), so it is called out, never hidden. Free from the option chains Yahoo serves.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from typing import Callable, Optional

from tracker import clock, indicators, optchain

log = logging.getLogger(__name__)

MAX_DAYS = 60
MAX_CHAINS = 8
TARGET_DAYS = 30
FAR_ABOVE_PTS = 15.0      # front IV this many points over the 30-day is called out
CACHE_S = 10 * 60
_cache: dict = {}
_lock = threading.Lock()


def _day(unix: int) -> dt.date:
    return dt.datetime.fromtimestamp(unix, dt.timezone.utc).date()


def rows(chains: list[dict], spot: float, today: dt.date) -> list[dict]:
    out = []
    for ch in chains:
        exp = ch.get("expiry")
        em = indicators.expected_move(ch, spot) if exp else None
        if not em or em.get("atm_iv") is None:
            continue
        d = _day(exp)
        out.append({"expiry": d.isoformat(), "days": (d - today).days, "iv": em["atm_iv"], "move_pct": em["pct"],
                    "today": d == today})
    return sorted(out, key=lambda r: r["days"])


def iv_at(rs: list[dict], days: int) -> Optional[float]:
    """IV at `days` out, straight-line between the expirations either side (None if they don't reach)."""
    later = [r for r in rs if r["days"] >= days and not r["today"]]
    sooner = [r for r in rs if r["days"] <= days and not r["today"]]
    if not later or not sooner:
        return None
    a, b = sooner[-1], later[0]
    if a["days"] == b["days"]:
        return a["iv"]
    w = (days - a["days"]) / (b["days"] - a["days"])
    return round(a["iv"] + w * (b["iv"] - a["iv"]), 1)


def summary(rs: list[dict]) -> dict:
    if not rs:
        return {"note": "No expiration had a usable at-the-money IV.", "flag": None}
    front, base = rs[0], iv_at(rs, TARGET_DAYS)
    d = dt.date.fromisoformat(front["expiry"])
    when = "today" if front["today"] else "%s %d" % (d.strftime("%b"), d.day)
    if base is None:
        return {"note": "Front (%s) IV %.1f%%; the chain doesn't reach 30 days to compare." % (when, front["iv"]),
                "flag": None, "iv_30d": None}
    gap = round(front["iv"] - base, 1)
    word = "above" if gap >= 0 else "below"
    note = "Front (%s) IV %.1f%% is %.1f pts %s the 30-day %.1f%%." % (when, front["iv"], abs(gap), word, base)
    flag = None
    if front["today"]:
        flag = "Expires today: IV this high is normal with hours left, so read the next expiration instead."
    elif gap >= FAR_ABOVE_PTS:
        flag = "Front IV is far above the 30-day: a known event (earnings, a release) is likely priced in."
    return {"note": note, "flag": flag, "iv_30d": base, "front_gap_pts": gap}


def build(symbol: str, now: dt.datetime, fetch: Callable = optchain.chain) -> dict:
    first = fetch(symbol)
    spot = (first.get("quote") or {}).get("regularMarketPrice")
    if not spot:
        return {"symbol": symbol, "error": "No price for %s right now." % symbol}
    today = now.date()
    exps = [e for e in first.get("expirations") or [] if 0 <= (_day(e) - today).days <= MAX_DAYS][:MAX_CHAINS]
    chains = []
    for e in exps:
        try:
            chains.append(first if e == first.get("expiry") else fetch(symbol, e))
        except optchain.ChainError as err:
            log.info("iv term: %s %s: %s", symbol, e, err)
    rs = rows(chains, float(spot), today)
    return {"symbol": symbol, "spot": round(float(spot), 2), "rows": rs, **summary(rs),
            "as_of": now.isoformat(timespec="minutes"), "source": "Yahoo option chains (delayed)"}


def get(symbol: str, now: Optional[dt.datetime] = None, fetch: Callable = optchain.chain) -> dict:
    symbol = str(symbol or "").strip().upper()
    if not optchain.SYMBOL_RE.fullmatch(symbol):
        return {"symbol": symbol[:12], "error": "Not a ticker."}
    now = now or clock.now_ny()
    with _lock:
        hit = _cache.get(symbol)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    try:
        out = build(symbol, now, fetch)
    except optchain.ChainError as e:
        return {"symbol": symbol, "error": "Couldn't read %s's option chain: %s" % (symbol, str(e)[:80])}
    with _lock:
        _cache[symbol] = (time.time(), out)
    return out
