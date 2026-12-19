"""What the market looked like when you marked a trade taken, saved with the trade (it can't be rebuilt later):
the session window, SPY's gamma regime, the index lean, the stock's opening range and chase limits, its nearest
walls, and the cost against your per-trade limit. Worked out here on the server, never taken from the page.
Every piece is read on its own; one that can't be read is left out and named in "missing".
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Callable, Optional

from tracker import clock, keylevels, leanline, orbdata

log = logging.getLogger(__name__)


def _gamma(get_levels: Callable, now: dt.datetime) -> Optional[dict]:
    lv = get_levels("SPY", now)
    if not lv or lv.get("error") or lv.get("regime") is None:
        return None
    return {"regime": lv["regime"], "flip": lv.get("flip"), "to_flip_pct": (lv.get("to_flip") or {}).get("pct"),
            "state": (lv.get("freshness") or {}).get("state")}


def _lean(lean_page: Callable, or_minutes: int, now: dt.datetime) -> Optional[dict]:
    page = lean_page(or_minutes, now)
    cur = page.get("now") if page and not page.get("error") and page.get("live") else None
    if not cur:
        return None
    return {k: cur.get(k) for k in ("lean", "weight", "posture", "rule_id", "time")}


def _stock(symbol: str, orb_page: Callable, get_levels: Callable, or_minutes: int, chase_pct: float,
           now: dt.datetime) -> tuple[Optional[dict], Optional[dict]]:
    orb = orb_page(symbol, or_minutes, chase_pct, now)
    rng = None
    if orb and not orb.get("error") and orb.get("live") and orb.get("range"):
        rng = {"high": orb["range"]["high"], "low": orb["range"]["low"], "chase_limit": orb.get("chase_limit"),
               "chase_limit_put": orb.get("chase_limit_put")}
    lv = get_levels(symbol, now)
    walls = None
    if lv and not lv.get("error"):
        near = lv.get("nearest") or {}
        walls = {"call_wall": lv.get("call_wall"), "put_wall": lv.get("put_wall"), "flip": lv.get("flip"),
                 "above": (near.get("above") or {}).get("key"), "above_pct": (near.get("above") or {}).get("pct"),
                 "below": (near.get("below") or {}).get("key"), "below_pct": (near.get("below") or {}).get("pct")}
    return rng, walls


def snapshot(rec: dict, cfg: dict, now: Optional[dt.datetime] = None, get_levels: Callable = keylevels.get,
             lean_page: Callable = leanline.page, orb_page: Callable = orbdata.page) -> dict:
    """The context for one new position (rec as held.new_position made it)."""
    now = now or clock.now_ny()
    or_min, chase = int(cfg.get("or_minutes") or 30), float(cfg.get("chase_limit_pct") or 1.0)
    out = {"at": now.isoformat(timespec="minutes"), "window": clock.window_state(now, cfg)[0],
           "cost": round(rec["entry"] * 100 * rec["qty_start"], 2),
           "max_order": cfg.get("max_option_order_usd"), "stock_at": rec.get("stock_at_entry")}
    missing = []
    parts = (("gamma", lambda: _gamma(get_levels, now)), ("lean", lambda: _lean(lean_page, or_min, now)))
    for name, read in parts:
        try:
            out[name] = read()
        except Exception as e:  # noqa: BLE001 - context is extra; the trade is saved either way
            log.info("entry context %s: %r", name, e)
            out[name] = None
        if out[name] is None:
            missing.append(name)
    try:
        out["range"], out["walls"] = _stock(rec["symbol"], orb_page, get_levels, or_min, chase, now)
    except Exception as e:  # noqa: BLE001
        log.info("entry context %s: %r", rec["symbol"], e)
        out["range"], out["walls"] = None, None
    missing += [k for k in ("range", "walls") if out[k] is None]
    return {**out, "missing": missing}


def rules_check(rec: dict, ctx: Optional[dict]) -> list[dict]:
    """Your rules at the moment of entry: [{"rule", "ok": True / False / None (not recorded)}]."""
    if not ctx:
        return [{"rule": "Entry context", "ok": None, "why": "Not recorded for this trade."}]
    kind, lean, rng = rec.get("kind"), ctx.get("lean") or {}, ctx.get("range") or {}
    stock = ctx.get("stock_at")
    out = [{"rule": "In your entry window", "ok": ctx.get("window") == "open", "why": "Window: %s" % ctx.get("window")}]
    if ctx.get("max_order"):
        out.append({"rule": "Under $%g a trade" % ctx["max_order"], "ok": ctx["cost"] <= ctx["max_order"],
                    "why": "Cost $%.0f" % ctx["cost"]})
    limit = rng.get("chase_limit") if kind == "call" else rng.get("chase_limit_put")
    if limit and stock:
        ok = stock <= limit if kind == "call" else stock >= limit
        out.append({"rule": "Inside the chase limit", "ok": ok, "why": "Stock %.2f, limit %.2f" % (stock, limit)})
    else:
        out.append({"rule": "Inside the chase limit", "ok": None, "why": "Range or stock price not recorded."})
    want = "calls" if kind == "call" else "puts"
    if lean.get("lean"):
        ok = lean["lean"] == want and lean.get("posture") != "sit_aside"
        out.append({"rule": "With the index lean", "ok": ok,
                    "why": "Lean %s%s (%s)" % (lean["lean"], " · sit aside" if lean.get("posture") == "sit_aside" else "",
                                               lean.get("rule_id"))})
    else:
        out.append({"rule": "With the index lean", "ok": None, "why": "No lean yet at entry."})
    return out
