"""Finding plays in the options flow with common flow-scanner rules, on free data.

Each flow-collector minute (tracker/flow.py) gives {contract: [buy_usd, sell_usd]} per tracked ticker.
How the rules were chosen and their limits on free data: docs/plays-research.md.

    burst     one contract, one minute, premium >= $25K ("notable"), side from where it traded:
              ask-side (>= 75% at the ask), bid-side (<= 25%), else mixed
    flags     ask-side, opening (today's volume above open interest), repeat (3+ bursts, same contract
              and side, within 5 minutes). score = premium x 2^flags
    gate      a play posts only when four reads agree: flow (a burst), chart (last completed 5-min close
              above VWAP and the session open for calls), market (SPY and QQQ on that side of VWAP) and
              strength (stock beating SPY from the open for calls, two bars running). 9:45 to 15:45 ET.
    stack     plays on the same ticker and side within 15 minutes fold into the first: 2 = elevated, 3+ = high
    prime     ask-side + opening or repeat + supportive chart + stock just past the 15-min range (not >1%
              extended) + spread <= 5% of mid + strike within 1.5% of the stock + with the market lean
    conviction 1-5: ask-side, opening, repeat or stack, past the range, with the lean

Yahoo hygiene: no zero bids, crossed or wide (>15%) quotes, or contracts whose last trade is 20+ minutes older
than the chain's newest. Yahoo's option data is ~15 minutes late, so these are late too. Every burst that was
looked at goes to trader/plays_log/<date>.jsonl with the reason it did or didn't post, to tune the numbers.
Read-only: nothing here trades.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Callable, Optional

from tracker import chartwait, clock, events, flow, optchain, playfilters, playplan, playreads, plays, shadows, tape
from tracker.skills import TRADER, append_jsonl, read_json, write_json

log = logging.getLogger("tracker.plays")
NY = clock.NY
NOTABLE_USD = 25_000
ASK_SHARE, BID_SHARE = 0.75, 0.25
REPEAT_HITS, REPEAT_WINDOW_S = 3, 5 * 60
STACK_WINDOW_S = 15 * 60
HOUR_S = 3600
MIN_PRICE = 0.10
MAX_OTM = 0.05
MAX_DTE = 21
MAX_SPREAD = 0.15
PRIME_SPREAD = 0.05
PRIME_STRIKE = 0.015
PRIME_EXTENDED_PCT = 1.0
STALE_S = 20 * 60
START_MIN, END_MIN = 9 * 60 + 45, 15 * 60 + 45
PUSH_GAP_S = 30 * 60
LOG_DIR = TRADER / "plays_log"
BURSTS = TRADER / "state" / "plays_bursts.json"
LOG_KEEP_DAYS = 20
_lock = threading.Lock()

# kept for older callers and tests
session, vwap, opening_range = playreads.session, playreads.vwap, playreads.opening_range


def cfg() -> dict:
    return {**(read_json(TRADER / "config.json") or {}), **(read_json(TRADER / "tracker.json") or {})}


def _chain(s: str, e: Optional[int]) -> dict:
    return optchain.chain(s, e, 30)


# ---------------------------------------------------------------- one flow minute -> bursts

def side_of(buy: float, sell: float) -> str:
    total = buy + sell
    share = buy / total if total else 0.5
    return "ask" if share >= ASK_SHARE else "bid" if share <= BID_SHARE else "mixed"


def bursts(tick: dict, notable: float = NOTABLE_USD) -> list[dict]:
    """Contracts in one flow minute with notable premium, biggest first."""
    spot, out = tick.get("spot"), []
    for k, (buy, sell) in (tick.get("d") or {}).items():
        if buy + sell < notable:
            continue
        strike = float(k[1:])
        if spot and abs(strike / spot - 1) > MAX_OTM:
            continue
        out.append({"key": k, "kind": "call" if k[0] == "C" else "put", "strike": strike, "premium": buy + sell,
                    "buy": buy, "sell": sell, "side": side_of(buy, sell)})
    return sorted(out, key=lambda b: -b["premium"])


def quote_problem(row: Optional[dict], newest_trade: int) -> Optional[str]:
    """Why a contract's quote can't be trusted for an entry, or None."""
    if not row:
        return "not in the chain"
    bid, ask = float(row.get("bid") or 0), float(row.get("ask") or 0)
    if bid <= 0 or ask < bid:
        return "no bid or crossed quote"
    m = (bid + ask) / 2
    if m < MIN_PRICE:
        return "under $%.2f" % MIN_PRICE
    if (ask - bid) / m > MAX_SPREAD:
        return "spread %.0f%% of the price" % ((ask - bid) / m * 100)
    if newest_trade and newest_trade - int(row.get("lastTradeDate") or 0) > STALE_S:
        return "stale quote"
    return None


def flags(b: dict, row: dict, repeats: int) -> dict:
    return {"ask": b["side"] == "ask", "opening": int(row.get("volume") or 0) > int(row.get("openInterest") or 0) > 0,
            "repeat": repeats >= REPEAT_HITS}


def score(premium: float, f: dict) -> float:
    """Rank: premium, doubled for each flag."""
    return premium * 2 ** sum(1 for v in f.values() if v)


# ---------------------------------------------------------------- burst memory (repeats, alerts in the prior hour)

def remember(rec: list, now: dt.datetime, path=None) -> list:
    """Keep the last hour of bursts: [symbol, key, side, epoch_s, premium]."""
    path = path or BURSTS
    doc = read_json(path) or {}
    keep = [b for b in doc.get("bursts") or [] if doc.get("date") == now.date().isoformat() and b[3] >= now.timestamp() - HOUR_S]
    keep = keep + [rec]
    write_json(path, {"date": now.date().isoformat(), "bursts": keep})
    return keep


def repeats(memory: list, sym: str, key: str, side: str, now_ts: float) -> int:
    return sum(1 for b in memory if b[0] == sym and b[1] == key and b[2] == side and b[3] >= now_ts - REPEAT_WINDOW_S)


def hour_count(memory: list, sym: str, now_ts: float) -> int:
    return sum(1 for b in memory if b[0] == sym and b[3] >= now_ts - HOUR_S)


# ---------------------------------------------------------------- the decision

def reads_of(r: dict) -> dict:
    return {"flow": True, "chart": r["chart"]["ok"], "market": r["market"]["ok"], "strength": r["strength"]["ok"]}


def extension_pct(kind: str, price: Optional[float], rng: Optional[dict]) -> Optional[float]:
    """How far past the 15-min range the stock is, in % (negative = still inside)."""
    if not price or not rng:
        return None
    lvl = rng["high"] if kind == "call" else rng["low"]
    return round(((price / lvl - 1) if kind == "call" else (1 - price / lvl)) * 100, 2)


def prime_checks(b: dict, f: dict, r: dict, row: dict, spot: Optional[float]) -> dict:
    """Each part of Prime ("aligned flow, clean price structure, liquid pricing, early move, balanced strike")."""
    bid, ask = float(row.get("bid") or 0), float(row.get("ask") or 0)
    m = (bid + ask) / 2 or 1
    ext = extension_pct(b["kind"], r.get("price"), r.get("range"))
    return {"aligned flow": f["ask"] and (f["opening"] or f["repeat"]) and r["market"]["tide"] == "with",
            "clean structure": r["chart"]["word"] == "supportive",
            "early move": ext is not None and 0 <= ext <= PRIME_EXTENDED_PCT,
            "liquid pricing": (ask - bid) / m <= PRIME_SPREAD,
            "balanced strike": bool(spot) and abs(b["strike"] / spot - 1) <= PRIME_STRIKE}


def conviction(f: dict, stacked: bool, r: dict) -> int:
    """1-5: one point each for ask-side, opening, repeat or stack, stock past the 15-min range, with the lean."""
    ext = extension_pct(r["kind"], r.get("price"), r.get("range"))
    return max(1, sum([f["ask"], f["opening"], f["repeat"] or stacked, ext is not None and ext >= 0, r["market"]["tide"] == "with"]))


def gate_all(r: dict, mode: str) -> list[str]:
    """Every read that disagreed (or is unknown), in the order the finder checks them; [] when it may post."""
    if mode == "flow":
        return []
    names = {"chart": "chart (VWAP / open)", "market": "market (SPY/QQQ vs VWAP)", "strength": "strength vs SPY"}
    return [word + (" unknown" if r[k]["ok"] is None else " disagrees") for k, word in names.items() if r[k]["ok"] is not True]


def gate(r: dict, mode: str) -> Optional[str]:
    """None when the play may post, else the first read that disagreed."""
    return next(iter(gate_all(r, mode)), None)


def post_filters(b: dict, ctx: dict, r: dict, checks: dict, spot: Optional[float], now: dt.datetime, expiry: str,
                 c: Optional[dict]) -> list[str]:
    """Every accuracy filter that would block this burst, in the finder's order."""
    nm, dte_now = playfilters.now_min(now), plays.dte(expiry, now.date())
    walls = ctx.get("walls") or {}
    wall = playfilters.wall_between(b["kind"], spot, walls, ctx.get("em"))
    found = [playfilters.news(ctx.get("events") or [], nm),
             playfilters.reach(b["kind"], b["strike"], spot, ctx.get("em")),
             playfilters.gamma_late(ctx.get("spy_regime"), nm),
             wall if walls.get("regime") == "positive" else None,
             playfilters.rvol_block(ctx.get("rvol"), float((c or {}).get("plays_min_rvol") or playfilters.MIN_RVOL)),
             playfilters.chase(extension_pct(b["kind"], r.get("price"), r.get("range"))),
             playfilters.time_rule(nm, dte_now, all(checks.values()))]
    return [x for x in found if x]


def _checks(b: dict, f: dict, r: dict, row: Optional[dict], spot: Optional[float], ctx: dict) -> dict:
    rv = ctx.get("rvol")
    return {**prime_checks(b, f, r, row, spot), "busy stock": rv is not None and rv >= playfilters.PRIME_RVOL}


def _shadow(sym: str, expiry: str, b: dict, ch: dict, row: Optional[dict], f: dict, spot: Optional[float],
            now: dt.datetime, mode: str, first: str, read_for: Callable, ctx_for: Optional[Callable], c: Optional[dict],
            r: Optional[dict] = None, ctx: Optional[dict] = None, path=None) -> None:
    """Track a blocked burst as a shadow play, with every reason that would have blocked it. Reads that weren't
    needed to block it are only made when there is room for the shadow. Never affects the real play."""
    try:
        key = shadows.reason_key(first)
        day = now.date().isoformat()
        if not key or not row or not shadows.wants(day, key, sym, b["kind"], now.timestamp(), c):
            return
        items = plays.load(path or plays.FILE)
        if plays.find_same(items, sym, b["kind"], b["strike"], expiry, day) or _stack_root(items, sym, b["kind"], day, now.timestamp()):
            return      # it would have folded into a posted play: not a burst a filter kept out
        reasons = [first]
        if mode != "flow":
            ts, day = now.timestamp(), now.date().isoformat()
            r = r or {**read_for(sym, b["kind"], ts, day), "kind": b["kind"]}
            ctx = ctx if ctx is not None else (ctx_for or context_data)(sym, ch, spot, now)
            reasons += gate_all(r, mode) + post_filters(b, ctx, r, _checks(b, f, r, row, spot, ctx), spot, now, expiry, c)
        shadows.add_blocked(sym, expiry, b, row, spot, now, list(dict.fromkeys(reasons)), c)
    except Exception as e:  # noqa: BLE001 - shadows are measurement only
        log.warning("plays: shadow for %s not saved: %r", sym, e)


def in_window(now: dt.datetime) -> bool:
    m = now.hour * 60 + now.minute
    return now.weekday() < 5 and START_MIN <= m <= END_MIN


# ---------------------------------------------------------------- flagging

def flag(wrote: list[dict], now: dt.datetime, path=None, chain_for: Callable = _chain,
         read_for: Callable = playreads.snapshot, notify: Optional[Callable] = None,
         ctx_for: Optional[Callable] = None) -> list[dict]:
    """Turn the collector's new minutes into plays (or extra alerts on today's plays). Returns new/changed plays."""
    c = cfg()
    notable = float(c.get("plays_min_premium_usd") or NOTABLE_USD)
    mode = c.get("plays_gate") or "all"
    path, day, ts = path or plays.FILE, now.date().isoformat(), now.timestamp()
    read_for = _with_rule(read_for, c)
    changed = []
    for w in wrote:
        if not w.get("expiry"):
            continue
        expiry = plays.expiry_date(w["expiry"])
        found = bursts(w["tick"], notable)
        if not found:
            continue
        try:
            ch = chain_for(w["symbol"], w["expiry"])
        except Exception as e:  # noqa: BLE001 - try again next minute
            log.warning("plays: chain %s: %r", w["symbol"], e)
            continue
        newest = max([int(x.get("lastTradeDate") or 0) for k in ("calls", "puts") for x in ch.get(k) or []] or [0])
        spot = (ch.get("quote") or {}).get("regularMarketPrice") or w["tick"].get("spot")
        minute_total = sum(float(sum(v)) for v in (w["tick"].get("d") or {}).values())
        for b in found:
            p = _consider(w["symbol"], expiry, b, ch, newest, spot, now, mode, path, read_for,
                          [o for o in found if o is not b], ctx_for or context_data, c, minute_total=minute_total)
            if p:
                changed.append(p)
    for p in changed:
        if notify and p.get("_push"):
            notify(p)
    return [{k: v for k, v in p.items() if k != "_push"} for p in changed]


def _with_rule(read_for: Callable, c: Optional[dict]) -> Callable:
    """The chart rule from settings ("chart_rule": first_bar / vwap / strict), for the real reads only."""
    rule = (c or {}).get("chart_rule") or playreads.CHART_RULE
    if read_for is not playreads.snapshot or rule not in playreads.CHART_RULES:
        return read_for
    return lambda sym, kind, ts, day: playreads.snapshot(sym, kind, ts, day, rule=rule)


def _pairs(b: dict, others: list, minute_total: Optional[float], c: Optional[dict]) -> tuple[Optional[str], list, dict]:
    """(what the pairing check decided: straddle / vertical / risk reversal / None, extra tags, both verdicts)."""
    old = playfilters.pairing(b, others)
    total = minute_total if minute_total else b["premium"] + sum(o["premium"] for o in others)
    new = playfilters.pairing_v2(b, others, total)
    use_old = (c or {}).get("pair_rule") == "old"
    straddle = (old if use_old else new) == "straddle"
    pair = "straddle" if straddle else (old if old in ("vertical", "risk reversal") else None)
    tags = (["possible pair"] if new == "possible pair" and not straddle else []) + \
           (["old rule: straddle"] if old == "straddle" and not straddle else [])
    return pair, tags, {"old": old, "v2": new}


def _consider(sym: str, expiry: str, b: dict, ch: dict, newest: int, spot: Optional[float], now: dt.datetime,
              mode: str, path, read_for: Callable, others: Optional[list] = None,
              ctx_for: Optional[Callable] = None, c: Optional[dict] = None, minute_total: Optional[float] = None,
              confirming: Optional[dict] = None) -> Optional[dict]:
    """One burst. confirming: a chart-wait candidate whose chart just turned (its flags come from the first burst
    and it isn't counted as a new burst)."""
    day, ts = now.date().isoformat(), now.timestamp()
    row = plays.chain_row(ch, b["kind"], b["strike"])
    if confirming:
        memory, f = [], confirming["flags"]
    else:
        memory = remember([sym, b["key"], b["side"], round(ts), round(b["premium"])], now)
        f = flags(b, row or {}, repeats(memory, sym, b["key"], b["side"], ts))
    pair, pair_tags, pair_both = _pairs(b, others or [], minute_total, c)
    entry = {"t": now.strftime("%H:%M:%S"), "symbol": sym, "contract": b["key"], "expiry": expiry, "premium": b["premium"],
             "side": b["side"], "flags": f, "score": round(score(b["premium"], f)), "pair": pair_both,
             **({"confirming": confirming["first_at"]} if confirming else {})}
    why = quote_problem(row, newest)
    if not why and plays.dte(expiry, now.date()) > MAX_DTE:
        why = "more than %d days to expiry" % MAX_DTE
    if not why and not in_window(now):
        why = "outside 9:45-15:45"
    if not why and pair == "straddle":
        why = "paired call + put (straddle or strangle): no direction"
    if pair == "vertical":
        entry = {**entry, "score": round(entry["score"] / 2)}
    if why:
        _log(day, {**entry, "posted": False, "why": why})
        _shadow(sym, expiry, b, ch, row, f, spot, now, mode, why, read_for, ctx_for, c, path=path)
        return None
    with _lock:
        items = plays.load(path)
        same = plays.find_same(items, sym, b["kind"], b["strike"], expiry, day)
        stack = same or _stack_root(items, sym, b["kind"], day, ts)
        if stack:
            upd = _fold(stack, b, now, same is not None)
            plays.save([upd if p["id"] == stack["id"] else p for p in items], path)
            _log(day, {**entry, "posted": False, "why": "added to play %s" % stack["id"]})
            push = ts - float(stack.get("pushed_ts") or 0) >= PUSH_GAP_S
            return {**upd, "_push": push}
    r = {**read_for(sym, b["kind"], ts, day), "kind": b["kind"]}
    blocked = gate(r, mode)
    if blocked and confirming:
        _log(day, {**entry, "posted": False, "why": "%s (after the chart confirmed)" % blocked, "reads": reads_of(r)})
        return None
    if blocked and gate_all(r, mode) == [blocked] and blocked.startswith("chart"):
        cand = chartwait.add(sym, expiry, b, f, now, c, r.get("chart"))
        _log(day, {**entry, "posted": False, "why": "%s · waiting up to %d min for the chart" % (blocked, chartwait.wait_min(c)),
                   "reads": reads_of(r), "waiting_since": cand["first_at"]})
        _shadow(sym, expiry, b, ch, row, f, spot, now, mode, blocked, read_for, ctx_for, c, r=r, path=path)
        return None
    if blocked:
        _log(day, {**entry, "posted": False, "why": blocked, "reads": reads_of(r)})
        _shadow(sym, expiry, b, ch, row, f, spot, now, mode, blocked, read_for, ctx_for, c, r=r, path=path)
        return None
    ctx = (ctx_for or context_data)(sym, ch, spot, now)
    checks = _checks(b, f, r, row, spot, ctx)
    rv = ctx.get("rvol")
    walls = ctx.get("walls") or {}
    wall = playfilters.wall_between(b["kind"], spot, walls, ctx.get("em"))
    blocked = next(iter(post_filters(b, ctx, r, checks, spot, now, expiry, c)), None)
    if blocked and mode != "flow":
        _log(day, {**entry, "posted": False, "why": blocked, "reads": reads_of(r)})
        _shadow(sym, expiry, b, ch, row, f, spot, now, mode, blocked, read_for, ctx_for, c, r=r, ctx=ctx, path=path)
        return None
    tags = playfilters.risk_tags(ctx.get("vix_change"), ctx.get("day_kind"))
    tags += pair_tags + (["chart confirmed late"] if confirming else [])
    tags += [t for t in (pair, playfilters.news_tag(ctx.get("events") or [], playfilters.now_min(now)), wall and "wall in the way", ctx.get("spy_regime") and "SPY %s gamma" % ctx["spy_regime"],
                         rv is not None and ("busy stock" if rv >= playfilters.PRIME_RVOL else "normal volume")) if t]
    rd = reads_of(r)
    paused = tape.prime_pause(ctx.get("tape"), ctx.get("vix"))
    if paused and all(checks.values()):
        tags += ["Prime paused: %s" % paused.lower()]
    p = plays.new_play(sym, b["kind"], b["strike"], expiry, plays.mid(row), now, "flow", contract=row.get("contractSymbol"),
                       reads=rd, prime=all(checks.values()) and not paused, prime_checks=checks,
                       prime_paused=paused, tape=(ctx.get("tape") or {}).get("state"), flags=f, side=b["side"],
                       score=entry["score"], conviction=conviction(f, False, r), tide=r["market"]["tide"],
                       lean=r["market"]["lean"], thesis=thesis(b), trigger=r["trigger"],
                       context=context(sym, b, memory, ts, r), spot=r.get("price") or spot, quote=_quote(row),
                       alert_quote=_quote(row), evidence=playplan.evidence(r, now),
                       invalidation=playplan.invalidation(b["kind"], r),
                       premium={"buy": b["buy"], "sell": b["sell"]}, contracts=[b["key"]], pushed_ts=ts,
                       tags=tags, risk="half" if playfilters.half_risk(tags) else "full",
                       otm_pct=shadows.otm_pct(b["kind"], b["strike"], r.get("price") or spot),
                       chart_rules=r.get("charts"), pair_check=pair_both,
                       **({"chart_wait": {"first_at": confirming["first_at"], "confirmed_at": now.strftime("%H:%M"),
                                          "bursts": confirming.get("bursts"), "chart_at_first": confirming.get("chart_at_first")}}
                          if confirming else {}),
                       filters={"rvol": rv, "em": ctx.get("em"), "walls": {k: walls.get(k) for k in ("call_wall", "put_wall", "regime")},
                                "spy_gamma": ctx.get("spy_regime"), "vix_change": ctx.get("vix_change"), "day": ctx.get("day_kind")})
    with _lock:
        items = plays.load(path)
        p, items = cluster_tags(p, items)
        plays.save(items + [p], path)
    _log(day, {**entry, "posted": True, "id": p["id"], "prime": p["prime"], "conviction": p["conviction"]})
    try:
        shadows.add_baseline(p, ch, r.get("price") or spot, now, c)
    except Exception as e:  # noqa: BLE001 - the baseline is measurement only
        log.warning("plays: baseline for %s not saved: %r", sym, e)
    return {**p, "_push": True}


_SPY_GAMMA: dict = {}
SPY_GAMMA_TTL_S = 30 * 60


def _try(fn: Callable, what: str):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - a missing extra read just leaves that filter out
        log.info("plays: %s unavailable: %r", what, e)
        return None


def context_data(sym: str, ch: dict, spot: Optional[float], now: dt.datetime) -> dict:
    """What the accuracy filters need. Each piece is optional: a failed read just skips that filter."""
    from tracker import bars, events, gex, indicators, regime
    day, nm = now.date().isoformat(), playfilters.now_min(now)
    rows = _try(lambda: bars.intraday(sym, day), "bars") or []
    rv = _try(lambda: indicators.rvol(rows, day, nm), "rvol")
    kind = _try(lambda: regime.day_type(rows, day, nm), "day type")
    vix = _try(lambda: bars.live_daily("^VIX"), "VIX") or []
    walls = _try(lambda: gex.levels([ch], float(spot), now.date()), "walls") if spot else None
    return {"events": _try(lambda: events.on_day(day), "events") or [],
            "em": _try(lambda: indicators.expected_move(ch, spot), "expected move"),
            "walls": walls if walls and not walls.get("error") else {},
            "rvol": (rv or {}).get("rvol"), "day_kind": (kind or {}).get("type"),
            "vix_change": round((vix[-1]["close"] / vix[-2]["close"] - 1) * 100, 1) if len(vix) >= 2 and vix[-2]["close"] else None,
            "vix": vix[-1]["close"] if vix else None, "tape": _try(lambda: tape_now(now), "tape"),
            "spy_regime": spy_gamma(now)}


def tape_now(now: dt.datetime) -> Optional[dict]:
    """Normal / chop / macro window right now, from the lean timeline (cached by leanline) and the calendar."""
    from tracker import leanline
    lean = leanline.page(int(cfg().get("or_minutes") or 30), now)
    if lean.get("error") or not lean.get("live"):
        return None
    news = playfilters.news(events.on_day(now.date().isoformat()), playfilters.now_min(now))
    return tape.state(lean["changes"], playfilters.now_min(now), news)


def spy_gamma(now: dt.datetime) -> Optional[str]:
    """SPY's dealer gamma regime (positive / negative) from its nearest expiration, cached 30 minutes."""
    from tracker import gex
    hit = _SPY_GAMMA.get("v")
    if hit and now.timestamp() - hit[0] < SPY_GAMMA_TTL_S:
        return hit[1]
    ch = _try(lambda: optchain.chain("SPY"), "SPY chain")
    s = ((ch or {}).get("quote") or {}).get("regularMarketPrice")
    g = _try(lambda: gex.levels([ch], float(s), now.date()), "SPY gamma") if ch and s else None
    out = g.get("regime") if g and not g.get("error") else None
    _SPY_GAMMA["v"] = (now.timestamp(), out)
    return out


def _stack_root(items: list[dict], sym: str, kind: str, day: str, ts: float) -> Optional[dict]:
    return next((p for p in items if p["symbol"] == sym and p["kind"] == kind and p["date"] == day
                 and p.get("source") == "flow" and 0 <= ts - p["alert_ts"] <= STACK_WINDOW_S), None)


CLUSTER_S = 5 * 60
OPPOSITE_TAG = "opposite-side alert within 5 min"
SAME_SIDE_TAG = "several alerts within 5 min"


def _last_alert_ts(p: dict) -> float:
    """The newest alert time on a play (alerts are kept as HH:MM on the alert's day)."""
    last = (p.get("alerts") or [p["alert_at"][11:16]])[-1]
    base = dt.datetime.fromisoformat(p["alert_at"])
    h, m = (int(x) for x in last.split(":"))
    return base.replace(hour=h, minute=m, second=0).timestamp()


def _tag(p: dict, t: str) -> dict:
    return p if t in (p.get("tags") or []) else {**p, "tags": list(p.get("tags") or []) + [t]}


def cluster_tags(new: dict, items: list[dict]) -> tuple[dict, list[dict]]:
    """A call and a put alert on the same ticker within 5 minutes: a chop caution on both, never a hidden play."""
    ts, out, hit = new["alert_ts"], [], False
    for p in items:
        if (p["symbol"] == new["symbol"] and p["kind"] != new["kind"] and p["date"] == new["date"]
                and abs(ts - _last_alert_ts(p)) <= CLUSTER_S):
            p, hit = _tag(p, OPPOSITE_TAG), True
        out.append(p)
    return (_tag(new, OPPOSITE_TAG) if hit else new), out


def _fold(p: dict, b: dict, now: dt.datetime, same_contract: bool) -> dict:
    """A repeat on the play's contract, or another contract on the same ticker and side within 15 minutes."""
    if now.timestamp() - _last_alert_ts(p) <= CLUSTER_S:
        p = _tag(p, SAME_SIDE_TAG)
    upd = plays.with_alert(p, now)
    contracts = list(p.get("contracts") or [])
    if b["key"] not in contracts:
        contracts = contracts + [b["key"]]
    stacked = len(contracts) > 1
    f = {**(p.get("flags") or {}), "repeat": bool((p.get("flags") or {}).get("repeat")) or same_contract}
    return {**upd, "contracts": contracts, "flags": f, "conviction": min(5, int(p.get("conviction") or 1) + (1 if stacked and len(contracts) == 2 else 0)),
            "stack": "high" if len(upd["alerts"]) >= 3 else "elevated"}


def thesis(b: dict) -> str:
    word = {"ask": "ask-side (buyers paid up)", "bid": "bid-side (filled near the bid: seller-leaning)", "mixed": "mixed-side"}[b["side"]]
    return "%s %s flow (%s)" % (b["kind"].capitalize(), word, _k(b["premium"]))


def context(sym: str, b: dict, memory: list, ts: float, r: dict) -> str:
    n = hour_count(memory, sym, ts)
    lean = {"calls": "market leans calls", "puts": "market leans puts", "mixed": "market lean mixed"}[r["market"]["lean"]]
    tide = {"with": "with the lean", "counter": "against the lean", "neutral": "no clear lean"}[r["market"]["tide"]]
    return "%s flow · %d %s alert%s in the prior hour · %s, %s" % (b["side"].capitalize() + "-side" if b["side"] != "mixed" else "Mixed",
                                                                 n, sym, "" if n == 1 else "s", lean, tide)


def _k(usd: float) -> str:
    return "$%.1fM" % (usd / 1e6) if usd >= 1e6 else "$%dK" % round(usd / 1000)


def _quote(row: Optional[dict]) -> Optional[dict]:
    if not row:
        return None
    return {k: row.get(k) for k in ("bid", "ask", "lastPrice", "lastTradeDate", "volume", "openInterest", "impliedVolatility")}


def _log(day: str, rec: dict) -> None:
    try:
        append_jsonl(LOG_DIR / (day + ".jsonl"), rec)
    except OSError as e:
        log.warning("plays: log: %r", e)


def log_summary(day: str) -> dict:
    """How many bursts were looked at today, how many posted, and the top reasons the rest didn't."""
    from tracker.skills import read_jsonl
    rows = read_jsonl(LOG_DIR / (day + ".jsonl"))
    why: dict = {}
    for r in rows:
        if not r.get("posted"):
            key = _why_group(str(r.get("why") or ""))
            why[key] = why.get(key, 0) + 1
    pairs = [r.get("pair") or {} for r in rows if isinstance(r.get("pair"), dict)]
    return {"looked": len(rows), "posted": sum(1 for r in rows if r.get("posted")),
            "why_not": sorted(why.items(), key=lambda kv: -kv[1])[:6],
            "pair_rules": {"old_straddle": sum(1 for x in pairs if x.get("old") == "straddle"),
                           "new_straddle": sum(1 for x in pairs if x.get("v2") == "straddle"),
                           "possible_pair": sum(1 for x in pairs if x.get("v2") == "possible pair")},
            "chart_waits": {"started": sum(1 for r in rows if r.get("waiting_since") and r["waiting_since"] == r["t"][:5]),
                            "confirmed": sum(1 for r in rows if r.get("posted") and r.get("confirming")),
                            "never": sum(1 for r in rows if str(r.get("why") or "").startswith("chart never confirmed"))}}


def _why_group(key: str) -> str:
    """One line per reason in the summary (times and waits folded together)."""
    if key.startswith("added to play"):
        return "added to an open play"
    if key.startswith("chart never confirmed"):
        return "chart never confirmed"
    if "waiting up to" in key:
        return "chart: waiting to confirm"
    return key


def prune_logs(today: dt.date) -> None:
    if not LOG_DIR.exists():
        return
    cutoff = (today - dt.timedelta(days=LOG_KEEP_DAYS)).isoformat()
    for f in LOG_DIR.glob("*.jsonl"):
        if f.stem < cutoff:
            f.unlink()


# ---------------------------------------------------------------- typed-in plays

def flow_side(sym: str, kind: str, day: str) -> Optional[bool]:
    """For a typed-in play: did today's tracked flow lean this way? None when the ticker isn't tracked."""
    folder = flow.FLOW_DIR / day
    files = sorted(folder.glob(sym + "-*.jsonl")) if folder.exists() else []
    if not files:
        return None
    letter = "C" if kind == "call" else "P"
    net = sum(b - s for f in files for t in flow.read_ticks(f) for k, (b, s) in t["d"].items() if k[0] == letter)
    return net > 0


def add_typed(text: str, now: dt.datetime, path=None, chain_for: Callable = _chain,
              read_for: Callable = playreads.snapshot) -> dict:
    """A play you typed in, like an alert another service posted: 'INTC 61C 12/4 @0.98'."""
    path = path or plays.FILE
    want = plays.parse(text, now.date())
    sym, kind, strike = want["symbol"], want["kind"], want["strike"]
    ch = chain_for(sym, plays.expiry_ts(want["expiry"]) if want["expiry"] else None)
    expiry = want["expiry"] or plays.expiry_date(ch["expiry"])
    row = plays.chain_row(ch, kind, strike)
    if not row and not want["entry"]:
        raise plays.PlayError("no %g %s on %s for that date" % (strike, kind, sym))
    px = want["entry"] or plays.mid(row)
    if not px:
        raise plays.PlayError("no price for that contract yet; add the entry like @0.98")
    with _lock:
        if plays.find_same(plays.load(path), sym, kind, strike, expiry, now.date().isoformat()):
            raise plays.PlayError("that contract is already on today's plays")
    r = {**read_for(sym, kind, now.timestamp(), now.date().isoformat()), "kind": kind}
    rd = {**reads_of(r), "flow": flow_side(sym, kind, now.date().isoformat())}
    p = plays.new_play(sym, kind, strike, expiry, px, now, "typed", contract=(row or {}).get("contractSymbol"),
                       reads=rd, prime=False, tide=r["market"]["tide"], lean=r["market"]["lean"],
                       thesis="Typed in by you", trigger=r["trigger"], spot=r.get("price"), quote=_quote(row),
                       context="Market lean %s · %s" % (r["market"]["lean"], r["chart"]["word"] + " chart"))
    with _lock:
        plays.save(plays.load(path) + [p], path)
    return p


# ---------------------------------------------------------------- chart confirmation

MAX_CONFIRM_PER_PASS = 10


def confirm_waiting(now: dt.datetime, path=None, chain_for: Callable = _chain, read_for: Callable = playreads.snapshot,
                    ctx_for: Optional[Callable] = None, notify: Optional[Callable] = None) -> list[dict]:
    """One pass over the chart-wait list: post the ones whose chart turned supportive, log the ones that ran out.
    Returns the plays posted (or changed)."""
    c = cfg()
    mode = c.get("plays_gate") or "all"
    path, day, ts = path or plays.FILE, now.date().isoformat(), now.timestamp()
    read = _with_rule(read_for, c)
    waiting, expired = chartwait.due(now)
    for x in expired:
        _log(day, {"t": now.strftime("%H:%M:%S"), "symbol": x["symbol"], "contract": x["burst"]["key"],
                   "expiry": x["expiry"], "premium": x["burst"]["premium"], "side": x["burst"]["side"], "posted": False,
                   "why": "chart never confirmed (waited from %s)" % x["first_at"]})
    finished, changed = list(expired), []
    for x in waiting[:MAX_CONFIRM_PER_PASS]:
        b = x["burst"]
        r = read(x["symbol"], b["kind"], ts, day)
        if (r.get("chart") or {}).get("ok") is not True:
            continue
        try:
            ch = chain_for(x["symbol"], plays.expiry_ts(x["expiry"]))
        except Exception as e:  # noqa: BLE001 - try again next minute
            log.warning("plays: chart confirm chain %s: %r", x["symbol"], e)
            continue
        newest = max([int(o.get("lastTradeDate") or 0) for k in ("calls", "puts") for o in ch.get(k) or []] or [0])
        spot = (ch.get("quote") or {}).get("regularMarketPrice")
        p = _consider(x["symbol"], x["expiry"], b, ch, newest, spot, now, mode, path, lambda *a: r, [],
                      ctx_for or context_data, c, confirming=x)
        finished.append(x)      # posted, folded into a play, or blocked by another check: either way it's done
        if p:
            changed.append(p)
    if finished:
        chartwait.drop(finished)
    for p in changed:
        if notify and p.get("_push"):
            notify(p)
    return [{k: v for k, v in p.items() if k != "_push"} for p in changed]


# ---------------------------------------------------------------- pricing open plays

def track(now: dt.datetime, path=None, chain_for: Callable = _chain,
          bars_for: Callable[[str], list] = playreads.session, chains: Optional[dict] = None) -> int:
    """One pass: the midpoint of every open play (one chain read per ticker+expiry), and today's triggers.
    chains: filled with {(symbol, expiry_ts): chain} for the shadow pass to reuse."""
    path = path or plays.FILE
    if not events.tradable(now):
        return 0      # outside the session a quote isn't a price anyone could trade at (and 0DTE has expired)
    with _lock:
        items = plays.tidy(plays.load(path), now.date())
    groups: dict = {}
    for p in items:
        if plays.alive(p, now.date()):
            groups.setdefault((p["symbol"], p["expiry"]), []).append(p)
    prices: dict = {}
    for (sym, expiry), group in groups.items():
        try:
            ch = chain_for(sym, plays.expiry_ts(expiry))
        except Exception as e:  # noqa: BLE001 - try again next minute
            log.warning("plays: pricing %s %s: %r", sym, expiry, e)
            continue
        if chains is not None:
            chains[(sym, plays.expiry_ts(expiry))] = ch
        for p in group:
            row = plays.chain_row(ch, p["kind"], p["strike"])
            px = plays.mid(row) if row else None
            if px:
                prices[p["id"]] = (px, _quote(row))
    ts, day = now.timestamp(), now.date().isoformat()
    trig = {p["id"]: playreads.trigger(p["kind"], playreads.done(bars_for(p["symbol"]), ts), p["alert_ts"])
            for p in items if p["date"] == day and plays.alive(p, now.date())}
    with _lock:   # re-read: a play may have been added while chains were loading
        out = []
        for p in plays.tidy(plays.load(path), now.date()):
            if p["id"] in prices:
                p = plays.with_price(p, ts, *prices[p["id"]])
            if p["id"] in trig:
                p = {**p, "trigger": trig[p["id"]]}
            out.append(p)
        plays.save(out, path)
    return len(prices)


# ---------------------------------------------------------------- the collector hook

def push(p: dict) -> None:
    """A Mac notification for a new play (at most one per play every 30 minutes)."""
    from tracker import livealert, livestream
    from tracker import deskalerts, monitor
    c = cfg()
    if c.get("plays_notify") is False:
        return
    now_ts = clock.now_ny().timestamp()
    if deskalerts.throttled(_PUSHED, p["symbol"], "PLAY", now_ts):
        return                                          # at most one new-play banner per ticker every 15 minutes
    if c.get("alert_board_only"):
        today = clock.now_ny().date().isoformat()
        if p["symbol"] not in {s for s, _ in monitor.board_symbols(today, monitor.positions(today))}:
            return
    _PUSHED["%s|PLAY" % p["symbol"]] = now_ts
    if c.get("notify_privacy"):
        title, body = "New play", "Open the Plays tab"
    else:
        title = "%s%s play: %s" % ("✦ Prime " if p.get("prime") else "", "Call" if p["kind"] == "call" else "Put", plays.label(p))
        body = "%s · entry $%.2f mid · conviction %s/5" % (p.get("thesis") or "", p["entry"], p.get("conviction") or "?")
    livestream.notify(livealert.Alert(p["symbol"], "PLAY", title, body, False))
    with _lock:
        items = plays.load()
        plays.save([{**x, "pushed_ts": clock.now_ny().timestamp()} if x["id"] == p["id"] else x for x in items])


_PUSHED: dict = {}
_pruned: dict = {}


def on_poll(wrote: list[dict], now: Optional[dt.datetime] = None) -> None:
    """Called by the flow collector after each pass."""
    now = now or clock.now_ny()
    chains: dict = {}
    try:
        if _pruned.get("day") != now.date():
            prune_logs(now.date())
            _pruned["day"] = now.date()
        flag(wrote, now, notify=push)
        confirm_waiting(now, notify=push)
        track(now, chains=chains)
    except Exception as e:  # noqa: BLE001 - never take the collector down
        log.warning("plays: pass failed: %r", e)
    try:     # shadows after the real plays, reusing their chains; a failure here never touches the plays
        if _pruned.get("shadows") != now.date():
            shadows.prune(now.date())
            _pruned["shadows"] = now.date()
        shadows.track(now, _chain, chains)
    except Exception as e:  # noqa: BLE001 - never take the collector down
        log.warning("plays: shadow pass failed: %r", e)

