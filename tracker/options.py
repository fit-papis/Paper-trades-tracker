"""Calls and puts for a stock setup: which contract, what it costs, and what it's worth at your stop and target.

Pure functions of an option chain (tracker/optchain.py), the stock's signal and your rules. The greeks come
from Black-Scholes on each contract's own implied volatility, so they are estimates, not quotes.
Exits: with options_stop_loss_pct / options_take_profit_pct set (trader/tracker.json), the stop and the
take-profit are on the OPTION's own price, a percent off your limit, so the dollars at each are exact.
Without them, exits are keyed to the STOCK price (your stop and target) and the dollars are estimates.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Optional
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
RATE = 0.04                 # risk-free rate for calls; puts use 0 (see _rate)
WEEKLY_MAX_DTE = 10         # "weekly" = the nearest expiration after today, within this many days
LEAPS_MIN_DTE = 365         # LEAPS = the first expiration at least a year out
TARGET_DELTAS = {"weekly": (0.60, 0.50, 0.35), "leaps": (0.80, 0.70, 0.55)}
MAX_SPREAD_PCT = 10.0       # wider than this and you lose too much just getting in and out
MIN_OPEN_INTEREST = 100
MULTIPLIER = 100            # shares per contract
EARNINGS_LOOKBACK_H = 18    # a report after yesterday's close still inflates today's pre-open quotes


# ---------------------------------------------------------------- Black-Scholes
def _cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _rate(kind: str) -> float:
    """US options can be exercised early. With a positive rate the European model prices deep in-the-money
    puts below intrinsic, which makes the implied vol and delta nonsense; a zero rate removes that bias."""
    return RATE if kind == "call" else 0.0


def _d1(s: float, k: float, t: float, iv: float, r: float) -> float:
    return (math.log(s / k) + (r + iv * iv / 2) * t) / (iv * math.sqrt(t))


def price(s: float, k: float, t: float, iv: float, kind: str) -> float:
    """Model value of one share's worth of option (multiply by 100 for a contract)."""
    if t <= 0 or iv <= 0:
        return max(0.0, s - k) if kind == "call" else max(0.0, k - s)
    r = _rate(kind)
    d1 = _d1(s, k, t, iv, r)
    d2 = d1 - iv * math.sqrt(t)
    disc = k * math.exp(-r * t)
    return s * _cdf(d1) - disc * _cdf(d2) if kind == "call" else disc * _cdf(-d2) - s * _cdf(-d1)


def delta(s: float, k: float, t: float, iv: float, kind: str) -> float:
    if t <= 0 or iv <= 0:
        itm = s > k if kind == "call" else s < k
        return (1.0 if itm else 0.0) * (1 if kind == "call" else -1)
    d = _cdf(_d1(s, k, t, iv, _rate(kind)))
    return d if kind == "call" else d - 1


def implied_vol(premium: float, s: float, k: float, t: float, kind: str) -> Optional[float]:
    """Volatility that makes the model match the market mid (bisection); None if the mid is below intrinsic."""
    if t <= 0 or premium <= price(s, k, t, 1e-4, kind):
        return None
    lo, hi = 1e-4, 5.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if price(s, k, t, mid, kind) < premium else (lo, mid)
    return (lo + hi) / 2


# ---------------------------------------------------------------- time
def expiry_date(stamp: int) -> dt.date:
    return dt.datetime.fromtimestamp(stamp, dt.timezone.utc).date()


def years_left(exp: dt.date, at: dt.datetime) -> float:
    close = dt.datetime.combine(exp, dt.time(16, 0), NY)
    return max(0.0, (close - at).total_seconds() / (365 * 86400))


DAYS_OUT = (0, 3, 7)        # the Desk's expiry switch: next one, or the first at least 3 / 7 calendar days out


def pick_expiry(stamps: list[int], today: dt.date, style: str, days_out: int = 0) -> Optional[int]:
    later = sorted(s for s in stamps if expiry_date(s) > today)
    if not later:
        return None
    if style == "weekly":
        if days_out:
            far = [s for s in later if (expiry_date(s) - today).days >= days_out]
            return far[0] if far else later[-1]
        return later[0]
    far = [s for s in later if (expiry_date(s) - today).days >= LEAPS_MIN_DTE]
    return far[0] if far else later[-1]


# ---------------------------------------------------------------- stock levels
def stock_levels(kind: str, sig: dict, plan: Optional[dict]) -> dict:
    """Entry/stop/target on the STOCK for this direction, and whether there's a live setup for it."""
    sym, rng, px = sig.get("symbol"), sig.get("range") or {}, sig.get("price")
    if kind == "call":
        if plan and plan.get("symbol") == sym:
            return {"entry": plan["entry"], "stop": plan["stop"], "target": plan["target"], "setup": True,
                    "why": "your plan's levels (opening-range breakout)"}
        lv = sig.get("levels") or {}
        if lv.get("trigger"):
            return {"entry": lv["trigger"], "stop": lv["stop"], "target": lv["target"],
                    "setup": sig.get("signal") == "BUY", "why": "the breakout's levels"}
        if rng and px and px > rng["mid"]:
            return {"entry": px, "stop": rng["mid"], "target": round(px + 2 * (px - rng["mid"]), 2), "setup": False,
                    "why": "what-if: no breakout yet, stop at the range midpoint"}
        return {"entry": px, "stop": None, "target": None, "setup": False, "why": "no range levels to measure from"}
    if rng and px and px < rng["mid"]:
        return {"entry": px, "stop": rng["mid"], "target": round(px - 2 * (rng["mid"] - px), 2),
                "setup": sig.get("signal") == "AVOID",
                "why": "the breakdown's levels" if sig.get("signal") == "AVOID" else "what-if: no breakdown yet, stop at the range midpoint"}
    return {"entry": px, "stop": None, "target": None, "setup": False,
            "why": "price is above the range midpoint: no put setup to measure"}


# ---------------------------------------------------------------- one contract
def _tick(v: float) -> float:
    step = 0.05 if v >= 3 else 0.01
    return round(round(v / step) * step, 2)


def _quote(c: dict) -> tuple[Optional[float], bool]:
    bid, ask = c.get("bid") or 0, c.get("ask") or 0
    if bid > 0 and ask >= bid:
        return (bid + ask) / 2, True
    last = c.get("lastPrice") or 0
    return (last or None), False


def premium_exits(limit: float, exits: dict) -> dict:
    """Stop and take-profit a percent off the option's entry limit, on tick, and the exact dollars at each."""
    stop_px = _tick(limit * (1 - exits["stop_pct"] / 100))
    target_px = _tick(limit * (1 + exits["take_profit_pct"] / 100))
    if stop_px >= limit:  # a penny option: the tick rounds the stop back up to the entry
        stop_px = round(limit - 0.01, 2)
    return {"stop_px": stop_px, "target_px": target_px,
            "at_stop": round(stop_px * MULTIPLIER, 2), "at_target": round(target_px * MULTIPLIER, 2),
            "loss_each": round((limit - stop_px) * MULTIPLIER, 2),
            "gain_each": round((target_px - limit) * MULTIPLIER, 2)}


def analyze(c: dict, s: float, kind: str, exp: dt.date, now: dt.datetime, exit_at: dt.datetime,
            levels: dict, max_loss: float, max_order: float, exits: Optional[dict] = None) -> Optional[dict]:
    mid, live = _quote(c)
    t_now = years_left(exp, now)
    if not mid or t_now <= 0:
        return None
    k = float(c["strike"])
    iv = implied_vol(mid, s, k, t_now, kind) or c.get("impliedVolatility") or 0
    if iv <= 0.01:
        return None
    bid, ask = c.get("bid") or 0, c.get("ask") or 0
    half_spread = (ask - bid) / 2 if live else 0
    t_exit = years_left(exp, exit_at)

    def worth(stock: float) -> float:  # what you'd get selling 1 contract then, near the bid
        return round(max(0.0, price(stock, k, t_exit, iv, kind) - half_spread) * MULTIPLIER, 2)

    premium = round(mid * MULTIPLIER, 2)
    out = {"contract": c.get("contractSymbol"), "strike": k, "bid": bid, "ask": ask, "mid": round(mid, 2),
           "limit": _tick(mid), "live_quote": live, "iv": round(iv * 100), "premium": premium,
           "delta": round(delta(s, k, t_now, iv, kind), 2),
           "theta_day": round((price(s, k, max(0.0, t_now - 1 / 365), iv, kind) - price(s, k, t_now, iv, kind)) * MULTIPLIER, 2),
           "breakeven": round(k + mid if kind == "call" else k - mid, 2),
           "spread_pct": round((ask - bid) / mid * 100, 1) if live else None,
           "oi": int(c.get("openInterest") or 0), "volume": int(c.get("volume") or 0)}
    out["shares_like"] = round(abs(out["delta"]) * MULTIPLIER)
    cost = round(out["limit"] * MULTIPLIER, 2)  # what you actually pay at your limit
    if exits:
        out.update(premium_exits(out["limit"], exits), exit_mode="option", cost_each=cost)
        loss = out["loss_each"]
        by_loss = int((max_loss + 0.005) // loss) if max_loss and loss > 0 else 10 ** 6
        by_cash = int((max_order + 0.005) // cost) if cost > 0 else 0
        out["qty"] = max(0, min(by_loss, by_cash))
        out["issues"] = _issues(out, max_loss, max_order)
        return out
    out["exit_mode"], out["cost_each"] = "stock", cost
    if levels.get("stop") is not None:
        at_stop, at_target = worth(levels["stop"]), worth(levels["target"])
        loss = round(premium - at_stop, 2)
        out.update(at_stop=at_stop, at_target=at_target, loss_each=loss, gain_each=round(at_target - premium, 2))
    else:
        loss = premium  # no stop on the stock: the honest worst case is the whole premium
        out.update(at_stop=None, at_target=None, loss_each=loss, gain_each=None)
    by_loss = int(max_loss // loss) if loss > 0 else 0
    by_cash = int(max_order // premium) if premium > 0 else 0
    out["qty"] = max(0, min(by_loss, by_cash))
    out["issues"] = _issues(out, max_loss, max_order)
    return out


def _usd(v: float) -> str:
    return "$%d" % math.floor(v + 0.5)  # half up, the same as the page's rounding


def _issues(o: dict, max_loss: float, max_order: float) -> list[str]:
    issues = []
    if not o["live_quote"]:
        issues.append("No live bid/ask (market closed or no quotes): prices are the last trade")
    elif o["spread_pct"] > MAX_SPREAD_PCT:
        issues.append("Bid/ask spread %.0f%% of the price: you lose that just getting in and out" % o["spread_pct"])
    if o["oi"] < MIN_OPEN_INTEREST:
        issues.append("Only %d open contracts: thin, hard to sell" % o["oi"])
    if o.get("cost_each", o["premium"]) > max_order:
        issues.append("One contract costs %s, over your %s max for an option trade"
                      % (_usd(o.get("cost_each", o["premium"])), _usd(max_order)))
    elif o["qty"] == 0 and o["at_stop"] is None:
        issues.append("No stop level, so one contract risks all %s, over your %s max loss a trade" % (_usd(o["premium"]), _usd(max_loss)))
    elif o["qty"] == 0:
        issues.append("One contract loses about %s at the stop, over your %s max loss a trade" % (_usd(o["loss_each"]), _usd(max_loss)))
    return issues


def _with_reward_risk(r: dict, min_rr: float) -> dict:
    """The option's own reward:risk (what you make at the target vs lose at the stop), checked like trader-risk does."""
    if r.get("gain_each") is None or not r["loss_each"] or r["loss_each"] <= 0:
        return {**r, "reward_risk": None}
    rr = round(r["gain_each"] / r["loss_each"], 2)
    issues = r["issues"] + (["Reward:risk %.2f is under your %s minimum" % (rr, min_rr)] if min_rr and rr < min_rr else [])
    return {**r, "reward_risk": rr, "issues": issues}


def candidates(rows: list[dict], style: str) -> list[dict]:
    """The contract closest to each target delta, nearest first, no repeats."""
    picked: list[dict] = []
    for want in TARGET_DELTAS[style]:
        best = min(rows, key=lambda r: abs(abs(r["delta"]) - want), default=None)
        if best and best not in picked:
            picked.append(best)
    return picked


def earnings_warning(quote: dict, now: dt.datetime, exp: dt.date) -> Optional[str]:
    """Options price in a big move before earnings and lose it right after (IV crush)."""
    cutoff = (now - dt.timedelta(hours=EARNINGS_LOOKBACK_H)).timestamp()
    stamps = [quote.get(k) for k in ("earningsTimestamp", "earningsTimestampStart")]  # the last report, the next one
    stamps = sorted(t for t in stamps if isinstance(t, (int, float)) and t >= cutoff)
    if not stamps:
        return None
    when = dt.datetime.fromtimestamp(stamps[0], NY)
    if when.date() > exp or when < now - dt.timedelta(hours=EARNINGS_LOOKBACK_H):
        return None
    day = when.strftime("%a %b %-d")
    if when <= now:
        return "Earnings came out %s: IV is still inflated and usually drops hard at the next open (IV crush)" % day
    return ("Earnings %s%s, before this expires: you pay for the expected move, and IV usually drops right after"
            % (day, " (estimated)" if quote.get("isEarningsDateEstimate") else ""))


# ---------------------------------------------------------------- the card
DEFAULT_MAX_OPTION_ORDER_USD = 1000.0  # max_option_order_usd in examples/trader/config.json


def option_limits(cfg: dict) -> tuple[float, float, Optional[dict]]:
    """(max loss a trade, max cost a trade, premium exits or None) for options.
    max_option_order_usd / max_loss_per_option_trade_usd fall back to the stock limits, and with neither
    order cap set the cost cap is the example config's $1,000 (DEFAULT_MAX_OPTION_ORDER_USD); a
    max_loss_per_option_trade_usd of null means no dollar cap (the % stop and the max cost bound the loss)."""
    from tracker import habits  # max_risk_pct of the budget lowers the dollar cap
    max_loss = float(habits.risk_cap(cfg, option=True) or 0)
    max_order = float(cfg.get("max_option_order_usd") or cfg.get("max_order_usd") or DEFAULT_MAX_OPTION_ORDER_USD)
    tp, sl = cfg.get("options_take_profit_pct"), cfg.get("options_stop_loss_pct")
    exits = {"take_profit_pct": float(tp), "stop_pct": float(sl)} if tp and sl else None
    return max_loss, max_order, exits


def card(symbol: str, kind: str, style: str, ch: dict, sig: dict, plan: Optional[dict],
         cfg: dict, now: dt.datetime, window_open: bool) -> dict:
    s = sig.get("price") or (ch.get("quote") or {}).get("regularMarketPrice")
    if not s or not ch.get("expiry"):
        return {"symbol": symbol, "kind": kind, "style": style, "verdict": "NO DATA",
                "reasons": ["No stock price or option chain for %s right now." % symbol]}
    exp = expiry_date(ch["expiry"])
    levels = stock_levels(kind, {**sig, "price": s}, plan)
    flat = dt.datetime.combine(now.date(), dt.time(*map(int, cfg.get("flat_by", "15:55").split(":"))), NY)
    exit_at = max(now, flat) if style == "weekly" else now
    max_loss, max_order, exits = option_limits(cfg)
    rows = [r for r in (analyze(c, s, kind, exp, now, exit_at, levels, max_loss, max_order, exits)
                        for c in ch["calls" if kind == "call" else "puts"]) if r]
    rows = [_with_reward_risk(r, float(cfg.get("min_reward_risk") or 0)) for r in rows]
    if exits and cfg.get("options_scale_out", True):
        rows = [_with_press(r, exits, float(cfg.get("options_trail_pct") or 15), cfg.get("options_scale_step_pct"),
                            float(cfg.get("options_scale_step_share") or 0.25)) for r in rows]
    traded = [r for r in rows if r["live_quote"] and r["oi"] > 0]  # others carry stale, meaningless prices
    picks = candidates(traded or rows, style)
    best = next((i for i, r in enumerate(picks) if not r["issues"]), 0)
    reasons = _reasons(symbol, kind, levels, cfg, window_open, picks[best] if picks else None)
    warn = earnings_warning(ch.get("quote") or {}, now, exp)
    if warn and cfg.get("options_block_earnings", True):
        reasons = reasons + ["%s. Your rules skip these (options_block_earnings)" % warn]
        warn = None
    return {"warnings": [warn] if warn else [], "symbol": symbol, "kind": kind, "style": style, "price": round(s, 2), "signal": sig.get("signal"),
            "expiry": exp.isoformat(), "dte": (exp - now.date()).days, "levels": levels, "flat_by": cfg.get("flat_by"),
            "exits": exits, "max_order": max_order,
            "contracts": picks, "pick": best, "verdict": "GO" if not reasons else "DON'T PLACE", "reasons": reasons}


def _with_press(r: dict, exits: dict, trail_pct: float, step_pct: Optional[float] = None, step_share: float = 0.25) -> dict:
    """Pressing the winner: at the take profit sell half, then more every step; the rest rides on a trailing stop."""
    from tracker import habits
    if r.get("exit_mode") != "option" or not r.get("limit"):
        return r
    return {**r, "press": habits.press_plan(r["limit"], int(r.get("qty") or 0), exits["take_profit_pct"], trail_pct,
                                                float(step_pct) if step_pct else None, step_share)}


def _reasons(symbol: str, kind: str, levels: dict, cfg: dict, window_open: bool, best: Optional[dict]) -> list[str]:
    out = []
    if not cfg.get("allow_options"):
        out.append("Options are off in your rules (allow_options is false in trader/config.json)")
    if not levels["setup"]:
        out.append("No %s on %s right now: %s" % (("breakout" if kind == "call" else "breakdown"), symbol,
                   "calls need a BUY signal" if kind == "call" else "puts need an AVOID signal (a close below the range)"))
    if not window_open:
        out.append("Outside your entry window (%s-%s)" % (cfg.get("no_entries_before"), cfg.get("no_entries_after")))
    if not best:
        out.append("No contract with a usable price at this expiration")
    else:
        out.extend(best["issues"])
    return out


# ---------------------------------------------------------------- a paper order for one contract
def order(c: dict, contract: Optional[str] = None, qty: Optional[int] = None) -> dict:
    """The proposed Alpaca order for a contract on this card (the suggested one by default).
    Prices are per share of the option, as Alpaca takes them; the plan's stop and target are what the
    option should be worth when the STOCK hits its stop and target. Raises ValueError with the reason."""
    rows = c.get("contracts") or []
    if not rows:
        raise ValueError("; ".join(c.get("reasons") or ["no contracts to order"]))
    if c.get("verdict") != "GO":
        raise ValueError("the card says %s: %s" % (c.get("verdict") or "no GO",
                                                   "; ".join(c.get("reasons") or ["no reason given"])))
    pick = next((r for r in rows if r["contract"] == contract), None) if contract else rows[c["pick"]]
    if not pick:
        raise ValueError("%s isn't one of this card's contracts; reload the card" % contract)
    n = qty or pick["qty"]
    if n < 1:
        raise ValueError(pick["issues"][0] if pick["issues"] else "no contracts fit your rules")
    lv = c["levels"]
    plan = {"entry": pick["limit"], "underlying": c["symbol"], "kind": c["kind"], "style": c["style"],
            "expiry": c["expiry"], "strike": pick["strike"], "stock_stop": lv.get("stop"),
            "stock_target": lv.get("target"), "max_loss": round(pick["loss_each"] * n, 2)}
    if pick.get("exit_mode") == "option":
        plan.update(stop=pick["stop_px"], target=pick["target_px"], exit_mode="option")
    elif pick.get("at_stop") is not None:
        plan.update(stop=round(pick["at_stop"] / MULTIPLIER, 2), target=round(pick["at_target"] / MULTIPLIER, 2))
    return {"symbol": pick["contract"], "side": "buy", "qty": str(n), "type": "limit", "time_in_force": "day",
            "limit_price": "%.2f" % pick["limit"], "position_intent": "buy_to_open",
            "why": "%s %s %s: %d x $%s %s, exits follow %s's stop $%s and target $%s"
                   % (c["symbol"], c["style"], c["kind"], n, pick["strike"], c["kind"], c["symbol"],
                      lv.get("stop"), lv.get("target")),
            "plan": plan}
