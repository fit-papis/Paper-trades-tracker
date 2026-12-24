"""Options you hold, for the Live Desk's live card: what you paid, how many are left, your sells so far, and,
from the option's current price, profit now, the next sell step, the stop (fixed until the first sell,
then trailing under the best price) and the time left before flat-by.
You record buys and sells yourself (you trade on Robinhood); nothing here places an order.
"""
from __future__ import annotations

import datetime as dt
import re
import secrets
from typing import Optional

from tracker import habits, pacecues, pctfmt, tradereview
from tracker.skills import TRADER, read_json, write_json

FILE = TRADER / "held_options.json"
OCC_RE = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{8}$")
SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^[0-9a-f]{8}$")
MAX_QTY = 99
CLOSED_KEPT = 50
MAX_WHY = 120
GRADES = ("A", "B", "C")
JOURNAL = TRADER / "journal.json"


def _num(v: object, name: str, lo: float = 0.01, hi: float = 100000) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % name)
    if not lo <= x <= hi:
        raise ValueError("%s is out of range" % name)
    return round(x, 2)


def _qty(v: object) -> int:
    try:
        n = int(str(v))
    except ValueError:
        raise ValueError("contracts must be a whole number")
    if not 1 <= n <= MAX_QTY:
        raise ValueError("contracts must be 1 to %d" % MAX_QTY)
    return n


def _why(v: object) -> str:
    text = " ".join(str(v or "").split())
    if len(text) > MAX_WHY:
        raise ValueError("keep the reason under %d characters" % MAX_WHY)
    return text


def _grade(v: object) -> Optional[str]:
    g = str(v or "").strip().upper()
    if g and g not in GRADES:
        raise ValueError("grade must be A, B or C")
    return g or None


def load(path=FILE) -> dict:
    d = read_json(path) or {}
    return {"open": list(d.get("open") or []), "closed": list(d.get("closed") or [])}


def new_position(p: dict, now: dt.datetime) -> dict:
    """A checked record of an option you just bought."""
    sym = str(p.get("symbol") or "").upper()
    contract = str(p.get("contract") or "").upper()
    kind = str(p.get("kind") or "").lower()
    expiry = str(p.get("expiry") or "")
    if not SYMBOL_RE.fullmatch(sym) or not OCC_RE.fullmatch(contract) or kind not in ("call", "put") or not DATE_RE.fullmatch(expiry):
        raise ValueError("that contract doesn't look right")
    if (contract[-9] == "C") != (kind == "call"):
        raise ValueError("call/put doesn't match the contract")
    qty = _qty(p.get("qty"))
    return {"id": secrets.token_hex(4), "symbol": sym, "contract": contract, "kind": kind, "expiry": expiry,
            "strike": _num(p.get("strike"), "strike"), "label": str(p.get("label") or contract)[:40],
            "entry": _num(p.get("price"), "price"), "qty_start": qty, "qty_left": qty,
            "stock_at_entry": _num(p["stock_at"], "stock price") if p.get("stock_at") not in (None, "") else None,
            "opened": now.isoformat(timespec="minutes"), "high": None, "sells": [], "why": _why(p.get("why")),
            **_signal(p)}


PLAY_ID_RE = re.compile(r"^[0-9a-f]{6,16}$")


def _signal(p: dict) -> dict:
    """The play this came from and its alert price, so results can show "since the signal" beside "since I took it"."""
    pid, price = p.get("play_id"), p.get("signal_entry")
    if not isinstance(pid, str) or not PLAY_ID_RE.fullmatch(pid) or price in (None, ""):
        return {}
    return {"play_id": pid, "signal_entry": _num(price, "signal price"), "signal_at": str(p.get("signal_at") or "")[:16]}


def add(p: dict, now: dt.datetime, path=FILE) -> dict:
    book = load(path)
    rec = new_position(p, now)
    write_json(path, {**book, "open": book["open"] + [rec]})
    return rec


def _find(book: dict, pid: str) -> dict:
    if not ID_RE.fullmatch(str(pid)):
        raise ValueError("unknown position")
    for r in book["open"]:
        if r["id"] == pid:
            return r
    raise ValueError("unknown position")


def sell(pid: str, qty: object, price: object, now: dt.datetime, path=FILE, grade: object = None,
         review: Optional[dict] = None) -> dict:
    """Record contracts you sold (grade A/B/C: did you follow your plan, yes / partly / no; review: what went right
    and what you would change, both optional). When none are left the position moves to the closed list."""
    book = load(path)
    rec = _find(book, pid)
    n, px, g, notes = _qty(qty), _num(price, "price"), _grade(grade), tradereview.clean(review)
    if n > rec["qty_left"]:
        raise ValueError("you only hold %d" % rec["qty_left"])
    sells = rec["sells"] + [{"qty": n, "price": px, "at": now.isoformat(timespec="minutes")}]
    new = {**rec, "qty_left": rec["qty_left"] - n, "sells": sells, **({"grade": g} if g else {}), **notes}
    rest = [r for r in book["open"] if r["id"] != pid]
    if new["qty_left"] == 0:
        write_json(path, {"open": rest, "closed": (book["closed"] + [new])[-CLOSED_KEPT:]})
    else:
        write_json(path, {**book, "open": rest + [new]})
    return new


def remove(pid: str, path=FILE) -> None:
    """Drop a position entered by mistake."""
    book = load(path)
    _find(book, pid)
    write_json(path, {**book, "open": [r for r in book["open"] if r["id"] != pid]})


def note_high(pid: str, mark: float, path=FILE) -> None:
    """Remember the best option price seen since the first sell (the trailing stop hangs under it)."""
    book = load(path)
    rec = _find(book, pid)
    if not rec["sells"] or (rec["high"] or 0) >= mark:
        return
    write_json(path, {**book, "open": [{**r, "high": mark} if r["id"] == pid else r for r in book["open"]]})


def note_peak(pid: str, mark: float, now: dt.datetime, path=FILE) -> None:
    """Remember the best option price since you bought (for the pace notes), and when it was seen."""
    book = load(path)
    rec = _find(book, pid)
    if (rec.get("peak") or rec["entry"]) >= mark:
        return
    stamp = now.isoformat(timespec="minutes")
    write_json(path, {**book, "open": [{**r, "peak": mark, "peak_at": stamp} if r["id"] == pid else r
                                       for r in book["open"]]})


def set_context(pid: str, ctx: dict, path=FILE) -> None:
    """Save the market context worked out when the position was added (entryctx.snapshot)."""
    book = load(path)
    _find(book, pid)
    write_json(path, {**book, "open": [{**r, "context": ctx} if r["id"] == pid else r for r in book["open"]]})


def find_any(pid: str, path=FILE) -> Optional[tuple[dict, bool]]:
    """(record, closed?) for an open or closed position, or None."""
    if not ID_RE.fullmatch(str(pid)):
        return None
    book = load(path)
    for closed, rows in ((False, book["open"]), (True, book["closed"])):
        for r in rows:
            if r["id"] == pid:
                return r, closed
    return None


# Pace notes on the held card (information only; your stop and sell ladder still decide the exits)
PACE_DRAWDOWN_PCT = -10.0       # Drawdown watch: at or below this
PACE_AIR_PEAK_PCT = 20.0        # Air-pocket watch: was up this much ...
PACE_AIR_BACK_PCT = 5.0         # ... and is back to this or less
PACE_TIME_MIN = 30              # Time-stop watch: this long in ...
PACE_TIME_PEAK_PCT = 10.0       # ... and never up this much
PACE_PRESS_PCT = 20.0           # Press zone: up at least this ...
PACE_PRESS_NEAR = 0.10          # ... and within 10% of the best price


def pace(entry: float, mark: Optional[float], peak: Optional[float], opened: str, now: dt.datetime,
         target_pct: float = 30.0, th: Optional[dict] = None) -> Optional[dict]:
    """One pace note for a held option, or None. Checked worst first. target_pct: your take-profit, the held
    version of a play's +25% (pacecues)."""
    if mark is None or not entry:
        return None
    best = max(peak or entry, mark)
    now_pct, peak_pct = (mark / entry - 1) * 100, (best / entry - 1) * 100
    opened_at = dt.datetime.fromisoformat(opened)
    held_min = (now - opened_at).total_seconds() / 60
    th = th or pacecues.DEFAULTS
    multi = opened_at.date() != now.date()
    reached = peak_pct >= target_pct
    loss = pacecues.loss_cue(now_pct, mark, reached, held_min, multi, th, target_pct)
    if loss:
        return loss
    if now_pct <= PACE_DRAWDOWN_PCT:
        return {"tag": "Drawdown watch", "tone": "bad", "text": "Down %s: your stop is close." % pctfmt.label(abs(now_pct), signed=False)}
    if peak_pct >= PACE_AIR_PEAK_PCT and now_pct <= PACE_AIR_BACK_PCT:
        return {"tag": "Air-pocket watch", "tone": "warn",
                "text": "Was up %s, now back to %s: the early strength faded." % (pctfmt.label(peak_pct, signed=False), pctfmt.label(now_pct))}
    if now_pct >= PACE_PRESS_PCT and mark >= best * (1 - PACE_PRESS_NEAR):
        return {"tag": "Press zone", "tone": "good",
                "text": "Up %s and holding near the best price: follow your sell ladder." % pctfmt.label(now_pct, signed=False)}
    if held_min >= PACE_TIME_MIN and peak_pct < PACE_TIME_PEAK_PCT:
        return {"tag": "Time-stop watch", "tone": "warn", "text": "%d minutes in and never up %.0f%%: it has stalled."
                % (held_min, PACE_TIME_PEAK_PCT)}
    return pacecues.stall_cue(now_pct, reached, multi, th, target_pct)


def plan(rec: dict, mark: Optional[float], cfg: dict, now: dt.datetime, flat_by: str) -> dict:
    """Everything the live card shows, from the option's price now."""
    entry, qty = rec["entry"], rec["qty_left"]
    tp = float(cfg.get("options_take_profit_pct") or 30)
    stop_pct = float(cfg.get("options_stop_loss_pct") or DEFAULT_STOP_PCT)
    trail = float(cfg.get("options_trail_pct") or 15)
    step = cfg.get("options_scale_step_pct")
    ladder = habits.sell_ladder(entry, rec["qty_start"], tp, float(step) if step else None,
                                float(cfg.get("options_scale_step_share") or 0.25))
    done = len(rec["sells"])
    nxt = ladder[done] if done < len(ladder) else None
    if done:
        best = max(x for x in (rec.get("high") or 0, mark or 0, max(s["price"] for s in rec["sells"])))
        stop_px, stop_why = habits.trail_stop(entry, best, trail), "trailing %g%% under the best $%.2f" % (trail, best)
    else:
        stop_px, stop_why = round(entry * (1 - stop_pct / 100), 2), "−%g%% off what you paid" % stop_pct
    out = {"id": rec["id"], "symbol": rec["symbol"], "label": rec["label"], "kind": rec["kind"], "entry": entry,
           "qty_left": qty, "qty_start": rec["qty_start"], "sells": rec["sells"], "mark": mark,
           "stop_px": stop_px, "stop_why": stop_why, "next": nxt, "minutes_left": _minutes_left(now, flat_by),
           "realized": round(sum((s["price"] - entry) * s["qty"] for s in rec["sells"]) * 100, 2)}
    if mark is not None:
        out.update(pnl_pct=round((mark / entry - 1) * 100, 1), pnl_usd=round((mark - entry) * qty * 100, 2),
                   hit_stop=mark <= stop_px,
                   progress=None if not nxt else round(max(0.0, min(1.0, (mark - entry) / (nxt["at_px"] - entry))), 2),
                   pace=pace(entry, mark, rec.get("peak"), rec["opened"], now, tp, pacecues.settings(cfg)))
    best = max(rec.get("peak") or entry, mark or entry)
    out.update(best_pct=round((best / entry - 1) * 100, 1),
               held_min=max(0, int((now - dt.datetime.fromisoformat(rec["opened"])).total_seconds() // 60)),
               milestones=[{"pct": step["pct"], "hit": best >= step["at_px"]} for step in ladder[:3]])
    return out


def _minutes_left(now: dt.datetime, flat_by: str) -> int:
    hh, mm = flat_by.split(":")
    return max(0, int(hh) * 60 + int(mm) - (now.hour * 60 + now.minute))


DEFAULT_STOP_PCT = 15.0   # options_stop_loss_pct when your rules don't set it (as in plan())


def as_trade(rec: dict, stop_pct: float = DEFAULT_STOP_PCT, outcome: Optional[dict] = None) -> dict:
    """A closed position as a journal trade: average sell price, option P&L x100, the reason and the grade.
    The stop is your options_stop_loss_pct off what you paid, so R-multiples match your rules."""
    sold = sum(x["qty"] for x in rec["sells"])
    avg = round(sum(x["qty"] * x["price"] for x in rec["sells"]) / sold, 4)
    return {"id": "held-%s" % rec["id"], "source": "desk", "date": rec["opened"][:10], "symbol": rec["symbol"],
            "qty": sold, "entry": rec["entry"], "entry_time": rec["opened"][11:16], "exit": avg,
            "exit_time": rec["sells"][-1]["at"][11:16], "stop": round(rec["entry"] * (1 - float(stop_pct) / 100), 2), "trigger": None,
            "note": rec.get("why") or "", "why": rec.get("why") or "", "grade": rec.get("grade"),
            "setup": None, "kind": "option", "side": rec["kind"], "contract": rec["contract"],
            "label": rec.get("label"), "expiry": rec.get("expiry"), "qty_start": rec.get("qty_start"),
            "sells": rec.get("sells") or [], "opened": rec.get("opened"), "context": rec.get("context"),
            **{k: rec[k] for k in ("play_id", "signal_entry", "signal_at") if rec.get(k) is not None},
            **{k: rec[k] for k in tradereview.FIELDS if rec.get(k)},
            **({"outcome": outcome} if outcome else {})}


def to_journal(rec: dict, path=JOURNAL, stop_pct: float = DEFAULT_STOP_PCT, outcome: Optional[dict] = None) -> dict:
    """Add (or replace) the closed position's trade in your journal, so limits, cool-down and results see it.
    outcome: the peak / low / milestones summary (tradestats.outcome), saved so results outlive the path file."""
    t = as_trade(rec, stop_pct, outcome)
    trades = [x for x in (read_json(path) or {}).get("trades", []) if x.get("id") != t["id"]] + [t]
    write_json(path, {"trades": sorted(trades, key=lambda x: (x["date"], x.get("entry_time") or ""))})
    return t
