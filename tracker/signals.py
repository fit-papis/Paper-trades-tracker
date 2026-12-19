"""Buy/sell signals and volume flow from 5-minute bars, for the app's signal board and chart.

Pure functions over bar rows ({t, date, open, high, low, close, volume}); no network here.
Long-only, like the rest of the pack: AVOID means "no long", never "short it".
Signals use completed bars only, so a practice replay can't see the future.

  BUY    a 5-min bar closed above the opening-range high, price is above VWAP and within the chase limit
  CHASE  it broke out, but price already ran past the chase limit: the "bought too high" trade
  WAIT   range still building, price inside the range, outside the entry window, or a failed breakout
  AVOID  a bar closed below the opening-range low and price is under VWAP
  HOLD   you hold it and nothing says get out
  SELL   you hold it and the stop, the target, or the flat-by time was reached
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from tracker import sessions, timeframes

BAR_MIN = 5
OPEN_MIN = 9 * 60 + 30
CLOSE_MIN = 16 * 60  # Yahoo's 16:00 "bar" is the closing auction print; it isn't a trading bar
FRESH_SIGNAL_MIN = 15  # a breakout older than this is a late entry
FLOW_LOOKBACK_BARS = 6  # last 30 minutes
RELVOL_FULL = 2.0  # relative volume that earns the full score
PRIORITY = {"SELL": 0, "BUY": 1, "HOLD": 2, "CHASE": 3, "WAIT": 4, "AVOID": 5, "NO DATA": 6}


def hhmm_to_min(hhmm: str) -> int:
    hh, mm = str(hhmm).split(":")[:2]
    return int(hh) * 60 + int(mm)


def bar_min(row: dict) -> int:
    """Minute of day the bar starts (row["t"] is an ISO time in New York)."""
    t = dt.datetime.fromisoformat(row["t"])
    return t.hour * 60 + t.minute


def hm(minute: int) -> str:
    return "%d:%02d" % (minute // 60, minute % 60)


def completed(rows: list[dict], date: str, now_min: int) -> list[dict]:
    """That day's regular-session bars that had closed by now_min."""
    return [r for r in rows if r["date"] == date and OPEN_MIN <= bar_min(r) < CLOSE_MIN and bar_min(r) + BAR_MIN <= now_min]


def prior_days(rows: list[dict], date: str, days: int = 5) -> list[list[dict]]:
    dates = sorted({r["date"] for r in rows if r["date"] < date})[-days:]
    return [[r for r in rows if r["date"] == d and OPEN_MIN <= bar_min(r) < CLOSE_MIN] for d in dates]


def last_close(days: list[list[dict]]) -> Optional[float]:
    return days[-1][-1]["close"] if days and days[-1] else None


def opening_range(bars: list[dict], or_minutes: int) -> Optional[dict]:
    end = OPEN_MIN + or_minutes
    inside = [b for b in bars if bar_min(b) < end]
    if not inside or bar_min(inside[-1]) + BAR_MIN < end:
        return None
    hi, lo = max(b["high"] for b in inside), min(b["low"] for b in inside)
    return {"high": round(hi, 2), "low": round(lo, 2), "mid": round((hi + lo) / 2, 2), "end": hm(end)}


def vwap_series(bars: list[dict]) -> list[float]:
    """Running VWAP. Indexes (SPX, NDX) have no volume on Yahoo, so for them every bar counts the same."""
    out, pv, vol, tsum = [], 0.0, 0.0, 0.0
    for n, b in enumerate(bars, 1):
        typical = (b["high"] + b["low"] + b["close"]) / 3
        v = b.get("volume") or 0
        pv, vol, tsum = pv + typical * v, vol + v, tsum + typical
        out.append(round(pv / vol, 2) if vol else round(tsum / n, 2))
    return out


def flow_split(bars: list[dict], prev_close: Optional[float] = None) -> list[tuple[float, float]]:
    """(buy volume, sell volume) per bar by the tick rule: up bars are buying, down bars selling."""
    out, ref = [], prev_close
    for b in bars:
        v = float(b.get("volume") or 0)
        base = ref if ref is not None else b["open"]
        if b["close"] > base:
            out.append((v, 0.0))
        elif b["close"] < base:
            out.append((0.0, v))
        else:
            out.append((v / 2, v / 2))
        ref = b["close"]
    return out


def buy_share(split: list[tuple[float, float]]) -> Optional[float]:
    buy, sell = sum(x[0] for x in split), sum(x[1] for x in split)
    return round(buy / (buy + sell) * 100) if buy + sell else None


def relative_volume(bars: list[dict], history: list[list[dict]]) -> Optional[float]:
    """Today's volume so far vs the average of past days at the same time of day."""
    if not bars or not history:
        return None
    cut = bar_min(bars[-1])
    today = sum(b.get("volume") or 0 for b in bars)
    past = [sum(b.get("volume") or 0 for b in day if bar_min(b) <= cut) for day in history if day]
    avg = sum(past) / len(past) if past else 0
    return round(today / avg, 2) if avg else None


def first_close(bars: list[dict], after_min: int, beyond: float, above: bool) -> Optional[int]:
    """Index of the first bar starting at/after after_min that closed beyond the level."""
    for i, b in enumerate(bars):
        if bar_min(b) >= after_min and (b["close"] > beyond if above else b["close"] < beyond):
            return i
    return None


def check(ok: bool, text: str) -> dict:
    return {"ok": bool(ok), "text": text}


def strength(price: float, rng: dict, vwap: float, share: Optional[float], rvol: Optional[float]) -> int:
    """0-100 momentum score: where price sits vs the range and VWAP, buy flow, volume. Not odds."""
    width = max(rng["high"] - rng["low"], 0.01)
    pos = min(max((price - rng["low"]) / width, 0), 1.5) / 1.5
    vw = 1.0 if price > vwap else 0.0
    fl = (share or 50) / 100
    rv = min((rvol or 1) / RELVOL_FULL, 1)
    return round((pos * 0.35 + vw * 0.2 + fl * 0.25 + rv * 0.2) * 100)


def evaluate(symbol: str, rows: list[dict], now: dt.datetime, cfg: dict, tcfg: dict,
             position: Optional[dict] = None, prev_close: Optional[float] = None) -> dict:
    """One symbol's signal, the checks behind it, and the series the chart draws."""
    date, now_min = now.date().isoformat(), now.hour * 60 + now.minute
    bars = completed(rows, date, now_min)
    base = {"symbol": symbol, "as_of": now.strftime("%H:%M"), "held": bool(position)}
    if not bars:
        why = "Market not open yet." if now_min < OPEN_MIN + BAR_MIN else "No bars for this day."
        return {**base, "signal": "NO DATA" if now_min >= OPEN_MIN + BAR_MIN else "WAIT", "headline": why,
                "checks": [], "strength": None, "bars": []}

    session = sessions.session_at(now_min)
    or_min, chase_pct = sessions.or_minutes(session, tcfg), float(tcfg.get("chase_limit_pct", 1.0))
    history = prior_days(rows, date)
    prev = prev_close if prev_close is not None else last_close(history)
    vw = vwap_series(bars)
    split = flow_split(bars, prev)
    price, last_vwap = bars[-1]["close"], vw[-1]
    share = buy_share(split[-FLOW_LOOKBACK_BARS:])
    rvol = relative_volume(bars, history)
    rng = opening_range(bars, or_min)
    cum, series = 0.0, []
    for b, v, (buy, sell) in zip(bars, vw, split):
        cum += buy - sell
        series.append({"t": hm(bar_min(b)), "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"],
                       "v": int(b.get("volume") or 0), "vw": v, "up": buy >= sell, "cd": int(cum)})
    out = {**base, "price": round(price, 2), "vwap": last_vwap, "buy_share": share, "rvol": rvol,
           "change_pct": round((price - prev) / prev * 100, 2) if prev else None, "prev_close": prev,
           "range": rng, "bars": series, "markers": [], "levels": {}, "session": session,
           "bars15": timeframes.chart_bars(series),
           "timeframes": timeframes.analyze([b for day in history for b in day] + bars)}

    if not rng:
        return {**out, "signal": "WAIT", "headline": "Opening range building until %s." % hm(OPEN_MIN + or_min),
                "checks": [check(False, "Range sets at %s; no entries before %s" % (hm(OPEN_MIN + or_min), cfg.get("no_entries_before", "10:00")))],
                "strength": None}

    after, trig_level, stop_level = OPEN_MIN + or_min, rng["high"], rng["mid"]
    trig_label = "the %d-min range high" % or_min
    if session == "power":
        pw = sessions.power_levels(bars, vw)
        if pw:
            after, trig_level, stop_level = sessions.POWER_START, pw["level"], pw["stop"]
            trig_label = "the day's high before 15:00"
    out["watch_level"] = round(trig_level, 2)  # the live stream alerts on a cross of this level
    out["plan_stop"] = round(stop_level, 2)    # the stop a breakout here would use (the desk draws it before the BUY)
    up_i = first_close(bars, after, trig_level, above=True)
    dn_i = first_close(bars, after, rng["low"], above=False)
    if up_i is not None:
        out["markers"].append({"i": up_i, "kind": "buy", "price": bars[up_i]["close"], "t": series[up_i]["t"]})
    if dn_i is not None:
        out["markers"].append({"i": dn_i, "kind": "sell", "price": bars[dn_i]["close"], "t": series[dn_i]["t"]})
    out["strength"] = strength(price, rng, last_vwap, share, rvol)
    flow_ok = share is not None and share >= 55
    flow_text = "Buy flow %s%% of the last 30 min volume" % share if share is not None else "No volume data"
    rvol_text = "Volume %sx a normal day so far" % rvol if rvol is not None else "No past volume to compare"

    if position:
        return {**out, **_held(out, position, price, last_vwap, now_min, cfg, flow_text)}

    window_open = hhmm_to_min(cfg.get("no_entries_before", "10:00")) <= now_min < hhmm_to_min(cfg.get("no_entries_after", "15:30"))
    if up_i is not None and price > trig_level:
        trig = bars[up_i]["close"]
        limit = round(trig * (1 + chase_pct / 100), 2)
        ext = (price - trig) / trig * 100
        age = now_min - (bar_min(bars[up_i]) + BAR_MIN)
        out["levels"] = {"trigger": round(trig, 2), "chase_limit": limit, "stop": stop_level,
                         "target": round(trig + 2 * (trig - stop_level), 2)}
        checks = [check(True, "Closed above %s $%.2f at %s" % (trig_label, trig_level, series[up_i]["t"])),
                  check(ext <= chase_pct, "%+.2f%% from the trigger $%.2f (limit %.1f%%)" % (ext, trig, chase_pct)),
                  check(price > last_vwap, "Price %s VWAP $%.2f" % ("above" if price > last_vwap else "below", last_vwap)),
                  check(flow_ok, flow_text), check((rvol or 0) >= 1, rvol_text),
                  check(window_open, "Entry window %s-%s" % (cfg.get("no_entries_before"), cfg.get("no_entries_after"))),
                  check(age <= FRESH_SIGNAL_MIN, "Signal %d min old%s" % (age, "" if age <= FRESH_SIGNAL_MIN else ": a late entry"))]
        if ext > chase_pct:
            return {**out, "signal": "CHASE", "headline": "Already %.1f%% past the trigger. Don't buy it up here." % ext, "checks": checks}
        if not window_open:
            return {**out, "signal": "WAIT", "headline": "Broke out, but outside your entry window.", "checks": checks}
        if price <= last_vwap:
            return {**out, "signal": "WAIT", "headline": "Above the range but under VWAP: weak breakout.", "checks": checks}
        late = " (late)" if age > FRESH_SIGNAL_MIN else ""
        kind = {"open": "Opening-hour breakout", "power": "Power-hour breakout"}.get(session, "Breakout")
        return {**out, "signal": "BUY", "headline": "%s%s: plan it before buying. Limit at or under $%.2f." % (kind, late, limit),
                "checks": checks}

    if dn_i is not None and price < rng["low"] and price < last_vwap:
        return {**out, "signal": "AVOID", "headline": "Broke below the range low $%.2f, under VWAP. No longs." % rng["low"],
                "checks": [check(False, "Closed below the range low $%.2f at %s" % (rng["low"], series[dn_i]["t"])),
                           check(False, "Price below VWAP $%.2f" % last_vwap), check(flow_ok, flow_text)]}

    to_high = (trig_level - price) / price * 100
    faded = up_i is not None
    headline = ("Broke out at %s, then fell back under %s: failed breakout." % (series[up_i]["t"], trig_label) if faded
                else "Needs a 5-min close above %s $%.2f (%.1f%% away)." % (trig_label, trig_level, max(to_high, 0)))
    return {**out, "signal": "WAIT", "headline": headline,
            "checks": [check(False, "Close above %s $%.2f" % (trig_label, trig_level)),
                       check(price > last_vwap, "Price %s VWAP $%.2f" % ("above" if price > last_vwap else "below", last_vwap)),
                       check(flow_ok, flow_text), check((rvol or 0) >= 1, rvol_text)]}


def _held(out: dict, pos: dict, price: float, vwap: float, now_min: int, cfg: dict, flow_text: str) -> dict:
    stop, target = pos.get("stop"), pos.get("target")
    flat = hhmm_to_min(cfg.get("flat_by", "15:55"))
    levels = {k: pos[k] for k in ("entry", "stop", "target") if pos.get(k) is not None}
    checks = [check(stop is None or price > stop, "Stop $%.2f" % stop if stop else "No stop recorded: set one"),
              check(target is None or price < target, "Target $%.2f" % target if target else "No target recorded"),
              check(now_min < flat, "Flat by %s" % cfg.get("flat_by", "15:55")),
              check(price > vwap, "Price %s VWAP $%.2f" % ("above" if price > vwap else "below", vwap)),
              check(True, flow_text)]
    if stop is not None and price <= stop:
        return {"signal": "SELL", "headline": "Stop hit at $%.2f. Get out; the idea failed." % stop, "levels": levels, "checks": checks}
    if target is not None and price >= target:
        return {"signal": "SELL", "headline": "Target $%.2f reached: take the profit." % target, "levels": levels, "checks": checks}
    if now_min >= flat:
        return {"signal": "SELL", "headline": "Flat-by time. Sell; no overnight holds.", "levels": levels, "checks": checks}
    if pos.get("entry"):
        pnl = (price - pos["entry"]) / pos["entry"] * 100
        note = " Under VWAP: watch the stop, don't move it." if price <= vwap else ""
        return {"signal": "HOLD", "headline": "Holding, %+.2f%% from your entry.%s" % (pnl, note), "levels": levels, "checks": checks}
    return {"signal": "HOLD", "headline": "Holding. Let the stop and target do the work.", "levels": levels, "checks": checks}


def sort_key(s: dict) -> tuple:
    return (PRIORITY.get(s.get("signal"), 9), -(s.get("strength") or 0), s.get("symbol", ""))
