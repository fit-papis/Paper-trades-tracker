"""Accounts you copy trades from: parse their posts into calls, then score how those calls did.

X has no free API, so posts are pasted in. Parsing is deliberately plain: cashtags ($TSLA),
a direction word, and numbers next to entry / stop / target words. Anything it can't read
is left blank rather than guessed.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Optional

PROFILE_URL = "https://x.com/%s"
CASHTAG_RE = re.compile(r"\$([A-Za-z]{1,5}(?:\.[A-Za-z])?)\b")
OPTION_RE = re.compile(r"\b\d+(?:\.\d+)?\s?[cp]\b|\b(calls?|puts?|strike|expiry|exp)\b", re.I)
NUM = r"\$?(\d+(?:\.\d+)?)"
PRICE_PATTERNS = {
    "entry": re.compile(r"(?:\b(?:entry|entered|in at|bought at|buy at|avg)|@)\s*:?\s*" + NUM, re.I),
    "stop": re.compile(r"\b(?:stop(?:\s*loss)?|sl|stopped at)\s*:?\s*" + NUM, re.I),
    "target": re.compile(r"\b(?:target|tgt|pt|tp|price target)\s*:?\s*" + NUM, re.I),
}
SIDE_WORDS = (  # first match wins, checked in this order
    ("watch", r"\b(watching|watchlist|on watch|eyeing|on my radar|alert)\b"),
    ("exit", r"\b(sold|selling|sell|trim(?:med|ming)?|took profits?|closed|out of|stopped out|exited)\b"),
    ("short", r"\b(short(?:ing|ed)?|puts?)\b"),
    ("long", r"\b(buy(?:ing)?|bought|long|adding|added|entered|entry|calls?|starter|position in)\b"),
)
HORIZONS = (1, 5, 20)  # trading days after the post


def norm_handle(handle: str) -> str:
    h = handle.strip()
    m = re.match(r"^(?:https?://)?(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/?$", h)
    if m:
        h = m.group(1)
    h = h.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", h):
        raise ValueError("an X handle looks like @name or https://x.com/name")
    return "@" + h


def side_of(text: str) -> Optional[str]:
    for side, pattern in SIDE_WORDS:
        if re.search(pattern, text, re.I):
            return side
    return None


def price_after(text: str, kind: str) -> Optional[float]:
    m = PRICE_PATTERNS[kind].search(text)
    return float(m.group(1)) if m else None


def parse_post(text: str) -> list[dict]:
    """One call per cashtag. Prices are only attached when the post names a single ticker."""
    if not text or not text.strip():
        raise ValueError("paste the post's text")
    tickers = []
    for t in CASHTAG_RE.findall(text):
        t = t.upper()
        if t not in tickers:
            tickers.append(t)
    single = len(tickers) == 1
    side = side_of(text)
    options = bool(OPTION_RE.search(text))
    return [{
        "symbol": t,
        "side": side,
        "options": options,
        "entry": price_after(text, "entry") if single else None,
        "stop": price_after(text, "stop") if single else None,
        "target": price_after(text, "target") if single else None,
    } for t in tickers]


# ---------------------------------------------------------------- scoring

def _pct(a: float, b: float) -> float:
    return round((b - a) / a * 100, 2)


def score_call(call: dict, bars: list[dict]) -> dict:
    """bars: daily {date, high, low, close}, oldest first. Returns a new dict with the outcome.

    Baseline is the price when they posted (price_posted), else the price when you logged it.
    For a long call: move after N trading days, best and worst within 5 days, and whether their
    target or their stop was touched first (a day touching both counts as the stop).
    """
    base = call.get("price_posted") or call.get("price_seen")
    day = (call.get("posted_at") or call.get("at") or "")[:10]
    after = [b for b in bars if b["date"] > day]
    out = {**call, "baseline": base, "days_since": len(after)}
    if call.get("side") != "long":
        return {**out, "scored": False, "why_not": "only clear buy calls are scored (this one: %s)" % (call.get("side") or "direction unclear")}
    if not base:
        return {**out, "scored": False, "why_not": "no price at the post"}
    for n in HORIZONS:
        out["move_%dd" % n] = _pct(base, after[n - 1]["close"]) if len(after) >= n else None
    window = after[:5]
    out["best_5d"] = _pct(base, max(b["high"] for b in window)) if window else None
    out["worst_5d"] = _pct(base, min(b["low"] for b in window)) if window else None
    out["first_hit"] = first_hit({**call, "baseline": base}, after)
    out["realized_pct"] = _pct(base, call["exit_price"]) if call.get("exit_price") else None
    return {**out, "scored": True}


def first_hit(call: dict, after: list[dict]) -> Optional[str]:
    stop, target, base = call.get("stop"), call.get("target"), call.get("baseline")
    if not stop and not target:
        return None
    if base and ((stop and stop >= base) or (target and target <= base)):
        return "levels don't fit the price"
    for b in after:
        if stop and b["low"] <= stop:
            return "stop"
        if target and b["high"] >= target:
            return "target"
    return "neither yet"


def _rate(rows: list[dict], key: str) -> Optional[float]:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(100 * sum(1 for v in vals if v > 0) / len(vals), 1) if vals else None


def _avg(rows: list[dict], key: str) -> Optional[float]:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def scorecard(scored: list[dict]) -> dict:
    rows = [r for r in scored if r.get("scored")]
    hits = [r["first_hit"] for r in rows if r.get("first_hit") in ("stop", "target")]
    return {
        "calls": len(scored),
        "scored": len(rows),
        "up_1d_pct": _rate(rows, "move_1d"),
        "up_5d_pct": _rate(rows, "move_5d"),
        "avg_1d": _avg(rows, "move_1d"),
        "avg_5d": _avg(rows, "move_5d"),
        "avg_20d": _avg(rows, "move_20d"),
        "avg_best_5d": _avg(rows, "best_5d"),
        "avg_worst_5d": _avg(rows, "worst_5d"),
        "target_first": sum(1 for h in hits if h == "target"),
        "stop_first": sum(1 for h in hits if h == "stop"),
        "options_calls": sum(1 for r in scored if r.get("options")),
        "closed": sum(1 for r in rows if r.get("realized_pct") is not None),
        "avg_realized": _avg(rows, "realized_pct"),
    }


def entry_mismatch(call: dict, tolerance_pct: float = 3.0) -> Optional[float]:
    """How far their stated entry is from the market price at the post, when that's suspicious."""
    entry, base = call.get("entry"), call.get("price_posted")
    if not entry or not base:
        return None
    gap = _pct(base, entry)
    return gap if abs(gap) > tolerance_pct else None


def parse_posted(value: Optional[str], now: dt.datetime) -> Optional[str]:
    """'2026-10-27 09:41' (New York) -> ISO minutes; empty -> None. Never in the future."""
    if not value:
        return None
    try:
        t = dt.datetime.strptime(value.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    except ValueError:
        raise ValueError("posted time must look like 2026-10-27 09:41 (New York time)")
    if t > now + dt.timedelta(minutes=1):
        raise ValueError("posted time is in the future")
    return t.isoformat(timespec="minutes")
