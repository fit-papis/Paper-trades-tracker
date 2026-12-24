"""Flow page labels and the names table.

    basis()          the one place every flow total gets its label: what it counts and over what time
    coverage_line()  a plain sentence for under the chart (late start, gaps, closed session, partial)
    names()          every ticker recorded that day: call net, put net, a bullish/bearish lean, reads,
                     split into bullish and bearish names with the share the top rows hold

Flow here is read from Yahoo option chains once a minute (volume changes priced near the bid or ask), not from
single prints, so there is no "n fills" grouping: each read is already one row per contract per minute.
Information only: buy/sell is an estimate from quotes and says nothing about opening or closing positions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from tracker import flow

TOP_NAMES = 8


def _hm12(hms: Optional[str]) -> str:
    if not hms:
        return "?"
    h, m = (int(x) for x in hms.split(":")[:2])
    return "%d:%02d %s" % (h % 12 or 12, m, "PM" if h >= 12 else "AM")


def basis(window_min: int, since: Optional[str], updated: Optional[str], at: Optional[str]) -> dict:
    """Labels for the totals (the chosen window) and the chart (the whole day), both through the same time."""
    through = _hm12(at or updated)
    if window_min:
        h, m = (int(x) for x in (at or updated or "00:00").split(":")[:2])
        start = max(0, h * 60 + m - window_min)
        tiles = "Last %d min (%s–%s ET) · all reads" % (window_min, _hm12("%d:%02d" % divmod(start, 60)), through)
    else:
        tiles = "Whole day, %s–%s ET · all reads" % (_hm12(since), through)
    return {"tiles": tiles, "chart": "Whole day, %s–%s ET · all reads" % (_hm12(since), _hm12(updated)),
            "names": "Whole day to the latest read · all reads · all recorded expirations"}


def coverage_line(audit: Optional[dict], live: bool) -> str:
    a = audit or {}
    if a.get("state") in (None, "none"):
        return "No coverage record for this day, so missing minutes can't be shown."
    gaps = ["%s–%s" % (_hm12(g[0]), _hm12(g[1])) for g in a.get("gaps") or []]
    head = "Session so far" if live else "Closed session"
    if a["state"] == "complete":
        return "%s · complete: a read every minute from %s to %s ET." % (head, _hm12(a.get("from")), _hm12(a.get("to")))
    said = "No reads %s ET." % ", ".join(gaps) if gaps else (a.get("reason") or "")
    return "%s · partial. %s Totals leave those minutes out." % (head, said)


def _sum(ticks: list[dict]) -> dict:
    cb = cs = pb = ps = 0.0
    for t in ticks:
        for k, (b, s) in t["d"].items():
            if k[0] == "C":
                cb, cs = cb + b, cs + s
            elif k[0] == "P":
                pb, ps = pb + b, ps + s
    return {"call_net": cb - cs, "put_net": pb - ps, "reads": len(ticks), "gross": cb + cs + pb + ps}


def names(day: str, board: Optional[set] = None, folder: Optional[Path] = None) -> dict:
    """Bullish names (calls bought, puts sold) and bearish names, biggest first. lean = call net − put net."""
    folder = folder or (flow.FLOW_DIR / day)
    per: dict = {}
    for f in sorted(folder.glob("*.jsonl")) if folder.exists() else []:
        sym = f.name.rsplit("-", 1)[0]
        got = _sum(flow.read_ticks(f))
        old = per.get(sym, {"call_net": 0.0, "put_net": 0.0, "reads": 0, "gross": 0.0})
        per[sym] = {k: old[k] + got[k] for k in old}
    rows = [{"symbol": s, **v, "lean": v["call_net"] - v["put_net"], "board": bool(board and s in board)}
            for s, v in per.items() if v["reads"]]
    total = sum(abs(r["lean"]) for r in rows)

    def side(rs: list[dict]) -> dict:
        rs = sorted(rs, key=lambda r: -abs(r["lean"]))
        top, rest = rs[:TOP_NAMES], rs[TOP_NAMES:]
        share = round(sum(abs(r["lean"]) for r in top) / total * 100) if total else None
        return {"rows": top, "share_pct": share, "more": len(rest), "more_lean": sum(r["lean"] for r in rest)}
    return {"day": day, "count": len(rows), "bullish": side([r for r in rows if r["lean"] > 0]),
            "bearish": side([r for r in rows if r["lean"] < 0]), "flat": sum(1 for r in rows if r["lean"] == 0),
            "rule": "Lean = call premium bought minus sold, minus put premium bought minus sold."}
