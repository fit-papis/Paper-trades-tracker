"""Context tags for a trade card: is there room to the nearest wall, is the stock already stretched past its
expected 1-day move, does the trade go against the index lean, does the contract expire today.

Pure functions over numbers the app already has. Tags are information only: they never change a BUY, SELL or
verdict. Options flow is deliberately not used here (flow stays information-only, on its own page).
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Optional

ROOM_EM_SHARE = 0.5     # ROOM TIGHT when the wall is closer than half of the expected 1-day move


def _tag(tag: str, tone: str, why: str) -> dict:
    return {"tag": tag, "tone": tone, "why": why}


def one_day_move(em: Optional[dict], expiry: Optional[dt.date], today: dt.date) -> Optional[float]:
    """The expected 1-day move in $, from the straddle on the nearest expiry, scaled by the square root of time."""
    if not em or not em.get("move") or expiry is None:
        return None
    days = max(1, (expiry - today).days)
    return round(em["move"] / math.sqrt(days), 2)


def room_tight(kind: str, spot: Optional[float], call_wall: Optional[float], put_wall: Optional[float],
               move1d: Optional[float]) -> Optional[dict]:
    """The nearest wall in the trade's direction is closer than ROOM_EM_SHARE of a normal day's move."""
    if not spot or not move1d:
        return None
    wall = call_wall if kind == "call" else put_wall
    if wall is None or (kind == "call" and wall <= spot) or (kind == "put" and wall >= spot):
        return None
    dist = abs(wall - spot)
    if dist >= ROOM_EM_SHARE * move1d:
        return None
    name = "Call wall" if kind == "call" else "Put wall"
    return _tag("ROOM TIGHT", "warn", "%s $%g is $%.2f away, under half of a normal day's move ($%.2f): the stock may "
                "stall there before your first sell." % (name, wall, dist, move1d))


def stretched(spot: Optional[float], prev_close: Optional[float], move1d: Optional[float]) -> Optional[dict]:
    """The stock is already outside its expected 1-day band (previous close +- the 1-day move)."""
    if not spot or not prev_close or not move1d:
        return None
    hi, lo = prev_close + move1d, prev_close - move1d
    if lo <= spot <= hi:
        return None
    return _tag("STRETCHED", "warn", "$%.2f is outside today's expected range $%.2f–$%.2f: much of the move may "
                "already be done." % (spot, lo, hi))


def inside_band(spot: Optional[float], prev_close: Optional[float], move1d: Optional[float]) -> Optional[dict]:
    """The stock is still inside its expected 1-day range: room left for the move."""
    if not spot or not prev_close or not move1d or not prev_close - move1d <= spot <= prev_close + move1d:
        return None
    used = abs(spot - prev_close) / move1d * 100
    return _tag("INSIDE EM", "good", "$%.2f has used %.0f%% of today's expected move ($%.2f)." % (spot, used, move1d))


def with_lean(kind: str, lean: dict) -> Optional[dict]:
    side = (lean or {}).get("lean")
    if (kind == "call" and side == "calls") or (kind == "put" and side == "puts"):
        return _tag("WITH LEAN", "good", "Same side as the index lean (%s)." % lean.get("rule", "").rstrip("."))
    return None


def _side(sig: Optional[dict]) -> Optional[str]:
    """up / down / mixed for one index from its signal row; None before the opening range is set."""
    rng, px, vw = (sig or {}).get("range") or {}, (sig or {}).get("price"), (sig or {}).get("vwap")
    hi, lo = rng.get("high"), rng.get("low")
    if px is None or vw is None or hi is None or lo is None:
        return None
    if px > vw and px > hi:
        return "up"
    if px < vw and px < lo:
        return "down"
    return "mixed"


# The lean rules, in order. Each read names the rule that fired.
RULES = {
    "R1": ("calls", "full", None, "SPY and QQQ both above VWAP and their range high."),
    "R2": ("calls", "half", None, "One index above VWAP and its range high, the other in between."),
    "R3": ("puts", "full", None, "SPY and QQQ both below VWAP and their range low."),
    "R4": ("puts", "half", None, "One index below VWAP and its range low, the other in between."),
    "R5": ("neither", None, "sit_aside", "SPY and QQQ point opposite ways."),
    "R6": ("neither", None, None, "Both in between: no clear side."),
}


def lean_from_sides(a: Optional[str], b: Optional[str]) -> dict:
    """The index lean from SPY's and QQQ's sides (up / down / mixed)."""
    if a is None or b is None:
        return {"lean": None, "weight": None, "posture": None, "rule_id": None,
                "rule": "Opening range not set yet for SPY or QQQ."}
    pair = {a, b}
    rid = ("R1" if pair == {"up"} else "R2" if pair == {"up", "mixed"} else "R3" if pair == {"down"}
           else "R4" if pair == {"down", "mixed"} else "R5" if pair == {"up", "down"} else "R6")
    lean, weight, posture, rule = RULES[rid]
    words = {"up": "above VWAP and its range high", "down": "below VWAP and its range low", "mixed": "in between"}
    if rid in ("R2", "R4", "R5"):
        rule = "SPY %s; QQQ %s." % (words[a], words[b])
    return {"lean": lean, "weight": weight, "posture": posture, "rule_id": rid, "rule": rule}


def index_lean(spy: Optional[dict], qqq: Optional[dict]) -> dict:
    """The lean right now from SPY's and QQQ's signal rows (rules R1-R6)."""
    return lean_from_sides(_side(spy), _side(qqq))


def counter_trend(kind: str, lean: dict) -> Optional[dict]:
    """The trade is on the other side from the index lean."""
    side = (lean or {}).get("lean")
    if (kind == "call" and side == "puts") or (kind == "put" and side == "calls"):
        return _tag("COUNTER-TREND", "warn", "The index lean is %s (%s)" % (side, lean.get("rule", "").rstrip(".")) + ".")
    return None


def exp_today(expiry_iso: Optional[str], today: dt.date) -> Optional[dict]:
    if expiry_iso and expiry_iso == today.isoformat():
        return _tag("EXP TODAY", "info", "This contract expires today: it loses value fast after midday.")
    return None


def badges(kind: str, spot: Optional[float], prev_close: Optional[float], walls: dict, move1d: Optional[float],
           lean: dict, expiry_iso: Optional[str], today: dt.date) -> list[dict]:
    """Every tag that applies, most important first."""
    found = [room_tight(kind, spot, (walls or {}).get("call_wall"), (walls or {}).get("put_wall"), move1d),
             stretched(spot, prev_close, move1d) or inside_band(spot, prev_close, move1d),
             counter_trend(kind, lean) or with_lean(kind, lean), exp_today(expiry_iso, today)]
    return [b for b in found if b]
