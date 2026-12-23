"""Where a number came from, when, and whether it can still be trusted: fresh, stale or unavailable.

Every module that shows market data attaches one of these, so the page can say "unavailable" (never 0) when a
source is down and "stale" when the last good read is too old. A stamp also says how old the number is (age_s),
when it turns stale (stale_after_s), how it arrived (via: rest or stream), whether the source itself runs behind
(delayed), and in plain words why it isn't fresh (reason).

Ages go out of date in cached payloads, so the server calls served() on the way out: it works the age and the
state out again for the moment of the request. Pure functions: callers pass the reason (for example Yahoo's
back-off), this module reads nothing.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Optional

FRESH, STALE, UNAVAILABLE = "fresh", "stale", "unavailable"

# How long a number stays fresh while the market is open
QUOTE_STALE_S = 75          # a stock or index quote
FLOW_STALE_S = 5 * 60       # an options-flow read
SECTOR_STALE_S = 15 * 60    # a sector read

CLOSED_REASON = "Market closed: last session shown."
NO_DATA_REASON = "No data from the source right now."


def _age_words(age_s: float) -> str:
    if age_s < 90:
        return "%d s" % age_s
    if age_s < 90 * 60:
        return "%d min" % round(age_s / 60)
    if age_s < 36 * 3600:
        return "%d h" % round(age_s / 3600)
    return "%d days" % round(age_s / 86400)


def default_reason(state: str, age_s: Optional[float]) -> Optional[str]:
    if state == UNAVAILABLE:
        return NO_DATA_REASON
    if state == STALE and age_s is not None:
        return "Last value is %s old." % _age_words(age_s)
    return None


def _finite(v: Optional[float]) -> Optional[int]:
    return int(v) if v is not None and math.isfinite(v) else None


def stamp(source: str, as_of: Optional[dt.datetime], now: dt.datetime, stale_after_s: Optional[float], via: str = "rest",
          delayed: Optional[bool] = None, reason: Optional[str] = None) -> dict:
    """{"source", "as_of" (ISO, New York time), "state", "age_s", "stale_after_s", "via", "delayed", "reason"}.
    No as_of means the source gave nothing."""
    after = _finite(stale_after_s)
    if as_of is None:
        state, age = UNAVAILABLE, None
    else:
        age = max(0, int((now - as_of).total_seconds()))
        state = STALE if stale_after_s is not None and age > stale_after_s else FRESH
    return {"source": source, "as_of": as_of.isoformat(timespec="seconds") if as_of else None, "state": state,
            "age_s": age, "stale_after_s": after, "via": via, "delayed": delayed,
            "reason": reason if reason and state != FRESH else default_reason(state, age)}


def same_day(source: str, as_of: Optional[dt.datetime], now: dt.datetime, delayed: Optional[bool] = None) -> dict:
    """For once-a-day numbers (open interest updates overnight): fresh only on the day they were worked out."""
    if as_of is None:
        return stamp(source, None, now, 0, delayed=delayed)
    base = stamp(source, as_of, now, float("inf"), delayed=delayed)
    state = FRESH if as_of.date() == now.date() else STALE
    return {**base, "state": state, "reason": default_reason(state, base["age_s"])}


def refresh(st: Optional[dict], now: dt.datetime, reason: Optional[str] = None) -> Optional[dict]:
    """The same stamp seen at `now`: age again, and fresh turns stale once past stale_after_s. Old saved stamps
    (source / as_of / state only) load with the new fields filled in and their state kept."""
    if not isinstance(st, dict):
        return None
    try:
        as_of = dt.datetime.fromisoformat(st["as_of"]) if st.get("as_of") else None
    except (TypeError, ValueError):
        as_of = None
    age = max(0, int((now - as_of).total_seconds())) if as_of else None
    state = st.get("state") or (UNAVAILABLE if as_of is None else FRESH)
    after = st.get("stale_after_s")
    if state == FRESH and age is not None and isinstance(after, (int, float)) and age > after:
        state = STALE
    keep = st.get("reason") if st.get("state") == state else None
    why = reason if reason and state != FRESH else keep or default_reason(state, age)
    return {**st, "state": state, "age_s": age, "stale_after_s": after, "via": st.get("via") or "rest",
            "delayed": st.get("delayed"), "reason": why}


def served(payload: dict, now: dt.datetime, pushback: Optional[str] = None) -> dict:
    """A copy of the payload with every top-level *freshness stamp refreshed for `now`. `pushback` (Yahoo asked us
    to slow down) becomes the reason on any stamp that isn't fresh."""
    if not isinstance(payload, dict):
        return payload
    return {k: (refresh(v, now, pushback) if k.endswith("freshness") and isinstance(v, dict) else v)
            for k, v in payload.items()}


def section(have: int, of: int, pending: bool = False, reason: Optional[str] = None) -> dict:
    """Coverage of one part of a composite page: observed (all of it), partial, pending (not due yet) or
    unavailable, with the counts."""
    if of and have >= of or not of:
        state = "observed"
    elif have:
        state = "partial"
    else:
        state = "pending" if pending else "unavailable"
    return {"state": state, "have": have, "of": of, "reason": reason}
