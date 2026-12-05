"""Trade journal: did I chase, did I trade the open, did I respect the stop?

Trades come from two places:
  - trader/state/broker.json fills (trader-broker), paired buy -> sell per symbol (FIFO, across days),
    matched to the plan archived in trader/history/plans.jsonl;
  - trades typed in by hand (journal add), e.g. ones placed in another app.
Pure functions here; the CLI in track.py does the file IO.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from typing import Any, Optional

OPEN_MINUTE = 9 * 60 + 30
# (label, start minute after open inclusive, end exclusive)
BUCKETS = (
    ("9:30-9:45 open pop/drop", 0, 15),
    ("9:45-10:00", 15, 30),
    ("10:00-10:30", 30, 60),
    ("10:30-12:00", 60, 150),
    ("12:00-close", 150, 24 * 60),
)
CHASE_WARN_PCT = 0.5
STOP_SLIP_TOLERANCE = 0.005  # an exit 0.5% under the stop means the stop was moved or skipped
OCC = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{8}$")  # an option contract symbol, e.g. MU261202C00650000
CARRIED = ("grade", "why", "note")  # what you typed on a journal row; kept when the row is rebuilt from fills


def parse_hhmm(text: Optional[str]) -> Optional[int]:
    """'10:35', '10:35 AM', '3:55 PM' or an ISO timestamp -> minutes after midnight."""
    if not text:
        return None
    s = str(text).strip().upper()
    if "T" in s and len(s) >= 16:
        s = s[11:16]
    pm, am = s.endswith("PM"), s.endswith("AM")
    s = s.replace("AM", "").replace("PM", "").strip()
    try:
        hh, mm = [int(p) for p in s.split(":")[:2]]
    except ValueError:
        return None
    if pm and hh != 12:
        hh += 12
    if am and hh == 12:
        hh = 0
    return hh * 60 + mm


def minutes_after_open(entry_time: Optional[str]) -> Optional[int]:
    m = parse_hhmm(entry_time)
    return None if m is None else m - OPEN_MINUTE


def bucket_of(minutes: Optional[int]) -> str:
    if minutes is None:
        return "unknown time"
    if minutes < 0:
        return "pre-market"
    for label, lo, hi in BUCKETS:
        if lo <= minutes < hi:
            return label
    return "after close"


def r_multiple(trade: dict) -> Optional[float]:
    entry, exit_, stop = trade.get("entry"), trade.get("exit"), trade.get("stop")
    if entry is None or exit_ is None or stop is None or entry <= stop:
        return None
    return round((exit_ - entry) / (entry - stop), 2)


def pnl(trade: dict) -> Optional[float]:
    if trade.get("entry") is None or trade.get("exit") is None or not trade.get("qty"):
        return None
    mult = float(trade.get("multiplier") or (100 if trade.get("kind") == "option" else 1))
    return round((trade["exit"] - trade["entry"]) * float(trade["qty"]) * mult, 2)


def chase_pct(trade: dict) -> Optional[float]:
    """How far above the setup's trigger price the fill was. The habit to break."""
    trig, entry = trade.get("trigger"), trade.get("entry")
    if not trig or entry is None:
        return None
    return round((entry - trig) / trig * 100, 2)


def stop_slipped(trade: dict) -> bool:
    stop, exit_ = trade.get("stop"), trade.get("exit")
    return bool(stop and exit_ is not None and exit_ < stop * (1 - STOP_SLIP_TOLERANCE))


def enrich(trade: dict, window_start: Optional[str]) -> dict:
    """A new dict with the derived numbers; the input is not changed."""
    mins = minutes_after_open(trade.get("entry_time"))
    start = minutes_after_open(window_start)
    return {
        **trade,
        "minutes_after_open": mins,
        "bucket": bucket_of(mins),
        "R": r_multiple(trade),
        "pnl": pnl(trade),
        "chase_pct": chase_pct(trade),
        "before_window": mins is not None and start is not None and 0 <= mins < start,
        "stop_slipped": stop_slipped(trade),
    }


def _avg(values: list) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _group_summary(trades: list[dict]) -> dict:
    closed = [t for t in trades if t.get("R") is not None]
    wins = [t for t in closed if t["R"] > 0]
    return {
        "count": len(trades),
        "win_rate": round(100 * len(wins) / len(closed), 1) if closed else None,
        "avg_R": _avg([t["R"] for t in closed]),
        "pnl": round(sum(t["pnl"] for t in trades if t.get("pnl") is not None), 2),
    }


def stats(trades: list[dict], config: dict) -> dict:
    window_start = config.get("no_entries_before")
    max_per_day = config.get("max_trades_per_day")
    rows = [enrich(t, window_start) for t in trades]
    by_bucket: dict = defaultdict(list)
    by_day: dict = defaultdict(list)
    for t in rows:
        by_bucket[t["bucket"]].append(t)
        by_day[t.get("date")].append(t)
    order = [b[0] for b in BUCKETS] + ["pre-market", "after close", "unknown time"]
    chases = [t["chase_pct"] for t in rows if t["chase_pct"] is not None]
    return {
        "overall": _group_summary(rows),
        "by_bucket": [dict(bucket=b, **_group_summary(by_bucket[b])) for b in order if by_bucket.get(b)],
        "avg_chase_pct": _avg(chases),
        "chased_trades": sum(1 for c in chases if c > CHASE_WARN_PCT),
        "before_window": sum(1 for t in rows if t["before_window"]),
        "stop_slips": sum(1 for t in rows if t["stop_slipped"]),
        "days": len(by_day),
        "days_over_limit": sum(1 for d in by_day.values() if max_per_day and len(d) > max_per_day),
        "trades": rows,
    }


def _plan_for(plans: list[dict], symbol: str, date: str) -> dict:
    """The latest archived plan for that symbol and day."""
    matches = [p for p in plans if p.get("symbol") == symbol and p.get("date") == date]
    return matches[-1] if matches else {}


def _time_of(iso: Any) -> Optional[str]:
    s = str(iso or "")
    return s[11:16] if len(s) >= 16 else None


def trades_from_broker(broker_state: dict, plans: list[dict]) -> list[dict]:
    """Pair buy fills with later sell fills, FIFO per symbol across days, so a position held overnight
    (a LEAPS option, a swing) still becomes a trade. The trade's date is the day it was SOLD (when the
    profit or loss is made, which is what today's loss cap and lockout count); entry_date is the buy day,
    and the plan is the one archived for that day.
    Each piece of a buy (a scale-out sells it in parts) is its own trade with its own id:
    sell date-symbol-buy time-sell time. An option contract (OCC symbol) is marked kind "option" so its P&L is x100."""
    fills = [o for o in (broker_state or {}).get("orders", []) if o.get("status") == "filled"]
    open_buys: dict = defaultdict(list)
    trades = []
    for f in sorted(fills, key=lambda o: str(o.get("at"))):
        symbol, day = f.get("symbol"), f.get("date")
        qty = float(f.get("qty") or 0)
        if f.get("side") == "buy":
            open_buys[symbol].append({"qty": qty, "price": float(f["price"]), "at": f.get("at"), "date": day})
            continue
        while qty > 1e-9 and open_buys[symbol]:
            buy = open_buys[symbol][0]
            take = min(qty, buy["qty"])
            plan = _plan_for(plans, symbol, buy["date"])
            trades.append({
                "id": _piece_id(trades, "%s-%s-%s-%s" % (day, symbol, buy["at"], f.get("at"))),
                "source": "tracker",
                "date": day,
                "entry_date": buy["date"],
                "symbol": symbol,
                "kind": "option" if OCC.match(str(symbol or "")) else "stock",
                "qty": take,
                "entry": buy["price"],
                "entry_time": _time_of(buy["at"]),
                "exit": float(f["price"]),
                "exit_time": _time_of(f.get("at")),
                "stop": plan.get("stop"),
                "target": plan.get("target"),
                "trigger": plan.get("entry"),
                "setup": plan.get("setup"),
            })
            buy["qty"] -= take
            qty -= take
            if buy["qty"] <= 1e-9:
                open_buys[symbol].pop(0)
    return trades


def _piece_id(trades: list[dict], base: str) -> str:
    """base, or base-2, base-3... when a piece with that id is already in the list (two sells at the same time)."""
    taken = {t["id"] for t in trades}
    n, out = 1, base
    while out in taken:
        n += 1
        out = "%s-%d" % (base, n)
    return out


def _is_piece_of(fresh_id: str, old_id: str) -> bool:
    """Before pieces had their own ids, every piece of one buy shared date-symbol-buy time; the new ids extend it."""
    return fresh_id.startswith(old_id + "-")


def merge_trades(existing: list[dict], fresh: list[dict]) -> tuple[list[dict], int]:
    """The journal plus the broker trades not in it yet, one row per id: (rows, how many were added).
    A tracker row saved under the old shared id is replaced by the pieces it stood for, which keep its grade
    and notes. New lists and dicts; the inputs are not changed."""
    fresh_ids = {t["id"] for t in fresh}
    stale = {t["id"]: t for t in existing if t.get("source") == "tracker" and t["id"] not in fresh_ids
             and any(_is_piece_of(f, t["id"]) for f in fresh_ids)}
    kept = {t["id"]: t for t in existing if t["id"] not in stale}
    added = []
    for t in fresh:
        if t["id"] in kept:
            continue
        old = next((o for oid, o in stale.items() if _is_piece_of(t["id"], oid)), {})
        added.append({**t, **{k: old[k] for k in CARRIED if old.get(k)}})
    return list(kept.values()) + added, len(added)


def add_manual(existing: list[dict], trade: dict) -> list[dict]:
    """The journal with a hand-entered trade added. A trade whose id is already taken (same date, symbol and
    entry minute) gets -2, -3... instead of replacing the other one. New list; the inputs are not changed."""
    return list(existing) + [{**trade, "id": _piece_id(existing, trade["id"])}]


def manual_trade(symbol: str, date: str, entry_time: str, entry: float, exit_: float, qty: float,
                 stop: Optional[float] = None, trigger: Optional[float] = None,
                 exit_time: Optional[str] = None, source: str = "manual", note: str = "",
                 setup: Optional[str] = None, option: bool = False, side: Optional[str] = None,
                 why: str = "", grade: Optional[str] = None) -> dict:
    side = (side or "").strip().lower() or None
    grade = (grade or "").strip().upper() or None
    if grade not in (None, "A", "B", "C"):
        raise ValueError("grade must be A, B or C")
    if side not in (None, "call", "put"):
        raise ValueError("side must be call or put")
    if not symbol or entry <= 0 or exit_ <= 0 or qty <= 0:
        raise ValueError("symbol, entry, exit and qty must be positive")
    if stop is not None and stop >= entry:
        raise ValueError("stop must be below the entry for a long trade")
    dt.date.fromisoformat(date)  # raises on a bad date
    if parse_hhmm(entry_time) is None:
        raise ValueError("entry time must look like 9:35 or 10:35 AM")
    return {
        "id": "%s-%s-%s-manual" % (date, symbol.upper(), entry_time),
        "source": source,
        "date": date,
        "symbol": symbol.upper(),
        "qty": qty,
        "entry": entry,
        "entry_time": entry_time,
        "exit": exit_,
        "exit_time": exit_time,
        "stop": stop,
        "trigger": trigger,
        "note": note,
        "setup": (setup or "").strip().lower() or None,
        "kind": "option" if option else "stock",
        "side": side,
        "why": " ".join(str(why or "").split())[:120],
        "grade": grade,
    }


def coaching(summary: dict, config: dict) -> list[str]:
    """Plain lines about the habits the user asked to fix. Facts from the journal only."""
    lines = []
    n = summary["overall"]["count"]
    if not n:
        return ["No trades in the journal yet. Add past trades with: track.py journal add ..."]
    early = next((b for b in summary["by_bucket"] if b["bucket"].startswith("9:30")), None)
    rest = [b for b in summary["by_bucket"] if not b["bucket"].startswith("9:30") and b["avg_R"] is not None]
    if early and early["avg_R"] is not None:
        line = "%d of %d trades were entered in the first 15 minutes (avg %+.2fR)" % (early["count"], n, early["avg_R"])
        if rest:
            line += " vs %+.2fR the rest of the day" % _avg([b["avg_R"] for b in rest])
        lines.append(line + ".")
    if summary["before_window"]:
        lines.append("%d trade(s) were entered before your %s window opens."
                     % (summary["before_window"], config.get("no_entries_before")))
    if summary["avg_chase_pct"] is not None:
        lines.append("Average fill was %+.2f%% from the setup's trigger price; %d trade(s) chased more than %.1f%%."
                     % (summary["avg_chase_pct"], summary["chased_trades"], CHASE_WARN_PCT))
    if summary["stop_slips"]:
        lines.append("%d exit(s) were well under the planned stop: the stop was moved, skipped or gapped."
                     % summary["stop_slips"])
    if summary["days_over_limit"]:
        lines.append("%d day(s) had more than %s trades." % (summary["days_over_limit"], config.get("max_trades_per_day")))
    return lines
