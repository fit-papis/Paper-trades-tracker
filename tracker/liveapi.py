"""The Live Desk's extra endpoints: per-stock context (volume, strength vs the market, expected move, IV rank),
the options you hold (live card), skipped signals and the Health page. Every input is checked here; nothing
places an order.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from tracker import bars, clock, events, health, held, indicators, insights, optchain, secure
from tracker.skills import TRADER, read_json

log = logging.getLogger("liveapi")

CONTEXT_TTL_S = 60
MAX_SYMBOLS = 12
MARKET = ("SPY", "QQQ")
HELD_MARK_TTL_S = 30
_lock = threading.Lock()
_context: dict = {}     # symbol -> (read at, context)
_marks: dict = {}       # contract -> (read at, mark)


def _symbols(raw: object) -> list[str]:
    out = []
    for s in str(raw or "").upper().split(","):
        s = s.strip()
        if s and held.SYMBOL_RE.fullmatch(s) and s not in out:
            out.append(s)
    return out[:MAX_SYMBOLS]


def _cached(store: dict, key: str, ttl: float):
    with _lock:
        hit = store.get(key)
    return hit[1] if hit and time.time() - hit[0] < ttl else None


def _put(store: dict, key: str, value) -> None:
    with _lock:
        store[key] = (time.time(), value)


def _day_change(sym: str, today: str) -> tuple[Optional[float], list]:
    try:
        rows = bars.intraday(sym, today)
    except bars.BarsError as e:
        log.warning("context: %s bars: %s", sym, e)
        return None, []
    return indicators.change_pct(rows, today), rows


def _one(sym: str, now, market: dict) -> dict:
    hit = _cached(_context, sym, CONTEXT_TTL_S)
    if hit:
        return hit
    today, now_min = now.date().isoformat(), now.hour * 60 + now.minute
    chg, rows = _day_change(sym, today)
    out = {"symbol": sym, "change_pct": chg, "rvol": indicators.rvol(rows, today, now_min),
           "rs": indicators.rel_strength(chg, market.get("SPY"), market.get("QQQ")) if sym not in MARKET else None}
    try:
        out.update(indicators.vol_summary(sym, _weekly_chain(sym, now), today, now=now, live=_settled(now)))
    except optchain.ChainError as e:
        out["vol_error"] = str(e)[:120]
    _put(_context, sym, out)
    return out


def _weekly_chain(sym: str, now) -> dict:
    """The same expiry the desk's option rows use (not a same-day one, whose prices say little)."""
    from tracker import options
    first = optchain.chain(sym)
    exp = options.pick_expiry(first.get("expirations") or [], now.date(), "weekly")
    return first if not exp or exp == first.get("expiry") else optchain.chain(sym, exp)


def context(q: dict) -> tuple[int, dict]:
    syms = _symbols(q.get("symbols"))
    if not syms:
        return 400, {"error": "no tickers"}
    now = clock.now_ny()
    today = now.date().isoformat()
    market = {}
    for m in MARKET:
        hit = _cached(_context, "~" + m, CONTEXT_TTL_S)
        if hit is None:
            hit = {"chg": _day_change(m, today)[0]}
            _put(_context, "~" + m, hit)
        market[m] = hit["chg"]
    return 200, {"market": market, "stocks": {s: _one(s, now, market) for s in syms}}


# ---------------------------------------------------------------- held options
def _mark(rec: dict) -> Optional[float]:
    hit = _cached(_marks, rec["contract"], HELD_MARK_TTL_S)
    if hit is not None:
        return hit
    try:
        first = optchain.chain(rec["symbol"])
        exp = next((e for e in first.get("expirations") or []
                    if time.strftime("%Y-%m-%d", time.gmtime(e)) == rec["expiry"]), None)
        ch = first if exp is None or exp == first.get("expiry") else optchain.chain(rec["symbol"], exp)
    except optchain.ChainError as e:
        log.warning("held: %s: %s", rec["contract"], e)
        return None
    for c in (ch.get("calls") or []) + (ch.get("puts") or []):
        if c.get("contractSymbol") == rec["contract"]:
            bid, ask = c.get("bid") or 0, c.get("ask") or 0
            mark = round((bid + ask) / 2, 2) if bid > 0 and ask >= bid else (c.get("lastPrice") or None)
            _put(_marks, rec["contract"], mark)
            return mark
    return None


def held_page(cfg: dict) -> dict:
    now = clock.now_ny()
    flat = events.flat_by(now.date().isoformat(), cfg.get("flat_by") or "15:55")
    out = []
    for rec in held.load()["open"]:
        mark = _mark(rec)
        if mark:
            held.note_high(rec["id"], mark)
            rec = next((r for r in held.load()["open"] if r["id"] == rec["id"]), rec)
        out.append(held.plan(rec, mark, cfg, now, flat))
    return {"held": out, "flat_by": flat}


def held_change(body: dict) -> dict:
    """{"op": "add", ...the contract...} | {"op": "sell", "id", "qty", "price"} | {"op": "remove", "id"}."""
    op, now = body.get("op"), clock.now_ny()
    if op == "add":
        rec = held.add(body, now)
        secure.audit("held add", {"contract": rec["contract"], "qty": rec["qty_start"], "price": rec["entry"]})
        return {"ok": True, "id": rec["id"]}
    if op == "sell":
        rec = held.sell(str(body.get("id")), body.get("qty"), body.get("price"), now)
        secure.audit("held sell", {"contract": rec["contract"], "qty": body.get("qty"), "price": body.get("price")})
        return {"ok": True, "left": rec["qty_left"]}
    if op == "remove":
        held.remove(str(body.get("id")))
        secure.audit("held remove", {"id": body.get("id")})
        return {"ok": True}
    raise ValueError("unknown change")


# ---------------------------------------------------------------- skips
def skip_change(body: dict) -> dict:
    rec = insights.skip_record(body.get("symbol"), body.get("side"), body.get("price"), body.get("level"),
                               body.get("reason"), clock.now_ny())
    insights.add_skip(rec)
    secure.audit("skip", rec)
    return {"ok": True}


# ---------------------------------------------------------------- health
def health_page(live) -> dict:
    status = dict(live.status) if live else {}
    rep = health.report(status, bool(live) and _open())
    rep["audit_log"] = _audit_tail()
    return rep


IV_FROM_MIN, IV_UNTIL_MIN = 9 * 60 + 45, 15 * 60 + 45   # skip the open's and close's jumpy quotes


def _settled(now) -> bool:
    from tracker import livestream
    return livestream.market_open(now) and IV_FROM_MIN <= now.hour * 60 + now.minute <= IV_UNTIL_MIN


def _open() -> bool:
    from tracker import livestream
    return livestream.market_open(clock.now_ny())


def _audit_tail(n: int = 10) -> list[dict]:
    from tracker.skills import read_jsonl
    return read_jsonl(secure.AUDIT)[-n:][::-1]


def events_page() -> dict:
    today = clock.now_ny().date().isoformat()
    return {"today": events.on_day(today), "upcoming": events.upcoming(today), "own_file": str(TRADER / "events.json"),
            "own": bool(read_json(TRADER / "events.json"))}
