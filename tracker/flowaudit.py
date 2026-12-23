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


def note(doc: Optional[dict], now: dt.datetime, ok: bool, source: Optional[str] = None,
         counts: Optional[dict] = None, reset: bool = False, error: Optional[str] = None,
         restarted: bool = False) -> dict:
    """The audit with one more look added (a new dict; the old one is left as it was)."""
    d = doc or {"policy": POLICY, "method": METHOD, "source": source or "yahoo", "delayed": True,
                "polls_ok": 0, "polls_failed": 0, "resets": 0, "looks": [], "failed": [],
                "counts": dict.fromkeys(COUNT_KEYS, 0), "started_partial": restarted}
    t = now.strftime("%H:%M:%S")
    out = {**d, "policy": POLICY, "updated": now.isoformat(timespec="seconds")}
    if ok:
        src = source or d.get("source") or "yahoo"
        out = {**out, "polls_ok": d["polls_ok"] + 1, "looks": (d["looks"] + [t])[-MAX_LOOKS:],
               "resets": d["resets"] + int(reset), "source": src, "delayed": src == "yahoo",
               "counts": {k: d["counts"].get(k, 0) + (counts or {}).get(k, 0) for k in COUNT_KEYS}}
    else:
        out = {**out, "polls_failed": d["polls_failed"] + 1,
               "failed": (d["failed"] + [{"t": t, "error": (error or "unknown")[:MAX_ERROR]}])[-MAX_FAILED:]}
    return out


def _min(hms: str) -> float:
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 60 + m + s / 60


def _hm(m: float) -> str:
    m = int(round(m))
    return "%d:%02d" % (m // 60, m % 60)


def summary(doc: Optional[dict], now: dt.datetime, day: str) -> dict:
    """{"state": complete / partial / none, "from", "to", "gaps": [[from, to]], counts, polls, policy, reason}.
    A gap is any stretch of the session over GAP_S with no successful look, including a late start and, once the
    day is over, an early stop."""
    if not doc or not doc.get("looks"):
        return {"state": "none", "gaps": [], "reason": "Nothing recorded for this day.",
                "polls_failed": (doc or {}).get("polls_failed", 0)}
    looks = sorted(_min(t) for t in doc["looks"])
    gap_m = GAP_S / 60
    live = day == now.date().isoformat() and now.hour * 60 + now.minute < CLOSE_MIN
    end = now.hour * 60 + now.minute + now.second / 60 if live else CLOSE_MIN
    gaps = []
    if looks[0] - OPEN_MIN > gap_m:
        gaps.append([OPEN_MIN, looks[0]])
    gaps += [[a, b] for a, b in zip(looks, looks[1:]) if b - a > gap_m]
    if end - looks[-1] > gap_m:
        gaps.append([looks[-1], end])
    partial = bool(gaps) or doc.get("started_partial")
    reason = None
    if doc.get("started_partial"):
        reason = "Recording began before coverage was tracked: earlier minutes aren't checked."
    elif gaps:
        reason = "%d gap%s in the session with no read." % (len(gaps), "" if len(gaps) == 1 else "s")
    return {"state": "partial" if partial else "complete", "from": _hm(looks[0]), "to": _hm(looks[-1]),
            "gaps": [[_hm(a), _hm(b)] for a, b in gaps], "reason": reason, "policy": doc.get("policy"),
            "method": doc.get("method"), "source": doc.get("source"), "delayed": doc.get("delayed"),
            "polls_ok": doc.get("polls_ok", 0), "polls_failed": doc.get("polls_failed", 0),
            "resets": doc.get("resets", 0), "counts": doc.get("counts") or {}, "last_error": (doc.get("failed") or [None])[-1]}
