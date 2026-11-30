"""Idea inbox for trades seen on X/Twitter (or anywhere else).

An idea is not a trade. It is logged with the price when you saw it, then checked the same
way every other setup is: has the price already run (chasing), is there news, does the
chart actually trigger an entry. Nothing here reads X automatically: there is no free X API,
so ideas are typed or pasted in.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional

CHASE_LIMIT_PCT = 1.0
HANDLE_RE = re.compile(r"^@?[A-Za-z0-9_]{1,15}$")
TICKER_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")
MAX_NOTE_LEN = 500


def validate(handle: str, symbol: str, note: str) -> tuple[str, str, str]:
    h = handle.strip()
    s = symbol.strip().upper().lstrip("$")
    if not HANDLE_RE.match(h):
        raise ValueError("handle must look like @name (letters, digits, _; up to 15)")
    if not TICKER_RE.match(s):
        raise ValueError("symbol must be a US stock ticker like TSLA or BRK.B")
    return ("@" + h.lstrip("@")), s, note.strip()[:MAX_NOTE_LEN]


def new_idea(ideas: list[dict], handle: str, symbol: str, note: str, price: Optional[float],
             now: dt.datetime, extra: Optional[dict] = None) -> dict:
    """extra: fields parsed from the account's post (side, entry, stop, target, posted_at...)."""
    h, s, n = validate(handle, symbol, note)
    return {
        **(extra or {}),
        "id": "%s-%s-%d" % (now.strftime("%Y%m%d%H%M"), s, len(ideas) + 1),
        "at": now.isoformat(timespec="minutes"),
        "date": now.date().isoformat(),
        "handle": h,
        "symbol": s,
        "note": n,
        "price_seen": price,
        "status": "new",
        "checks": {},
    }


def moved_since(idea: dict, price_now: Optional[float]) -> Optional[float]:
    seen = idea.get("price_seen")
    if not seen or price_now is None:
        return None
    return round((price_now - seen) / seen * 100, 2)


def verdict(idea: dict, price_now: Optional[float], entry_status: Optional[str],
            news_moving: bool, chase_limit: float = CHASE_LIMIT_PCT) -> tuple[str, str]:
    """(status, reason) after a check. Statuses: chasing, triggered, waiting, expired, watch."""
    moved = moved_since(idea, price_now)
    if moved is not None and moved > chase_limit:
        return "chasing", "up %.2f%% since you saw it (limit %.1f%%): the move already happened" % (moved, chase_limit)
    if entry_status == "triggered":
        return "triggered", "the chart gave an entry: plan it with track.py plan %s" % idea["symbol"]
    if entry_status == "expired":
        return "expired", "no entry today; it stays an idea"
    if entry_status == "waiting":
        return "waiting", "no entry yet: wait for a bar to close above the opening range"
    reason = "logged; check again during the session"
    if news_moving:
        reason = "moving 3%+ on the day: read the news before anything else"
    return "watch", reason


def with_check(idea: dict, status: str, reason: str, price_now: Optional[float],
               now: dt.datetime) -> dict:
    """A new idea dict with this check recorded."""
    return {
        **idea,
        "status": status,
        "checks": {
            "at": now.isoformat(timespec="minutes"),
            "price_now": price_now,
            "moved_pct": moved_since(idea, price_now),
            "reason": reason,
        },
    }


def by_handle(ideas: list[dict]) -> list[dict]:
    """Per account: how many ideas, how many would have been chases, how many triggered."""
    out: dict = {}
    for i in ideas:
        row = out.setdefault(i["handle"], {"handle": i["handle"], "ideas": 0, "chasing": 0, "triggered": 0})
        row["ideas"] += 1
        row["chasing"] += i["status"] == "chasing"
        row["triggered"] += i["status"] in ("triggered", "traded")
    return sorted(out.values(), key=lambda r: -r["ideas"])
