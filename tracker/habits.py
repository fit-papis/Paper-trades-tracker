"""The eight habits of traders who last, measured from your own journal.

Knowing their expectancy, risking a small fixed % a trade, cutting losers instantly, pressing winners,
journaling every trade, sitting out bad days, mastering 1-2 setups and reading dealer positioning.
Pure functions: the CLI in track.py reads the files and passes the trades in.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Optional

OPTION_MULTIPLIER = 100
DEFAULT_LOCKOUT_LOSSES = 2
DEFAULT_SETUPS = ("orb",)
DEFAULT_TRAIL_PCT = 15.0
LOSER_SLACK_R = 1.1      # a loss bigger than this many R was not cut at the stop
GOOD_PAYOFF = 1.5        # average win at least 1.5x the average loss = winners were pressed
SETUP_WINDOW = 30        # the last 30 trades decide how many setups you're trading

GOOD, WARN, NONE = "good", "warn", "none"


# ---------------------------------------------------------------- risk
def risk_cap(cfg: dict, option: bool = False) -> Optional[float]:
    """The most one trade may lose: the dollar cap, lowered to max_risk_pct of the budget when that is set.
    For options, max_loss_per_option_trade_usd (null = none) replaces the stock cap."""
    if option and "max_loss_per_option_trade_usd" in cfg:
        cap = cfg["max_loss_per_option_trade_usd"]
    else:
        cap = cfg.get("max_loss_per_trade_usd")
    caps = [float(cap)] if cap else []
    pct, budget = cfg.get("max_risk_pct"), cfg.get("budget")
    if pct and budget:
        caps.append(round(float(budget) * float(pct) / 100, 2))
    return min(caps) if caps else None


def multiplier(trade: dict) -> float:
    return float(trade.get("multiplier") or (OPTION_MULTIPLIER if trade.get("kind") == "option" else 1))


def risk_usd(trade: dict) -> Optional[float]:
    entry, stop, qty = trade.get("entry"), trade.get("stop"), trade.get("qty")
    if entry is None or stop is None or not qty or entry <= stop:
        return None
    return round((float(entry) - float(stop)) * float(qty) * multiplier(trade), 2)


# ---------------------------------------------------------------- pressing winners
LADDER_STEPS_SHOWN = 3   # sell steps listed after the first half when the contract count isn't known yet


def sell_ladder(limit: float, qty: int, take_profit_pct: float, step_pct: Optional[float],
                step_share: float) -> list[dict]:
    """The sells, in order: half at the take profit, then step_share of the ORIGINAL count every step_pct
    more (gain over what you paid: +30%, +55%, +80%...) until nothing is left. qty 0 = count not known yet."""
    def rung(pct: float, n: int) -> dict:
        return {"pct": round(pct, 2), "at_px": round(limit * (1 + pct / 100), 2), "sell_qty": n}
    half = qty // 2 if qty >= 2 else 0
    out = [rung(take_profit_pct, half)]
    if not step_pct:
        return out
    each, left, k = (math.ceil(qty * step_share) if qty else 0), qty - half, 1
    while (left > 0 and qty >= 2) or (qty < 2 and k <= LADDER_STEPS_SHOWN):
        n = min(each, left) if qty >= 2 else 0
        out.append(rung(take_profit_pct + k * step_pct, n))
        left, k = left - n, k + 1
    return out


def press_plan(limit: float, qty: int, take_profit_pct: float, trail_pct: float = DEFAULT_TRAIL_PCT,
               step_pct: Optional[float] = None, step_share: float = 0.25) -> dict:
    """Scale out at the take-profit (then in steps, when step_pct is set), keep a runner with a breakeven stop that
    trails up. With one contract there is nothing to split: the stop goes to breakeven and trails instead."""
    if limit <= 0 or take_profit_pct <= 0:
        raise ValueError("limit and take profit must be positive")
    if step_pct is not None and (step_pct <= 0 or not 0 < step_share <= 1):
        raise ValueError("sell steps need a positive step and a share between 0 and 1")
    ladder = sell_ladder(limit, qty, take_profit_pct, step_pct, step_share)
    at, sell = ladder[0]["at_px"], ladder[0]["sell_qty"]
    return {"at_px": at, "sell_qty": sell, "runner_qty": max(0, qty - sell), "runner_stop_px": round(limit, 2),
            "trail_pct": float(trail_pct), "ladder": ladder, "step_pct": step_pct, "step_share": step_share,
            "first_trail_px": round(at * (1 - trail_pct / 100), 2)}


def trail_stop(entry: float, high: float, trail_pct: float) -> float:
    """The runner's stop: trail_pct under the highest price since the scale-out, never below breakeven."""
    return round(max(entry, high * (1 - trail_pct / 100)), 2)


# ---------------------------------------------------------------- sitting out bad days
DEFAULT_COOLDOWN_MIN = 15        # no new trade this long after a losing one closes
DEFAULT_GIVEBACK_PEAK_USD = 150  # once up this much on the day...
DEFAULT_GIVEBACK_SHARE = 0.5     # ...giving back this share of the best locks the day


def _closed_at(t: dict) -> Optional[int]:
    from tracker import journal
    return journal.parse_hhmm(t.get("exit_time") or t.get("entry_time"))


def giveback(closed: list[dict], cfg: dict) -> Optional[dict]:
    """{"peak", "now"} when today's running P&L peaked at the threshold or more and then gave back the set share."""
    peak_min = float(cfg.get("giveback_lock_peak_usd") or DEFAULT_GIVEBACK_PEAK_USD)
    share = float(cfg.get("giveback_lock_share") or DEFAULT_GIVEBACK_SHARE)
    running = peak = 0.0
    for t in sorted(closed, key=lambda t: _closed_at(t) or 0):
        running += t["pnl"]
        peak = max(peak, running)
    if peak >= peak_min and running <= peak * (1 - share):
        return {"peak": round(peak, 2), "now": round(running, 2)}
    return None


def cooldown(closed: list[dict], cfg: dict, now_min: Optional[int]) -> Optional[dict]:
    """{"until": "HH:MM", "left_min": n} while inside the wait after the latest losing trade closed."""
    wait = int(cfg.get("cooldown_after_loss_min", DEFAULT_COOLDOWN_MIN) or 0)
    if now_min is None or wait <= 0:
        return None
    ends = [m for m in (_closed_at(t) for t in closed if t["pnl"] < 0) if m is not None]
    if not ends:
        return None
    until = max(ends) + wait
    if not max(ends) <= now_min < until:
        return None
    return {"until": "%d:%02d" % divmod(until, 60), "left_min": until - now_min}


def lockout(trades_today: list[dict], cfg: dict, sit_out: Optional[dict] = None, today: str = "",
            now_min: Optional[int] = None) -> dict:
    """{"locked": bool, "why": str, "losses": n, "loss_usd": x}. Locked after N losing trades today,
    once today's closed losses reach the daily loss cap, after giving back half of a good day, when you chose to
    sit the day out, and for a short cool-down after each losing trade (now_min: minutes since midnight, NY)."""
    closed = [t for t in trades_today if t.get("pnl") is not None]
    losers = [t for t in closed if t["pnl"] < 0]
    loss_usd = round(-sum(t["pnl"] for t in losers), 2)
    after = int(cfg.get("lockout_after_losses") or DEFAULT_LOCKOUT_LOSSES)
    cap = cfg.get("max_daily_loss_usd")
    out = {"locked": False, "why": "", "losses": len(losers), "loss_usd": loss_usd, "after": after}
    if sit_out and sit_out.get("date") == today:
        return {**out, "locked": True, "why": "You chose to sit today out%s." % (
            ": " + sit_out["reason"] if sit_out.get("reason") else "")}
    if len(losers) >= after:
        return {**out, "locked": True, "why": "%d losing trades today (your limit is %d). Done for the day: bad days get"
                                              " worse when you keep swinging." % (len(losers), after)}
    if cap and loss_usd >= float(cap):
        return {**out, "locked": True, "why": "Today's losses $%.2f reached your $%.0f daily cap. Done for the day."
                                              % (loss_usd, float(cap))}
    gb = giveback(closed, cfg)
    if gb:
        return {**out, "locked": True, "giveback": gb, "why": "You were up $%.0f today and gave back half or more (now $%.0f)."
                " Done for the day: keep what's left." % (gb["peak"], gb["now"])}
    cd = cooldown(closed, cfg, now_min)
    if cd:
        return {**out, "locked": True, "cooldown": cd, "why": "Cool-down after a loss: no new trade until %s (%d min)."
                % (cd["until"], cd["left_min"])}
    return out


def lock_record(lock: dict, today: str) -> dict:
    """What trader-risk reads (trader/state/lock.json) to block new entries on a locked day.
    "until" is a cool-down's end, so the lock lapses by itself; "after" is your losing-trades limit."""
    rec = {"date": today, "locked": bool(lock.get("locked")), "why": lock.get("why") or "",
           "after": lock.get("after")}
    cd = lock.get("cooldown")
    return {**rec, "until": cd["until"]} if cd and cd.get("until") else rec


# ---------------------------------------------------------------- the scorecard
def _r(trade: dict) -> Optional[float]:
    rk, pnl = risk_usd(trade), trade.get("pnl")
    if trade.get("R") is not None:
        return trade["R"]
    return round(pnl / rk, 2) if rk and pnl is not None else None


def expectancy(trades: list[dict]) -> dict:
    """Per trade, on average: (win rate x average win) - (loss rate x average loss), in $ and in R."""
    closed = [t for t in trades if t.get("pnl") is not None]
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] <= 0]
    n = len(closed)
    if not n:
        return {"count": 0}
    avg = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    win_usd, loss_usd = avg([t["pnl"] for t in wins]), -avg([t["pnl"] for t in losses])
    rs = [r for r in (_r(t) for t in closed) if r is not None]
    win_r = avg([r for r in rs if r > 0])
    loss_r = -avg([r for r in rs if r <= 0])
    return {"count": n, "win_rate": round(100 * len(wins) / n, 1),
            "avg_win_usd": round(win_usd, 2), "avg_loss_usd": round(loss_usd, 2),
            "usd": round(sum(t["pnl"] for t in closed) / n, 2),
            "R": round(sum(rs) / len(rs), 2) if rs else None,
            "payoff": round(win_usd / loss_usd, 2) if wins and loss_usd > 0 else None,
            "avg_win_R": round(win_r, 2) if any(r > 0 for r in rs) else None,
            "avg_loss_R": round(loss_r, 2) if any(r <= 0 for r in rs) else None}


def by_setup(trades: list[dict]) -> list[dict]:
    groups: dict = defaultdict(list)
    for t in trades:
        groups[(t.get("setup") or "untagged").lower()].append(t)
    rows = [{"setup": k, **expectancy(v)} for k, v in groups.items()]
    return sorted(rows, key=lambda r: -r["count"])


def _row(key: str, title: str, status: str, line: str) -> dict:
    return {"key": key, "title": title, "status": status, "line": line}


def _expectancy_row(e: dict) -> dict:
    if not e.get("count"):
        return _row("expectancy", "Knowing your expectancy", NONE, "No closed trades yet. Log trades to learn it.")
    ok = e["usd"] > 0
    r = " (%+.2fR)" % e["R"] if e.get("R") is not None else ""
    return _row("expectancy", "Knowing your expectancy", GOOD if ok else WARN,
                "%s%.2f a trade%s over %d trades: win %s%%, avg win $%.2f, avg loss $%.2f."
                % ("+$" if e["usd"] >= 0 else "-$", abs(e["usd"]), r, e["count"], e["win_rate"],
                   e["avg_win_usd"], e["avg_loss_usd"]))


def _risk_row(trades: list[dict], cfg: dict) -> dict:
    sized = [(t, risk_usd(t)) for t in trades]
    sized = [(t, r) for t, r in sized if r is not None]
    pct = cfg.get("max_risk_pct")
    label = "Risking ≤%g%% a trade" % pct if pct else "Risking a small fixed amount"
    if not sized:
        return _row("risk", label, NONE, "No trades with a stop logged: risk can't be measured without one.")
    over = [t for t, r in sized if r > (risk_cap(cfg, t.get("kind") == "option") or math.inf) + 0.01]
    worst = max(r for _, r in sized)
    budget = float(cfg.get("budget") or 0)
    share = " (%.1f%% of budget)" % (100 * worst / budget) if budget else ""
    return _row("risk", label, WARN if over else GOOD,
                "%d of %d trades risked more than your cap. Biggest risk $%.2f%s."
                % (len(over), len(sized), worst, share))


def _cut_row(trades: list[dict]) -> dict:
    losers = [(t, _r(t)) for t in trades if (t.get("pnl") or 0) < 0]
    rated = [(t, r) for t, r in losers if r is not None]
    if not rated:
        return _row("cut", "Cutting losers instantly", NONE, "No losing trades with a stop logged yet.")
    late = [t for t, r in rated if r < -LOSER_SLACK_R]
    return _row("cut", "Cutting losers instantly", WARN if late else GOOD,
                "%d of %d losers ran past the stop (worse than -%.1fR). Worst %+.2fR."
                % (len(late), len(rated), LOSER_SLACK_R, min(r for _, r in rated)))


def _press_row(e: dict) -> dict:
    if e.get("payoff") is None:
        return _row("press", "Pressing winners", NONE, "Needs at least one win and one loss to compare.")
    return _row("press", "Pressing winners", GOOD if e["payoff"] >= GOOD_PAYOFF else WARN,
                "Average win is %.2fx the average loss (aim for %.1fx+): scale out half at the take profit, trail the rest."
                % (e["payoff"], GOOD_PAYOFF))


def _journal_row(trades: list[dict], unsynced: int) -> dict:
    if not trades and not unsynced:
        return _row("journal", "Journaling every trade", NONE, "Nothing logged yet.")
    full = [t for t in trades if t.get("stop") is not None and (t.get("setup") or t.get("note"))]
    bad = unsynced or len(full) < len(trades)
    extra = " %d fill(s) not in the journal yet: press Add today's fills." % unsynced if unsynced else ""
    return _row("journal", "Journaling every trade", WARN if bad else GOOD,
                "%d of %d trades have a stop and a setup or note.%s" % (len(full), len(trades), extra))


def _sit_out_row(trades: list[dict], cfg: dict) -> dict:
    after = int(cfg.get("lockout_after_losses") or DEFAULT_LOCKOUT_LOSSES)
    days: dict = defaultdict(list)
    for t in trades:
        days[t.get("date")].append(t)
    if not days:
        return _row("sitout", "Sitting out bad days", NONE, "Locks new trades after %d losses in a day." % after)
    kept_going = 0
    for day in days.values():
        losses = 0
        for t in sorted(day, key=lambda x: str(x.get("entry_time") or "")):
            if losses >= after:
                kept_going += 1
                break
            losses += 1 if (t.get("pnl") or 0) < 0 else 0
    return _row("sitout", "Sitting out bad days", WARN if kept_going else GOOD,
                "%d of %d trading days kept going after %d losses. The app now locks new trades at %d."
                % (kept_going, len(days), after, after))


def _setups_row(trades: list[dict], cfg: dict) -> dict:
    mine = [s.lower() for s in (cfg.get("my_setups") or DEFAULT_SETUPS)]
    recent = trades[-SETUP_WINDOW:]
    if not recent:
        return _row("setups", "Mastering 1-2 setups", NONE, "Your setups: %s." % ", ".join(mine))
    off = [t for t in recent if (t.get("setup") or "").lower() not in mine]
    used = sorted({(t.get("setup") or "untagged").lower() for t in recent})
    return _row("setups", "Mastering 1-2 setups", WARN if off or len(used) > 2 else GOOD,
                "Last %d trades used %s. %d were outside your setups (%s)."
                % (len(recent), ", ".join(used), len(off), ", ".join(mine)))


def scorecard(trades: list[dict], cfg: dict, unsynced: int = 0) -> dict:
    """Eight rows, one per habit, each good / warn / none with a plain line. Facts from the trades only."""
    trades = sorted(trades, key=lambda t: (str(t.get("date")), str(t.get("entry_time") or "")))
    e = expectancy(trades)
    rows = [
        _expectancy_row(e), _risk_row(trades, cfg), _cut_row(trades), _press_row(e),
        _journal_row(trades, unsynced), _sit_out_row(trades, cfg), _setups_row(trades, cfg),
        _row("dealers", "Reading dealer positioning", NONE,
             "Check the Dealer levels box on the trade card: call wall, put wall and gamma flip."),
    ]
    return {"rows": rows, "expectancy": e, "setups": by_setup(trades),
            "good": sum(1 for r in rows if r["status"] == GOOD)}


# ---------------------------------------------------------------- the pre-trade checklist
MANUAL_ITEMS = (
    ("why", "I wrote down why I'm taking this (it goes in the journal)"),
    ("cut", "If it hits the stop I sell. No moving it, no hoping"),
    ("press", "At the take profit I sell half, then more each step, and trail the rest"),
    ("dealers", "I looked at the dealer levels: no wall right in the way"),
)


def checklist(cfg: dict, lock: dict, setup: Optional[str], risk: Optional[float], option: bool,
              has_stop: bool) -> dict:
    """Auto items the tracker can check, plus the ones only you can tick. The card stays closed until all pass."""
    cap = risk_cap(cfg, option)
    mine = [s.lower() for s in (cfg.get("my_setups") or DEFAULT_SETUPS)]
    auto = [
        {"key": "risk", "ok": risk is not None and (cap is None or risk <= cap + 0.01),
         "label": "Risk $%s ≤ your $%s cap" % ("%.2f" % risk if risk is not None else "?", "%.0f" % cap if cap else "–")},
        {"key": "stop", "ok": has_stop, "label": "Stop is set before you buy"},
        {"key": "setup", "ok": bool(setup) and setup.lower() in mine,
         "label": "Setup %s is one of yours (%s)" % ((setup or "none").upper(), ", ".join(m.upper() for m in mine))},
        {"key": "day", "ok": not lock.get("locked"),
         "label": lock.get("why") or "Not a bad day: %d loss(es) of %d" % (lock.get("losses", 0), lock.get("after", 2))},
    ]
    return {"auto": auto, "manual": [{"key": k, "label": v} for k, v in MANUAL_ITEMS],
            "passed": all(a["ok"] for a in auto), "cap": cap}
