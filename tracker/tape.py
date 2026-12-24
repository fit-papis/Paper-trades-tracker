"""Tape state, Prime pauses, VIX tiers, the index list, and the lean's no-reversal cooldown.

    tape        normal / chop / macro window. Chop = the index lean flipped (calls, puts or neither changing) 2+
                times in 30 minutes, or 3+ times in the session. Macro window = inside a high-impact release's
                news window (playfilters.news).
    Prime pause Prime tags (never the plays themselves) pause in chop, in a macro window, and when VIX is 25+.
    VIX tiers   under 13 quiet · 13-20 normal · 20-25 elevated · 25+ volatile
    cooldown    after the lean takes a side, a move straight to the OTHER side shows Neither for one bar first.
                Only scored (enginescore "lean_cooldown"); the Desk lean is unchanged until it proves itself.
Information only.
"""

from __future__ import annotations

from typing import Optional

INDEX_PLAY_SYMBOLS = ("SPY", "QQQ", "IWM", "SPX", "SPXW", "XSP", "NDX", "NDXP", "RUT", "DIA")
CHOP_WINDOW_MIN = 30
CHOP_IN_WINDOW = 2
CHOP_IN_SESSION = 3
VIX_TIERS = ((13.0, "quiet"), (20.0, "normal"), (25.0, "elevated"), (None, "volatile"))
VIX_PAUSE = 25.0
COOLDOWN_RULE = "Standing aside first: the side changed too recently to reverse it now."


def is_index(symbol: str) -> bool:
    return symbol.upper() in INDEX_PLAY_SYMBOLS


def vix_tier(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    for edge, name in VIX_TIERS:
        if edge is None or value < edge:
            return name
    return VIX_TIERS[-1][1]


def flips(changes: list[dict], now_min: Optional[int] = None) -> list[int]:
    """Minutes at which the lean's side changed (the first reading of the day isn't a flip)."""
    out, last = [], None
    for c in changes:
        if now_min is not None and c["m"] > now_min:
            break
        side = c.get("lean") or "neither"
        if last is not None and side != last:
            out.append(c["m"])
        last = side
    return out


def state(changes: list[dict], now_min: int, news: Optional[str] = None) -> dict:
    """{"state": normal|chop|macro_window, "why", "flips_30m", "flips_session"}."""
    f = flips(changes, now_min)
    recent = [m for m in f if now_min - m <= CHOP_WINDOW_MIN]
    out = {"flips_30m": len(recent), "flips_session": len(f)}
    if news:
        return {**out, "state": "macro_window", "why": news}
    if len(recent) >= CHOP_IN_WINDOW or len(f) >= CHOP_IN_SESSION:
        why = ("the lean flipped %d times in the last 30 minutes" % len(recent) if len(recent) >= CHOP_IN_WINDOW
               else "the lean has flipped %d times today" % len(f))
        return {**out, "state": "chop", "why": why}
    return {**out, "state": "normal", "why": None}


def prime_pause(tape: Optional[dict], vix: Optional[float]) -> Optional[str]:
    """Why Prime is paused right now, or None."""
    if tape and tape.get("state") == "macro_window":
        return "Macro window"
    if tape and tape.get("state") == "chop":
        return "Chop"
    if vix is not None and vix >= VIX_PAUSE:
        return "Extreme vol"
    return None


def cooled(leans: list[dict]) -> list[dict]:
    """The lean bar by bar with the no-reversal cooldown: a straight calls <-> puts reversal shows Neither first.
    leans: lean dicts in time order (tradectx.lean_from_sides). Returns new dicts."""
    out, last = [], None
    for x in leans:
        side = x.get("lean")
        if last in ("calls", "puts") and side in ("calls", "puts") and side != last:
            out.append({**x, "lean": "neither", "weight": None, "posture": "sit_aside", "rule_id": "COOL",
                        "rule": COOLDOWN_RULE})
            last = "neither"
            continue
        out.append(x)
        last = side or last
    return out
