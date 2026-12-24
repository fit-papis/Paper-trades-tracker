"""The stock-side reads behind a play, from 5-minute bars. Pure functions plus a short bars cache.

See docs/plays-research.md for how these were chosen:
    chart     the last COMPLETED 5-minute close vs session VWAP and vs the session open: both on the
              play's side = supportive, split = mixed. The "open" is the first 5-minute bar's average price
              (rule first_bar), not its first print, so an opening spike doesn't decide the day; "strict" keeps
              the first print and "vwap" uses VWAP alone ("chart_rule" in settings)
    trigger   a completed 5-minute close beyond the first 15-minute opening range (9:30-9:45) after the alert
              confirms; a later close back inside the range invalidates
    market    SPY and QQQ on the play's side of their VWAP; the "lean" adds net option premium on SPY/QQQ
              (call buys - call sells - put buys + put sells) over the last 30 minutes when you track their flow
    strength  % move from today's open: stock minus SPY, on the play's side for the last two completed bars
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Optional

from tracker import bars, clock, flow

log = logging.getLogger("tracker.plays")
NY = clock.NY
OPEN_MIN, OR_END_MIN = 9 * 60 + 30, 9 * 60 + 45
BAR_S = 300
BARS_TTL_S = 30
LEAN_WINDOW_S = 30 * 60
_cache: dict = {}


def _minute(t: str) -> int:
    return int(t[11:13]) * 60 + int(t[14:16])


def _start(r: dict) -> float:
    return dt.datetime.fromisoformat(r["t"]).timestamp()


def session(symbol: str) -> list[dict]:
    """Today's regular-session 5-minute bars (cached 30s), or [] when Yahoo can't be read."""
    hit = _cache.get(symbol)
    if hit and time.time() - hit[0] < BARS_TTL_S:
        return hit[1]
    try:
        rows = [r for r in bars.session_5m(symbol) if _minute(r["t"]) >= OPEN_MIN]
    except bars.BarsError as e:
        log.warning("plays: bars for %s: %s", symbol, e)
        rows = hit[1] if hit else []
    _cache[symbol] = (time.time(), rows)
    return rows


def done(rows: list[dict], now_ts: float) -> list[dict]:
    """Only bars that have finished (the one still forming would flicker the reads)."""
    return [r for r in rows if _start(r) + BAR_S <= now_ts]


def vwap(rows: list[dict]) -> Optional[float]:
    if not rows:
        return None
    vol = sum(r["volume"] for r in rows)
    typical = [(r["high"] + r["low"] + r["close"]) / 3 for r in rows]
    if not vol:
        return round(sum(typical) / len(rows), 4)
    return round(sum(t * r["volume"] for t, r in zip(typical, rows)) / vol, 4)


def opening_range(rows: list[dict]) -> Optional[dict]:
    first = [r for r in rows if _minute(r["t"]) < OR_END_MIN]
    if len(first) < 3:
        return None
    return {"high": max(r["high"] for r in first), "low": min(r["low"] for r in first)}


def _side(x: Optional[float], up: bool) -> Optional[bool]:
    return None if x is None else (x > 0 if up else x < 0)


CHART_RULES = ("first_bar", "vwap", "strict")
CHART_RULE = "first_bar"


def session_open(rows: list[dict], rule: str = CHART_RULE) -> Optional[float]:
    """The 'open' the chart read compares with. strict: the first print (an opening spike can decide the day);
    first_bar: the 9:30-9:35 bar's average price (high + low + close) / 3; vwap: none (VWAP alone)."""
    if not rows or rule == "vwap":
        return None
    first = rows[0]
    return first["open"] if rule == "strict" else round((first["high"] + first["low"] + first["close"]) / 3, 4)


def chart(kind: str, rows: list[dict], rule: str = CHART_RULE) -> dict:
    """{"ok": True/False/None, "word": supportive|mixed|against, "vwap", "open", "close", "rule"}: the last
    completed close vs session VWAP and vs the session open (see session_open)."""
    if not rows:
        return {"ok": None, "word": "no bars", "rule": rule}
    up, last, vw = kind == "call", rows[-1]["close"], vwap(rows)
    op = session_open(rows, rule)
    a = _side(last - vw, up)
    b = a if op is None else _side(last - op, up)
    word = "supportive" if a and b else "against" if a is False and b is False else "mixed"
    return {"ok": a and b, "word": word, "vwap": vw, "open": op, "close": last, "rule": rule,
            "bar_at": rows[-1]["t"][11:16] if isinstance(rows[-1].get("t"), str) else None}


def charts(kind: str, rows: list[dict]) -> dict:
    """The chart read under every rule, so the edge report can compare them on the same plays."""
    return {rule: chart(kind, rows, rule)["word"] for rule in CHART_RULES}


def trigger(kind: str, rows: list[dict], after_ts: float) -> dict:
    """Confirmation after the alert, then invalidation on a close back inside the range. rows: completed bars."""
    rng = opening_range(rows)
    word = "above" if kind == "call" else "below"
    if not rng:
        return {"text": "Close %s the 15-minute opening range" % word, "level": None, "state": "waiting"}
    up = kind == "call"
    level = rng["high"] if up else rng["low"]
    text = "Close %s 15-minute opening range ($%.2f)" % (word, level)
    beyond = (lambda c: c > level) if up else (lambda c: c < level)
    after = [r for r in rows if _start(r) + BAR_S > after_ts]
    hit = next((i for i, r in enumerate(after) if beyond(r["close"])), None)
    if hit is None:
        return {"text": text, "level": level, "state": "pending"}
    back = next((r for r in after[hit + 1:] if not beyond(r["close"])), None)
    out = {"text": text, "level": level, "state": "confirmed", "at": after[hit]["t"][11:16]}
    return {**out, "state": "invalidated", "lost_at": back["t"][11:16]} if back else out


def from_open_pct(rows: list[dict]) -> list[float]:
    """% from today's open at each completed bar's close."""
    if not rows or not rows[0]["open"]:
        return []
    op = rows[0]["open"]
    return [(r["close"] / op - 1) * 100 for r in rows]


def strength(kind: str, stock: list[dict], spy: list[dict]) -> dict:
    """Stock vs SPY from the open, on the play's side for the last two completed bars."""
    a, b = from_open_pct(stock), from_open_pct(spy)
    n = min(len(a), len(b))
    if n < 2:
        return {"ok": None, "gap": None}
    gaps = [a[i] - b[i] for i in range(n - 2, n)]
    up = kind == "call"
    return {"ok": all(_side(g, up) for g in gaps), "gap": round(gaps[-1], 2)}


def net_premium(symbol: str, day: str, since_ts: float) -> Optional[float]:
    """Call buys - call sells - put buys + put sells on a tracked ticker since a moment, from the flow files."""
    folder = flow.FLOW_DIR / day
    files = sorted(folder.glob(symbol + "-*.jsonl")) if folder.exists() else []
    if not files:
        return None
    total = 0.0
    for f in files:
        for t in flow.read_ticks(f):
            h, m, s = (int(x) for x in (t["t"] + ":00")[:8].split(":"))
            when = dt.datetime.fromisoformat(day).replace(hour=h, minute=m, second=s, tzinfo=NY).timestamp()
            if when < since_ts:
                continue
            for k, (buy, sell) in t["d"].items():
                total += (buy - sell) if k[0] == "C" else (sell - buy)
    return total


def market(kind: str, idx: dict, net: Optional[float]) -> dict:
    """idx: {"SPY": completed bars, "QQQ": ...}. ok = both on the play's side of VWAP.
    lean: calls / puts / mixed from VWAP, firmed (or split) by the index net premium when known.
    tide: with / counter / neutral for this play."""
    up = kind == "call"
    sides = {}
    for sym, rows in idx.items():
        vw = vwap(rows)
        sides[sym] = None if not rows or vw is None else rows[-1]["close"] > vw
    known = [v for v in sides.values() if v is not None]
    vw_lean = "calls" if known and all(known) else "puts" if known and not any(known) else "mixed"
    prem_lean = None if net is None else "calls" if net > 0 else "puts" if net < 0 else "mixed"
    lean = vw_lean if prem_lean in (None, vw_lean) else "mixed"
    mine = "calls" if up else "puts"
    tide = "with" if lean == mine else "neutral" if lean == "mixed" else "counter"
    ok = None if not known else all((v if up else not v) for v in known)
    return {"ok": ok, "lean": lean, "tide": tide, "above_vwap": sides, "net_premium": net}


def snapshot(symbol: str, kind: str, now_ts: float, day: str, rule: str = CHART_RULE) -> dict:
    """All four stock-side reads for one play at one moment (network: bars for the stock, SPY and QQQ)."""
    rows, spy, qqq = (done(session(s), now_ts) for s in (symbol, "SPY", "QQQ"))
    nets = [n for n in (net_premium(s, day, now_ts - LEAN_WINDOW_S) for s in ("SPY", "QQQ")) if n is not None]
    rng = opening_range(rows)
    return {"chart": chart(kind, rows, rule), "charts": charts(kind, rows), "market": market(kind, {"SPY": spy, "QQQ": qqq}, sum(nets) if nets else None),
            "strength": strength(kind, rows, spy), "range": rng, "price": rows[-1]["close"] if rows else None,
            "trigger": trigger(kind, rows, now_ts - BAR_S)}
