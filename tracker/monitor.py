"""Your own watchlist (trader/monitor.json) and the signal board over it plus the focus list.

The board covers, in order: what you hold, today's plan, the focus list, then your watchlist.
"""

from __future__ import annotations

import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from tracker import premarket, bars, callouts, signals, vix, watchtext
from tracker.skills import APP_ROOT, TRADER, read_json, write_json

# One watchlist for live and practice: practice runs on a copy of trader/, but your list is always the real one.
WATCHLIST_FILE = APP_ROOT / "trader" / "monitor.json"
MONITOR = WATCHLIST_FILE
UNIVERSE = TRADER / "universe.txt"
CALLOUTS = TRADER / "callouts.json"
MAX_WATCH = 25
MAX_BOARD = 32
FETCH_WORKERS = 4
SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


def norm(symbol: str) -> str:
    s = str(symbol or "").strip().upper().lstrip("$")
    if not SYMBOL_RE.fullmatch(s):
        raise ValueError("ticker must look like TSLA or BRK.B")
    return s


def universe() -> frozenset:
    """Tickers the scanner knows (trader/universe.txt, "SYM|Name" per line)."""
    try:
        lines = UNIVERSE.read_text().splitlines()
    except OSError:
        return frozenset()
    return frozenset(l.split("|", 1)[0].strip().upper() for l in lines if l.strip())


def _items() -> list[dict]:
    """Every stored entry, expired or not. An old {"symbols": [...]} file means "keep" for each."""
    doc = read_json(MONITOR) or {}
    items = doc.get("items")
    if items is None:
        items = [{"symbol": s, "until": None, "note": ""} for s in doc.get("symbols", [])]
    return [i for i in items if SYMBOL_RE.fullmatch(str(i.get("symbol", "")))]


def active(today: str) -> list[dict]:
    """Entries still on the list today: {symbol, until (None = until removed), note, added}."""
    return [i for i in _items() if not i.get("until") or i["until"] >= today]


def load(today: Optional[str] = None) -> list[str]:
    return [i["symbol"] for i in active(today or dt.date.today().isoformat())]


def _save(items: list[dict], today: str) -> list[dict]:
    kept = [i for i in items if not i.get("until") or i["until"] >= today]  # drop the expired on every write
    write_json(MONITOR, {"items": kept})
    return kept


def _later(a: Optional[str], b: Optional[str]) -> Optional[str]:
    return None if a is None or b is None else max(a, b)


def add_many(entries: list[dict], span: str, today: dt.date) -> dict:
    """Add {symbol, note} entries for the day, the week, or to keep. Re-adding extends the date.
    Returns {"added": [...], "extended": [...], "full": [...], "items": [...]}."""
    until = watchtext.expiry(span, today)
    iso = today.isoformat()
    items = active(iso)
    by_sym = {i["symbol"]: i for i in items}
    added, extended, full = [], [], []
    for e in entries:
        sym, note = norm(e["symbol"]), str(e.get("note") or "")[:watchtext.MAX_NOTE]
        if sym in by_sym:
            old = by_sym[sym]
            by_sym[sym] = {**old, "until": _later(old.get("until"), until), "note": note or old.get("note", "")}
            extended.append(sym)
        elif len(by_sym) >= MAX_WATCH:
            full.append(sym)
        else:
            by_sym[sym] = {"symbol": sym, "until": until, "note": note, "added": iso}
            added.append(sym)
    kept = _save(list(by_sym.values()), iso)
    return {"added": added, "extended": extended, "full": full, "until": until, "items": kept}


def add(symbol: str, span: str = "keep", today: Optional[dt.date] = None) -> list[str]:
    res = add_many([{"symbol": symbol}], span, today or dt.date.today())
    if res["full"]:
        raise ValueError("your watchlist holds %d tickers; remove one first" % MAX_WATCH)
    return [i["symbol"] for i in res["items"]]


def remove(symbol: str, today: Optional[dt.date] = None) -> list[str]:
    sym, iso = norm(symbol), (today or dt.date.today()).isoformat()
    return [i["symbol"] for i in _save([i for i in active(iso) if i["symbol"] != sym], iso)]


def clear(today: Optional[dt.date] = None) -> list[str]:
    _save([], (today or dt.date.today()).isoformat())
    return []


def positions(today: str) -> dict:
    """{symbol: {entry, stop, target}} for what you hold. Levels come from today's plan when it matches."""
    plan = read_json(TRADER / "plan.json") or {}
    plan = plan if plan.get("date") == today else {}
    held = {}
    for p in (read_json(TRADER / "portfolio.json") or {}).get("positions", []):
        sym = str(p.get("symbol") or p.get("ticker") or "").upper()
        if not SYMBOL_RE.fullmatch(sym) or not float(p.get("shares") or 0):
            continue
        levels = plan if plan.get("symbol") == sym else {}
        held[sym] = {"entry": levels.get("entry") or p.get("avg_price"), "stop": levels.get("stop"),
                     "target": levels.get("target")}
    return held


def board_symbols(today: str, held: dict) -> list[tuple[str, str]]:
    """(symbol, source) pairs, deduplicated, at most MAX_BOARD."""
    plan = read_json(TRADER / "plan.json") or {}
    foc = read_json(TRADER / "focus.json") or {}
    focus = [h["symbol"] for h in foc.get("hits", [])] if foc.get("date") == today else []  # only this morning's
    ordered = ([(s, "held") for s in held]
               + ([(plan["symbol"], "plan")] if plan.get("date") == today and plan.get("symbol") else [])
               + [(s, "focus") for s in focus] + [(s, "watch") for s in load(today)]
               + [(c["symbol"], "callout") for c in callout_day(today).get("calls", [])])
    seen, out = set(), []
    for sym, src in ordered:
        if sym not in seen and SYMBOL_RE.fullmatch(str(sym)):
            seen.add(sym)
            out.append((sym, src))
    return out[:MAX_BOARD]


def callout_day(today: str) -> dict:
    """Today's levels from the account you follow, or {}."""
    return callouts.today_doc(read_json(CALLOUTS), today)


def with_callouts(results: list[dict], day: dict) -> list[dict]:
    """Attach their levels and where price sits against them. New dicts; the signal itself is untouched."""
    calls = {c["symbol"]: c for c in day.get("calls", [])}
    moves = {}
    for r in results:
        if r.get("price") is not None and r.get("change_pct") is not None:
            prev = r["price"] / (1 + r["change_pct"] / 100)
            moves[r["symbol"]] = round(r["price"] - prev, 2)
    out = []
    for r in results:
        c = calls.get(r["symbol"])
        if not c:
            out.append(r)
            continue
        st = callouts.status(c, r.get("price"), callouts.condition_met(c.get("condition"), moves))
        notes = [n["text"] for n in day.get("notes", []) if r["symbol"] in n.get("mentions", [])]
        out.append({**r, "callout": {**{k: c.get(k) for k in ("above", "up_targets", "below", "down_targets", "stretch",
                                                               "option", "condition")},
                                    "post": c.get("text"), "handle": day.get("handle"), "summary": callouts.summary(c), "notes": notes, **st}})
    return out


def board(now: dt.datetime, cfg: dict, tcfg: dict, only: Optional[list[str]] = None) -> dict:
    today = now.date().isoformat()
    held = positions(today)
    pairs = [(s, "watch") for s in only] if only else board_symbols(today, held)
    items = active(today)
    watch = {i["symbol"]: {"watch_until": i.get("until"), "note": i.get("note", "")} for i in items}

    is_live = today == dt.datetime.now(bars.NY).date().isoformat()   # a practice replay keeps that day's close

    def one(pair: tuple[str, str]) -> dict:
        sym, src = pair
        pm = premarket.for_symbol(sym, today, now) if is_live else None
        try:
            rows = bars.intraday(sym, today)
        except bars.BarsError as e:
            return {"symbol": sym, "source": src, "signal": "NO DATA", "headline": str(e), "checks": [], "bars": [],
                    "premarket": pm}
        return {**signals.evaluate(sym, rows, now, cfg, tcfg, held.get(sym)), "source": src, "as_of_date": today,
                "premarket": pm, **watch.get(sym, {})}

    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        results = list(pool.map(one, pairs))
    fear = vix.board([s for s, _ in pairs], today, live_loader=bars.live_daily if is_live else None)
    results = [{**r, "vix": fear["by_symbol"].get(r["symbol"])} for r in results]
    day = callout_day(today)
    return {"now": now.strftime("%Y-%m-%d %H:%M"), "watchlist": [i["symbol"] for i in items], "watch_items": items,
            "vix": fear["level"],
            "signals": sorted(with_callouts(results, day), key=signals.sort_key),
            "callout_notes": [n for n in day.get("notes", []) if not n.get("mentions")],
            "callout_handle": day.get("handle")}
