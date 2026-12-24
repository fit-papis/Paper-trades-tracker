"""Dealer positioning: estimated gamma exposure (GEX) from open interest on free Yahoo chains.

The usual public estimate: dealers are short the calls and long the puts customers trade the most, so
call gamma counts positive and put gamma negative. Positive total GEX = dealers sell rips and buy dips
(calmer, pinned moves); negative = they chase the move (faster, wider swings).
  call wall  strike with the most call GEX: price tends to stall under it
  put wall   strike with the most put GEX: price tends to find support over it
  flip       the price where total GEX changes sign
Open interest updates once a day and the dealer side is assumed, so this is an estimate. Info only.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Optional

MULTIPLIER = 100
YEAR_DAYS = 365.0
MIN_T = 0.5 / YEAR_DAYS      # expiring today still has hours left
MIN_IV = 0.01
FLIP_RANGE = 0.12            # look for the flip within +-12% of the price
FLIP_STEPS = 96
NEAR_STRIKES = 0.25          # ignore strikes more than 25% away: no gamma left there


def gamma(s: float, k: float, t: float, iv: float) -> float:
    """Black-Scholes gamma per share (same for calls and puts)."""
    if s <= 0 or k <= 0 or t <= 0 or iv <= 0:
        return 0.0
    d1 = (math.log(s / k) + iv * iv / 2 * t) / (iv * math.sqrt(t))
    return math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi) / (s * iv * math.sqrt(t))


def _rows(chains: list[dict], s: float, today: dt.date,
          iv_band: Optional[tuple] = None) -> list[tuple[float, float, float, float, int]]:
    """(strike, years, iv, open interest, +1 call / -1 put) for every usable contract. iv_band (lo, hi): leave out
    contracts whose quoted IV is outside it (Yahoo's IV is noisy away from the money) instead of flooring it."""
    out = []
    for ch in chains:
        exp = ch.get("expiry")
        if not exp:
            continue
        days = (dt.datetime.fromtimestamp(exp, dt.timezone.utc).date() - today).days
        t = max(MIN_T, days / YEAR_DAYS)
        for sign, side in ((1, "calls"), (-1, "puts")):
            for c in ch.get(side) or []:
                k, oi = float(c.get("strike") or 0), int(c.get("openInterest") or 0)
                if k <= 0 or oi <= 0 or abs(k / s - 1) > NEAR_STRIKES:
                    continue
                if iv_band and not iv_band[0] <= float(c.get("impliedVolatility") or 0) <= iv_band[1]:
                    continue
                out.append((k, t, max(MIN_IV, float(c.get("impliedVolatility") or 0)), oi, sign))
    return out


def _total(rows: list, s: float) -> float:
    """Dollars of stock dealers trade for a 1% move, at price s."""
    return sum(sign * gamma(s, k, t, iv) * oi * MULTIPLIER * s * s * 0.01 for k, t, iv, oi, sign in rows)


def flip_level(rows: list, s: float) -> Optional[float]:
    """The price nearest s where total GEX changes sign, or None if it doesn't within FLIP_RANGE."""
    lo = s * (1 - FLIP_RANGE)
    grid = [lo + i * (2 * FLIP_RANGE * s) / FLIP_STEPS for i in range(FLIP_STEPS + 1)]
    vals = [_total(rows, p) for p in grid]
    crossings = []
    for a, b, va, vb in zip(grid, grid[1:], vals, vals[1:]):
        if va == 0 or (va < 0) != (vb < 0):
            crossings.append(a + (b - a) * (abs(va) / (abs(va) + abs(vb)) if va != vb else 0))
    return round(min(crossings, key=lambda p: abs(p - s)), 2) if crossings else None


def levels(chains: list[dict], s: float, today: dt.date, iv_band: Optional[tuple] = None) -> dict:
    """Walls, flip and the sign of total GEX for the chains given. Each contract counts by its gamma x open
    interest, so adding expirations weights them by open interest without any extra factor."""
    rows = _rows(chains, s, today, iv_band)
    if not rows:
        return {"price": s, "error": "No open interest near the price in these chains."}
    by_strike: dict = {}
    for k, t, iv, oi, sign in rows:
        g = gamma(s, k, t, iv) * oi * MULTIPLIER * s * s * 0.01
        cur = by_strike.get(k, {"strike": k, "call": 0.0, "put": 0.0})
        side = "call" if sign > 0 else "put"
        by_strike[k] = {**cur, side: cur[side] + g}
    strikes = sorted(by_strike.values(), key=lambda r: r["strike"])
    total = _total(rows, s)
    call_wall = max(strikes, key=lambda r: r["call"])
    put_wall = max(strikes, key=lambda r: r["put"])
    flip = flip_level(rows, s)
    regime = "positive" if total >= 0 else "negative"
    return {
        "price": round(s, 2), "total_usd": round(total), "regime": regime,
        "call_wall": call_wall["strike"] if call_wall["call"] > 0 else None,
        "put_wall": put_wall["strike"] if put_wall["put"] > 0 else None,
        "flip": flip,
        "strikes": [{"strike": r["strike"], "net": round(r["call"] - r["put"])} for r in strikes
                    if abs(r["strike"] / s - 1) <= 0.08],
        "read": read(s, regime, call_wall["strike"], put_wall["strike"], flip),
    }


def read(s: float, regime: str, call_wall: float, put_wall: float, flip: Optional[float]) -> list[str]:
    lines = [("Positive gamma: dealers lean against the move. Expect chop and pins; breakouts fade more often."
              if regime == "positive" else
              "Negative gamma: dealers chase the move. Expect faster, bigger swings both ways; keep size small.")]
    if call_wall and call_wall > s:
        lines.append("Call wall $%g is %.1f%% above: a call breakout has to get through it." % (call_wall, (call_wall / s - 1) * 100))
    if put_wall and put_wall < s:
        lines.append("Put wall $%g is %.1f%% below: support until it breaks." % (put_wall, (1 - put_wall / s) * 100))
    if flip:
        lines.append("Gamma flip near $%.2f: %s it, moves get %s." % (flip, "below" if s >= flip else "above",
                                                                       "faster" if s >= flip else "calmer"))
    return lines


def wall_in_the_way(g: dict, kind: str, target: Optional[float]) -> Optional[str]:
    """A wall between the price and the trade's target, as a warning; None if the path is clear."""
    if not g or g.get("error") or not target:
        return None
    s = g["price"]
    if kind == "call" and g.get("call_wall") and s < g["call_wall"] < target:
        return "Call wall $%g sits between the price and your target $%.2f" % (g["call_wall"], target)
    if kind == "put" and g.get("put_wall") and target < g["put_wall"] < s:
        return "Put wall $%g sits between the price and your target $%.2f" % (g["put_wall"], target)
    return None


def max_pain(chain: dict) -> Optional[float]:
    """The strike where the options of one expiry would pay their holders the least at expiry (open interest
    only, so an end-of-day estimate). None when the chain has no open interest."""
    legs = [(float(c.get("strike") or 0), int(c.get("openInterest") or 0), side)
            for side in ("calls", "puts") for c in chain.get(side) or []]
    legs = [(k, oi, side) for k, oi, side in legs if k > 0 and oi > 0]
    if not legs:
        return None

    def payout(x: float) -> float:
        return sum(oi * MULTIPLIER * (max(0.0, x - k) if side == "calls" else max(0.0, k - x)) for k, oi, side in legs)

    return min(sorted({k for k, _, _ in legs}), key=payout)


def corridor(s: float, call_wall: Optional[float], put_wall: Optional[float]) -> Optional[dict]:
    """The put wall to call wall span: its width in $ and % of the price, and where the price sits in it."""
    if not s or call_wall is None or put_wall is None:
        return None
    lo, hi = min(call_wall, put_wall), max(call_wall, put_wall)
    status = "above call wall" if s > call_wall else "below put wall" if s < put_wall else "inside"
    return {"low": lo, "high": hi, "width": round(hi - lo, 2), "width_pct": round((hi - lo) / s * 100, 2),
            "status": status}
