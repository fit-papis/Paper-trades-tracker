"""Setups tested: the opening-range breakout against a VWAP reclaim, over the last ~60 days of 5-minute bars,
with your option exits (stop −15%, half at +30%, a quarter more every +25%, then trail 15% from breakeven,
flat by 15:55). Pure functions; information only.

The option's % move is ESTIMATED as the stock's % move × a leverage factor (default 25×: roughly a 0.5-delta
weekly). Real options also lose value with time and spreads, so treat the numbers as a comparison of the two
setups, not a forecast.
"""
from __future__ import annotations

from typing import Callable, Optional

from tracker.signals import opening_range, vwap_series

OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60
DEFAULT_LEVERAGE = 25.0
OR_MIN = 30
ENTRY_FROM, ENTRY_UNTIL, FLAT_AT = 10 * 60, 15 * 60 + 30, 15 * 60 + 55
CHASE_PCT = 1.0
RECLAIM_BARS = 2          # closes on the wrong side of VWAP before the reclaim counts
STOP, HALF_AT, STEP, TRAIL = -15.0, 30.0, 25.0, 0.15
SETUPS = ("orb", "vwap")
NAMES = {"orb": "Opening-range breakout", "vwap": "VWAP reclaim"}
MIN_TRADES, CLEAR_EDGE_PCT = 30, 1.0   # below these, call it a tie


def _minute(b: dict) -> int:
    return int(b["t"][11:13]) * 60 + int(b["t"][14:16])


def _by_day(rows: list[dict]) -> dict:
    days: dict = {}
    for r in rows:
        if OPEN_MIN <= _minute(r) < CLOSE_MIN:
            days.setdefault(r["date"], []).append(r)
    return days


def _chased(price: float, level: float, side: str) -> bool:
    return abs(price / level - 1) * 100 > CHASE_PCT if side == "call" else abs(level / price - 1) * 100 > CHASE_PCT


def orb_entry(day: list[dict]) -> Optional[dict]:
    """First 5-minute close above the 30-min high (call) or below its low (put) from 10:00, within 1% of the level."""
    rng = opening_range(day, OR_MIN)
    if not rng:
        return None
    for i, b in enumerate(day):
        m = _minute(b)
        if m + 5 <= ENTRY_FROM or m + 5 > ENTRY_UNTIL:
            continue
        for side, hit, level in (("call", b["close"] > rng["high"], rng["high"]), ("put", b["close"] < rng["low"], rng["low"])):
            if hit:
                return None if _chased(b["close"], level, side) else {"i": i, "side": side, "price": b["close"]}
    return None


def vwap_entry(day: list[dict]) -> Optional[dict]:
    """From 10:00: after RECLAIM_BARS closes under VWAP, the first close back over it (call); the mirror for a put."""
    vw = vwap_series(day)
    under = over = 0
    for i, (b, v) in enumerate(zip(day, vw)):
        m = _minute(b)
        if m + 5 > ENTRY_FROM and m + 5 <= ENTRY_UNTIL:
            if b["close"] > v and under >= RECLAIM_BARS and not _chased(b["close"], v, "call"):
                return {"i": i, "side": "call", "price": b["close"]}
            if b["close"] < v and over >= RECLAIM_BARS and not _chased(b["close"], v, "put"):
                return {"i": i, "side": "put", "price": b["close"]}
        under, over = (under + 1, 0) if b["close"] < v else (0, over + 1) if b["close"] > v else (under, over)
    return None


def _opt_pct(price: float, entry: float, side: str, lev: float) -> float:
    move = (price / entry - 1) * 100
    return max(-100.0, (move if side == "call" else -move) * lev)


def simulate(day: list[dict], entry: dict, lev: float = DEFAULT_LEVERAGE) -> dict:
    """Walk the bars after entry with the exit ladder. Within a bar the stop is checked first (the cautious
    order). Returns {"pct": blended option % return, "exit": why the last piece closed}."""
    side, px = entry["side"], entry["price"]
    left, got, stop, peak, half, nxt, why = 1.0, 0.0, STOP, 0.0, False, HALF_AT + STEP, "15:55 close"
    for b in day[entry["i"] + 1:]:
        lo = _opt_pct(b["low"] if side == "call" else b["high"], px, side, lev)
        hi = _opt_pct(b["high"] if side == "call" else b["low"], px, side, lev)
        if lo <= stop:
            got, left, why = got + left * stop, 0.0, "trail" if half else "stop"
            break
        peak = max(peak, hi)
        if not half and hi >= HALF_AT:
            got, left, half = got + 0.5 * HALF_AT, 0.5, True
        while half and left > 0 and hi >= nxt:
            piece = min(0.25, left)
            got, left, nxt = got + piece * nxt, left - piece, nxt + STEP
        if left <= 0:
            why = "all sold at targets"
            break
        if half:
            stop = max(0.0, ((1 + peak / 100) * (1 - TRAIL) - 1) * 100)
        if _minute(b) + 5 >= FLAT_AT:
            break
    else:
        b = day[-1]
    if left > 0:
        got += left * _opt_pct(b["close"], px, side, lev)
    return {"pct": round(got, 1), "exit": why}


def _stats(trades: list[dict], order_usd: float) -> dict:
    n = len(trades)
    if not n:
        return {"trades": 0}
    wins = [t for t in trades if t["pct"] > 0]
    avg = sum(t["pct"] for t in trades) / n
    return {"trades": n, "win_rate": round(len(wins) / n * 100), "avg_pct": round(avg, 1),
            "best_pct": max(t["pct"] for t in trades), "worst_pct": min(t["pct"] for t in trades),
            "usd": round(sum(t["pct"] for t in trades) / 100 * order_usd, 2),
            "calls": sum(1 for t in trades if t["side"] == "call"), "puts": sum(1 for t in trades if t["side"] == "put")}


def run(symbols: list[str], fetch: Callable[[str], list[dict]], lev: float = DEFAULT_LEVERAGE,
        order_usd: float = 1000.0, skip_date: str = "") -> dict:
    """Both setups over every full day in the bars for each symbol (today, still trading, left out)."""
    finders = {"orb": orb_entry, "vwap": vwap_entry}
    trades: dict = {k: [] for k in SETUPS}
    days_seen, errors = set(), []
    for sym in symbols:
        try:
            rows = fetch(sym)
        except Exception as e:  # noqa: BLE001 - one bad ticker must not stop the rest
            errors.append("%s: %s" % (sym, str(e)[:80]))
            continue
        for date, day in sorted(_by_day(rows).items()):
            if date == skip_date or len(day) < 70:
                continue
            days_seen.add(date)
            for key, find in finders.items():
                e = find(day)
                if e:
                    trades[key].append({"symbol": sym, "date": date, "side": e["side"], **simulate(day, e, lev)})
    out = {k: {"name": NAMES[k], **_stats(trades[k], order_usd), "list": trades[k][-40:]} for k in SETUPS}
    return {"symbols": symbols, "days": len(days_seen), "leverage": lev, "order_usd": order_usd, "setups": out,
            "better": better(out), "errors": errors}


def better(out: dict) -> Optional[str]:
    """The setup that did clearly better: enough trades each and at least CLEAR_EDGE_PCT more on average."""
    a, b = (out[k] for k in SETUPS)
    if min(a["trades"], b["trades"]) < MIN_TRADES or abs(a["avg_pct"] - b["avg_pct"]) < CLEAR_EDGE_PCT:
        return None
    return SETUPS[0] if a["avg_pct"] > b["avg_pct"] else SETUPS[1]
