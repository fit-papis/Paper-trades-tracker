"""How each ticker's daily moves line up with the VIX, the market's fear gauge.

Correlation of daily close-to-close % changes, matched by date, over the last 20 and 60 trading days.
Most stocks sit below zero: when fear jumps they fall. A ticker near -1 is a "fear trade" (a VIX spike
hurts it most); near 0 it ignores the mood; above zero it rises with fear (rare: hedges, gold, some
defensives). This describes the past, it doesn't predict, and it never changes a BUY/SELL signal.

Pure math up top; report() takes a loader so tests need no network. Daily bars come from bars.daily
(cached per day), so the board pays for ^VIX once a day.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

from tracker import bars

VIX_SYMBOL = "^VIX"
SHORT_DAYS = 20
LONG_DAYS = 60
FETCH_WORKERS = 4
LONG_MIN_DAYS = 40      # a "60-day" number from fewer days than this is too thin to show
AGAINST, SOME_AGAINST, WITH = -0.5, -0.2, 0.2
CALM, NORMAL, NERVOUS = 13.0, 20.0, 30.0   # VIX levels: under 13 calm, 20-30 nervous, 30+ fear

LABELS = {
    "against": "falls hard when fear rises",
    "some_against": "tends to dip when fear rises",
    "unrelated": "mostly ignores the VIX",
    "with": "tends to rise with fear",
    "unknown": "not enough history",
}


def returns(closes: list[float]) -> list[float]:
    return [round((b - a) / a * 100, 6) for a, b in zip(closes, closes[1:]) if a]


def pearson(xs: list[float], ys: list[float]) -> Optional[float]:
    n = min(len(xs), len(ys))
    if n < 3:
        return None
    xs, ys = xs[-n:], ys[-n:]
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx == 0 or vy == 0:
        return None
    return cov / (vx * vy) ** 0.5


def _beta(stock: list[float], fear: list[float]) -> Optional[float]:
    """Stock % move for each 1% VIX move (regression slope)."""
    n = len(fear)
    if n < 3:
        return None
    mx, my = sum(fear) / n, sum(stock) / n
    var = sum((x - mx) ** 2 for x in fear)
    if var == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(fear, stock)) / var


def label(corr: Optional[float]) -> dict:
    if corr is None:
        key = "unknown"
    elif corr <= AGAINST:
        key = "against"
    elif corr <= SOME_AGAINST:
        key = "some_against"
    elif corr < WITH:
        key = "unrelated"
    else:
        key = "with"
    return {"key": key, "text": LABELS[key]}


def _window(stock: list[float], fear: list[float], days: int, min_days: int) -> tuple[list[float], list[float]]:
    if len(stock) < min_days:
        return [], []
    return stock[-days:], fear[-days:]


def _round(v: Optional[float], places: int = 2) -> Optional[float]:
    return None if v is None else round(v, places)


def compare(stock_rows: list[dict], vix_rows: list[dict]) -> dict:
    """{corr_20d, corr_60d, beta, days, label} from daily rows ({date, close}), matched by date."""
    fear_by_date = {r["date"]: r["close"] for r in vix_rows}
    shared = [(r["close"], fear_by_date[r["date"]]) for r in sorted(stock_rows, key=lambda r: r["date"])
              if r["date"] in fear_by_date]
    s_ret = returns([s for s, _ in shared])
    f_ret = returns([f for _, f in shared])
    short = _window(s_ret, f_ret, SHORT_DAYS, SHORT_DAYS)
    long_ = _window(s_ret, f_ret, LONG_DAYS, LONG_MIN_DAYS)
    corr_20, corr_60 = pearson(*short), pearson(*long_)
    beta = _beta(*long_) if long_[0] else _beta(*short)
    return {"corr_20d": _round(corr_20), "corr_60d": _round(corr_60), "beta": _round(beta, 3),
            "days": len(s_ret), "label": label(corr_60 if corr_60 is not None else corr_20)}


def level(vix_rows: list[dict], live: bool = False) -> Optional[dict]:
    """Latest VIX close, its 1-day change, and a plain mood word."""
    if not vix_rows:
        return None
    last = vix_rows[-1]["close"]
    prev = vix_rows[-2]["close"] if len(vix_rows) > 1 else None
    mood = "calm" if last < CALM else "normal" if last < NORMAL else "nervous" if last < NERVOUS else "fear"
    from tracker import tape
    return {"value": round(last, 2), "date": vix_rows[-1]["date"], "mood": mood, "tier": tape.vix_tier(last), "live": live,
            "change_pct": round((last - prev) / prev * 100, 2) if prev else None}


Loader = Callable[[str], list[dict]]


def live_level(fallback_rows: list[dict], live_loader: Optional[Loader]) -> Optional[dict]:
    """The VIX right now from live_loader (refreshed about once a minute); the daily rows if that fails."""
    if live_loader:
        try:
            rows = live_loader(VIX_SYMBOL)
            if rows:
                return level(rows, live=True)
        except bars.BarsError:
            pass  # the cached daily close below is the fallback
    return level(fallback_rows)


def report(symbols: list[str], loader: Loader = bars.daily, live_loader: Optional[Loader] = None) -> dict:
    """VIX level plus a compare() row per symbol. One bad ticker never sinks the rest."""
    try:
        fear = loader(VIX_SYMBOL)
    except bars.BarsError as e:
        return {"vix": None, "symbols": [], "error": "VIX history unavailable: %s" % e}
    rows = []
    for sym in symbols:
        try:
            rows.append({"symbol": sym, **compare(loader(sym), fear)})
        except bars.BarsError as e:
            rows.append({"symbol": sym, "error": str(e)})
    return {"vix": live_level(fear, live_loader), "symbols": rows}


def before(rows: list[dict], date: str) -> list[dict]:
    """Finished days only: no partial today bar, and a practice replay can't see later days."""
    return [r for r in rows if r["date"] < date]


def board(symbols: list[str], today: str, loader: Loader = bars.daily, live_loader: Optional[Loader] = None) -> dict:
    """For the signal board: {"level": VIX now (live_loader) or as of today, "by_symbol": {sym: compare()}}.
    Correlations always use finished daily closes; only the level is live.
    Anything that can't load is left out; the board never fails because of the VIX."""
    try:
        fear = loader(VIX_SYMBOL)
    except bars.BarsError:
        return {"level": None, "by_symbol": {}}
    past_fear = before(fear, today)

    def one(sym: str) -> Optional[tuple[str, dict]]:
        try:
            return sym, compare(before(loader(sym), today), past_fear)
        except bars.BarsError:
            return None

    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        found = [r for r in pool.map(one, symbols) if r]
    return {"level": live_level([r for r in fear if r["date"] <= today], live_loader), "by_symbol": dict(found)}
