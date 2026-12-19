"""Key levels for an index fund or stock: dealer gamma regime, distance to the gamma flip, the put wall to call
wall corridor, max pain and the 7-day expected move, laid out as a ladder around the price.

All of it is an ESTIMATE from Yahoo's free, delayed option chains. Open interest updates overnight, so the levels
are worked out once each morning (the 9:00 job) and saved for the day; the page can ask for a fresh read.
Missing pieces stay None and the page shows "unavailable", never 0. Information only.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Callable, Optional

from tracker import clock, freshness, gex, indicators, optchain
from tracker.bars import SYMBOL_RE
from tracker.skills import TRADER, read_json, write_json

log = logging.getLogger(__name__)

INDEXES = ("SPY", "QQQ", "IWM")
STORE = TRADER / "levels"
DAYS_KEPT = 30
GEX_EXPIRIES = 2            # walls and the flip come from the nearest two expirations
EM_DAYS = 7                 # the expected-move band looks a week out
LADDER_SCALE_PCT = 0.30     # the ladder's bars run to +-0.30% of the price; farther levels draw dashed
SOURCE = "Yahoo option chains (delayed, estimated)"
_lock = threading.Lock()

Fetch = Callable[..., dict]


def _expiry_day(unix: Optional[int]) -> Optional[dt.date]:
    return dt.datetime.fromtimestamp(unix, dt.timezone.utc).date() if unix else None


def week_expiry(expirations: list[int], today: dt.date, days: int = EM_DAYS) -> Optional[int]:
    """The expiration closest to `days` calendar days out (never today's)."""
    later = [e for e in expirations if (_expiry_day(e) - today).days >= 1]
    return min(later, key=lambda e: abs((_expiry_day(e) - today).days - days)) if later else None


def _pct(price: Optional[float], s: float) -> Optional[float]:
    return None if price is None else round((price / s - 1) * 100, 2)


def ladder(s: float, named: list[tuple[str, Optional[float]]]) -> list[dict]:
    """The price and each level, highest first, with % from the price and the bar length on a
    +-LADDER_SCALE_PCT scale (1.0 = the edge; beyond the scale is flagged so the page draws it dashed)."""
    rows = [{"key": "spot", "price": round(s, 2), "pct": 0.0, "bar": 0.0, "beyond": False}]
    for key, price in named:
        if price is None:
            continue
        pct = _pct(price, s)
        rows.append({"key": key, "price": price, "pct": pct, "bar": round(min(1.0, abs(pct) / LADDER_SCALE_PCT), 3),
                     "beyond": abs(pct) > LADDER_SCALE_PCT})
    return sorted(rows, key=lambda r: -r["price"])


def nearest(s: float, rows: list[dict]) -> dict:
    """The closest level above and below the price."""
    up = [r for r in rows if r["key"] != "spot" and r["price"] > s]
    down = [r for r in rows if r["key"] != "spot" and r["price"] <= s]
    pick = lambda rs: min(rs, key=lambda r: abs(r["price"] - s)) if rs else None  # noqa: E731
    return {"above": pick(up), "below": pick(down)}


def compose(symbol: str, near: list[dict], week: Optional[dict], s: Optional[float], today: dt.date,
            as_of: Optional[dt.datetime], now: dt.datetime) -> dict:
    """Everything the key-levels card shows, from chains already fetched. Pure: no network."""
    base = {"symbol": symbol, "spot": round(s, 2) if s else None, "scale_pct": LADDER_SCALE_PCT, "estimated": True,
            "freshness": freshness.same_day(SOURCE, as_of if s and near else None, now)}
    if not s or not near:
        return {**base, "error": "No option chain for %s right now." % symbol}
    g = gex.levels(near[:GEX_EXPIRIES], s, today)
    ok = not g.get("error")
    call_wall, put_wall, flip = (g.get("call_wall"), g.get("put_wall"), g.get("flip")) if ok else (None, None, None)
    pain = gex.max_pain(near[0])
    em = indicators.expected_move(week, s) if week else None
    week_day = _expiry_day((week or {}).get("expiry"))
    rows = ladder(s, [("call_wall", call_wall), ("put_wall", put_wall), ("flip", flip), ("max_pain", pain)])
    return {**base,
            "regime": g.get("regime") if ok else None,
            "flip": flip,
            "to_flip": {"usd": round(flip - s, 2), "pct": _pct(flip, s)} if flip else None,
            "call_wall": call_wall, "put_wall": put_wall,
            "corridor": gex.corridor(s, call_wall, put_wall),
            "max_pain": {"price": pain, "expiry": (_expiry_day(near[0].get("expiry")) or today).isoformat()} if pain else None,
            "expected_move": {**em, "days": (week_day - today).days, "expiry": week_day.isoformat()} if em and week_day else None,
            "ladder": rows, "nearest": nearest(s, rows),
            "read": g.get("read") if ok else []}


def build(symbol: str, now: dt.datetime, fetch: Fetch = optchain.chain) -> dict:
    """Read the chains (nearest two expirations plus the one about a week out) and compose the card."""
    today = now.date()
    try:
        first = fetch(symbol)
    except optchain.ChainError as e:
        log.warning("levels: %s: %s", symbol, e)
        return compose(symbol, [], None, None, today, None, now)
    s = (first.get("quote") or {}).get("regularMarketPrice")
    exps = first.get("expirations") or []
    near = [first]
    for e in exps[1:GEX_EXPIRIES]:
        try:
            near.append(fetch(symbol, e))
        except optchain.ChainError as err:
            log.info("levels: %s %s: %s", symbol, e, err)
    wk = week_expiry(exps, today)
    week = next((c for c in near if c.get("expiry") == wk), None)
    if wk and week is None:
        try:
            week = fetch(symbol, wk)
        except optchain.ChainError as err:
            log.info("levels: %s week chain: %s", symbol, err)
    return compose(symbol, near, week, float(s) if s else None, today, now, now)


def _path(day: str):
    return STORE / ("%s.json" % day)


def get(symbol: str, now: Optional[dt.datetime] = None, refresh: bool = False, fetch: Fetch = optchain.chain) -> dict:
    """Today's saved levels for symbol, worked out now if there are none yet (or refresh=True)."""
    symbol = symbol.strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        return {"symbol": symbol[:12], "error": "Not a ticker."}
    now = now or clock.now_ny()
    day = now.date().isoformat()
    with _lock:
        saved = read_json(_path(day)) or {}
    if not refresh and symbol in saved and not saved[symbol].get("error"):
        return {**saved[symbol], "freshness": freshness.same_day(
            SOURCE, dt.datetime.fromisoformat(saved[symbol]["freshness"]["as_of"]), now)}
    out = build(symbol, now, fetch)
    with _lock:
        saved = read_json(_path(day)) or {}
        write_json(_path(day), {**saved, symbol: out})
        _prune(now.date())
    return out


def _prune(today: dt.date) -> None:
    if not STORE.exists():
        return
    cutoff = (today - dt.timedelta(days=DAYS_KEPT)).isoformat()
    for f in STORE.glob("*.json"):
        if f.stem < cutoff:
            f.unlink(missing_ok=True)


def morning(now: dt.datetime, symbols: tuple = INDEXES) -> list[str]:
    """The 9:00 job: work out the index levels for the day. Returns the symbols that failed."""
    return [s for s in symbols if get(s, now, refresh=True).get("error")]
