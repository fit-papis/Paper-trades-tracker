"""Results for your own option trades, priced the way you could really trade them: in at what you paid (the ask),
the path at the bid. Per trade: peak, low before the peak, time to peak, which sell-ladder steps it reached and
whether your stop would have cut a winner. Across trades: hit rates with Wilson 95% ranges, a small-sample flag,
and breakdowns. A trade with no recorded path is "unpriced": counted, never treated as a 0% peak.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Callable, Optional

from tracker import entryctx, events, habits, held, plays, tradepath, tradereview
from tracker.skills import read_json

Z = 1.96
SMALL_SAMPLE = 10
FOLD_MIN = 15                     # the same contract again within this many minutes counts once
INDEXES = ("SPY", "QQQ", "IWM")
DAY_START, DAY_END, BUCKET_MIN = 10 * 60, 15 * 60 + 30, 30


# ---------------------------------------------------------------- formulas
def wilson(k: int, n: int) -> Optional[tuple[float, float]]:
    """95% Wilson score interval for k hits in n, as fractions (6/9 -> 0.354, 0.879). None when n is 0."""
    if n <= 0:
        return None
    p = k / n
    den = 1 + Z * Z / n
    centre = (p + Z * Z / (2 * n)) / den
    half = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None,
            "ci": [round(100 * ci[0], 1), round(100 * ci[1], 1)] if ci else None, "small": n < SMALL_SAMPLE}


def ladder_steps(cfg: dict) -> tuple:
    """Your first three sell-ladder steps (+30 / +55 / +80 with take profit 30 and steps of 25)."""
    rungs = habits.sell_ladder(1.0, 0, float(cfg.get("options_take_profit_pct") or 30),
                               float(cfg["options_scale_step_pct"]) if cfg.get("options_scale_step_pct") else None,
                               float(cfg.get("options_scale_step_share") or 0.25))
    return tuple(r["pct"] for r in rungs[:3])


def stop_pct(cfg: dict) -> float:
    return float(cfg.get("options_stop_loss_pct") or held.DEFAULT_STOP_PCT)


# ---------------------------------------------------------------- one trade
def outcome(trade: dict, path: list, cfg: dict) -> Optional[dict]:
    """The trade as you held it (to your last sell) and as the day went on (to 4:00 PM). None without a path."""
    path = events.tradable_points(path)
    if not path:
        return None      # nothing recorded inside a session: unpriced, never a 0% peak
    steps, stop = ladder_steps(cfg), stop_pct(cfg)
    base = {"entry": trade["entry"], "alert_ts": tradepath.epoch(trade["opened"])}
    rec = {"qty_left": trade.get("qty_left", 0), "sells": trade.get("sells") or []}
    mine = plays.outcome({**base, "path": tradepath.held_part(path, rec)}, stop, steps)
    day = plays.outcome({**base, "path": path}, stop, steps)
    reached = [m["pct"] for m in mine["milestones"] if m["reached"]]
    return {"steps": list(steps), "stop_pct": stop, "points": len(path),
            "peak_pct": mine["peak_pct"], "peak_at": mine["peak_at"], "peak": mine["peak"],
            "low_pct": mine["low_pct"], "low_at": mine["low_at"], "low": mine["low"],
            "to_peak_min": mine["to_peak_min"], "ratio": mine["ratio"], "milestones": mine["milestones"],
            # stopped: the bid hit your stop before it reached your first step (it may have ticked up first)
            "best_step": max(reached) if reached else None,
            "stopped": mine["stop_at"] is not None and not mine["milestones"][0]["before_stop"],
            "stop_at": mine["stop_at"], "stop_first": mine["stop_first"],
            "day_peak_pct": day["peak_pct"], "day_peak_at": day["peak_at"],
            # would your stop have cut a winner: it dipped to the stop before the peak, and the peak reached step 1
            "stop_cut_winner": day["low_pct"] <= -stop and day["peak_pct"] >= steps[0],
            "spark": mine["spark"], "day_spark": day["spark"], "data_gap": mine["data_gap"], "gap_min": mine["gap_min"]}


def pnl(trade: dict) -> Optional[float]:
    """Realised P&L on what you sold so far (x100 a contract)."""
    sells = trade.get("sells") or []
    if not sells:
        return None
    return round(sum((s["price"] - trade["entry"]) * s["qty"] for s in sells) * 100, 2)


def band(o: Optional[dict], steps: tuple) -> str:
    """Outcome group: stopped / under step 1 / +30 / +55 / +80+ (your own step numbers)."""
    if not o:
        return "unpriced"
    if o["stopped"]:
        return "stopped"
    if o["best_step"] is None:
        return "under +%g%%" % steps[0]
    return "+%g%%+" % o["best_step"] if o["best_step"] == steps[-1] else "+%g%%" % o["best_step"]


# ---------------------------------------------------------------- gathering
def gather(cfg: dict, load_journal: Callable = None, load_held: Callable = held.load,
           load_path: Callable = tradepath.load) -> list[dict]:
    """Every option trade: the journal's (closed) plus positions still open, each with its outcome or none."""
    journal = (load_journal() if load_journal else (read_json(held.JOURNAL) or {})).get("trades", [])
    rows = []
    for t in journal:
        if t.get("kind") != "option" or not t.get("date"):
            continue
        t = {**t, "opened": t.get("opened") or "%sT%s" % (t["date"], t.get("entry_time") or "00:00"),
             "contract": t.get("contract") or "%s %s" % (t.get("symbol"), t.get("side") or "option")}
        pid = str(t.get("id", ""))[5:] if str(t.get("id", "")).startswith("held-") else None
        path = load_path(pid) if pid else []
        o = outcome({**t, "qty_left": 0}, path, cfg) if path else t.get("outcome")
        rows.append({**_row(t, pid, "closed"), "outcome": o, "pnl": pnl(t)})
    for r in load_held()["open"]:
        path = load_path(r["id"])
        rows.append({**_row(r, r["id"], "open"), "outcome": outcome(r, path, cfg), "pnl": pnl(r)})
    return number(fold(sorted(rows, key=lambda x: x["opened"])))


def number(rows: list[dict]) -> list[dict]:
    """Each trade's place in its day (1st, 2nd, ...), counted before any filter, oldest first in."""
    seen: dict = defaultdict(int)
    out = []
    for r in rows:
        seen[r["date"]] += 1
        out.append({**r, "nth": seen[r["date"]]})
    return out


def nth_label(n: Optional[int]) -> str:
    return "trade 3+ of the day" if (n or 0) >= 3 else "trade %d of the day" % (n or 1)


def money(rows: list[dict]) -> dict:
    """Running P&L on closed trades, oldest first: the biggest drop from a high (and the day it bottomed) and
    losing trades in a row. Open positions are left out (a partial sell isn't a result yet); repeats count."""
    peak = total = 0.0
    worst, low_on, run, most = 0.0, None, 0, 0
    for r in rows:
        if r["status"] != "closed" or r["pnl"] is None:
            continue
        total += r["pnl"]
        peak = max(peak, total)
        if total - peak < worst:
            worst, low_on = total - peak, r["date"]
        run = run + 1 if r["pnl"] < 0 else 0
        most = max(most, run)
    return {"running": round(total, 2), "max_drop": round(worst, 2), "drop_low_on": low_on,
            "below_high": round(total - peak, 2), "losses_now": run, "losses_most": most}


def _row(t: dict, pid: Optional[str], status: str) -> dict:
    return {"id": pid or str(t.get("id")), "symbol": t.get("symbol"), "contract": t.get("contract"),
            "label": t.get("label") or t.get("contract"), "side": t.get("side") or t.get("kind"),
            "expiry": t.get("expiry"), "entry": t.get("entry"), "opened": t.get("opened"),
            "date": str(t.get("opened"))[:10], "entry_time": str(t.get("opened"))[11:16],
            "qty": t.get("qty_start") or t.get("qty"), "sells": t.get("sells") or [], "grade": t.get("grade"),
            "why": t.get("why") or "", **tradereview.answers(t), "context": t.get("context"), "status": status}


def fold(rows: list[dict]) -> list[dict]:
    """The same contract again within FOLD_MIN minutes is marked repeat_of the first: every trade stays (counts,
    P&L, the list) but a repeat is left out of hit rates, so one move isn't counted twice."""
    out, first = [], {}
    for r in rows:
        t = tradepath.epoch(r["opened"])
        prev = first.get(r["contract"])
        if prev is not None and t - prev[0] <= FOLD_MIN * 60:
            out.append({**r, "repeat_of": prev[1]})
            continue
        first[r["contract"]] = (t, r["id"])
        out.append({**r})
    return out


def counted(rows: list[dict]) -> list[dict]:
    """The trades that count in hit rates: priced, and not a repeat."""
    return [r for r in rows if r["outcome"] and not r.get("repeat_of") and not r["outcome"].get("data_gap")]


# ---------------------------------------------------------------- filters
def sessions_back(today: dt.date, n: int) -> set:
    """The last n trading days up to today."""
    days, d = [], today
    while len(days) < n:
        if d.weekday() < 5 and not events.closed_all_day(d.isoformat()):
            days.append(d.isoformat())
        d -= dt.timedelta(days=1)
    return set(days)


STRIP_DAYS = 10


def day_strip(rows: list[dict], end: dt.date, n: int = STRIP_DAYS) -> list[dict]:
    """The n weekdays up to end (oldest first) with your trade count on each; market holidays are marked closed."""
    count = defaultdict(int)
    for r in rows:
        count[r["date"]] += 1
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            iso = d.isoformat()
            days.append({"day": iso, "trades": count.get(iso, 0), "closed": events.closed_all_day(iso)})
        d -= dt.timedelta(days=1)
    return days[::-1]


def pick(rows: list[dict], today: dt.date, sessions: Optional[int] = None, side: str = "all",
         scope: str = "all", grade: str = "all", day: Optional[str] = None) -> list[dict]:
    keep = {day} if day else sessions_back(today, sessions) if sessions else None
    return [r for r in rows
            if (keep is None or r["date"] in keep)
            and (side == "all" or r["side"] == side)
            and (scope == "all" or (r["symbol"] in INDEXES) == (scope == "index"))
            and (grade == "all" or (r["grade"] or "") == grade)]


# ---------------------------------------------------------------- stats
def time_bucket(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    mins = h * 60 + m
    if mins < DAY_START:
        return "before 10:00"
    if mins >= DAY_END:
        return "15:30 or later"
    lo = DAY_START + (mins - DAY_START) // BUCKET_MIN * BUCKET_MIN
    return "%d:%02d–%d:%02d" % (lo // 60, lo % 60, (lo + BUCKET_MIN) // 60, (lo + BUCKET_MIN) % 60)


def _slice(rows: list[dict], steps: tuple) -> dict:
    measured = counted(rows)
    vals = [r["pnl"] for r in rows if r["pnl"] is not None]
    hit = sum(1 for r in measured if r["outcome"]["best_step"] is not None)
    return {"n": len(rows), "measured": len(measured), "first_step": rate(hit, len(measured)),
            "pnl": round(sum(vals), 2) if vals else None,
            "wins": sum(1 for v in vals if v > 0), "closed": len(vals)}


def _median(vals: list) -> Optional[float]:
    v = sorted(x for x in vals if x is not None)
    if not v:
        return None
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else round((v[mid - 1] + v[mid]) / 2, 1)


def stats(rows: list[dict], cfg: dict) -> dict:
    steps = ladder_steps(cfg)
    measured = counted(rows)
    n = len(measured)
    o = [r["outcome"] for r in measured]
    ladder = [{"step": s, **rate(sum(1 for x in o if x["best_step"] is not None and x["best_step"] >= s), n)}
              for s in steps]
    mix = defaultdict(int)
    for r in rows:
        if not r.get("repeat_of"):
            mix[band(r["outcome"], steps)] += 1
    groups = {"by_time": lambda r: time_bucket(r["entry_time"]), "by_side": lambda r: r["side"] or "not marked",
              "by_ticker": lambda r: r["symbol"], "by_grade": lambda r: "grade " + r["grade"] if r["grade"] else "not graded",
              "by_scope": lambda r: "index" if r["symbol"] in INDEXES else "single names",
              "by_number": lambda r: nth_label(r.get("nth"))}
    out = {}
    for name, key in groups.items():
        g = defaultdict(list)
        for r in rows:
            g[key(r)].append(r)
        out[name] = [{"slice": k, **_slice(v, steps)} for k, v in sorted(g.items())]
    repeats = sum(1 for r in rows if r.get("repeat_of"))
    return {"trades": len(rows), "measured": n, "repeats": repeats,
            "unpriced": sum(1 for r in rows if not r["outcome"] and not r.get("repeat_of")), "small": n < SMALL_SAMPLE,
            "gaps": sum(1 for r in rows if r["outcome"] and r["outcome"].get("data_gap") and not r.get("repeat_of")),
            "steps": list(steps), "stop_pct": stop_pct(cfg), "ladder": ladder,
            "stopped": rate(sum(1 for x in o if x["stopped"]), n),
            "mix": [{"band": b, "count": mix[b]} for b in
                    ["stopped", "under +%g%%" % steps[0]] + ["+%g%%" % s for s in steps[:-1]] + ["+%g%%+" % steps[-1], "unpriced"]
                    if mix.get(b)],
            "stop_cut_winner": sum(1 for x in o if x["stop_cut_winner"]),
            "median_to_peak_min": _median([x["to_peak_min"] for x in o if x["peak_pct"] > 0]),
            "median_ratio": _median([x["ratio"] for x in o]),
            "overall": _slice(rows, steps), "money": money(rows), "reviews": tradereview.weekly(rows), **out}


# ---------------------------------------------------------------- one trade in detail
def playback(r: dict) -> list[dict]:
    """Entry, low before the peak, each step reached, the peak, each sell, in time order."""
    o, ev = r["outcome"], [{"at": r["entry_time"], "what": "Entry", "price": r["entry"], "pct": 0.0}]
    if o:
        if o["low_at"]:
            ev.append({"at": o["low_at"], "what": "Low before peak", "price": o["low"], "pct": o["low_pct"]})
        ev += [{"at": m["at"], "what": "+%g%% step" % m["pct"], "price": m["price"], "pct": m["pct"]}
               for m in o["milestones"] if m["reached"]]
        if o["peak_pct"] > 0:
            ev.append({"at": o["peak_at"], "what": "Peak", "price": o["peak"], "pct": o["peak_pct"]})
    ev += [{"at": s["at"][11:16], "what": "Sold %d" % s["qty"], "price": s["price"],
            "pct": round((s["price"] / r["entry"] - 1) * 100, 1)} for s in r["sells"]]
    return sorted(ev, key=lambda e: e["at"] or "")


def detail(rows: list[dict], pid: str) -> Optional[dict]:
    for k, r in enumerate(rows):
        if r["id"] == pid:
            return {**r, "index": k + 1, "of": len(rows), "prev": rows[k - 1]["id"] if k else None,
                    "next": rows[k + 1]["id"] if k + 1 < len(rows) else None, "playback": playback(r),
                    "rules": entryctx.rules_check({"kind": r["side"]}, r["context"])}
    return None
