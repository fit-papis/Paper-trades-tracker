"""The calendar block: a strip of the next five trading days with event counts, today's (or a chosen day's)
releases with Released / Upcoming and impact, the next release with a countdown, and earnings on the board.

Pure over the event list (events.all_events) and the earnings rows (newsfeed.earnings). Information only.
The calendar has no prior or consensus values: the tracker keeps release dates and times, not their numbers.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from tracker import clock, events

STRIP_DAYS = 5
SHOWN_KINDS = events.RELEASE_KINDS + ("early_close",)


def _at(e: dict) -> dt.datetime:
    h, m = (int(x) for x in e["time"].split(":"))
    d = dt.date.fromisoformat(e["date"])
    return dt.datetime(d.year, d.month, d.day, h, m, tzinfo=clock.NY)


def trading_days(start: dt.date, n: int = STRIP_DAYS) -> list[dt.date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5 and d.isoformat() not in events._HOLIDAYS:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def row(e: dict, now: dt.datetime) -> dict:
    at = _at(e)
    return {"date": e["date"], "time": e["time"], "kind": e["kind"], "label": e["label"],
            "impact": events.IMPACT.get(e["kind"], "low"), "why": events.WHY.get(e["kind"], ""),
            "status": "released" if at <= now else "upcoming",
            "in_min": int((at - now).total_seconds() // 60) if at > now else None}


def _earn(r: dict, day: dt.date) -> bool:
    return str(r.get("date") or "")[:10] == day.isoformat()


def page(now: dt.datetime, evts: list[dict], earnings: list[dict], board: Optional[set] = None) -> dict:
    days = trading_days(now.date())
    keep = [e for e in evts if e["kind"] in SHOWN_KINDS]
    earn = [r for r in earnings if board is None or r.get("symbol") in board]
    strip, by_day = [], {}
    for d in days:
        rows = [row(e, now) for e in keep if e["date"] == d.isoformat()]
        reports = [{"symbol": r["symbol"], "date": r["date"], "estimate": bool(r.get("estimate"))} for r in earn if _earn(r, d)]
        by_day[d.isoformat()] = {"releases": sorted(rows, key=lambda r: r["time"]), "earnings": reports}
        high = sum(1 for r in rows if r["impact"] == "high")
        strip.append({"date": d.isoformat(), "label": d.strftime("%a %d").replace(" 0", " "), "today": d == now.date(),
                      "events": len(rows), "high": high, "earnings": len(reports), "quiet": not rows and not reports})
    ahead = sorted((row(e, now) for e in keep if _at(e) > now), key=lambda r: (r["date"], r["time"]))
    return {"as_of": now.isoformat(timespec="minutes"), "strip": strip, "days": by_day,
            "next": ahead[0] if ahead else None, "board_only": board is not None,
            "note": "Dates and times only: the tracker doesn't keep prior or expected values."}
