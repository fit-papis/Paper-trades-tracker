"""Extra read-outs for the cards: relative volume, strength against SPY/QQQ, the options' expected move and
IV rank. Pure math here except the IV history file. Information only: none of these change a BUY or SELL signal.
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from tracker.skills import TRADER, read_json, write_json

IV_HISTORY = TRADER / "state" / "iv_history.json"
IV_DAYS_KEPT = 400            # a little over a year of trading days
IV_RANK_MIN_DAYS = 20         # fewer days than this: IV rank isn't meaningful yet
RVOL_DAYS = 4                 # past sessions compared against today
HOT_RVOL, COLD_RVOL = 1.5, 0.7
OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60


def _minute(t: str) -> int:
    """'2026-11-30T10:35-05:00' -> minutes since midnight (10*60+35)."""
    hh, mm = t[11:16].split(":")
    return int(hh) * 60 + int(mm)


def rvol(rows: list[dict], today: str, now_min: int) -> Optional[dict]:
    """Today's volume so far against the average of the last few sessions at the same time of day.
    rows: 5-minute bars with "t", "date", "volume" (several days). None when there's nothing to compare."""
    def so_far(day: str) -> int:
        return sum(r["volume"] for r in rows if r["date"] == day and OPEN_MIN <= _minute(r["t"]) < min(now_min, CLOSE_MIN))
    past_days = sorted({r["date"] for r in rows if r["date"] < today})[-RVOL_DAYS:]
    past = [so_far(d) for d in past_days]
    past = [v for v in past if v > 0]
    mine = so_far(today)
    if not past or not mine or now_min <= OPEN_MIN:
        return None
    ratio = round(mine / (sum(past) / len(past)), 2)
    word = "busy" if ratio >= HOT_RVOL else "quiet" if ratio <= COLD_RVOL else "normal"
    return {"rvol": ratio, "word": word, "days": len(past)}


def change_pct(rows: list[dict], today: str) -> Optional[float]:
    """Today's % change from the last close before today (5-minute bars, regular hours only).
    Before today's first bar (pre-market, weekends) it's the latest session's change."""
    days = sorted({r["date"] for r in rows if r["date"] <= today})
    if days and today not in days:
        today = days[-1]
    prev = [r for r in rows if r["date"] < today and OPEN_MIN <= _minute(r["t"]) < CLOSE_MIN]
    cur = [r for r in rows if r["date"] == today and OPEN_MIN <= _minute(r["t"]) < CLOSE_MIN]
    if not prev or not cur or not prev[-1]["close"]:
        return None
    return round((cur[-1]["close"] / prev[-1]["close"] - 1) * 100, 2)


def rel_strength(stock: Optional[float], spy: Optional[float], qqq: Optional[float]) -> Optional[dict]:
    """How far ahead of (or behind) the market the stock is today, in % points."""
    if stock is None or (spy is None and qqq is None):
        return None
    vs_spy = None if spy is None else round(stock - spy, 2)
    vs_qqq = None if qqq is None else round(stock - qqq, 2)
    lead = min(v for v in (vs_spy, vs_qqq) if v is not None)
    lag = max(v for v in (vs_spy, vs_qqq) if v is not None)
    word = "stronger than the market" if lead > 0.3 else "weaker than the market" if lag < -0.3 else "with the market"
    return {"vs_spy": vs_spy, "vs_qqq": vs_qqq, "word": word}


def _mid(c: dict) -> Optional[float]:
    bid, ask = c.get("bid") or 0, c.get("ask") or 0
    if bid > 0 and ask >= bid:
        return (bid + ask) / 2
    return c.get("lastPrice") or None


def expected_move(chain: dict, spot: Optional[float]) -> Optional[dict]:
    """The at-the-money straddle (call + put at the strike nearest the price): the move the options price in
    by that expiry, in $ and %, and the range it implies."""
    if not spot or spot <= 0:
        return None
    puts = {p.get("strike"): p for p in chain.get("puts") or []}
    pairs = [(abs(c["strike"] - spot), c, puts[c["strike"]]) for c in chain.get("calls") or []
             if c.get("strike") in puts]
    if not pairs:
        return None
    _, call, put = min(pairs, key=lambda x: x[0])
    cm, pm = _mid(call), _mid(put)
    if not cm or not pm:
        return None
    move = round(cm + pm, 2)
    return {"move": move, "pct": round(move / spot * 100, 1), "low": round(spot - move, 2), "high": round(spot + move, 2),
            "strike": call["strike"], "atm_iv": _atm_iv(call, put)}


def _atm_iv(call: dict, put: dict) -> Optional[float]:
    ivs = [v for v in (call.get("impliedVolatility"), put.get("impliedVolatility")) if v and v > 0.01]
    return round(sum(ivs) / len(ivs) * 100, 1) if ivs else None


def record_iv(symbol: str, day: str, iv: Optional[float], path=IV_HISTORY) -> dict:
    """Save today's at-the-money IV (one number a day; the latest read of the day wins). Returns the history."""
    hist = read_json(path) or {}
    mine = dict(hist.get(symbol) or {})
    if iv is not None and iv > 0:
        mine[day] = iv
        mine = dict(sorted(mine.items())[-IV_DAYS_KEPT:])
        write_json(path, {**hist, symbol: mine})
    return mine


def iv_rank(history: dict, iv: Optional[float]) -> dict:
    """Where today's IV sits in its own past year: rank (0 = the year's low, 100 = the high) and percentile
    (% of days it was lower). Says 'building' until there are IV_RANK_MIN_DAYS days saved."""
    vals = list(history.values())
    if iv is None or len(vals) < IV_RANK_MIN_DAYS:
        return {"iv": iv, "rank": None, "pct": None, "days": len(vals),
                "word": "building history (%d of %d days)" % (len(vals), IV_RANK_MIN_DAYS)}
    lo, hi = min(vals), max(vals)
    rank = round((iv - lo) / (hi - lo) * 100) if hi > lo else 50
    pct = round(sum(1 for v in vals if v < iv) / len(vals) * 100)
    word = "options expensive" if rank >= 60 else "options cheap" if rank <= 25 else "options normal"
    return {"iv": iv, "rank": rank, "pct": pct, "days": len(vals), "word": word}


def theta_per_hour(theta_day: Optional[float]) -> Optional[float]:
    """Per contract, $ lost per hour from time decay alone (theta is per calendar day, so /24)."""
    return None if theta_day is None else round(theta_day / 24, 2)


def _model_iv(em: dict, spot: float, exp_day: dt.date, now: dt.datetime) -> Optional[float]:
    """IV worked out from the straddle price when Yahoo sends none (it often doesn't outside market hours)."""
    from tracker import options
    t = options.years_left(exp_day, now)
    iv = options.implied_vol(em["move"] / 2, spot, em["strike"], t, "call") if t > 0 else None
    return round(iv * 100, 1) if iv else None


def vol_summary(symbol: str, chain: dict, day: str, path=IV_HISTORY, now: Optional[dt.datetime] = None,
                live: bool = True) -> dict:
    """Expected move + IV rank for one stock (the chain's expiry). Today's IV is saved only from live quotes
    (live=True: market hours), so stale overnight prices never get into the IV history."""
    spot = (chain.get("quote") or {}).get("regularMarketPrice")
    em = expected_move(chain, spot)
    exp = chain.get("expiry")
    exp_day = dt.datetime.fromtimestamp(exp, dt.timezone.utc).date() if exp else None
    if em and em.get("atm_iv") is None and exp_day and now:
        em = {**em, "atm_iv": _model_iv(em, spot, exp_day, now)}
    out = {"expected_move": em, "expiry": exp_day.isoformat() if exp_day else None, "live": live}
    hist = record_iv(symbol, day, em and em.get("atm_iv") if live else None, path)
    out["iv_rank"] = iv_rank(hist, em and em.get("atm_iv"))
    return out
