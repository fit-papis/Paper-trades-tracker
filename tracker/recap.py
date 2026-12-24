"""The session recap (from 4:05 PM, or any past day): stat tiles, your trades grouped by how far they ran, and
which SPY levels price touched that day. The lean timeline for the day comes from /api/lean on the page.
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Optional

from tracker import clock, entryctx, freshness, orbdata, tradestats

RECAP_FROM = dt.time(16, 5)


def recap_day(now: dt.datetime, asked: Optional[str] = None) -> str:
    """The asked day, else today from 4:05 PM on a trading day, else the last trading day before today."""
    if asked:
        return dt.date.fromisoformat(asked).isoformat()
    today = now.date()
    if today.isoformat() in tradestats.sessions_back(today, 1) and now.time() >= RECAP_FROM:
        return today.isoformat()
    return max(tradestats.sessions_back(today - dt.timedelta(days=1), 1))


def touched(candles: list, levels: dict) -> list[dict]:
    """Each named level and the first 5-minute bar that traded through it (or None)."""
    out = []
    for name, price in levels.items():
        if price is None:
            continue
        hit = next((c for c in candles if c[3] <= price <= c[2]), None)
        out.append({"level": name, "price": price, "at": hit[0][11:16] if hit else None})
    return out


def _levels(orb: dict) -> dict:
    lv, rng = orb.get("levels") or {}, orb.get("range") or {}
    return {"Range high": rng.get("high"), "Range low": rng.get("low"), "Previous close": orb.get("prev_close"),
            "Gamma flip": lv.get("flip"), "Call wall": lv.get("call_wall"), "Put wall": lv.get("put_wall"),
            "Max pain": lv.get("max_pain")}


def build(rows: list[dict], cfg: dict, day: str, orb: Optional[dict]) -> dict:
    """Pure: the recap for one day from gathered trades and SPY's chart data."""
    steps = tradestats.ladder_steps(cfg)
    mine = [r for r in rows if r["date"] == day]
    vals = [r["pnl"] for r in mine if r["pnl"] is not None]
    broke = [r for r in mine if any(c["ok"] is False for c in entryctx.rules_check({"kind": r["side"]}, r["context"]))]
    order = ["+%g%%+" % steps[-1]] + ["+%g%%" % s for s in reversed(steps[:-1])] + \
        ["under +%g%%" % steps[0], "stopped", "unpriced"]
    groups = []
    for b in order:
        rows_b = [r for r in mine if tradestats.band(r["outcome"], steps) == b and not r.get("repeat_of")]
        if rows_b:
            groups.append({"band": b, "trades": [{k: r[k] for k in ("id", "label", "entry_time", "entry", "side", "status", "pnl")}
                                                 | {"outcome": _short(r["outcome"])} for r in rows_b]})
    spy = None
    if orb and not orb.get("error") and orb.get("day") == day:
        spy = {"touched": touched(orb.get("candles") or [], _levels(orb)), "levels_state": orb.get("levels_state")}
    return {"day": day, "tiles": {"trades": len(mine), "wins": sum(1 for v in vals if v > 0), "closed": len(vals),
                                  "pnl": round(sum(vals), 2) if vals else None, "rules_broken": len(broke)},
            "ladder": tradestats.stats(mine, cfg)["ladder"] if mine else [], "groups": groups, "spy": spy,
            "repeats": [{k: r[k] for k in ("id", "label", "entry_time", "repeat_of")} for r in mine if r.get("repeat_of")],
            "spy_note": None if spy else "SPY's bars for %s aren't available here (only the last few sessions are)." % day}


def _short(o: Optional[dict]) -> Optional[dict]:
    if not o:
        return None
    return {k: o[k] for k in ("peak_pct", "peak_at", "low_pct", "best_step", "stopped", "day_peak_pct", "spark")}


def page(cfg: dict, asked: Optional[str] = None, now: Optional[dt.datetime] = None,
         gather: Callable = tradestats.gather, orb_page: Callable = orbdata.page) -> dict:
    now = now or clock.now_ny()
    day = recap_day(now, asked)
    try:
        orb = orb_page("SPY", int(cfg.get("or_minutes") or 30), float(cfg.get("chase_limit_pct") or 1.0), now)
    except Exception:  # noqa: BLE001 - the recap still shows your trades without SPY
        orb = None
    out = build(gather(cfg), cfg, day, orb)
    final = day < now.date().isoformat() or now.time() >= RECAP_FROM
    spy_ok = bool(out.get("spy"))
    coverage = {"trades": freshness.section(1, 1),
                "spy": freshness.section(int(spy_ok), 1, reason=None if spy_ok else out.get("spy_note")),
                "session": freshness.section(int(final), 1, pending=not final,
                                             reason=None if final else "The session is still open.")}
    from tracker import events
    return {**out, "final": final, "coverage": coverage, "close": events.close_time(day)}
