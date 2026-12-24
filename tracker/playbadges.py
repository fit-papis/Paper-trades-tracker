"""Quote states and the one badge order every play card uses.

Quote states (plays; held options use the same words):
    waiting     no price since the alert yet
    no_quotes   no price at all: kept unknown, never shown as 0%
    paused      open, in market hours, but no fresh price for PAUSE_MIN: the numbers are the last good price
    live        prices coming in
    final       expired or closed: the numbers no longer change

BADGE_ORDER: lower shows first, so a stale quote or a loss cue is never hidden behind a green badge.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from tracker import events, plays

PAUSE_MIN = 10

QUOTE_TEXT = {
    "waiting": ("Waiting", "warn", "No price since the alert yet."),
    "no_quotes": ("No quotes", "bad", "No price for this contract: its result is unknown, not 0%."),
    "paused": ("Quote paused", "warn", "No fresh price for %d+ minutes: showing the last good one." % PAUSE_MIN),
    "final": ("Final", "muted", "Expired or closed: these numbers won't change."),
}

BADGE_ORDER = (
    "quote",                                     # waiting / no quotes / quote paused
    "invalidated", "post_peak_collapse", "near_zero", "deep_drawdown", "air_pocket", "drawdown", "stopped",
    "time_stop", "stall",
    "counter", "lean_against",
    "exp_today",
    "prime",
    "press",
    "swing_days",
    "style", "put", "alerts", "side", "conviction", "tags", "typed",
)
CUE_KEYS = {"Play invalidated": "invalidated", "Post-peak collapse": "post_peak_collapse", "Near zero": "near_zero",
            "Deep drawdown": "deep_drawdown", "Air-pocket watch": "air_pocket", "Drawdown watch": "drawdown",
            "Stopped": "stopped", "Time-stop watch": "time_stop", "Stall watch": "stall", "Press zone": "press"}


def quote_state(p: dict, o: dict, now: dt.datetime) -> str:
    day = now.date().isoformat()
    closed = now.strftime("%H:%M") >= events.close_time(day)
    if p.get("status") != "open" or p["expiry"] < day or (p["expiry"] == day and closed):
        return "final" if p.get("path") else "no_quotes"
    pts = [float(t) for t, px in events.tradable_points(p.get("path") or []) if px and float(t) >= float(p["alert_ts"])]
    if not p.get("path"):
        return "no_quotes"
    if not pts:
        return "waiting"
    if events.tradable(now) and now.timestamp() - pts[-1] > PAUSE_MIN * 60:
        return "paused"
    return "live"


def _b(key: str, text: str, tone: str = "", title: str = "") -> dict:
    return {"key": key, "text": text, "tone": tone, "title": title}


def ordered(badges: list[dict]) -> list[dict]:
    rank = {k: i for i, k in enumerate(BADGE_ORDER)}
    return sorted(badges, key=lambda b: rank.get(b["key"], len(BADGE_ORDER)))


def for_play(row: dict, quote: str, cue: Optional[dict], today: dt.date) -> list[dict]:
    """Every badge a play card shows, in BADGE_ORDER."""
    out = []
    if quote in QUOTE_TEXT and quote != "final":
        text, tone, title = QUOTE_TEXT[quote]
        out.append(_b("quote", text, tone, title))
    if cue and CUE_KEYS.get(cue["tag"]):
        out.append(_b(CUE_KEYS[cue["tag"]], cue["tag"], cue["tone"], cue["text"]))
    if row.get("tide") == "counter":
        out.append(_b("counter", "vs lean", "bad", "Against the market lean"))
    if row["expiry"] == today.isoformat() and quote != "final":
        out.append(_b("exp_today", "Expires today", "warn"))
    if row.get("prime"):
        out.append(_b("prime", "✦ Prime", "prime", "Flow, chart, market and strength all agreed at the alert"))
    if str(row.get("style", "")).startswith("Swing") and row.get("dte_now", 0) > 0 and row["date"] < today.isoformat():
        out.append(_b("swing_days", "Day %d" % ((today - dt.date.fromisoformat(row["date"])).days + 1), "",
                      "Days since the alert"))
    out.append(_b("style", row.get("style") or ""))
    if row["kind"] == "put":
        out.append(_b("put", "Put", "put"))
    n = row.get("alerts") or 0
    if n > 1:
        out.append(_b("alerts", "◎ %d alerts" % n, "hot" if n >= 3 else "",
                      "More flow on this ticker and side within 15 minutes (%s)" % ("high" if n >= 3 else "elevated")))
    if row.get("side"):
        out.append(_b("side", "%s-side" % row["side"], "side-%s" % row["side"], "Where the biggest burst traded"))
    if row.get("conviction"):
        c = int(row["conviction"])
        out.append(_b("conviction", "●" * c + "○" * (5 - c), "",
                      "Conviction: ask-side, opening, repeat or stack, past the range, with the lean"))
    if row.get("source") == "typed":
        out.append(_b("typed", "typed in"))
    return ordered(out)


def cue_for(o: dict, th: Optional[dict] = None) -> Optional[dict]:
    """The play's pace cue, if any (loss cues, early labels, stall, Stopped)."""
    m = plays.momentum(o, th)
    return m if m["tag"] in CUE_KEYS else None
