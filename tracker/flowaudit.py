"""The flow audit trail: for each tracked ticker and day, which rule version recorded the flow, from what source,
which minutes the collector actually read, which reads failed and why, when the running totals had to restart,
and how the buy / sell side of each traded row was decided.

It counts and never filters: the flow numbers (ticks) are exactly what they were without it. Saved beside the
flow files as <SYMBOL>.audit.json (not in the append-only .jsonl, whose first line would be rewritten all day
while a second collector may be reading it). Pure functions over plain dicts; flow.Collector reads and writes the
file.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Optional

POLICY = "flow-rules-2026-12-23"      # bump when a flow rule changes, so old stats can be split by rule version
METHOD = "chain_diff"                 # new volume between two looks at the chain x last price x 100
GAP_S = 150                           # looks come once a minute: further apart than this leaves a gap
WIDE_SPREAD = 0.5                     # a spread over half the midpoint makes the buy / sell split shaky
MAX_LOOKS, MAX_FAILED, MAX_ERROR = 600, 50, 200
OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60
COUNT_KEYS = ("traded", "by_quote", "no_quote", "crossed", "wide", "backwards")


def path(folder: Path, symbol: str) -> Path:
    return folder / ("%s.audit.json" % symbol)


def quote_counts(prev: dict, cur: dict) -> dict:
    """How the rows that traded between two looks were sided (mirrors flow.diff and flow.buy_share):
    by_quote: a usable bid < ask; no_quote / crossed: the side came from the price change instead;
    wide: sided by a quote whose spread is over WIDE_SPREAD of the midpoint; backwards: Yahoo served an older
    copy (volume went down), so nothing was counted for that row."""
    n = dict.fromkeys(COUNT_KEYS, 0)
    for k, (volume, _last, bid, ask) in cur.items():
        before = prev.get(k)
        if before and volume < before[0]:
            n["backwards"] += 1
            continue
        if volume - (before[0] if before else 0) <= 0:
            continue
        n["traded"] += 1
        if bid <= 0 or ask <= 0:
            n["no_quote"] += 1
        elif bid >= ask:
            n["crossed"] += 1
        else:
            n["by_quote"] += 1
            if (ask - bid) / ((ask + bid) / 2) > WIDE_SPREAD:
                n["wide"] += 1
    return n


def _clean(doc: object) -> Optional[dict]:
    """The saved audit if it has the shape note() writes, else None (a damaged file starts over)."""
    if not isinstance(doc, dict) or not isinstance(doc.get("expiries"), dict) or not isinstance(doc.get("failed"), list):
        return None
    return doc


def _blank_exp(source: str, restarted: bool) -> dict:
    return {"source": source, "delayed": source == "yahoo", "polls_ok": 0, "resets": 0, "looks": [],
            "counts": dict.fromkeys(COUNT_KEYS, 0), "started_partial": restarted}


def note(doc: object, now: dt.datetime, ok: bool, expiry: Optional[int] = None, source: Optional[str] = None,
         counts: Optional[dict] = None, reset: bool = False, error: Optional[str] = None,
         restarted: bool = False) -> dict:
    """The audit with one more look added (a new dict; the old one is left as it was). Looks are kept per
    expiration, one per minute; failed reads are kept per ticker (the expiration isn't known when a read fails)."""
    d = _clean(doc) or {"policy": POLICY, "method": METHOD, "polls_failed": 0, "failed": [], "expiries": {}}
    t = now.strftime("%H:%M")
    out = {**d, "policy": POLICY, "method": METHOD, "updated": now.isoformat(timespec="seconds")}
    if not ok:
        return {**out, "polls_failed": int(d.get("polls_failed") or 0) + 1,
                "failed": (d["failed"] + [{"t": now.strftime("%H:%M:%S"), "error": (error or "unknown")[:MAX_ERROR]}])[-MAX_FAILED:]}
    if expiry is None:
        return out
    src = source or "yahoo"
    key = str(expiry)
    e = d["expiries"].get(key)
    e = e if isinstance(e, dict) and isinstance(e.get("looks"), list) else _blank_exp(src, restarted)
    looks = e["looks"] if e["looks"] and e["looks"][-1] == t else (e["looks"] + [t])[-MAX_LOOKS:]
    old = e.get("counts") if isinstance(e.get("counts"), dict) else {}
    e = {**e, "polls_ok": int(e.get("polls_ok") or 0) + 1, "looks": looks, "resets": int(e.get("resets") or 0) + int(reset),
         "source": src, "delayed": src == "yahoo",
         "counts": {k: int(old.get(k) or 0) + int((counts or {}).get(k) or 0) for k in COUNT_KEYS}}
    return {**out, "expiries": {**d["expiries"], key: e}}


def _min(hm: str) -> int:
    h, m = hm.split(":")[:2]
    return int(h) * 60 + int(m)


def _hm(m: float) -> str:
    m = int(round(m))
    return "%d:%02d" % (m // 60, m % 60)


def summary(doc: object, now: dt.datetime, day: str, expiry: Optional[int], close_min: int = CLOSE_MIN) -> dict:
    """{"state": complete / partial / none, "from", "to", "gaps": [[from, to]], counts, polls, policy, reason}
    for one expiration. Only looks inside the session count; a gap is any stretch of it over GAP_S with no
    successful look, including a late start and, once the day is over, an early stop."""
    d = _clean(doc)
    failed = int((d or {}).get("polls_failed") or 0)
    e = (d or {}).get("expiries", {}).get(str(expiry)) if expiry is not None else None
    try:
        looks = sorted({_min(t) for t in (e or {}).get("looks", []) if OPEN_MIN <= _min(t) <= close_min})
    except (TypeError, ValueError, AttributeError):
        looks = []
    if not looks:
        why = "Audit file couldn't be read." if doc is not None and d is None else "Nothing recorded in the session for this expiration."
        return {"state": "none", "gaps": [], "reason": why, "polls_failed": failed}
    gap_m = GAP_S / 60
    now_m = now.hour * 60 + now.minute
    live = day == now.date().isoformat() and now_m < close_min
    end = now_m if live else close_min
    gaps = []
    if looks[0] - OPEN_MIN > gap_m:
        gaps.append([OPEN_MIN, looks[0]])
    gaps += [[a, b] for a, b in zip(looks, looks[1:]) if b - a > gap_m]
    if end - looks[-1] > gap_m:
        gaps.append([looks[-1], end])
    partial = bool(gaps) or bool(e.get("started_partial"))
    reason = None
    if e.get("started_partial"):
        reason = "Recording began before coverage was tracked: earlier minutes aren't checked."
    elif gaps:
        reason = "%d gap%s in the session with no read." % (len(gaps), "" if len(gaps) == 1 else "s")
    return {"state": "partial" if partial else "complete", "from": _hm(looks[0]), "to": _hm(looks[-1]),
            "gaps": [[_hm(a), _hm(b)] for a, b in gaps], "reason": reason, "policy": d.get("policy"),
            "method": d.get("method"), "source": e.get("source"), "delayed": e.get("delayed"),
            "polls_ok": e.get("polls_ok", 0), "polls_failed": failed, "resets": e.get("resets", 0),
            "counts": e.get("counts") or {}, "last_error": (d.get("failed") or [None])[-1]}
