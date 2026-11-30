"""5-minute and 15-minute views of the same stock: trend, RSI and head-and-shoulders patterns.

Pure functions over regular-session 5-minute bars ({t, date, open, high, low, close, volume}), oldest first.
15-minute bars are built from the 5-minute ones (9:30, 9:45, ...), so both views come from one download.

  trend    up: close above EMA 20 and EMA 9 above EMA 20; down: the mirror; else mixed
  RSI      14-period, Wilder's smoothing; over 70 stretched up, under 30 stretched down
  pattern  inverse head and shoulders (bullish: three lows, the middle one lowest; buy a close above the
           neckline through the two bounce highs) and head and shoulders (bearish, the mirror image)
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

OPEN_MIN = 9 * 60 + 30
EMA_FAST, EMA_SLOW, RSI_N = 9, 20, 14
RSI_HIGH, RSI_LOW = 70, 30
PIVOT_LEFT, PIVOT_RIGHT = 2, 1      # a swing low is the lowest of 2 bars before and 1 after
PATTERN_BARS = 40                   # look for patterns in the most recent bars only
PATTERN_RECENT = 10                 # the right shoulder must be this recent to still matter
SHOULDER_TOL = 0.4                  # shoulders within 40% of the pattern's height of each other
NECK_TILT_TOL = 0.5                 # neckline ends within half the pattern's height of each other
MIN_HEAD_DEPTH = 0.25               # head at least this share of the height under the higher shoulder
MIN_HEIGHT_PCT = 0.3                # smaller than this % of the price is noise, not a pattern


def bar_min(row: dict) -> int:
    t = dt.datetime.fromisoformat(row["t"])
    return t.hour * 60 + t.minute


# ---------------------------------------------------------------- bars and indicators
def aggregate(bars: list[dict], minutes: int = 15) -> list[dict]:
    """Complete N-minute bars built from 5-minute bars, aligned to the 9:30 open."""
    groups: dict = {}
    for b in bars:
        key = (b["date"], (bar_min(b) - OPEN_MIN) // minutes)
        groups.setdefault(key, []).append(b)
    out = []
    for (_, _), g in sorted(groups.items()):
        if len(g) * 5 < minutes:
            continue  # still forming
        out.append({"t": g[0]["t"], "date": g[0]["date"], "open": g[0]["open"], "high": max(x["high"] for x in g),
                    "low": min(x["low"] for x in g), "close": g[-1]["close"],
                    "volume": sum(x.get("volume") or 0 for x in g)})
    return out


def ema(values: list[float], n: int) -> list[float]:
    if not values:
        return []
    k, out = 2 / (n + 1), [values[0]]
    for v in values[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def rsi(closes: list[float], n: int = RSI_N) -> Optional[float]:
    if len(closes) <= n:
        return None
    gains = [max(b - a, 0) for a, b in zip(closes, closes[1:])]
    losses = [max(a - b, 0) for a, b in zip(closes, closes[1:])]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    for g, l in zip(gains[n:], losses[n:]):
        ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + l) / n
    return 100.0 if al == 0 else round(100 - 100 / (1 + ag / al), 1)


# ---------------------------------------------------------------- head and shoulders
def _pivot_lows(bars: list[dict]) -> list[int]:
    out = []
    for i in range(PIVOT_LEFT, len(bars) - PIVOT_RIGHT):
        window = bars[i - PIVOT_LEFT:i + PIVOT_RIGHT + 1]
        if bars[i]["low"] <= min(b["low"] for b in window) and bars[i]["low"] < bars[i - 1]["low"]:
            out.append(i)
    return out


def _mirror(bars: list[dict]) -> list[dict]:
    return [{**b, "open": -b["open"], "high": -b["low"], "low": -b["high"], "close": -b["close"]} for b in bars]


def _inverse_hs(bars: list[dict]) -> Optional[dict]:
    """The latest inverse head and shoulders in these bars, in their own price terms."""
    lows = _pivot_lows(bars)
    for j in range(len(lows) - 1, 1, -1):
        l1, h, l2 = lows[j - 2], lows[j - 1], lows[j]
        if len(bars) - 1 - l2 > PATTERN_RECENT:
            return None
        a1 = max(range(l1, h + 1), key=lambda i: bars[i]["high"])
        a2 = max(range(h, l2 + 1), key=lambda i: bars[i]["high"])
        if a2 == a1:
            continue
        head, s1, s2 = bars[h]["low"], bars[l1]["low"], bars[l2]["low"]
        n1, n2 = bars[a1]["high"], bars[a2]["high"]
        height = (n1 + n2) / 2 - head
        if height <= 0 or not (head < s1 and head < s2):
            continue
        if height / abs(bars[-1]["close"]) * 100 < MIN_HEIGHT_PCT:
            continue
        if abs(s1 - s2) > SHOULDER_TOL * height or abs(n1 - n2) > NECK_TILT_TOL * height:
            continue
        if min(s1, s2) - head < MIN_HEAD_DEPTH * height:
            continue
        slope = (n2 - n1) / (a2 - a1)
        neck = lambda i: n1 + slope * (i - a1)  # noqa: E731
        last = len(bars) - 1
        brk = next((i for i in range(l2 + 1, len(bars)) if bars[i]["close"] > neck(i)), None)
        if bars[last]["close"] < s2:
            status = "failed"
        elif brk is not None:
            status = "broke out"
        else:
            status = "forming"
        neck_now = neck(brk if brk is not None else last)
        return {"status": status, "neckline": neck_now, "head": head, "shoulders": (s1, s2),
                "target": neck_now + (neck(h) - head), "breakout_t": bars[brk]["t"] if brk is not None else None,
                "head_t": bars[h]["t"]}
    return None


def patterns(bars: list[dict]) -> Optional[dict]:
    """The most recent head-and-shoulders pattern, bullish (inverse) or bearish, in plain numbers."""
    recent = bars[-PATTERN_BARS:]
    if len(recent) < 8:
        return None
    found = []
    inv = _inverse_hs(recent)
    if inv:
        found.append(({**inv, "kind": "inverse head and shoulders", "bias": "bullish"}, inv["head_t"]))
    top = _inverse_hs(_mirror(recent))
    if top:
        flip = {**top, "neckline": -top["neckline"], "head": -top["head"], "target": -top["target"],
                "shoulders": tuple(-x for x in top["shoulders"])}
        found.append(({**flip, "kind": "head and shoulders", "bias": "bearish"}, top["head_t"]))
    if not found:
        return None
    p = max(found, key=lambda x: x[1])[0]
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in p.items() if k != "shoulders"}


# ---------------------------------------------------------------- one timeframe, and both
def frame(bars: list[dict], label: str) -> Optional[dict]:
    if len(bars) < 3:
        return None
    closes = [b["close"] for b in bars]
    e9, e20 = ema(closes, EMA_FAST)[-1], ema(closes, EMA_SLOW)[-1]
    last = closes[-1]
    trend = "up" if last > e20 and e9 > e20 else "down" if last < e20 and e9 < e20 else "mixed"
    r = rsi(closes)
    pat = patterns(bars)
    return {"tf": label, "trend": trend, "rsi": r, "ema9": round(e9, 2), "ema20": round(e20, 2),
            "pattern": pat, "text": _frame_text(label, trend, r, e9, e20, pat)}


def _frame_text(label: str, trend: str, r: Optional[float], e9: float, e20: float, pat: Optional[dict]) -> str:
    words = {"up": "uptrend (above EMA 20, EMA 9 over 20)", "down": "downtrend (below EMA 20, EMA 9 under 20)",
             "mixed": "no clear trend (price and EMAs crossing)"}[trend]
    parts = ["%s: %s" % (label, words)]
    if r is not None:
        mood = " stretched up" if r >= RSI_HIGH else " stretched down" if r <= RSI_LOW else ""
        parts.append("RSI %.0f%s" % (r, mood))
    if pat:
        parts.append("%s %s, neckline $%.2f, target $%.2f" % (pat["kind"], pat["status"], pat["neckline"], pat["target"]))
    return "; ".join(parts)


def analyze(bars5: list[dict]) -> dict:
    """{"5m": frame, "15m": frame, "agree": bool or None, "summary": one line}. bars5: completed regular-session
    5-minute bars of the last few days, oldest first (indicators carry across days)."""
    f5, f15 = frame(bars5, "5-min"), frame(aggregate(bars5, 15), "15-min")
    if not f5 or not f15:
        return {"5m": f5, "15m": f15, "agree": None, "summary": "Not enough bars yet for both timeframes."}
    if f5["trend"] == f15["trend"] and f5["trend"] != "mixed":
        agree, summary = True, "Both timeframes trend %s: the bigger picture agrees." % f5["trend"]
    elif "mixed" in (f5["trend"], f15["trend"]):
        agree, summary = None, "5-min %s, 15-min %s: no clear agreement." % (f5["trend"], f15["trend"])
    else:
        agree, summary = False, ("5-min %s against a 15-min %s: moves against the bigger trend fail more often."
                                 % (f5["trend"], f15["trend"]))
    return {"5m": f5, "15m": f15, "agree": agree, "summary": summary}


def chart_bars(series: list[dict], minutes: int = 15) -> list[dict]:
    """The chart's 5-min rows ({t, o, h, l, c, v, vw, up, cd}) regrouped into N-minute rows (forming bar included)."""
    out: list[dict] = []
    for r in series:
        hh, mm = map(int, r["t"].split(":"))
        key = (hh * 60 + mm - OPEN_MIN) // minutes
        if out and out[-1]["_k"] == key:
            g = out[-1]
            g.update(h=max(g["h"], r["h"]), l=min(g["l"], r["l"]), c=r["c"], v=g["v"] + r["v"], vw=r["vw"], cd=r["cd"])
            g["up"] = g["c"] >= g["o"]
        else:
            out.append({**r, "_k": key})
    return [{k: v for k, v in g.items() if k != "_k"} for g in out]
