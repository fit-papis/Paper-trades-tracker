"""Today's plan as one trade card: the numbers you type into Robinhood, and whether you may place it.

Built only from files the plan step already wrote (plan.json, orders.json, state/risk.json, timemachine.json).
This module reads nothing and places nothing.
"""

from __future__ import annotations

from typing import Optional

FILL_WAIT_MIN = 5  # cancel an unfilled limit buy after this many minutes rather than chase it


def _pct(v: object) -> Optional[int]:
    return None if v is None else round(float(v) * 100)


def _odds(tm: dict) -> Optional[dict]:
    mc = tm.get("mc") or {}
    if mc.get("p_target") is None:
        return None
    return {"target": _pct(mc["p_target"]), "stop": _pct(mc["p_stop"]), "neither": _pct(mc.get("p_neither")),
            "replays": mc.get("replays"), "avg_R": mc.get("avg_R"), "verdict": tm.get("verdict") or ""}


def _verdict(plan: dict, order: Optional[dict], risk: dict, today: str) -> tuple[str, list[str]]:
    """("GO" | "DON'T PLACE", reasons)."""
    if not order:
        return "DON'T PLACE", ["No order was sized. Run Plan it again and read the Size step."]
    result = next((r for r in risk.get("results", []) if r.get("index") == 1), None)
    if risk.get("date") != today or not result or result.get("symbol") != plan["symbol"]:
        return "DON'T PLACE", ["The risk check hasn't run on this plan today. Run Plan it again."]
    if result.get("verdict") != "PASS":
        return "DON'T PLACE", [_plain(r) for r in result.get("reasons") or ["risk check blocked it"]]
    return "GO", []


def _plain(reason: str) -> str:
    """trader-risk reasons start with a rule key ("window: ..."); drop it."""
    head, sep, rest = reason.partition(": ")
    return (rest[:1].upper() + rest[1:]) if sep and " " not in head else reason


def last_try(entry: Optional[dict], plan: dict, today: str, attempt: Optional[dict] = None) -> Optional[dict]:
    """The stock you last pressed Plan it on, when it didn't become this plan (no breakout yet, or a chase).
    attempt.json (written by Plan it) has the exact reason; entry.json is the fallback."""
    attempt = attempt or {}
    if attempt.get("date") == today and attempt.get("symbol"):
        if attempt.get("outcome") == "planned" or attempt["symbol"] == plan.get("symbol"):
            return None
        return {"symbol": attempt["symbol"], "status": attempt.get("outcome"), "why": attempt.get("why") or "",
                "at": attempt.get("at")}
    entry = entry or {}
    sym = entry.get("symbol")
    if not sym or str(entry.get("date") or "")[:10] != today or sym == plan.get("symbol"):
        return None
    if entry.get("status") == "triggered":
        why = "it broke out, but wasn't planned: most likely it already ran past your chase limit. See Output."
    else:
        why = "no breakout yet: %s." % (entry.get("reason") or entry.get("status") or "waiting")
    return {"symbol": sym, "status": entry.get("status"), "why": why, "at": None}


def card(plan: Optional[dict], orders: Optional[dict], risk: Optional[dict], tm: Optional[dict],
         tcfg: dict, today: str, session: Optional[dict] = None, entry: Optional[dict] = None,
         attempt: Optional[dict] = None) -> dict:
    """Everything needed to place today's plan by hand, or {"verdict": "NO PLAN"}."""
    plan, risk, tm = plan or {}, risk or {}, tm or {}
    tried = last_try(entry, plan, today, attempt)
    if plan.get("date") != today or not plan.get("symbol"):
        return {"verdict": "NO PLAN", "last_try": tried,
                "reasons": ["No plan today. Pick a BUY tile and press Plan it."]}
    order = next((o for o in (orders or {}).get("orders", []) if o.get("symbol") == plan["symbol"]), None)
    verdict, reasons = _verdict(plan, order, risk, today)
    entry, stop, target = float(plan["entry"]), float(plan["stop"]), float(plan["target"])
    shares = int(float(order["qty"])) if order else 0
    risk_ps = round(entry - stop, 2)
    result = next((r for r in risk.get("results", []) if r.get("index") == 1), {}) if verdict == "GO" else {}
    return {
        "verdict": verdict,
        "reasons": reasons,
        "warnings": [_plain(w) for w in result.get("warnings", [])],
        "symbol": plan["symbol"],
        "setup": plan.get("setup"),
        "signal_time": plan.get("entry_time"),
        "shares": shares,
        "entry": entry,
        "max_entry": round(entry * (1 + float(tcfg["chase_limit_pct"]) / 100), 2),
        "stop": stop,
        "stop_why": plan.get("stop_label") or "",
        "target": target,
        "target_why": plan.get("target_label") or "",
        "flat_by": plan.get("flat_by"),
        "cost": round(entry * shares, 2),
        "risk_per_share": risk_ps,
        "max_loss": round(risk_ps * shares, 2),
        "max_gain": round((target - entry) * shares, 2),
        "reward_risk": plan.get("reward_risk"),
        "fill_wait_min": FILL_WAIT_MIN,
        "odds": _odds(tm),
        "session": _session(session, plan["symbol"], today),
        "last_try": tried,
    }


def _session(s: Optional[dict], symbol: str, today: str) -> Optional[dict]:
    """The session the plan was made in (trader/session.json), if it's this plan's."""
    if not s or s.get("date") != today or s.get("symbol") != symbol:
        return None
    return {k: s.get(k) for k in ("session", "label", "span", "setup", "notes", "timeframes")}


def text(c: dict) -> list[str]:
    """The card as a few terminal lines."""
    tried = (["NO TRADE on %s: %s" % (c["last_try"]["symbol"], c["last_try"]["why"]),
              "(Your earlier %s plan is below.)" % c["symbol"] if c["verdict"] != "NO PLAN" else ""]
             if c.get("last_try") else [])
    tried = [t for t in tried if t]
    if c["verdict"] == "NO PLAN":
        return tried + c["reasons"]
    head = "%s  %s: buy %d share(s), limit $%.2f" % (c["verdict"], c["symbol"], c["shares"], c["entry"])
    if c.get("session"):
        head += "  [%s]" % c["session"]["label"]
    lines = [head, "  stop $%.2f   target $%.2f   out by %s" % (c["stop"], c["target"], c["flat_by"]),
             "  risk $%.2f to make $%.2f (%s:1). Skip it if the price is already over $%.2f."
             % (c["max_loss"], c["max_gain"], c["reward_risk"], c["max_entry"])]
    if c["odds"]:
        o = c["odds"]
        lines.append("  Replays: target first %s%%, stop first %s%%, neither by %s %s%%."
                     % (o["target"], o["stop"], c["flat_by"], o["neither"]))
    lines += ["  Why not: " + r for r in c["reasons"]]
    return tried + lines
