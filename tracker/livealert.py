"""Live breakout alerts: what to tell you, tick by tick. Pure functions; livestream.py feeds them.

Per symbol and day:
  CROSSING  the live price just went over the breakout level (heads-up: the 5-min bar hasn't closed yet)
  FADED     it fell back under the level before the bar closed (stand down)
  GO        a 5-min bar closed over the level, over VWAP, inside your window: your BUY rule, seconds after the close
  CHASE     after a GO, price ran past your chase limit (don't buy up there)
Puts, the mirror image (for buying puts; the pack never shorts stock):
  PUTCROSS  the live price just went under the range low (heads-up)
  PUTGO     a 5-min bar closed under the range low and under VWAP, inside your window
Your rules decide; the stream only makes you hear about it sooner.
"""

from __future__ import annotations

from typing import NamedTuple, Optional

BAR_S = 300
FADE_SLACK = 0.0005   # 0.05% under the level counts as fallen back (ignores a one-cent wiggle)


class Levels(NamedTuple):
    symbol: str
    level: Optional[float]        # the breakout level (range high, or the power-hour level); None while the range builds
    vwap: Optional[float]
    chase_pct: float
    limit: Optional[float] = None  # the board's chase limit when a breakout already happened today
    pm_high: Optional[float] = None  # today's pre-market high
    put_level: Optional[float] = None  # the breakdown level for puts: the opening-range low


class Alert(NamedTuple):
    symbol: str
    kind: str        # CROSSING | FADED | GO | CHASE | LOCKED | PMHIGH | PUTCROSS | PUTGO
    title: str
    body: str
    loud: bool


def bar_start(epoch_s: float) -> int:
    return int(epoch_s // BAR_S * BAR_S)


def fresh_state() -> dict:
    return {"bar": None, "crossed": None, "faded": None, "go": False, "chase": False, "last": None, "limit": None,
            "pm_above": None, "pm_done": False}


def on_tick(st: dict, lv: Levels, price: float, epoch_s: float, window_open: bool,
            locked: str = "") -> tuple[dict, list[Alert]]:
    """A new live price. Closes the previous bar first when this tick starts a new one."""
    st, alerts = on_clock(st, lv, epoch_s, window_open, locked)
    bar = bar_start(epoch_s)
    st = {**st, "bar": bar, "last": price}
    st, pm = on_pm_high(st, lv, price, window_open)
    alerts = alerts + pm
    if not window_open or lv.level is None:
        return st, alerts
    above = st.get("above", False)
    if not st["go"] and not above and price > lv.level:
        # only a move from under the level to over it; one heads-up per bar at most
        st = {**st, "above": True, "faded": None}
        if st["crossed"] != bar:
            st = {**st, "crossed": bar}
            alerts.append(Alert(lv.symbol, "CROSSING", "%s crossing $%.2f" % (lv.symbol, lv.level),
                                "Now $%.2f. Bar closes at :%02d. Open the trade card and get ready; buy only on the close."
                                % (price, (bar + BAR_S) // 60 % 60), False))
    elif not st["go"] and above and price < lv.level * (1 - FADE_SLACK):
        st = {**st, "above": False}
        if st["crossed"] == bar and st["faded"] != bar:
            st = {**st, "faded": bar}
            alerts.append(Alert(lv.symbol, "FADED", "%s fell back under $%.2f" % (lv.symbol, lv.level),
                                "Now $%.2f. Stand down unless it closes back over." % price, False))
    elif st["go"] and not st["chase"] and st["limit"] and price > st["limit"]:
        st = {**st, "chase": True}
        alerts.append(Alert(lv.symbol, "CHASE", "%s past your chase limit" % lv.symbol,
                            "Now $%.2f, over $%.2f. Don't buy it up here; cancel an unfilled order."
                            % (price, st["limit"]), False))
    return st, alerts


def on_pm_high(st: dict, lv: Levels, price: float, window_open: bool) -> tuple[dict, list[Alert]]:
    """Once a day: the price moves from under the pre-market high to over it after the open.
    The first price seen is only the starting point, so opening already above it doesn't ping."""
    if lv.pm_high is None or st.get("pm_done"):
        return st, []
    above = price > lv.pm_high
    if st.get("pm_above") is None or not (above and not st["pm_above"]):
        return {**st, "pm_above": above}, []
    when = "Entry rules still apply: a 5-min close over the range high." if window_open \
        else "No entries before 10:00; get the trade card ready."
    return {**st, "pm_above": True, "pm_done": True}, [Alert(
        lv.symbol, "PMHIGH", "%s broke its pre-market high $%.2f" % (lv.symbol, lv.pm_high),
        "Now $%.2f. %s" % (price, when), False)]


def on_clock(st: dict, lv: Levels, epoch_s: float, window_open: bool, locked: str = "") -> tuple[dict, list[Alert]]:
    """Close the bar once its time is up, even if no tick came after it (quiet stocks)."""
    if st["bar"] is None or st["last"] is None or bar_start(epoch_s) == st["bar"]:
        return st, []
    st2, alerts = on_bar_close(st, lv, st["last"], window_open, locked)
    return {**st2, "bar": bar_start(epoch_s)}, alerts


def already_broke_out(sig: dict) -> dict:
    """State for a symbol the board already shows BUY or CHASE on: its alert already went out."""
    if sig.get("signal") in ("BUY", "CHASE"):
        return {**fresh_state(), "go": True, "limit": (sig.get("levels") or {}).get("chase_limit")}
    return fresh_state()


def on_bar_close(st: dict, lv: Levels, close: float, window_open: bool,
                 locked: str = "") -> tuple[dict, list[Alert]]:
    """The 5-min bar just closed at this price (the last live tick before the boundary)."""
    if st["go"] or not window_open or lv.level is None or close <= lv.level:
        return st, []
    if lv.vwap is not None and close <= lv.vwap:
        return st, []  # over the level but under VWAP: your rule calls that a weak breakout
    limit = lv.limit or round(close * (1 + lv.chase_pct / 100), 2)
    st = {**st, "go": True, "limit": limit}
    if locked:
        return st, [Alert(lv.symbol, "LOCKED", "%s broke out, but you're locked today" % lv.symbol, locked, False)]
    return st, [Alert(lv.symbol, "GO", "BUY signal: %s closed $%.2f" % (lv.symbol, close),
                      "Over $%.2f and VWAP. Limit at or under $%.2f. Checklist, then Robinhood." % (lv.level, limit),
                      True)]


def levels_from_signal(sig: dict, chase_pct: float) -> Optional[Levels]:
    """Levels for one board tile, or None when there is nothing to watch (range still building, held, no data)."""
    level, pm_high = sig.get("watch_level"), (sig.get("premarket") or {}).get("high")
    low = (sig.get("range") or {}).get("low")
    if not (level or pm_high or low) or sig.get("held") or sig.get("signal") in ("NO DATA", "HOLD", "SELL"):
        return None
    return Levels(sig["symbol"], float(level) if level else None, sig.get("vwap"), chase_pct,
                  (sig.get("levels") or {}).get("chase_limit"), float(pm_high) if pm_high else None,
                  float(low) if low else None)


# ---------------------------------------------------------------- puts: the breakdown under the range low
def put_state(sig: Optional[dict] = None) -> dict:
    """A stock the board already shows AVOID on (closed under the range) has had its put alert."""
    return {"bar": None, "last": None, "below": False, "crossed": None, "go": (sig or {}).get("signal") == "AVOID"}


def on_put_tick(st: dict, lv: Levels, price: float, epoch_s: float, window_open: bool,
                locked: str = "") -> tuple[dict, list[Alert]]:
    """A new live price for the put side: closes the previous bar first, then a heads-up on a move under the low."""
    st, alerts = on_put_clock(st, lv, epoch_s, window_open, locked)
    bar = bar_start(epoch_s)
    st = {**st, "bar": bar, "last": price}
    if not window_open or lv.put_level is None or st["go"]:
        return st, alerts
    if not st["below"] and price < lv.put_level:
        st = {**st, "below": True}
        if st["crossed"] != bar:
            st = {**st, "crossed": bar}
            alerts = alerts + [Alert(lv.symbol, "PUTCROSS", "%s breaking under $%.2f" % (lv.symbol, lv.put_level),
                                     "Now $%.2f. Bar closes at :%02d. Puts only on a close under the low and VWAP."
                                     % (price, (bar + BAR_S) // 60 % 60), False)]
    elif st["below"] and price > lv.put_level * (1 + FADE_SLACK):
        st = {**st, "below": False}
    return st, alerts


def on_put_clock(st: dict, lv: Levels, epoch_s: float, window_open: bool, locked: str = "") -> tuple[dict, list[Alert]]:
    """Close the put side's bar once its time is up."""
    if st["bar"] is None or st["last"] is None or bar_start(epoch_s) == st["bar"]:
        return st, []
    st2, alerts = on_put_close(st, lv, st["last"], window_open, locked)
    return {**st2, "bar": bar_start(epoch_s)}, alerts


def on_put_close(st: dict, lv: Levels, close: float, window_open: bool, locked: str = "") -> tuple[dict, list[Alert]]:
    """The bar closed: under the range low and under VWAP, in your window, is the put signal."""
    if st["go"] or not window_open or lv.put_level is None or close >= lv.put_level:
        return st, []
    if lv.vwap is not None and close >= lv.vwap:
        return st, []
    st = {**st, "go": True}
    if locked:
        return st, [Alert(lv.symbol, "LOCKED", "%s broke down, but you're locked today" % lv.symbol, locked, False)]
    return st, [Alert(lv.symbol, "PUTGO", "BUY PUT signal: %s closed $%.2f" % (lv.symbol, close),
                      "Under the range low $%.2f and VWAP. Put limit and stop are on the Live Desk card. Checklist, then Robinhood."
                      % lv.put_level, True)]


# ---------------------------------------------------------------- stocks you hold: live SELL alerts
class Exit(NamedTuple):
    symbol: str
    stop: Optional[float]
    target: Optional[float]


def exit_from_signal(sig: dict) -> Optional[Exit]:
    """Your stop and target for a stock you hold, or None if you don't hold it."""
    if not sig.get("held"):
        return None
    lv = sig.get("levels") or {}
    return Exit(sig["symbol"], lv.get("stop"), lv.get("target"))


def exit_state(sig: dict) -> dict:
    """A stock the board already shows SELL on has had its alert."""
    return {"sold": sig.get("signal") == "SELL"}


def _sell(symbol: str, title: str, body: str) -> Alert:
    return Alert(symbol, "SELL", "SELL: %s %s" % (symbol, title), body, True)


def on_exit_tick(st: dict, ex: Exit, price: float) -> tuple[dict, list[Alert]]:
    """One SELL alert per stock per day: the live price hits your stop or your target."""
    if st.get("sold"):
        return st, []
    if ex.stop is not None and price <= ex.stop:
        return {**st, "sold": True}, [_sell(ex.symbol, "hit your stop $%.2f" % ex.stop,
                                            "Now $%.2f. Get out; the idea failed. Sell it in Robinhood." % price)]
    if ex.target is not None and price >= ex.target:
        return {**st, "sold": True}, [_sell(ex.symbol, "reached your target $%.2f" % ex.target,
                                            "Now $%.2f. Take the profit. Sell it in Robinhood." % price)]
    return st, []


def on_flat_time(st: dict, ex: Exit, now_min: int, flat_min: int) -> tuple[dict, list[Alert]]:
    if st.get("sold") or now_min < flat_min:
        return st, []
    return {**st, "sold": True}, [_sell(ex.symbol, "flat-by time",
                                        "No overnight holds. Sell it in Robinhood before the close.")]
