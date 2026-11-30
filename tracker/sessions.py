"""Which part of the trading day it is, and the setup each part uses.

  open    9:30-10:30   5-min opening-range breakout: a 5-min close above the FIRST 5-minute bar's high
  midday 10:30-15:00   30-min opening-range breakout (the original setup)
  power  15:00-close   power hour: a 5-min close above the day's high set before 15:00

Pure functions over completed 5-minute bars ({t, open, high, low, close, volume}); no network here.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

OPEN_MIN = 9 * 60 + 30
OPEN_HOUR_END = 10 * 60 + 30
POWER_START = 15 * 60
POWER_LOOKBACK_MIN = 30      # the power-hour stop sits under the last 30 minutes before 15:00
GAP_PCT = 2.0                # an open this far from yesterday's close is a gap worth naming
MIN_STOP_GAP_PCT = 0.2       # a stop must sit at least this far under the trigger

INFO = {
    "open": {"label": "Opening hour", "span": "9:30-10:30", "setup": "5-minute opening-range breakout",
             "trigger": "first 5-min bar's high",
             "notes": ["The first bars swing hardest: wide spreads and fake breakouts. Use limit orders.",
                       "Trigger: a 5-min close above the first 5-min bar's high, above VWAP. Stop: the middle of that bar."]},
    "midday": {"label": "Midday", "span": "10:30-15:00", "setup": "30-minute opening-range breakout",
               "trigger": "range high",
               "notes": ["Trigger: a 5-min close above the first 30 minutes' high, above VWAP. Stop: the middle of the range."]},
    "power": {"label": "Power hour", "span": "15:00-15:30 entries, out by flat-by",
              "setup": "power-hour breakout above the day's high", "trigger": "day's high before 15:00",
              "notes": ["Trend days often push to new highs after 15:00; reversals into the close are common too.",
                        "Trigger: a 5-min close above the day's high set before 15:00, above VWAP. "
                        "Stop: the tighter of VWAP and the 14:30-15:00 low.",
                        "Less time to work: you must be out by flat-by, so check the replay odds before you size it."]},
}


def bar_min(row: dict) -> int:
    t = dt.datetime.fromisoformat(row["t"])
    return t.hour * 60 + t.minute


def session_at(minute: int) -> str:
    if minute < OPEN_HOUR_END:
        return "open"
    return "power" if minute >= POWER_START else "midday"


def or_minutes(session: str, tcfg: dict) -> int:
    """The opening range this session trades: 5 minutes in the opening hour, else the usual 30."""
    return int(tcfg.get("open_or_minutes", 5)) if session == "open" else int(tcfg.get("or_minutes", 30))


def power_levels(bars: list[dict], vwaps: list[float]) -> Optional[dict]:
    """{"level", "stop"} from the bars before 15:00, or None before there's a full morning."""
    before = [(b, v) for b, v in zip(bars, vwaps) if bar_min(b) < POWER_START]
    if not before or bar_min(before[-1][0]) + 5 < POWER_START:
        return None
    level = round(max(b["high"] for b, _ in before), 2)
    late = [b for b, _ in before if bar_min(b) >= POWER_START - POWER_LOOKBACK_MIN]
    floor = round(min(b["low"] for b in late), 2)
    vwap = before[-1][1]
    ceiling = level * (1 - MIN_STOP_GAP_PCT / 100)
    stop = vwap if floor < vwap < ceiling else floor
    if stop >= ceiling:
        return None
    return {"level": level, "stop": round(stop, 2), "stop_why": "VWAP" if stop == vwap else "the 14:30-15:00 low"}


def open_context(bars: list[dict], prev_close: Optional[float]) -> list[str]:
    """Plain lines about the open: the gap, and whether price is holding above the opening price."""
    if not bars:
        return []
    first, last = bars[0], bars[-1]
    lines = []
    if prev_close:
        gap = (first["open"] - prev_close) / prev_close * 100
        if gap >= GAP_PCT:
            held = last["close"] >= first["open"]
            lines.append("Gapped up %.1f%% (open $%.2f vs yesterday's $%.2f close). %s"
                         % (gap, first["open"], prev_close,
                            "Holding above the open: gap-and-go so far." if held
                            else "Now below the open: gaps that lose the open often fade further."))
        elif gap <= -GAP_PCT:
            lines.append("Gapped down %.1f%% (open $%.2f vs $%.2f). Longs fight the tape until it reclaims the open "
                         "and VWAP; puts fit a breakdown better." % (-gap, first["open"], prev_close))
        else:
            lines.append("Opened %+.1f%% from yesterday's close: no real gap." % gap)
    lines.append("First 5-min bar: high $%.2f, low $%.2f." % (first["high"], first["low"]))
    return lines


def describe(session: str, bars: list[dict], vwaps: list[float], prev_close: Optional[float]) -> dict:
    """The session's label, setup and notes, with today's context added."""
    info = INFO[session]
    notes = list(info["notes"])
    if session == "open":
        notes = open_context(bars, prev_close) + notes
    elif session == "power":
        pw = power_levels(bars, vwaps)
        if pw:
            notes.insert(0, "Day's high before 15:00: $%.2f. Stop $%.2f (%s)." % (pw["level"], pw["stop"], pw["stop_why"]))
    return {"session": session, **{k: info[k] for k in ("label", "span", "setup")}, "notes": notes}
