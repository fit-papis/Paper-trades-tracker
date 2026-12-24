"""A short review after each closed trade: did you follow your plan (your A / B / C grade: yes / partly / no), what
went right, and what you would change. Checked here, saved with the trade, and summed by week for Results.
Old trades without a review stay valid; nothing here changes a trade's numbers.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Optional

MAX_TEXT = 200
FIELDS = ("went_right", "would_change")
PLAN_WORD = {"A": "yes", "B": "partly", "C": "no"}      # the grade read as "Followed my plan?"
WEEKS_SHOWN = 8


def _text(v: object, name: str) -> str:
    """One line of plain text: whitespace folded, control characters dropped, at most MAX_TEXT characters."""
    if v is None:
        return ""
    if not isinstance(v, (str, int, float)):
        raise ValueError("%s must be text" % name)
    text = " ".join("".join(ch for ch in str(v) if ch.isprintable() or ch.isspace()).split())
    if len(text) > MAX_TEXT:
        raise ValueError("keep %s under %d characters" % (name.replace("_", " "), MAX_TEXT))
    return text


def clean(p: Optional[dict]) -> dict:
    """The review's text answers from a form or CSV row, checked; only the ones filled in. Raises ValueError."""
    p = p if isinstance(p, dict) else {}
    out = {k: _text(p.get(k), {"went_right": "what went right", "would_change": "what you would change"}[k])
           for k in FIELDS}
    return {k: v for k, v in out.items() if v}


def answers(t: dict) -> dict:
    """The review fields of a saved trade, for display (empty strings when not answered)."""
    return {k: t.get(k) or "" for k in FIELDS}


def reviewed(t: dict) -> bool:
    return bool(t.get("grade") or any(t.get(k) for k in FIELDS))


def _monday(day: str) -> Optional[str]:
    try:
        d = dt.date.fromisoformat(str(day)[:10])
    except ValueError:
        return None
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def weekly(rows: list[dict], weeks: int = WEEKS_SHOWN) -> list[dict]:
    """Closed trades by week (Monday-started), newest first: how many you reviewed, the share graded A (followed
    your plan) of those you graded, and the P&L of trades that followed the plan against the rest you graded."""
    groups: dict = defaultdict(list)
    for r in rows:
        week = _monday(r.get("date") or "")
        if week and r.get("status", "closed") == "closed" and r.get("pnl") is not None:
            groups[week].append(r)
    out = []
    for week in sorted(groups, reverse=True)[:weeks]:
        g = groups[week]
        graded = [r for r in g if r.get("grade") in PLAN_WORD]
        yes = [r for r in graded if r["grade"] == "A"]
        rest = [r for r in graded if r["grade"] != "A"]
        out.append({"week": week, "closed": len(g), "reviewed": sum(1 for r in g if reviewed(r)), "graded": len(graded),
                    "followed": len(yes), "followed_pct": round(len(yes) / len(graded) * 100) if graded else None,
                    "pnl_followed": round(sum(r["pnl"] for r in yes), 2) if yes else None,
                    "pnl_not": round(sum(r["pnl"] for r in rest), 2) if rest else None})
    return out
