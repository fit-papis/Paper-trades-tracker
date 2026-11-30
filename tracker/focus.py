"""Narrow the scanner's watchlist to a handful of charts worth watching today.

Long-side setups only (the pack plans longs only), priced so the budget buys at least
MIN_SHARES whole shares, most traded first, plus any ideas logged from people you follow.
"""

from __future__ import annotations

from typing import Optional

LONG_SETUPS = ("breakout_20d", "bull_flag", "reclaim_ma20")
DEFAULT_SIZE = 8
MIN_SHARES = 3


def max_price(config: dict) -> float:
    cap = config.get("budget", 0) * config.get("max_position_pct", 100) / 100
    cap = min(cap, config.get("max_order_usd") or cap)
    return cap / MIN_SHARES


def pick(watchlist: Optional[dict], config: dict, extra_symbols: list[str],
         size: int = DEFAULT_SIZE) -> dict:
    """A watchlist-shaped dict ({"hits": [...]}) that trader-news and trader-scanner can read."""
    ceiling = max_price(config)
    blocked = {s.upper() for s in config.get("blocked", [])}
    hits = (watchlist or {}).get("hits", [])
    chosen = []
    for h in hits:  # already sorted most traded first by the scanner
        setups = [s for s in h.get("setups", []) if s in LONG_SETUPS]
        if not setups or h["symbol"] in blocked or (h.get("price") or 0) > ceiling:
            continue
        chosen.append({"symbol": h["symbol"], "setups": setups, "price": h.get("price"),
                       "rsi": h.get("rsi"), "why": "scanner"})
        if len(chosen) >= size:
            break
    have = {c["symbol"] for c in chosen}
    for s in extra_symbols:
        if s not in have and s not in blocked:
            chosen.append({"symbol": s, "setups": [], "price": None, "rsi": None, "why": "followed idea"})
            have.add(s)
    return {
        "created_by": "trader-tracker",
        "mode": "focus",
        "source_as_of": (watchlist or {}).get("as_of"),
        "max_price": round(ceiling, 2),
        "hits": chosen,
    }
