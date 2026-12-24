"""Key levels v1 against v2, scored on what the price did after the open. Information only: v2 is promoted by hand,
and only if it wins.

Both versions are scored from the snapshot taken BEFORE the open (keylevels.premarket_read), on the same days: a
day counts only when that snapshot has both v1 and v2, so v1's longer history can't flatter it. Three tests, all
on regular-session 5-minute bars:

    (a) range    each hour from 9:30, the side of the flip the price starts on (above = positive gamma). Within
                 the same hour of the day, the next hour's range in positive gamma should be smaller than in
                 negative. Score: the positive / negative ratio of average ranges, per hour slot, averaged
                 (below 1.0 = the claim holds; lower is better).
    (b) walls    the call wall above the open and the put wall below it. A touch is a bar coming within 0.1% of
                 the level; a stall is no close more than 0.1% beyond it in the 30 minutes after the first touch.
                 The control is the same distance on the other side of the open (the wall mirrored), touched and
                 judged the same way. Score: stall rate at walls minus stall rate at the controls (higher is better).
    (c) max pain the close nearer max pain than the open was: right; farther: wrong. Once per fund per day.

Results per day are saved in engines/levels-<day>.json so they outlive the 5-minute bars.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Callable, Optional

from tracker import bars, enginescore, keylevels, skills
from tracker.signals import BAR_MIN, CLOSE_MIN, OPEN_MIN, bar_min

log = logging.getLogger(__name__)

VERSIONS = ("v1", "v2")
NEAR = 0.001            # within 0.1% = a touch; more than 0.1% beyond = through
STALL_BARS = 6          # 30 minutes after the first touch
HOUR_BARS = 12


def session_bars(rows: list[dict], day: str) -> list[dict]:
    return [r for r in rows if r["t"][:10] == day and OPEN_MIN <= bar_min(r) < CLOSE_MIN]


def range_reads(rows: list[dict], flip: Optional[float]) -> list[dict]:
    """One read per full hour from the open: {slot, side, range_pct}."""
    if not flip:
        return []
    out = []
    for i in range(0, len(rows) - HOUR_BARS + 1, HOUR_BARS):
        hour, start = rows[i:i + HOUR_BARS], rows[i]["open"]
        if not start:
            continue
        out.append({"slot": bar_min(rows[i]), "side": "positive" if start >= flip else "negative",
                    "range_pct": (max(r["high"] for r in hour) - min(r["low"] for r in hour)) / start * 100})
    return out


def _touch(rows: list[dict], level: float, above: bool) -> Optional[dict]:
    """First touch of a level above (resistance) or below (support) the open, and whether it held 30 minutes."""
    for i, r in enumerate(rows):
        hit = r["high"] >= level * (1 - NEAR) if above else r["low"] <= level * (1 + NEAR)
        if not hit:
            continue
        after = rows[i:i + 1 + STALL_BARS]
        through = any((x["close"] > level * (1 + NEAR)) if above else (x["close"] < level * (1 - NEAR)) for x in after)
        return {"touched": True, "stalled": not through}
    return None


def wall_reads(rows: list[dict], call_wall: Optional[float], put_wall: Optional[float]) -> list[dict]:
    """{kind: wall|control, stalled} for each wall beyond the open that was touched, and its mirrored control."""
    if not rows:
        return []
    op, out = rows[0]["open"], []
    for wall, above in ((call_wall, True), (put_wall, False)):
        if not wall or (wall <= op if above else wall >= op):
            continue
        for kind, level, up in (("wall", wall, above), ("control", 2 * op - wall, not above)):
            t = _touch(rows, level, up)
            if t:
                out.append({"kind": kind, "stalled": t["stalled"]})
    return out


def pain_read(rows: list[dict], pain: Optional[float]) -> Optional[str]:
    if not rows or not pain:
        return None
    a, b = abs(rows[0]["open"] - pain), abs(rows[-1]["close"] - pain)
    return "flat" if a == b else "right" if b < a else "wrong"


def day_reads(rows: list[dict], snap: dict) -> dict:
    return {"range": range_reads(rows, snap.get("flip")),
            "walls": wall_reads(rows, snap.get("call_wall"), snap.get("put_wall")),
            "pain": pain_read(rows, snap.get("max_pain"))}


def history(now: dt.datetime, load: Callable = bars.intraday) -> list[dict]:
    """{day, symbol, v1: reads, v2: reads} for each finished day whose pre-open snapshot has both versions."""
    folder = skills.TRADER / "levels"
    if not folder.exists():
        return []
    today, ref = now.date().isoformat(), (now.date() - dt.timedelta(days=1)).isoformat()
    out, cache = [], {}
    for f in sorted(folder.glob("*.json")):
        day = f.stem
        if day >= today:
            continue
        spath = enginescore.store_dir() / ("levels-%s.json" % day)
        try:
            saved = json.loads(spath.read_text()) if spath.exists() else {}
            levels = json.loads(f.read_text())
        except (OSError, ValueError) as e:
            log.warning("levels score: skipped %s: %s", f.name, e)
            continue
        fresh = {}
        for sym, card in levels.items():
            pre = keylevels.premarket_read(card, day) if isinstance(card, dict) else None
            if not pre or not pre.get("v1") or not pre.get("v2"):
                continue
            r = saved.get(sym)
            if r is None:
                if sym not in cache:
                    try:
                        cache[sym] = load(sym, ref)
                    except bars.BarsError as e:
                        log.warning("levels score: no bars for %s: %s", sym, e)
                        cache[sym] = []
                rows = session_bars(cache[sym], day)
                if len(rows) < HOUR_BARS:
                    continue
                r = {v: day_reads(rows, pre[v]) for v in VERSIONS}
                fresh[sym] = r
            out.append({"day": day, "symbol": sym, **r})
        if fresh:
            spath.parent.mkdir(parents=True, exist_ok=True)
            spath.write_text(json.dumps({**saved, **fresh}))
    return out


def _avg(xs: list[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def summary(hist: list[dict], version: str) -> dict:
    reads = [h[version] for h in hist]
    by_slot: dict = {}
    for r in (x for d in reads for x in d["range"]):
        by_slot.setdefault(r["slot"], {"positive": [], "negative": []})[r["side"]].append(r["range_pct"])
    ratios = [_avg(v["positive"]) / _avg(v["negative"]) for v in by_slot.values()
              if v["positive"] and v["negative"] and _avg(v["negative"])]
    walls = [x for d in reads for x in d["walls"]]
    w = [x for x in walls if x["kind"] == "wall"]
    c = [x for x in walls if x["kind"] == "control"]
    rate = lambda xs: round(sum(1 for x in xs if x["stalled"]) / len(xs), 3) if xs else None  # noqa: E731
    pains = [d["pain"] for d in reads if d["pain"]]
    right, wrong = pains.count("right"), pains.count("wrong")
    return {"range_ratio": round(_avg(ratios), 3) if ratios else None, "range_slots": len(ratios),
            "wall_stall": rate(w), "control_stall": rate(c), "wall_touches": len(w), "control_touches": len(c),
            "wall_edge": round(rate(w) - rate(c), 3) if w and c else None,
            "pain_right": right, "pain_wrong": wrong,
            "pain_rate": round(right / (right + wrong), 3) if right + wrong else None}


def winner(a: dict, b: dict) -> dict:
    """Which version did better on each test (None when either has no score or they tie)."""
    def pick(key: str, lower: bool) -> Optional[str]:
        x, y = a.get(key), b.get(key)
        if x is None or y is None or x == y:
            return None
        return "v1" if (x < y) == lower else "v2"
    return {"range": pick("range_ratio", True), "walls": pick("wall_edge", False), "pain": pick("pain_rate", False)}


def report(hist: list[dict]) -> dict:
    sessions = len({h["day"] for h in hist})
    v1, v2 = summary(hist, "v1"), summary(hist, "v2")
    wins = winner(v1, v2)
    v2_wins = sum(1 for w in wins.values() if w == "v2")
    v1_wins = sum(1 for w in wins.values() if w == "v1")
    if sessions < enginescore.MIN_SESSIONS:
        verdict = "collecting"
    else:
        verdict = "v2_better" if v2_wins >= 2 else "v1_better" if v1_wins >= 2 else "no_clear_winner"
    return {"sessions": sessions, "min_sessions": enginescore.MIN_SESSIONS, "v1": v1, "v2": v2, "wins": wins,
            "verdict": verdict, "funds": sorted({h["symbol"] for h in hist})}
