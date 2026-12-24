"""Extra checks that make plays more accurate. Pure functions; playscan gathers the data and applies them.

Each check returns a reason to block the play, a tag to record on it (so the edge report can measure whether it
helps), or a risk cut. Evidence and sources: docs/plays-research.md ("Accuracy filters").

    news        no plays from 5 min before to 15 min after a high-impact release: Fed, CPI, jobs, PCE, GDP, PPI
                (Fed: until 14:45). A medium-impact one (retail sales, ISM, Fed minutes) in the same window only
                tags the play, so the edge report can measure it
    pairing     a call and a put on the same ticker, near the same strike, in the same minute = a straddle or
                strangle: no direction, dropped. Same side, two strikes, one bought one sold = a vertical:
                score halved. Call bought + put sold = risk reversal: tagged (a stronger bullish bet)
    reach       strike farther from the stock than the options' own expected move to that expiry: dropped
    gamma       SPY above its gamma flip (positive gamma: dealers damp moves) after 14:30: no new breakouts;
                a call/put wall between the stock and the expected-move target: dropped above the flip, tagged below
    rvol        stock volume so far vs recent days at the same time under plays_min_rvol (1.0): dropped;
                Prime also needs 1.5+
    time        11:30-13:30 lunch: Prime only. No new same-day (0DTE) plays after 15:15
    chase       stock already more than 1% past the 15-minute range: dropped
    risk        VIX up 10%+ today or a chop day: tagged, and Risk & sizing halves the loss cap
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from tracker import events

NEWS_KINDS = events.HIGH_IMPACT
TAG_KINDS = events.MEDIUM_IMPACT
NEWS_BEFORE_MIN, NEWS_AFTER_MIN = 5, 15
FED_QUIET_UNTIL = 14 * 60 + 45
PAIR_NEAR_STRIKE = 0.01
PAIR_RATIO = (0.5, 2.0)
LATE_GAMMA_MIN = 14 * 60 + 30
LUNCH = (11 * 60 + 30, 13 * 60 + 30)
LATE_0DTE_MIN = 15 * 60 + 15
MIN_RVOL, PRIME_RVOL = 1.0, 1.5
CHASE_PCT = 1.0
VIX_SPIKE_PCT = 10.0


def _min(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":"))
    return h * 60 + m


def news(events_today: list[dict], now_min: int) -> Optional[str]:
    for e in events_today:
        if e.get("kind") not in NEWS_KINDS:
            continue
        t = _min(e["time"])
        end = FED_QUIET_UNTIL if e["kind"] == "fed" else t + NEWS_AFTER_MIN
        if t - NEWS_BEFORE_MIN <= now_min <= end:
            return "news window: %s" % e.get("label", e["kind"])
    return None


def news_tag(events_today: list[dict], now_min: int) -> Optional[str]:
    """A tag when a medium-impact release is within the news window (no block)."""
    for e in events_today:
        t = _min(e["time"]) if e.get("kind") in TAG_KINDS else None
        if t is not None and t - NEWS_BEFORE_MIN <= now_min <= t + NEWS_AFTER_MIN:
            return "near %s" % e.get("label", e["kind"])
    return None


def pairing(b: dict, others: list[dict]) -> Optional[str]:
    """others: the other bursts on the same ticker and expiry in the same minute (from playscan.bursts)."""
    for o in others:
        if o["key"] == b["key"] or not PAIR_RATIO[0] <= o["premium"] / b["premium"] <= PAIR_RATIO[1]:
            continue
        near = abs(o["strike"] / b["strike"] - 1) <= PAIR_NEAR_STRIKE
        if o["kind"] != b["kind"] and near and o["side"] == b["side"] and b["side"] != "mixed":
            return "straddle"
        if o["kind"] == b["kind"] and o["strike"] != b["strike"] and {o["side"], b["side"]} == {"ask", "bid"}:
            return "vertical"
        if o["kind"] != b["kind"] and b["side"] == "ask" and o["side"] == "bid":
            return "risk reversal"
    return None


def reach(kind: str, strike: float, spot: Optional[float], em: Optional[dict]) -> Optional[str]:
    """Strike beyond the stock price ± the expected move for that expiry."""
    if not spot or not em or not em.get("move"):
        return None
    far = strike - spot if kind == "call" else spot - strike
    if far > em["move"]:
        return "strike beyond the expected move ($%.2f vs ±$%.2f)" % (abs(strike - spot), em["move"])
    return None


def wall_between(kind: str, spot: Optional[float], walls: dict, em: Optional[dict]) -> Optional[str]:
    """A call wall between the stock and its expected-move target (calls), or a put wall (puts)."""
    if not spot or not em or not em.get("move") or not walls:
        return None
    if kind == "call":
        w = walls.get("call_wall")
        return "call wall $%g in the way" % w if w and spot < w < spot + em["move"] else None
    w = walls.get("put_wall")
    return "put wall $%g in the way" % w if w and spot - em["move"] < w < spot else None


def gamma_late(spy_regime: Optional[str], now_min: int) -> Optional[str]:
    if spy_regime == "positive" and now_min >= LATE_GAMMA_MIN:
        return "SPY positive gamma after 2:30: breakouts tend to fade"
    return None


def rvol_block(rv: Optional[float], floor: float = MIN_RVOL) -> Optional[str]:
    if rv is not None and rv < floor:
        return "quiet stock (RVOL %.2f)" % rv
    return None


def time_rule(now_min: int, dte: int, prime: bool) -> Optional[str]:
    if dte <= 0 and now_min >= LATE_0DTE_MIN:
        return "no new same-day plays after 3:15"
    if LUNCH[0] <= now_min < LUNCH[1] and not prime:
        return "lunch hours: Prime plays only"
    return None


def chase(ext_pct: Optional[float]) -> Optional[str]:
    if ext_pct is not None and ext_pct > CHASE_PCT:
        return "stock already %.1f%% past the 15-minute range" % ext_pct
    return None


def risk_tags(vix_change: Optional[float], day_kind: Optional[str]) -> list[str]:
    tags = []
    if vix_change is not None and vix_change >= VIX_SPIKE_PCT:
        tags.append("VIX spike")
    if day_kind == "chop":
        tags.append("chop day")
    return tags


def half_risk(tags: list[str]) -> bool:
    return any(t in ("VIX spike", "chop day") for t in tags)


def now_min(now: dt.datetime) -> int:
    return now.hour * 60 + now.minute
