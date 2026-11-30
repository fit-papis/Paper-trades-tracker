"""Strike chooser: for the same signal, three contracts side by side (delta about 0.35, 0.50 and 0.65) with what
one costs, how many fit your max cost and max loss at the % stop, and what a 1% stock move does to each.
Pure math over one option chain. Information only.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from tracker import options

TARGET_DELTAS = (0.35, 0.50, 0.65)
MAX_DELTA_MISS = 0.12        # no contract within this of a target: that column is left out
MOVE_PCT = 1.0
MULTIPLIER = 100


def _row(c: dict, s: float, t: float, kind: str) -> Optional[dict]:
    mid, live = options._quote(c)
    k = c.get("strike")
    if not mid or not k or mid < 0.05:
        return None
    iv = options.implied_vol(mid, s, float(k), t, kind) or (c.get("impliedVolatility") or 0)
    if not iv:
        return None
    d = options.delta(s, float(k), t, iv, kind)
    bid, ask = c.get("bid") or 0, c.get("ask") or 0
    return {"contract": c.get("contractSymbol"), "strike": float(k), "mid": round(mid, 2), "delta": round(d, 2),
            "iv": round(iv * 100, 1), "live": live,
            "spread_pct": round((ask - bid) / mid * 100, 1) if live else None,
            "oi": int(c.get("openInterest") or 0)}


def _sized(r: dict, s: float, max_order: float, max_loss: float, stop_pct: float) -> dict:
    each = r["mid"] * MULTIPLIER
    by_cash = int((max_order + 0.005) // each) if each else 0
    by_loss = int((max_loss + 0.005) // (each * stop_pct / 100)) if max_loss else by_cash
    n = max(0, min(by_cash, by_loss))
    move_each = abs(r["delta"]) * s * MOVE_PCT / 100 * MULTIPLIER    # straight-line, before decay
    return {**r, "cost_each": round(each, 2), "qty": n, "cost": round(n * each, 2),
            "risk": round(n * each * stop_pct / 100, 2), "move_each": round(move_each, 2),
            "move_total": round(n * move_each, 2), "move_pct": round(move_each / each * 100, 1) if each else None}


def compare(chain: dict, kind: str, now: dt.datetime, max_order: float, max_loss: float,
            stop_pct: float) -> dict:
    """{"spot", "expiry", "rows": [... one per target delta ...]} for the chain's expiry."""
    if kind not in ("call", "put"):
        raise ValueError("kind must be call or put")
    s = float((chain.get("quote") or {}).get("regularMarketPrice") or 0)
    if not s:
        raise ValueError("no stock price in the chain")
    exp = options.expiry_date(chain["expiry"])
    t = options.years_left(exp, now)
    rows = [r for r in (_row(c, s, t, kind) for c in chain.get(kind + "s") or []) if r]
    picked, out = set(), []
    for target in TARGET_DELTAS:
        best = min(rows, key=lambda r: abs(abs(r["delta"]) - target), default=None)
        if not best or abs(abs(best["delta"]) - target) > MAX_DELTA_MISS or best["contract"] in picked:
            continue
        picked.add(best["contract"])
        out.append({"target": target, **_sized(best, s, max_order, max_loss, stop_pct)})
    return {"spot": round(s, 2), "expiry": exp.isoformat(), "kind": kind, "rows": out, "move_pct": MOVE_PCT}
