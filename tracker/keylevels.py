"""Key levels for an index fund or stock: dealer gamma regime, distance to the gamma flip, the put wall to call
wall corridor, max pain and the 7-day expected move, laid out as a ladder around the price.

All of it is an ESTIMATE from Yahoo's free, delayed option chains. Open interest updates overnight, so the levels
are worked out once each morning (the 9:00 job) and saved for the day; the page can ask for a fresh read.
Missing pieces stay None and the page shows "unavailable", never 0. Information only.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Callable, Optional

from tracker import bars, clock, events, freshness, gex, indicators, optchain
from tracker.bars import SYMBOL_RE
from tracker.skills import TRADER, read_json, write_json

log = logging.getLogger(__name__)

INDEXES = ("SPY", "QQQ", "IWM")
STORE = TRADER / "levels"
DAYS_KEPT = 30
RETRY_S = 300               # a missing or failed index card is tried again this often, 9:00 to the close
RETRY_FROM_MIN = 9 * 60
GEX_EXPIRIES = 2            # walls and the flip come from the nearest two expirations
V2_DAYS = 45               # levels v2: every expiration within 45 days ...
V2_MAX_CHAINS = 12          # ... up to this many (nearest first)
V2_IV_BAND = (0.03, 3.0)    # ... leaving out contracts quoted under 3% or over 300% IV
NOON = "12:00"              # after noon on its expiry day the expiring chain is left out of v2
EM_DAYS = 7                 # the expected-move band looks a week out
LADDER_SCALE_PCT = 0.30     # the ladder's bars run to +-0.30% of the price; farther levels draw dashed
SOURCE = "Yahoo option chains (delayed, estimated)"
PRICE_SOURCE = "Yahoo daily quote"
PRICE_STALE_S = 5 * 60
_lock = threading.Lock()

Fetch = Callable[..., dict]


def _expiry_day(unix: Optional[int]) -> Optional[dt.date]:
    return dt.datetime.fromtimestamp(unix, dt.timezone.utc).date() if unix else None


def week_expiry(expirations: list[int], today: dt.date, days: int = EM_DAYS) -> Optional[int]:
    """The expiration closest to `days` calendar days out (never today's)."""
    later = [e for e in expirations if (_expiry_day(e) - today).days >= 1]
    return min(later, key=lambda e: abs((_expiry_day(e) - today).days - days)) if later else None


def _pct(price: Optional[float], s: float) -> Optional[float]:
    return None if price is None else round((price / s - 1) * 100, 2)


def ladder(s: float, named: list[tuple[str, Optional[float]]]) -> list[dict]:
    """The price and each level, highest first, with % from the price and the bar length on a
    +-LADDER_SCALE_PCT scale (1.0 = the edge; beyond the scale is flagged so the page draws it dashed)."""
    rows = [{"key": "spot", "price": round(s, 2), "pct": 0.0, "bar": 0.0, "beyond": False}]
    for key, price in named:
        if price is None:
            continue
        pct = _pct(price, s)
        rows.append({"key": key, "price": price, "pct": pct, "bar": round(min(1.0, abs(pct) / LADDER_SCALE_PCT), 3),
                     "beyond": abs(pct) > LADDER_SCALE_PCT})
    return sorted(rows, key=lambda r: -r["price"])


def nearest(s: float, rows: list[dict]) -> dict:
    """The closest level above and below the price."""
    up = [r for r in rows if r["key"] != "spot" and r["price"] > s]
    down = [r for r in rows if r["key"] != "spot" and r["price"] <= s]
    pick = lambda rs: min(rs, key=lambda r: abs(r["price"] - s)) if rs else None  # noqa: E731
    return {"above": pick(up), "below": pick(down)}


def trading_day(day: dt.date) -> bool:
    return day.weekday() < 5 and not events.closed_all_day(day.isoformat())


def session_open(now: dt.datetime) -> bool:
    mins = now.hour * 60 + now.minute
    return trading_day(now.date()) and 9 * 60 + 30 <= mins < int(events.close_time(now.date().isoformat())[:2]) * 60


def levels_freshness(as_of: Optional[dt.datetime], built: Optional[dt.datetime], now: dt.datetime) -> dict:
    """as_of is the chain's own quote time. Fresh only when worked out today on a trading day: on a weekend or
    holiday the card shows the last session's levels as stale, with that session's time."""
    if as_of is None or built is None:
        return freshness.stamp(SOURCE, None, now, 0, delayed=True)
    ok = built.date() == now.date() and trading_day(now.date())
    base = freshness.stamp(SOURCE, as_of, now, None, delayed=True)
    return {**base, "state": freshness.FRESH if ok else freshness.STALE,
            "reason": None if ok else "Worked out for an earlier session; today's levels come at 9:00 on a trading day."}


def relocate(card: dict, s: Optional[float], now: dt.datetime, price_as_of: Optional[dt.datetime] = None) -> dict:
    """The parts measured from the price (distance to the flip, corridor status, ladder, nearest levels and the
    regime side), worked out again for price s. The walls, flip, max pain and band stay as saved."""
    if card.get("error") or not s:
        return card
    flip, cw, pw = card.get("flip"), card.get("call_wall"), card.get("put_wall")
    pain = (card.get("max_pain") or {}).get("price")
    rows = ladder(s, [("call_wall", cw), ("put_wall", pw), ("flip", flip), ("max_pain", pain)])
    return {**card, "spot": round(s, 2),
            "regime": ("positive" if s >= flip else "negative") if flip else card.get("regime"),
            "to_flip": {"usd": round(flip - s, 2), "pct": _pct(flip, s)} if flip else None,
            "corridor": gex.corridor(s, cw, pw), "ladder": rows, "nearest": nearest(s, rows),
            "price_freshness": freshness.stamp(PRICE_SOURCE, price_as_of, now, PRICE_STALE_S,
                                               reason=None if session_open(now) else freshness.CLOSED_REASON)}


def compose(symbol: str, near: list[dict], week: Optional[dict], s: Optional[float], today: dt.date,
            as_of: Optional[dt.datetime], now: dt.datetime) -> dict:
    """Everything the key-levels card shows, from chains already fetched. Pure: no network.
    as_of: the chains' quote time (when the data is from), now: when it was worked out."""
    base = {"symbol": symbol, "spot": round(s, 2) if s else None, "scale_pct": LADDER_SCALE_PCT, "estimated": True,
            "built": now.isoformat(timespec="seconds"),
            "freshness": levels_freshness(as_of if s and near else None, now, now)}
    if not s or not near:
        return {**base, "error": "No option chain for %s right now." % symbol}
    g = gex.levels(near[:GEX_EXPIRIES], s, today)
    ok = not g.get("error")
    call_wall, put_wall, flip = (g.get("call_wall"), g.get("put_wall"), g.get("flip")) if ok else (None, None, None)
    pain = gex.max_pain(near[0])
    em = indicators.expected_move(week, s) if week else None
    week_day = _expiry_day((week or {}).get("expiry"))
    card = {**base, "regime": g.get("regime") if ok else None, "flip": flip, "call_wall": call_wall, "put_wall": put_wall,
            "max_pain": {"price": pain, "expiry": (_expiry_day(near[0].get("expiry")) or today).isoformat()} if pain else None,
            "expected_move": {**em, "days": (week_day - today).days, "expiry": week_day.isoformat()} if em and week_day else None}
    return relocate(card, s, now, as_of)


def v2_expiries(exps: list[int], now: dt.datetime) -> list[int]:
    """The expirations levels v2 uses: within V2_DAYS, today's left out after NOON, nearest V2_MAX_CHAINS."""
    today, late = now.date(), now.strftime("%H:%M") >= NOON
    keep = [e for e in exps if 0 <= (_expiry_day(e) - today).days <= V2_DAYS and not (late and _expiry_day(e) == today)]
    return keep[:V2_MAX_CHAINS]


def compose_v2(chains: list[dict], s: float, now: dt.datetime, wanted: int) -> dict:
    """Levels v2 from the chains read (pure). Max pain uses the first expiry after today once it is past NOON."""
    today, late = now.date(), now.strftime("%H:%M") >= NOON
    chains = sorted((c for c in chains if c.get("expiry")), key=lambda c: c["expiry"])
    if not chains:
        return {"error": "No chains for levels v2."}
    g = gex.levels(chains, s, today, V2_IV_BAND)
    kept, all_rows = len(gex._rows(chains, s, today, V2_IV_BAND)), len(gex._rows(chains, s, today))
    pain_chain = next((c for c in chains if not late or _expiry_day(c["expiry"]) > today), None)
    pain = gex.max_pain(pain_chain) if pain_chain else None
    base = {"expiries": [_expiry_day(c["expiry"]).isoformat() for c in chains], "wanted": wanted,
            "contracts": kept, "iv_dropped": all_rows - kept,
            "max_pain": {"price": pain, "expiry": _expiry_day(pain_chain["expiry"]).isoformat()} if pain else None}
    if g.get("error"):
        return {**base, "error": g["error"]}
    return {**base, "regime": g["regime"], "flip": g["flip"], "call_wall": g["call_wall"], "put_wall": g["put_wall"]}


def build_v2(symbol: str, have: list[dict], exps: list[int], s: float, now: dt.datetime, fetch: Fetch) -> dict:
    """Read the extra chains v2 needs (reusing the ones v1 already read) and compose it. Never raises."""
    try:
        want = v2_expiries(exps, now)
        got = {c.get("expiry"): c for c in have if c.get("expiry")}
        for e in want:
            if e not in got:
                try:
                    got[e] = fetch(symbol, e)
                except optchain.ChainError as err:
                    log.info("levels v2: %s %s: %s", symbol, e, err)
        return compose_v2([got[e] for e in want if e in got], s, now, len(want))
    except Exception as e:  # noqa: BLE001 - v2 is a side measurement: it must never break the card
        log.warning("levels v2: %s: %r", symbol, e)
        return {"error": "levels v2 failed: %s" % str(e)[:80]}


def build(symbol: str, now: dt.datetime, fetch: Fetch = optchain.chain) -> dict:
    """Read the chains (nearest two expirations plus the one about a week out) and compose the card."""
    today = now.date()
    try:
        first = fetch(symbol)
    except optchain.ChainError as e:
        log.warning("levels: %s: %s", symbol, e)
        return compose(symbol, [], None, None, today, None, now)
    s = (first.get("quote") or {}).get("regularMarketPrice")
    exps = first.get("expirations") or []
    near = [first]
    for e in exps[1:GEX_EXPIRIES]:
        try:
            near.append(fetch(symbol, e))
        except optchain.ChainError as err:
            log.info("levels: %s %s: %s", symbol, e, err)
    wk = week_expiry(exps, today)
    week = next((c for c in near if c.get("expiry") == wk), None)
    if wk and week is None:
        try:
            week = fetch(symbol, wk)
        except optchain.ChainError as err:
            log.info("levels: %s week chain: %s", symbol, err)
    qt = (first.get("quote") or {}).get("regularMarketTime")
    as_of = dt.datetime.fromtimestamp(qt, clock.NY) if qt else now
    card = compose(symbol, near, week, float(s) if s else None, today, as_of, now)
    if card.get("error") or not s:
        return card
    return {**card, "v2": build_v2(symbol, near + ([week] if week else []), exps, float(s), now, fetch)}


def live_price(symbol: str, now: dt.datetime) -> tuple[Optional[float], Optional[dt.datetime]]:
    """The latest price (about a minute old in market hours) and when it is from; (None, None) if unavailable."""
    try:
        rows = bars.live_daily(symbol)
    except Exception as e:  # noqa: BLE001 - no live price: the card keeps the saved one, marked by its stamp
        log.info("levels: %s live price: %r", symbol, e)
        return None, None
    if not rows or rows[-1].get("close") is None:
        return None, None
    day = dt.date.fromisoformat(rows[-1]["date"])
    close_at = dt.datetime.combine(day, dt.time(*map(int, events.close_time(day.isoformat()).split(":"))), clock.NY)
    return float(rows[-1]["close"]), min(now, close_at) if day == now.date() else close_at


def _path(day: str):
    return STORE / ("%s.json" % day)


def get(symbol: str, now: Optional[dt.datetime] = None, refresh: bool = False, fetch: Fetch = optchain.chain,
        price: Optional[Callable] = None) -> dict:
    """Today's saved levels for symbol (worked out now if there are none yet, or refresh=True), measured from the
    live price. price(symbol, now) -> (price, as_of); defaults to live_price."""
    card = _saved_or_built(symbol, now, refresh, fetch)
    if card.get("error"):
        return card
    p, at = (price or live_price)(card["symbol"], now or clock.now_ny())
    return relocate(card, p, now or clock.now_ny(), at) if p else card


def _saved_or_built(symbol: str, now: Optional[dt.datetime], refresh: bool, fetch: Fetch) -> dict:
    symbol = symbol.strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        return {"symbol": symbol[:12], "error": "Not a ticker."}
    now = now or clock.now_ny()
    day = now.date().isoformat()
    with _lock:
        saved = read_json(_path(day)) or {}
    # a card saved by an older version (no "built" time) is worked out again rather than trusted
    if not refresh and symbol in saved and not saved[symbol].get("error") and saved[symbol].get("built"):
        card = saved[symbol]
        f = card.get("freshness") or {}
        as_of = dt.datetime.fromisoformat(f["as_of"]) if f.get("as_of") else None
        return {**card, "freshness": levels_freshness(as_of, dt.datetime.fromisoformat(card["built"]), now)}
    out = build(symbol, now, fetch)
    with _lock:
        saved = read_json(_path(day)) or {}
        good = saved.get(symbol) if isinstance(saved.get(symbol), dict) and not saved[symbol].get("error") else None
        if out.get("error") and good and good.get("built"):
            # a failed refresh never replaces a good card: keep it and say why it's older
            f = good.get("freshness") or {}
            as_of = dt.datetime.fromisoformat(f["as_of"]) if f.get("as_of") else None
            fresh = levels_freshness(as_of, dt.datetime.fromisoformat(good["built"]), now)
            reason = "Refresh failed at %s (%s); showing the %s card. Next try in %d min." % (
                now.strftime("%H:%M"), str(out["error"])[:80], good["built"][11:16], RETRY_S // 60)
            return {**good, "freshness": {**fresh, "reason": reason}}
        # a rebuild before the open is itself the morning read; only a later one carries the morning regime forward
        pre = premarket_read(good, day) if good and now.strftime("%H:%M") >= "09:30" else None
        if pre and not out.get("error"):
            out = {**out, "premarket": pre}
        write_json(_path(day), {**saved, symbol: out})
        _prune(now.date())
    return out


LEVEL_KEYS = ("regime", "flip", "call_wall", "put_wall")


def _snap(src: dict) -> dict:
    pain = src.get("max_pain") or {}
    return {**{k: src.get(k) for k in LEVEL_KEYS}, "max_pain": pain.get("price"), "max_pain_expiry": pain.get("expiry")}


def premarket_read(card: dict, day: str) -> Optional[dict]:
    """The levels as worked out before the open (v1, and v2 when it was built), carried forward when the card is
    rebuilt later in the day so a late refresh can't change what is scored."""
    if card.get("premarket"):
        return card["premarket"]
    built = card.get("built") or ""
    if card.get("regime") and built[:10] == day and built[11:16] < "09:30":
        v2 = card.get("v2") if isinstance(card.get("v2"), dict) and not card["v2"].get("error") else None
        return {"regime": card["regime"], "built": built, "v1": _snap(card),
                **({"v2": {**_snap(v2), "expiries": v2.get("expiries")}} if v2 else {})}
    return None


def needs_retry(now: dt.datetime, symbols: tuple = INDEXES) -> list[str]:
    """The index cards that are missing or failed today, between 9:00 and the close of a trading day."""
    mins = now.hour * 60 + now.minute
    close = int(events.close_time(now.date().isoformat())[:2]) * 60
    if not trading_day(now.date()) or not RETRY_FROM_MIN <= mins < close:
        return []
    with _lock:
        saved = read_json(_path(now.date().isoformat())) or {}
    return [s for s in symbols if not isinstance(saved.get(s), dict) or saved[s].get("error") or not saved[s].get("built")]


def retry_missing(now: dt.datetime, symbols: tuple = INDEXES, fetch: Fetch = None) -> list[str]:
    """Work out again every card that is missing or failed; returns the ones that still failed."""
    want = needs_retry(now, symbols)
    return [s for s in want if _saved_or_built(s, now, True, fetch or optchain.chain).get("error")]


def run_retries(stop, now_fn=None) -> None:
    """Background loop: every RETRY_S, fill in index cards that the 9:00 job couldn't build."""
    while not stop.is_set():
        try:
            failed = retry_missing((now_fn or clock.now_ny)())
            if failed:
                log.warning("key levels still unavailable for %s; next try in %d min", ", ".join(failed), RETRY_S // 60)
        except Exception as e:  # noqa: BLE001 - the retry loop must keep going
            log.warning("key levels retry failed: %r", e)
        stop.wait(RETRY_S)


def _prune(today: dt.date) -> None:
    if not STORE.exists():
        return
    cutoff = (today - dt.timedelta(days=DAYS_KEPT)).isoformat()
    for f in STORE.glob("*.json"):
        if f.stem < cutoff:
            f.unlink(missing_ok=True)


def morning(now: dt.datetime, symbols: tuple = INDEXES) -> list[str]:
    """The 9:00 job: work out the index levels for the day. Returns the symbols that failed."""
    return [s for s in symbols if _saved_or_built(s, now, True, optchain.chain).get("error")]
