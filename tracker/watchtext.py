"""Pull tickers out of a pasted watchlist in any shape: a clean list, a tweet, notes with prices.

  $nvda / $NVDA        always a ticker
  NVDA (all caps)      a ticker when it's in the scanner's universe (or a common ETF) and not an everyday word
  nvda, tsla and amd   lowercase only on a line that is nothing but tickers (and/or)
Everyday words that are also tickers (IT, ON, ALL, AI, CAN...) count only as $IT, $ON, ...
A line with one ticker and other words keeps those words as the note ("NVDA breakout over 220").
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Iterable, Optional

MAX_TEXT = 4000
MAX_NOTE = 100
TOKEN_RE = re.compile(r"(?<![\w.])\$?[A-Za-z]{1,5}(?:\.[A-Za-z])?(?!\w)(?!\.\w)")
CONNECTORS = frozenset({"and", "or", "plus", "also"})
BULLET_RE = re.compile(r"^[\s\-•*·>\d.)]+")
ETFS = frozenset("SPY QQQ IWM DIA VOO VTI XLK XLF XLE XLV XLY XLI SMH SOXX SOXL SOXS TQQQ SQQQ ARKK GLD SLV TLT HYG KRE XBI UVXY VXX".split())
# Words people write in a watchlist that are also tickers. Write $IT to mean the stock.
EVERYDAY = frozenset("""
A I AM PM IT ON ALL ARE BE SO GO NOW FOR EOD TP SL PT RSI DD USA OUT UP LOW CAN AI OR BY OPEN NEXT GOOD LOVE FUN
EAT CASH TECH AND THE TO IN AT OF IS IF MY ME WE US NO YES ANY BIG NEW HIGH HOD LOD ATH ATL CEO CFO EPS ETF IPO
OTC VWAP ORB EMA SMA MACD BUY SELL LONG SHORT CALL PUT CALLS PUTS STOP HOLD WATCH WEEK DAY TODAY GAP GAPS NEWS
FDA SEC CPI FOMC FED PPI GDP JOBS NFP EST ET PT AH PM RTH ER Q BEAT MISS RUN PUMP DUMP MOON BEAR BULL SWING
""".split())


def _known(sym: str, universe: frozenset) -> bool:
    return sym in ETFS or sym in universe


def _note(line: str, symbols: list[str]) -> str:
    """The line minus its ticker, when it says something more."""
    text = BULLET_RE.sub("", line).strip()
    rest = re.sub(r"\$?\b%s\b" % re.escape(symbols[0]), "", text, flags=re.I).strip(" -:,;|")
    return text[:MAX_NOTE] if rest and len(re.findall(r"[A-Za-z0-9]", rest)) >= 2 else ""


def parse(text: str, universe: Iterable[str]) -> dict:
    """{"found": [{"symbol", "note"}], "skipped": [unknown all-caps words]} in the order they appear."""
    if len(text or "") > MAX_TEXT:
        raise ValueError("that's over %d characters; paste a shorter list" % MAX_TEXT)
    uni = frozenset(universe)
    found: dict = {}
    skipped: list[str] = []
    for line in (text or "").splitlines():
        on_line: list[str] = []
        tokens = TOKEN_RE.findall(line)
        list_like = bool(tokens) and all(t.lower() in CONNECTORS or _known(t.lstrip("$").upper(), uni) for t in tokens)
        for raw in tokens:
            sym = raw.lstrip("$").upper()
            if raw.startswith("$"):
                ok = True
            elif sym in EVERYDAY:
                ok = False
            elif raw.isupper() or list_like:
                ok = _known(sym, uni)
                if not ok and raw.isupper() and len(sym) >= 2 and sym not in skipped:
                    skipped.append(sym)
            else:
                ok = False
            if ok and sym not in on_line:
                on_line.append(sym)
        for sym in on_line:
            note = _note(line, on_line) if len(on_line) == 1 else ""
            if sym not in found or (note and not found[sym]):
                found[sym] = note
    return {"found": [{"symbol": s, "note": n} for s, n in found.items()],
            "skipped": [s for s in skipped if s not in found]}


def next_trading_day(day: dt.date) -> dt.date:
    while day.weekday() >= 5:
        day += dt.timedelta(days=1)
    return day


def expiry(span: str, today: dt.date) -> Optional[str]:
    """Last day a ticker stays on the list: "day" = this trading day, "week" = this trading week's Friday,
    "keep" = until you remove it (None). On a weekend both look ahead to the coming week."""
    if span == "keep":
        return None
    day = next_trading_day(today)
    if span == "day":
        return day.isoformat()
    if span == "week":
        return (day + dt.timedelta(days=4 - day.weekday())).isoformat()
    raise ValueError("for must be day, week or keep")
