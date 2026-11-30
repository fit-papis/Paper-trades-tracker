"""The Friday review and the P&L calendar: the week's best and worst trades, the rules you broke, the skips that
cost you and one thing to repeat; and each day's P&L with your running total and its drawdowns. From your journal.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Optional

from tracker import insights, journal

CHASE_LIMIT_PCT = 1.0
MIN_SLICE_TRADES = 2


def week_of(day: dt.date) -> tuple[str, str]:
    """Monday and Friday of the week holding `day` (a weekend day belongs to the week just ended)."""
    monday = day - dt.timedelta(days=day.weekday())
    return monday.isoformat(), (monday + dt.timedelta(days=4)).isoformat()


def daily_pnl(trades: list[dict]) -> list[dict]:
    """[{"date", "pnl", "trades", "total", "drawdown"}] oldest first: each day's P&L, the running total and how
    far that total sits under its best so far."""
    by_day: dict = defaultdict(list)
    for t in trades:
        p = insights._pnl(t)
        if p is not None and t.get("date"):
            by_day[t["date"]].append(p)
    out, total, peak = [], 0.0, 0.0
    for day in sorted(by_day):
        pnl = sum(by_day[day])
        total += pnl
        peak = max(peak, total)
        out.append({"date": day, "pnl": round(pnl, 2), "trades": len(by_day[day]), "total": round(total, 2),
                    "drawdown": round(total - peak, 2)})
    return out


def _entry_min(t: dict) -> Optional[int]:
    return journal.parse_hhmm(t.get("entry_time"))


def rules_broken(trades: list[dict], cfg: dict) -> list[dict]:
    """Each broken rule once per trade: entered too early or late, chased, let the stop slip, graded C, or one
    trade too many that day."""
    start = journal.parse_hhmm(cfg.get("no_entries_before") or "10:00")
    end = journal.parse_hhmm(cfg.get("no_entries_after") or "15:30")
    max_day = int(cfg.get("max_trades_per_day") or 3)
    out, seen = [], defaultdict(int)
    for t in sorted(trades, key=lambda t: (t.get("date") or "", _entry_min(t) or 0)):
        seen[t.get("date")] += 1
        m, tag = _entry_min(t), "%s %s %s" % (t.get("date"), t.get("entry_time") or "", t.get("symbol"))
        if m is not None and start is not None and m < start:
            out.append({"trade": tag, "rule": "entered before %s" % cfg.get("no_entries_before", "10:00")})
        if m is not None and end is not None and m > end:
            out.append({"trade": tag, "rule": "entered after %s" % cfg.get("no_entries_after", "15:30")})
        chase = journal.chase_pct(t)
        if chase is not None and chase > CHASE_LIMIT_PCT:
            out.append({"trade": tag, "rule": "chased %.1f%% past the trigger" % chase})
        if journal.stop_slipped(t):
            out.append({"trade": tag, "rule": "sold well under the stop"})
        if str(t.get("grade") or "").upper() == "C":
            out.append({"trade": tag, "rule": "you graded it C"})
        if seen[t.get("date")] > max_day:
            out.append({"trade": tag, "rule": "trade %d of the day (limit %d)" % (seen[t.get("date")], max_day)})
    return out


def _brief(t: dict) -> dict:
    return {"date": t.get("date"), "symbol": t.get("symbol"), "side": t.get("side"), "pnl": insights._pnl(t),
            "why": t.get("why") or t.get("note") or "", "grade": t.get("grade")}


def repeat_this(trades: list[dict]) -> str:
    """One thing to repeat: the best-paying slice with enough trades, else the best trade's reason."""
    b = insights.breakdown(trades)
    slices = [s for key in ("by_side", "by_time", "by_grade") for s in b.get(key, [])
              if s["closed"] >= MIN_SLICE_TRADES and (s["avg"] or 0) > 0 and s["slice"] != "not graded"]
    if slices:
        s = max(slices, key=lambda s: s["avg"])
        return "Your %s trades paid best: %d trades, average $%.0f. Do more of those." % (s["slice"], s["closed"], s["avg"])
    wins = [t for t in trades if (insights._pnl(t) or 0) > 0]
    if wins:
        best = max(wins, key=lambda t: insights._pnl(t))
        why = best.get("why") or best.get("note")
        return "Your best trade was %s on %s%s. Look for that again." % (
            best.get("symbol"), best.get("date"), ": " + why if why else "")
    return "No winning trade this week. Next week: fewer trades, only your A setups."


def week_review(trades: list[dict], skips: list[dict], cfg: dict, today: dt.date) -> dict:
    mon, fri = week_of(today)
    week = [t for t in trades if mon <= str(t.get("date") or "") <= fri]
    closed = [t for t in week if insights._pnl(t) is not None]
    ranked = sorted(closed, key=lambda t: insights._pnl(t))
    cost = [s for s in skips if mon <= s.get("date", "") <= fri and s.get("outcome")
            and s["outcome"]["verdict"].startswith("it ran your way")]
    return {"from": mon, "to": fri, "summary": insights._summary(week),
            "best": [_brief(t) for t in ranked[::-1][:2] if insights._pnl(t) > 0],
            "worst": [_brief(t) for t in ranked[:2] if insights._pnl(t) < 0],
            "rules_broken": rules_broken(week, cfg), "costly_skips": cost[:5],
            "days": [d for d in daily_pnl(trades) if mon <= d["date"] <= fri],
            "repeat": repeat_this(week) if week else "No trades this week."}
