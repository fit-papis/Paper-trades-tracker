"""What kind of day it is, for the Live Desk's chips: the 15-minute trend (does the bigger chart agree with the
5-minute signal?) and trend day or chop day (first-hour range against recent days, and how often price crosses
VWAP). Pure functions over 5-minute bars. Information only: neither changes a BUY or SELL signal.
"""
from __future__ import annotations

from typing import Optional

from tracker.signals import vwap_series

OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60
FIRST_HOUR_END = OPEN_MIN + 60
TREND_BARS = 20                 # the 15-minute average's length
TREND_RANGE, CHOP_RANGE = 1.2, 0.8
TREND_CROSSES, CHOP_CROSSES = 3, 6


def _minute(r: dict) -> int:
    return int(r["t"][11:13]) * 60 + int(r["t"][14:16])


def _session(rows: list[dict]) -> list[dict]:
    return [r for r in rows if OPEN_MIN <= _minute(r) < CLOSE_MIN]


def bars_15m(rows: list[dict], now_min: Optional[int] = None, today: str = "") -> list[dict]:
    """5-minute bars rolled into 15-minute ones (regular hours). Today's bar still forming is left out."""
    out: dict = {}
    for r in _session(rows):
        m = _minute(r)
        start = OPEN_MIN + (m - OPEN_MIN) // 15 * 15
        if r["date"] == today and now_min is not None and start + 15 > now_min:
            continue
        key = (r["date"], start)
        b = out.get(key)
        out[key] = {"date": r["date"], "min": start, "open": r["open"], "high": r["high"], "low": r["low"],
                    "close": r["close"]} if b is None else {**b, "high": max(b["high"], r["high"]),
                                                            "low": min(b["low"], r["low"]), "close": r["close"]}
    return [out[k] for k in sorted(out)]


def trend_15m(rows: list[dict], now_min: Optional[int] = None, today: str = "") -> Optional[dict]:
    """{"side": "up"|"down", "close", "avg"}: the last finished 15-minute close against its 20-bar average."""
    bars = bars_15m(rows, now_min, today)
    if len(bars) < TREND_BARS:
        return None
    avg = sum(b["close"] for b in bars[-TREND_BARS:]) / TREND_BARS
    last = bars[-1]["close"]
    return {"side": "up" if last >= avg else "down", "close": round(last, 2), "avg": round(avg, 2)}


def _first_hour_range(day_rows: list[dict]) -> Optional[float]:
    first = [r for r in day_rows if OPEN_MIN <= _minute(r) < FIRST_HOUR_END]
    return max(r["high"] for r in first) - min(r["low"] for r in first) if first else None


def vwap_crosses(day_rows: list[dict]) -> int:
    """How many times the 5-minute close switched sides of VWAP today."""
    bars = _session(day_rows)
    sides = [1 if b["close"] >= v else -1 for b, v in zip(bars, vwap_series(bars))]
    return sum(1 for a, b in zip(sides, sides[1:]) if a != b)


def day_type(rows: list[dict], today: str, now_min: int) -> Optional[dict]:
    """{"type": "trend"|"chop"|"normal", "range_x", "crosses", "days"} once the first hour is done."""
    if now_min < FIRST_HOUR_END:
        return None
    mine = [r for r in rows if r["date"] == today]
    rng = _first_hour_range(mine)
    past = [x for x in (_first_hour_range([r for r in rows if r["date"] == d])
                        for d in sorted({r["date"] for r in rows if r["date"] < today})) if x]
    if not rng or not past:
        return None
    ratio = round(rng / (sum(past) / len(past)), 2)
    crosses = vwap_crosses([r for r in mine if _minute(r) + 5 <= now_min])
    kind = ("trend" if ratio >= TREND_RANGE and crosses <= TREND_CROSSES else
            "chop" if ratio < CHOP_RANGE or crosses >= CHOP_CROSSES else "normal")
    return {"type": kind, "range_x": ratio, "crosses": crosses, "days": len(past)}
