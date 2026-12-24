"""The journal on the new Desk: every trade in your journal (stock and option) plus option positions still open,
newest first, and removing a trade you typed in or imported by mistake. Fills synced from a broker and trades the
tracker recorded itself can't be removed here.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable, Optional

from tracker import clock, journal, tradeadd, tradereview, tradestats
from tracker.skills import read_json, write_json

HAND_ADDED = ("manual", "csv")
MAX_ROWS = 2000


def _row(t: dict, drawer: dict) -> dict:
    sells = t.get("sells") or []
    sold = sum(s.get("qty") or 0 for s in sells)
    exit_ = t.get("exit")
    if exit_ is None and sold:
        exit_ = round(sum(s["price"] * s["qty"] for s in sells) / sold, 2)
    pnl = tradestats.pnl(t) if sells else journal.pnl(t)
    tid = str(t.get("id") or "")
    pid = tid[5:] if tid.startswith("held-") else tid
    return {"id": tid, "date": t.get("date"), "time": t.get("entry_time") or str(t.get("opened") or "")[11:16],
            "symbol": t.get("symbol"), "label": t.get("label") or t.get("symbol"), "kind": t.get("kind") or "stock",
            "side": t.get("side"), "qty": t.get("qty_start") or t.get("qty"), "entry": t.get("entry"), "exit": exit_,
            "pnl": pnl, "grade": t.get("grade"), "why": t.get("why") or t.get("note") or "", **tradereview.answers(t),
            "source": t.get("source") or ("tracker" if tid.startswith("held-") else "other"),
            "status": "closed", "removable": t.get("source") in HAND_ADDED, "drawer": drawer.get(pid),
            **since(t.get("entry"), exit_, t.get("signal_entry"))}


def _pct(a, b) -> Optional[float]:
    try:
        return round((float(b) / float(a) - 1) * 100, 1) if a and b is not None else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def since(entry, exit_, signal_entry) -> dict:
    """% from your own entry ("since I took it") and, for a trade bought from a play, from the alert price."""
    return {"since_taken_pct": _pct(entry, exit_), "since_signal_pct": _pct(signal_entry, exit_),
            "signal_entry": signal_entry}


ACTIVITY_WEEKS = 12


def activity(trades: list[dict], opened: list[dict], today: dt.date) -> dict:
    """The last 12 weeks, Monday-started: per day how many positions you opened and closed."""
    start = today - dt.timedelta(days=today.weekday() + 7 * (ACTIVITY_WEEKS - 1))
    days: dict = {}

    def bump(day: Optional[str], key: str) -> None:
        if day and start.isoformat() <= day <= today.isoformat():
            days[day] = {**days.get(day, {"opened": 0, "closed": 0}), key: days.get(day, {}).get(key, 0) + 1}
    for t in trades:
        bump(str(t.get("opened") or t.get("date") or "")[:10], "opened")
        bump(str((t.get("sells") or [{}])[-1].get("at") or t.get("date") or "")[:10], "closed")
    for r in opened:
        bump(str(r.get("date") or "")[:10], "opened")
    return {"start": start.isoformat(), "end": today.isoformat(), "weeks": ACTIVITY_WEEKS, "days": days}


def page(path: Path, cfg: dict, gather: Callable = tradestats.gather, today: Optional[dt.date] = None) -> dict:
    trades = (read_json(path) or {}).get("trades", [])
    options = gather(cfg)
    drawer = {r["id"]: r["id"] for r in options}          # the ids the trade drawer opens
    rows = [_row(t, drawer) for t in trades if t.get("date")]
    opened = [r for r in options if r["status"] == "open"]
    rows += [{"id": r["id"], "date": r["date"], "time": r["entry_time"], "symbol": r["symbol"], "label": r["label"],
              "kind": "option", "side": r["side"], "qty": r["qty"], "entry": r["entry"], "exit": None,
              "pnl": r["pnl"], "grade": r["grade"], "why": r["why"], **tradereview.answers(r), "source": "tracker", "status": "open",
              "removable": False, "drawer": r["id"]} for r in opened]
    rows.sort(key=lambda r: (str(r["date"]), str(r["time"] or "")), reverse=True)
    return {"trades": rows[:MAX_ROWS], "total": len(rows), "shown": min(len(rows), MAX_ROWS),
            "activity": activity([t for t in trades if t.get("date")], opened, (today or clock.now_ny().date()))}


def remove(trade_id: str, path: Path) -> dict:
    """Takes one hand-added trade out of the journal. Raises ValueError for anything else."""
    with tradeadd._LOCK:
        trades = (read_json(path) or {}).get("trades", [])
        hit = next((t for t in trades if str(t.get("id")) == trade_id), None)
        if hit is None:
            raise ValueError("That trade isn't in your journal.")
        if hit.get("source") not in HAND_ADDED:
            raise ValueError("Only trades you added by hand or from a CSV can be removed here.")
        write_json(path, {**(read_json(path) or {}), "trades": [t for t in trades if t is not hit]})
    return {"removed": trade_id, "label": hit.get("label") or hit.get("symbol"), "date": hit.get("date")}
