"""The trade-plan parts of a play's detail: the spread-and-chase check, the stock invalidation level and when it was
crossed, the chart read split into Support and Counterpoint, when the evidence was observed / received / written,
and the best bid beside the best trade. Pure functions; playscan stores the alert-time parts, playspage shows them.
Information only.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

WIDE_SPREAD_PCT = 10.0       # bid-ask spread above this share of the midpoint: "Wide spread"
INVALIDATION_WHY = {"call": "back under the day's average price (VWAP)", "put": "back over the day's average price (VWAP)"}


# ---- stored when the play posts

def evidence(r: dict, now: dt.datetime) -> dict:
    """The chart read's numbers and its three times: the bar it came from (observed), when the data arrived
    (received: this pass, Yahoo is about 15 minutes behind) and when the play was written."""
    ch = r.get("chart") or {}
    return {"vwap": ch.get("vwap"), "open": ch.get("open"), "close": ch.get("close"), "word": ch.get("word"),
            "rule": ch.get("rule"), "observed": ch.get("bar_at"), "received": now.strftime("%H:%M:%S"),
            "written": now.strftime("%H:%M:%S")}


def invalidation(kind: str, r: dict) -> Optional[dict]:
    vw = (r.get("chart") or {}).get("vwap")
    return {"level": round(vw, 2), "why": INVALIDATION_WHY[kind]} if vw else None


# ---- worked out when the detail opens

def spread_check(quote: Optional[dict], entry: float, live: bool) -> Optional[dict]:
    """{text, mid_text, cue}: for open plays, what buying now would cost against the alert's entry."""
    if not live:
        return None
    bid, ask = (quote or {}).get("bid") or 0, (quote or {}).get("ask") or 0
    if not ask:
        return {"text": "Live bid and ask are not available right now.", "mid_text": None, "cue": None}
    if bid <= 0:
        return {"text": "Bid $0.00 / Ask $%.2f" % ask, "mid_text": None,
                "cue": {"tag": "No bid", "tone": "bad", "text": "Nobody is bidding: you could not sell it back right now."}}
    mid = (bid + ask) / 2
    spread = (ask - bid) / mid * 100
    cue = {"tag": "Wide spread", "tone": "warn",
           "text": "The spread is %.0f%% of the price: a fill at the ask starts well behind." % spread} \
        if spread > WIDE_SPREAD_PCT else None
    vs = (mid / entry - 1) * 100 if entry else 0
    return {"text": "Bid $%.2f / Ask $%.2f (%.1f%% spread)" % (bid, ask, spread),
            "mid_text": "Mid $%.2f · %+.0f%% vs the $%.2f entry" % (mid, vs, entry), "cue": cue}


def _hm(t: str) -> str:
    return t[11:16]


def invalidation_state(inv: Optional[dict], kind: str, rows: list[dict], alert_hm: str,
                       price: Optional[float]) -> Optional[dict]:
    """{level, why, state: holding|crossed, crossed_at, away}: the first COMPLETED 5-minute close on the wrong side
    of the level after the alert. rows: today's completed 5-minute bars of the stock."""
    if not inv or not inv.get("level"):
        return None
    lvl, up = inv["level"], kind == "call"
    crossed = next((r for r in rows if _hm(r["t"]) >= alert_hm and ((r["close"] < lvl) if up else (r["close"] > lvl))), None)
    away = None
    if price:
        d = price - lvl if up else lvl - price
        away = {"usd": round(d, 2), "pct": round(d / price * 100, 1)}
    return {**inv, "state": "crossed" if crossed else "holding", "crossed_at": _hm(crossed["t"]) if crossed else None,
            "away": away}


def support_lines(ev: Optional[dict], kind: str) -> Optional[dict]:
    """The chart read as two lists: what backed the play and what argued against it."""
    if not ev or ev.get("close") is None:
        return None
    up, c = kind == "call", ev["close"]
    support, counter = [], []
    for name, lvl in (("estimated session VWAP", ev.get("vwap")), ("the session open", ev.get("open"))):
        if lvl is None:
            continue
        above = c > lvl
        line = "5-minute bar closed %s %s ($%.2f vs $%.2f)" % ("above" if above else "below", name, c, lvl)
        (support if above == up else counter).append(line)
    return {"support": support, "counterpoint": counter, "observed": ev.get("observed"),
            "received": ev.get("received"), "written": ev.get("written")}


def best_line(best: Optional[dict]) -> Optional[str]:
    """Best bid and best last trade are different numbers: show both."""
    if not best or not (best.get("bid") or best.get("trade")):
        return None
    parts = []
    if best.get("bid"):
        parts.append("Peak bid $%.2f%s" % (best["bid"], " at %s" % best["bid_at"] if best.get("bid_at") else ""))
    if best.get("trade"):
        parts.append("highest trade $%.2f%s" % (best["trade"], " at %s" % best["trade_at"] if best.get("trade_at") else ""))
    return " · ".join(parts)


def note_best(best: Optional[dict], quote: Optional[dict], hm: str, since_ts: float) -> Optional[dict]:
    """The running best bid and best last trade, from each live quote. A last trade from before the alert (Yahoo
    keeps the last print, even yesterday's) doesn't count."""
    if not quote:
        return best
    out = dict(best or {})
    bid = quote.get("bid") or 0
    last = (quote.get("lastPrice") or 0) if (quote.get("lastTradeDate") or 0) >= since_ts else 0
    if bid and bid > (out.get("bid") or 0):
        out = {**out, "bid": round(bid, 4), "bid_at": hm}
    if last and last > (out.get("trade") or 0):
        out = {**out, "trade": round(last, 4), "trade_at": hm}
    return out or None
