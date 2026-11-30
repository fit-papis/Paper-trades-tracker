"""Your results, sliced: by call vs put, by time of day, by which trade of the day it was; the worst losing
streak and the deepest drawdown; and the signals you skipped, with what the stock did afterwards.
Facts from your journal only.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from typing import Callable, Optional

from tracker import journal
from tracker.skills import TRADER, append_jsonl, read_jsonl

SKIPS = TRADER / "skips.jsonl"
SIDES = ("call", "put")
REASON_MAX = 120
SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")
OPTION_WIN_PCT = 30            # the move an option needed for your first sell; used to label skips
CLOSE_MIN = 16 * 60


def _pnl(t: dict) -> Optional[float]:
    if t.get("pnl") is not None:
        return float(t["pnl"])
    return journal.pnl(t)


def _summary(trades: list[dict]) -> dict:
    vals = [p for p in (_pnl(t) for t in trades) if p is not None]
    wins = [p for p in vals if p > 0]
    return {"count": len(trades), "closed": len(vals),
            "win_rate": round(100 * len(wins) / len(vals), 1) if vals else None,
            "avg": round(sum(vals) / len(vals), 2) if vals else None,
            "pnl": round(sum(vals), 2)}


def _ordered(trades: list[dict]) -> list[dict]:
    return sorted(trades, key=lambda t: (str(t.get("date")), journal.parse_hhmm(t.get("entry_time")) or 0))


def side_of(t: dict) -> str:
    s = str(t.get("side") or "").lower()
    return s if s in SIDES else "not marked"


def breakdown(trades: list[dict]) -> dict:
    """Win rate, average and total P&L for each slice."""
    rows = _ordered(trades)
    by_side, by_time, by_num, by_grade = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    count_today: dict = defaultdict(int)
    for t in rows:
        by_side[side_of(t)].append(t)
        by_grade[str(t.get("grade") or "not graded").upper() if t.get("grade") else "not graded"].append(t)
        by_time[journal.bucket_of(journal.minutes_after_open(t.get("entry_time")))].append(t)
        count_today[t.get("date")] += 1
        n = count_today[t.get("date")]
        by_num["trade %d of the day" % n if n < 3 else "trade 3+ of the day"].append(t)
    order = [b[0] for b in journal.BUCKETS] + ["pre-market", "after close", "unknown time"]
    return {"overall": _summary(rows),
            "by_side": [{"slice": k, **_summary(by_side[k])} for k in (*SIDES, "not marked") if by_side.get(k)],
            "by_time": [{"slice": k, **_summary(by_time[k])} for k in order if by_time.get(k)],
            "by_number": [{"slice": k, **_summary(v)} for k, v in sorted(by_num.items())],
            "by_grade": [{"slice": k if k == "not graded" else "grade " + k, **_summary(by_grade[k])}
                         for k in ("A", "B", "C", "not graded") if by_grade.get(k)],
            **streaks(rows), **drawdown(rows)}


def streaks(trades: list[dict]) -> dict:
    """Longest run of losing trades in a row (and the current run), oldest to newest."""
    worst = run = 0
    for t in _ordered(trades):
        p = _pnl(t)
        if p is None:
            continue
        run = run + 1 if p < 0 else 0
        worst = max(worst, run)
    return {"max_losses_in_a_row": worst, "losses_in_a_row_now": run}


def drawdown(trades: list[dict]) -> dict:
    """The biggest drop of your running P&L from a high, in $, and when it bottomed."""
    peak = total = 0.0
    worst, when = 0.0, None
    for t in _ordered(trades):
        p = _pnl(t)
        if p is None:
            continue
        total += p
        peak = max(peak, total)
        if total - peak < worst:
            worst, when = total - peak, t.get("date")
    return {"max_drawdown": round(worst, 2), "drawdown_low_on": when, "running_pnl": round(total, 2)}


# ---------------------------------------------------------------- skipped signals
def skip_record(symbol: object, side: object, price: object, level: object, reason: object, now: dt.datetime) -> dict:
    """A checked record of a signal you passed on. Raises ValueError on anything odd."""
    sym = str(symbol or "").strip().upper()
    if not SYMBOL_RE.fullmatch(sym):
        raise ValueError("not a ticker")
    sd = str(side or "").lower()
    if sd not in SIDES:
        raise ValueError("side must be call or put")
    try:
        px = round(float(price), 2)
        lv = None if level in (None, "") else round(float(level), 2)
    except (TypeError, ValueError):
        raise ValueError("price must be a number")
    if px <= 0 or (lv is not None and lv <= 0):
        raise ValueError("price must be positive")
    why = re.sub(r"\s+", " ", str(reason or "")).strip()[:REASON_MAX]
    return {"date": now.date().isoformat(), "time": now.strftime("%H:%M"), "symbol": sym, "side": sd,
            "price": px, "level": lv, "reason": why or "no reason given"}


def add_skip(rec: dict, path=SKIPS) -> None:
    append_jsonl(path, rec)


def skip_outcome(rec: dict, rows: list[dict]) -> Optional[dict]:
    """What the stock did after you skipped, the rest of that day: best move your way, and where it closed.
    rows: that day's 5-minute bars. 'your way' is up for a call, down for a put."""
    start = journal.parse_hhmm(rec["time"]) or 0
    after = [r for r in rows if r["date"] == rec["date"] and start <= int(r["t"][11:13]) * 60 + int(r["t"][14:16]) < CLOSE_MIN]
    if not after:
        return None
    sign = 1 if rec["side"] == "call" else -1
    best = max(sign * (r["high" if sign > 0 else "low"] / rec["price"] - 1) * 100 for r in after)
    close = sign * (after[-1]["close"] / rec["price"] - 1) * 100
    return {"best_pct": round(best, 2), "close_pct": round(close, 2),
            "verdict": "it ran your way: the skip cost you" if best >= 1.0 else
                       "it went against you: good skip" if close <= -0.5 else "it went nowhere: fine skip"}


def skips_report(bars_for: Callable[[str, str], list[dict]], path=SKIPS, limit: int = 30) -> list[dict]:
    """Your latest skips with their outcomes (today's may still be moving)."""
    out = []
    for rec in read_jsonl(path)[-limit:][::-1]:
        try:
            res = skip_outcome(rec, bars_for(rec["symbol"], rec["date"]))
        except Exception:  # noqa: BLE001 - a missing day of bars must not hide the other skips
            res = None
        out.append({**rec, "outcome": res})
    return out
