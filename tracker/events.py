"""Market-moving days: Fed decisions, CPI, jobs reports, early closes and holidays (New York time).

Dates come from the official calendars (checked 2026-11-30):
  Fed:  federalreserve.gov FOMC calendar + the 2026-11-12 revised 2027 schedule (Oct 26-27, 2027 is a
        strategy-only meeting with no rate decision; the December 2027 meeting moved to Nov 16-17)
  CPI and jobs: bls.gov release schedules
  Early closes and holidays: NYSE 2026-2028 holiday calendar
Add or fix a date without touching code: trader/events.json, a list of {"date", "time", "kind", "label"}.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from tracker.clock import NY
from tracker.skills import TRADER, read_json

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
KINDS = ("fed", "cpi", "jobs", "early_close", "holiday")
EARLY_CLOSE_TIME = "13:00"
EARLY_FLAT_BY = "12:55"
UPCOMING_DAYS = 7

_FED = ["2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15",
        "2027-11-17"]
_CPI = ["2026-12-10", "2027-01-13", "2027-02-11", "2027-03-10", "2027-04-13", "2027-05-12", "2027-06-10",
        "2027-07-14", "2027-08-11", "2027-09-14", "2027-10-14", "2027-11-10", "2027-12-10"]
_JOBS = ["2026-12-04", "2027-01-08", "2027-02-05", "2027-03-05", "2027-04-02", "2027-05-07", "2027-06-04",
         "2027-07-02", "2027-08-06", "2027-09-03", "2027-10-08", "2027-11-05", "2027-12-03"]
_EARLY = ["2026-12-24", "2027-11-26"]
_HOLIDAYS = {"2026-12-25": "Christmas", "2027-01-01": "New Year's Day", "2027-01-18": "Martin Luther King Jr. Day",
             "2027-02-15": "Washington's Birthday", "2027-03-26": "Good Friday", "2027-05-31": "Memorial Day",
             "2027-06-18": "Juneteenth (observed)", "2027-07-05": "Independence Day (observed)",
             "2027-09-06": "Labor Day", "2027-11-25": "Thanksgiving", "2027-12-24": "Christmas (observed)"}

BUILT_IN = sorted(
    [{"date": d, "time": "14:00", "kind": "fed", "label": "Fed rate decision 2:00 PM (press conference 2:30)"} for d in _FED]
    + [{"date": d, "time": "08:30", "kind": "cpi", "label": "CPI inflation report 8:30 AM"} for d in _CPI]
    + [{"date": d, "time": "08:30", "kind": "jobs", "label": "Jobs report 8:30 AM"} for d in _JOBS]
    + [{"date": d, "time": EARLY_CLOSE_TIME, "kind": "early_close", "label": "Early close: market shuts at 1:00 PM"}
       for d in _EARLY]
    + [{"date": d, "time": "00:00", "kind": "holiday", "label": "Market closed: %s" % name} for d, name in _HOLIDAYS.items()],
    key=lambda e: (e["date"], e["time"]))

WHY = {"fed": "Big swings around 2:00 PM; options IV drops right after.",
       "cpi": "The open can gap and whip; wait for the opening range.",
       "jobs": "The open can gap and whip; wait for the opening range.",
       "early_close": "Flat by 12:55, not 3:55.",
       "holiday": "No trading today."}


def _valid(e: object) -> Optional[dict]:
    """One of your own events from trader/events.json, or None if it doesn't look right."""
    if not isinstance(e, dict):
        return None
    d, t, k, label = e.get("date"), str(e.get("time") or "09:30"), e.get("kind"), str(e.get("label") or "")[:80]
    if not (isinstance(d, str) and DATE_RE.fullmatch(d) and TIME_RE.fullmatch(t) and k in KINDS and label):
        return None
    try:
        dt.date.fromisoformat(d)
    except ValueError:
        return None
    return {"date": d, "time": t.zfill(5), "kind": k, "label": label}


def all_events(extra: Optional[list] = None) -> list[dict]:
    """Built-in dates plus yours (trader/events.json); yours win on the same date and kind."""
    mine = extra if extra is not None else (read_json(TRADER / "events.json") or [])
    own = [v for v in (_valid(e) for e in (mine if isinstance(mine, list) else [])) if v]
    keys = {(e["date"], e["kind"]) for e in own}
    return sorted([e for e in BUILT_IN if (e["date"], e["kind"]) not in keys] + own, key=lambda e: (e["date"], e["time"]))


def on_day(day: str, events: Optional[list] = None) -> list[dict]:
    return [{**e, "why": WHY[e["kind"]]} for e in (events if events is not None else all_events()) if e["date"] == day]


def upcoming(day: str, days: int = UPCOMING_DAYS, events: Optional[list] = None) -> list[dict]:
    """Events from `day` through the next `days` days, soonest first."""
    start = dt.date.fromisoformat(day)
    end = (start + dt.timedelta(days=days)).isoformat()
    return [{**e, "why": WHY[e["kind"]], "in_days": (dt.date.fromisoformat(e["date"]) - start).days}
            for e in (events if events is not None else all_events()) if day <= e["date"] <= end]


def closed_all_day(day: str, events: Optional[list] = None) -> bool:
    return any(e["kind"] == "holiday" for e in on_day(day, events))


def close_time(day: str, events: Optional[list] = None) -> str:
    """When the market shuts that day: 13:00 on an early close, else 16:00."""
    return EARLY_CLOSE_TIME if any(e["kind"] == "early_close" for e in on_day(day, events)) else "16:00"


SESSION_OPEN_MIN = 9 * 60 + 30


def session_bounds(day: str, events: Optional[list] = None) -> Optional[tuple[int, int]]:
    """(open, close) minute of the regular session that day; None on a weekend or market holiday."""
    if dt.date.fromisoformat(day).weekday() >= 5 or closed_all_day(day, events):
        return None
    h, m = close_time(day, events).split(":")
    return SESSION_OPEN_MIN, int(h) * 60 + int(m)


def tradable_points(points: list, events: Optional[list] = None) -> list:
    """The [[epoch_s, price], ...] points stamped inside a regular session (9:30 up to the close, 1:00 PM on an
    early-close day; none on weekends or holidays). Quotes outside it aren't prices anyone could trade at."""
    if not points:
        return []
    evs = events if events is not None else _cached_events()
    out = []
    span: tuple = (None, None, None)       # (day start epoch, day end epoch, (open_s, close_s) or None)
    for pt in points:
        e = float(pt[0])
        if not (span[0] is not None and span[0] <= e < span[1]):
            t = dt.datetime.fromtimestamp(e, NY)
            start = dt.datetime.combine(t.date(), dt.time(), NY)
            b = session_bounds(t.date().isoformat(), evs)
            day0 = start.timestamp()
            span = (day0, (start + dt.timedelta(days=1)).timestamp(),
                    (day0 + b[0] * 60, day0 + b[1] * 60) if b else None)
        if span[2] and span[2][0] <= e < span[2][1]:
            out.append(pt)
    return out


_EVENTS_CACHE: dict = {}


def _cached_events() -> list[dict]:
    """all_events(), re-read only when trader/events.json changes (paths are scored thousands of times a page)."""
    f = TRADER / "events.json"
    try:
        stamp = f.stat().st_mtime_ns
    except OSError:
        stamp = None
    hit = _EVENTS_CACHE.get("v")
    if hit and hit[0] == (str(f), stamp):
        return hit[1]
    evs = all_events()
    _EVENTS_CACHE["v"] = ((str(f), stamp), evs)
    return evs


def tradable(when: dt.datetime, events: Optional[list] = None) -> bool:
    """Is this moment inside a regular session?"""
    return bool(tradable_points([[when.timestamp(), 1]], events))


def flat_by(day: str, usual: str, events: Optional[list] = None) -> str:
    """Your flat-by time, pulled in to 12:55 on an early-close day."""
    return min(usual, EARLY_FLAT_BY) if close_time(day, events) == EARLY_CLOSE_TIME else usual
