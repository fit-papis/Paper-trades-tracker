"""One opening-range chart's data for the workspace desk: today's (or the last session's) regular-hours 5-minute
candles, the opening range, the running VWAP, the chase limit, the previous close and the day's key levels.

Information only. Missing pieces stay None so the page can say "unavailable".
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Callable, Optional

from tracker import bars, clock, events, freshness, keylevels
from tracker.leanline import _session_day, day_bars
from tracker.signals import BAR_MIN, bar_min, opening_range, vwap_series

log = logging.getLogger(__name__)

SOURCE = "Yahoo 5-minute bars (delayed)"
STALE_S = 10 * 60


def prev_close(rows: list[dict], day: str) -> Optional[float]:
    """The last regular-hours close before `day`."""
    earlier = sorted({r["t"][:10] for r in rows if r["t"][:10] < day})
    if not earlier:
        return None
    last_day = day_bars(rows, earlier[-1])
    return round(last_day[-1]["close"], 2) if last_day else None


def compose(symbol: str, rows: list[dict], day: str, live: bool, or_minutes: int, chase_pct: float,
            levels: dict, now: dt.datetime) -> dict:
    """Pure: everything one chart draws, from bar rows already read."""
    session = day_bars(rows, day)
    if live:
        now_min = now.hour * 60 + now.minute
        session = [r for r in session if bar_min(r) < now_min]       # the forming bar is kept: it's drawn hollow
    rng = opening_range(session, or_minutes)
    vw = vwap_series(session) if session else []
    candles = [[r["t"], round(r["open"], 2), round(r["high"], 2), round(r["low"], 2), round(r["close"], 2),
                int(r.get("volume") or 0)] for r in session]
    last = session[-1] if session else None
    as_of = None
    if last:
        end = bar_min(last) + BAR_MIN
        as_of = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(end // 60, end % 60), clock.NY)
        if live:
            as_of = min(as_of, now)
    h, m = events.close_time(day).split(":")
    shut = not live or now.hour * 60 + now.minute >= int(h) * 60 + int(m)
    stamp = freshness.stamp(SOURCE, as_of, now, STALE_S, delayed=True,
                            reason=freshness.CLOSED_REASON if shut else None)
    if not live and as_of:
        stamp = {**stamp, "state": freshness.STALE, "reason": freshness.CLOSED_REASON}
    lv = levels if levels and not levels.get("error") else {}
    return {"symbol": symbol, "day": day, "live": live, "or_minutes": or_minutes, "close": events.close_time(day),
            "candles": candles,
            "vwap": [round(v, 2) for v in vw], "range": rng,
            "chase_limit": round(rng["high"] * (1 + chase_pct / 100), 2) if rng else None,
            "chase_limit_put": round(rng["low"] * (1 - chase_pct / 100), 2) if rng else None,
            "prev_close": prev_close(rows, day),
            "levels": {"flip": lv.get("flip"), "call_wall": lv.get("call_wall"), "put_wall": lv.get("put_wall"),
                       "max_pain": (lv.get("max_pain") or {}).get("price")},
            "levels_state": (lv.get("freshness") or {}).get("state", freshness.UNAVAILABLE),
            "freshness": stamp}


def page(symbol: str, or_minutes: int, chase_pct: float, now: Optional[dt.datetime] = None,
         load: Callable = bars.intraday, get_levels: Callable = keylevels.get) -> dict:
    now = now or clock.now_ny()
    symbol = symbol.strip().upper()
    if not bars.valid(symbol):
        return {"symbol": symbol[:12], "error": "Not a ticker."}
    try:
        rows = load(symbol, now.date().isoformat())
    except bars.BarsError as e:
        log.warning("orb: %s: %s", symbol, e)
        return {"symbol": symbol, "error": "Couldn't read %s's bars right now." % symbol,
                "freshness": freshness.stamp(SOURCE, None, now, 0, delayed=True)}
    day = _session_day(now, rows)
    if not day:
        return {"symbol": symbol, "error": "No bars for %s yet." % symbol, "freshness": freshness.stamp(SOURCE, None, now, 0, delayed=True)}
    try:
        lv = get_levels(symbol, now)
    except Exception as e:  # noqa: BLE001 - levels are extra; the chart still draws without them
        log.info("orb: %s levels: %r", symbol, e)
        lv = {}
    return compose(symbol, rows, day, day == now.date().isoformat(), or_minutes, chase_pct, lv, now)
