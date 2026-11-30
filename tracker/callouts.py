"""Daily level calls from an account you follow (set "callouts_handle" in trader/tracker.json), written in their shorthand.

    "coin 143 151 under 129"          over 143 -> 151; under 129 is the line
    "amd ... 509 532 under 452 is 391 ... if rils 581 poss"
                                      over 509 -> 532; under 452 -> 391; stretch 581
    "mu 891 up 832 doens"             over 891; under 832
    "stx 652 BUT ONLY works if sndk up 100"
                                      over 652, only if SNDK is up $100 on the day
    "net love 300 at under 2"         likes the 300 strike for $2 or less
    "election today"                  a market note for the day

The ticker has to be the first word of the line. Lines that mention a ticker later
("relax lets see how snkd does...") become notes on that ticker. Numbers that are far from the
stock's price (ratios, minutes, P/E math) are dropped once a price is known, not guessed at.
These levels are their read of the day: they never change your own BUY / SELL rules.

Pure functions; trader/callouts.json is read and written by track.py and monitor.py.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

from tracker import watchtext

DEFAULT_HANDLE = "@example_trader"
MAX_TEXT = 6000
MAX_LINE = 240
FIT_PCT = 35.0  # a level further than this from the price is not a price level
ALIASES = {"SNKD": "SNDK", "SDNK": "SNDK", "NVIDIA": "NVDA", "APPL": "AAPL"}
PREFIX_RE = re.compile(r"^\s*[A-Za-z0-9_.@-]{2,30}:\s+")  # "smartertrader: ..."
WORD_RE = re.compile(r"\d[\d,]*(?:\.\d+)?%?|[A-Za-z']+")
OPTION_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:c|p|calls?|puts?)?\s+at\s+(?:under\s+|below\s+|<\s*)?\$?(\d+(?:\.\d+)?)\b(\s+max)?", re.I)
STRETCH_RE = re.compile(r"\b(?:rils|reclaims?|reclaimed|rips?|gets? over|over)\s+\$?(\d+(?:\.\d+)?)", re.I)
COND_RE = re.compile(r"\bif\s+\$?([A-Za-z]{1,5})\s+(?:is\s+)?(up|down)\s+\$?(\d+(?:\.\d+)?)", re.I)
STOP_WORDS = frozenset("if but only they because cause since unless".split())
DOWN_BEFORE = frozenset("under below lose loses losing sub".split())
DOWN_AFTER = frozenset("down downs dn doens dwn".split())
TARGET_BEFORE = frozenset("is then to next target targets tgt".split())
MAX_GAP_WORDS = 4  # words allowed between two numbers of one level run


def _sym(word: str, universe: frozenset) -> Optional[str]:
    w = word.strip("$").upper()
    w = ALIASES.get(w, w)
    if w in watchtext.EVERYDAY:
        return None
    return w if w in universe or w in watchtext.ETFS else None


def _num(token: str) -> Optional[float]:
    if token.endswith("%") or not token[0].isdigit():
        return None
    return float(token.replace(",", ""))


def level_tokens(body: str) -> list[tuple[float, str]]:
    """The first run of numbers, each tagged with how it was introduced: "down", "target" or ""."""
    words = [w.lower() for w in WORD_RE.findall(body)]
    out: list[tuple[float, str]] = []
    gap = 0
    for i, w in enumerate(words):
        if w in STOP_WORDS:
            break
        n = _num(w)
        if n is None:
            gap += 1
            if out and gap > MAX_GAP_WORDS:
                break
            continue
        gap = 0
        before = words[i - 1] if i else ""
        after = words[i + 1] if i + 1 < len(words) else ""
        kind = "down" if before in DOWN_BEFORE or after in DOWN_AFTER else "target" if before in TARGET_BEFORE else ""
        out.append((n, kind))
    return out


def fits(n: float, price: Optional[float]) -> bool:
    return price is None or abs(n - price) / price * 100 <= FIT_PCT


def build_levels(tokens: list[tuple[float, str]], price: Optional[float] = None) -> dict:
    """{above, up_targets, below, down_targets, dropped} from tagged numbers. Nothing edited in place."""
    above, below, ups, downs, dropped = None, None, [], [], []
    side = None
    for n, kind in tokens:
        if not fits(n, price):
            dropped.append(n)
            continue
        if kind == "down":
            if below is None:
                below, side = n, "down"
            elif n < (downs[-1] if downs else below):
                downs.append(n)
        elif kind == "target" and side == "up" and n > (ups[-1] if ups else above):
            ups.append(n)
        elif kind == "target" and side == "down" and n < (downs[-1] if downs else below):
            downs.append(n)
        elif above is None and side is None and price is not None and n < price:
            below, side = n, "down"  # "pltr 151 132" with PLTR at 178: both are levels under the price
        elif above is None and side is None:
            above, side = n, "up"
        elif side == "up" and n > (ups[-1] if ups else above):
            ups.append(n)
        elif side == "up" and below is None:
            below, side = n, "down"
        elif side == "down" and n < (downs[-1] if downs else below):
            downs.append(n)
        else:
            dropped.append(n)
    return {"above": above, "up_targets": ups, "below": below, "down_targets": downs, "dropped": dropped}


def _split_line(line: str) -> str:
    return PREFIX_RE.sub("", line.strip(), count=1).strip()[:MAX_LINE]


def parse_line(line: str, universe: frozenset) -> Optional[dict]:
    """One line -> a call (ticker first) or a note ({"note", "mentions"}). Blank -> None."""
    text = _split_line(line)
    if not text:
        return None
    words = text.split()
    symbol = _sym(re.sub(r"[^A-Za-z$]", "", words[0]), universe) if words else None
    if not symbol:
        return {"kind": "note", "text": text, "mentions": []}
    body = " ".join(words[1:])
    opt = OPTION_RE.search(body)
    option = {"strike": float(opt.group(1)), "max_premium": float(opt.group(2))} if opt else None
    levels_body = OPTION_RE.sub(" ", body) if opt else body
    cond = COND_RE.search(body)
    condition = None
    if cond and _sym(cond.group(1), universe):
        condition = {"symbol": _sym(cond.group(1), universe), "dir": cond.group(2).lower(), "dollars": float(cond.group(3))}
    stop_at = re.search(r"\b(?:%s)\b" % "|".join(STOP_WORDS), body, re.I)
    stretch = STRETCH_RE.search(body[stop_at.start():]) if stop_at else None
    return {"kind": "call", "symbol": symbol, "text": text, "tokens": level_tokens(levels_body),
            "option": option, "condition": condition,
            "stretch": float(stretch.group(1)) if stretch else None}


def parse(text: str, universe: Iterable[str]) -> dict:
    """{"calls": [...], "notes": [...]}. Notes that mention a ticker they called get attached to it."""
    if not text or not text.strip():
        raise ValueError("paste their posts")
    if len(text) > MAX_TEXT:
        raise ValueError("that's over %d characters; paste less at once" % MAX_TEXT)
    uni = frozenset(universe)
    rows = [r for r in (parse_line(l, uni) for l in text.splitlines()) if r]
    called = {r["symbol"] for r in rows if r["kind"] == "call"}
    calls: dict[str, dict] = {}
    notes = []
    for r in rows:
        if r["kind"] == "call":
            prev = calls.get(r["symbol"])
            calls[r["symbol"]] = merge_call(prev, r) if prev else r
            continue
        mentions = [s for s in (_sym(w, uni) for w in re.findall(r"\$?[A-Za-z]{2,5}", r["text"])) if s in called]
        notes.append({**r, "mentions": sorted(set(mentions))})
    return {"calls": list(calls.values()), "notes": notes}


def merge_call(old: dict, new: dict) -> dict:
    """Same ticker twice in one paste: the newer line's levels win, texts are kept."""
    return {**old, **{k: v for k, v in new.items() if v}, "text": old["text"] + " / " + new["text"]}


def finish(call: dict, price: Optional[float]) -> dict:
    """A stored call: levels checked against the price when they posted (or when you pasted)."""
    lv = build_levels([tuple(t) for t in call.get("tokens", [])], price)
    if call.get("stretch") and not fits(call["stretch"], price):
        lv = {**lv, "dropped": lv["dropped"] + [call["stretch"]]}
        call = {**call, "stretch": None}
    return {k: v for k, v in {**call, **lv, "price_at_paste": price}.items() if k not in ("tokens", "kind")}


def summary(c: dict) -> str:
    """'over 509 -> 532 · under 452 -> 391 · stretch 581'"""
    parts = []
    if c.get("above") is not None:
        parts.append("over %s%s" % (_f(c["above"]), "".join(" → " + _f(t) for t in c.get("up_targets", []))))
    if c.get("below") is not None:
        parts.append("under %s%s" % (_f(c["below"]), "".join(" → " + _f(t) for t in c.get("down_targets", []))))
    if c.get("stretch"):
        parts.append("stretch %s" % _f(c["stretch"]))
    if c.get("option"):
        parts.append("likes the %s strike at ≤ $%s" % (_f(c["option"]["strike"]), _f(c["option"]["max_premium"])))
    if c.get("condition"):
        cd = c["condition"]
        parts.append("only if %s is %s $%s" % (cd["symbol"], cd["dir"], _f(cd["dollars"])))
    return " · ".join(parts) or "note only"


def _f(v: float) -> str:
    return ("%.2f" % v).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- live status

def condition_met(cond: Optional[dict], moves: dict) -> Optional[bool]:
    """moves: {symbol: dollars from yesterday's close}. None when that symbol has no price yet."""
    if not cond:
        return None
    move = moves.get(cond["symbol"])
    if move is None:
        return None
    return move >= cond["dollars"] if cond["dir"] == "up" else move <= -cond["dollars"]


def status(c: dict, price: Optional[float], cond_ok: Optional[bool] = None) -> dict:
    """Where the price sits against their levels: OVER, UNDER, BETWEEN or NO PRICE, with a sentence."""
    if price is None:
        return {"state": "NO PRICE", "text": "No price yet. Their levels: %s." % summary(c)}
    above, below = c.get("above"), c.get("below")
    ups, downs = c.get("up_targets") or [], c.get("down_targets") or []
    gate = ""
    if c.get("condition"):
        cd = c["condition"]
        want = "%s %s $%s" % (cd["symbol"], cd["dir"], _f(cd["dollars"]))
        gate = {True: " %s: yes." % want, False: " Needs %s: not yet, so their call isn't on." % want, None: " Needs %s." % want}[cond_ok]
    if above is not None and price >= above:
        hit = [t for t in ups if price >= t]
        nxt = next((t for t in ups if price < t), None)
        text = ("Over their %s, past their %s target." % (_f(above), _f(hit[-1])) if hit
                else "Over their %s%s." % (_f(above), ", next %s" % _f(nxt) if nxt else ""))
        return {"state": "OVER", "text": text + gate, "on": cond_ok is not False}
    if below is not None and price <= below:
        hit = [t for t in downs if price <= t]
        text = ("Under their %s and through %s." % (_f(below), _f(hit[-1])) if hit
                else "Under their %s%s." % (_f(below), ", they say %s next" % _f(downs[0]) if downs else ""))
        return {"state": "UNDER", "text": text + gate, "on": True}
    if above is None and below is None:
        return {"state": "NOTE", "text": summary(c) + "." + gate}
    bits = []
    if above is not None:
        bits.append("%.1f%% below their %s" % ((above - price) / price * 100, _f(above)))
    if below is not None:
        bits.append("%.1f%% above their %s" % ((price - below) / price * 100, _f(below)))
    return {"state": "BETWEEN", "text": "Between their levels: %s." % ", ".join(bits) + gate}


def today_doc(doc: Optional[dict], date: str) -> dict:
    return ((doc or {}).get("days") or {}).get(date) or {}


def with_day(doc: Optional[dict], date: str, handle: str, calls: list[dict], notes: list[dict],
             replace: bool, keep_days: int = 60) -> dict:
    """A new callouts.json with this day's calls added (or replacing the day). Old days are kept for review."""
    days = dict((doc or {}).get("days") or {})
    old = {} if replace else days.get(date) or {}
    by_sym = {c["symbol"]: c for c in old.get("calls", [])}
    by_sym.update({c["symbol"]: c for c in calls})
    days[date] = {"handle": handle, "calls": list(by_sym.values()), "notes": (old.get("notes") or []) + notes}
    kept = sorted(days)[-keep_days:]
    return {"days": {d: days[d] for d in kept}}
