"""Yahoo's live price stream -> Mac notifications for breakouts on your board symbols.

The same push stream finance.yahoo.com uses for its quote pages: real-time US prices, no account, free.
It is unofficial, so it can change or go away; when it drops this reconnects, and the app's normal
(delayed) signal alerts keep working either way. Notifications only: nothing is ever ordered.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import struct
import subprocess
import threading
import time
from collections import deque
from typing import Callable, Optional

from tracker import bars, clock, events, health, keylevels, livealert, monitor, netguard, premarket
from tracker.skills import TRADER, append_jsonl

log = logging.getLogger("livestream")

URL = "wss://streamer.finance.yahoo.com/?version=2"
LEVELS_EVERY_S = 60       # re-read ranges and VWAP from the 5-min bars
RECV_TIMEOUT_S = 1.0
MAX_BACKOFF_S = 60
OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60
SUMMARY_MIN = 9 * 60      # the pre-market summary notification goes out from 9:00
ALERT_LOG = TRADER / "live_alerts.jsonl"
SOUND_DIR = "/System/Library/Sounds/%s.aiff"
SOUNDS = {"GO": "Glass", "PUTGO": "Glass", "SELL": "Basso"}   # BUY (call or put) and SELL each have their own sound
SOUND_LOUD, SOUND_SOFT = "Glass", "Tink"
SOUND_REPEAT = 2
TICKS_KEPT = 360          # live points per stock for the desk's chart (one per TICK_EVERY_S at most)
TICK_EVERY_S = 5
ALERTS_KEPT = 60                            # BUY and SELL play twice so you hear them from across the room


# ---------------------------------------------------------------- Yahoo's message format (protobuf, by hand)
def _varint(b: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        c = b[i]
        i += 1
        result |= (c & 0x7F) << shift
        shift += 7
        if c < 0x80:
            return result, i


def decode(message: str) -> Optional[dict]:
    """{"symbol", "price", "epoch_s"} from one base64 pricing message, or None if it isn't one."""
    try:
        b, i, f = base64.b64decode(message), 0, {}
        while i < len(b):
            key, i = _varint(b, i)
            field, wire = key >> 3, key & 7
            if wire == 0:
                v, i = _varint(b, i)
            elif wire == 1:
                v, i = struct.unpack("<d", b[i:i + 8])[0], i + 8
            elif wire == 5:
                v, i = struct.unpack("<f", b[i:i + 4])[0], i + 4
            elif wire == 2:
                n, i = _varint(b, i)
                v, i = b[i:i + n], i + n
            else:
                return None
            f[field] = v
        sym, price = f.get(1), f.get(2)
        if not isinstance(sym, bytes) or not price:
            return None
        ms = f.get(3)
        epoch = ((ms >> 1) ^ -(ms & 1)) / 1000 if isinstance(ms, int) else time.time()  # sint64 zigzag
        return {"symbol": bars.from_yahoo(sym.decode()), "price": round(float(price), 4), "epoch_s": epoch}
    except (ValueError, IndexError, struct.error, UnicodeDecodeError):
        return None


# ---------------------------------------------------------------- notifications
NOTIFY_SCRIPT = ["-e", "on run argv", "-e",
                 "display notification (item 2 of argv) with title (item 1 of argv) sound name (item 3 of argv)",
                 "-e", "end run"]


def play(sound: str, times: int = 1) -> None:
    """Play a Mac sound directly, so BUY and SELL are heard even when notification sounds are off."""
    path = SOUND_DIR % sound
    cmd = " ; ".join(["/usr/bin/afplay %s" % path] * times)  # path is one of the fixed system sounds above
    try:
        subprocess.Popen(["/bin/sh", "-c", cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.warning("live: sound failed: %r", e)


def notify(alert: livealert.Alert) -> bool:
    """A macOS notification. Text goes in as arguments, never into the script, so nothing in it can run.
    BUY and SELL also play their own sound out loud; the rest use the soft notification sound.
    True when macOS took the banner (it can still be hidden by Focus or notification settings)."""
    loud = SOUNDS.get(alert.kind) if alert.loud else None
    banner_sound = "" if loud else SOUND_SOFT
    ok = False
    try:
        ok = subprocess.run(["osascript"] + NOTIFY_SCRIPT + [alert.title, alert.body, banner_sound],
                            check=False, timeout=10, capture_output=True).returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("live: notification failed: %r", e)
    if loud:
        play(loud, SOUND_REPEAT)
    return ok


SPOKEN = {"GO": "%s, buy call", "PUTGO": "%s, buy put", "SELL": "%s, sell", "CHASE": "%s, too far, don't chase"}
SAY = "/usr/bin/say"


def spoken(alert: livealert.Alert, hide: bool = False) -> Optional[str]:
    """What the Mac says out loud for the alerts that need action now; None for the rest."""
    line = SPOKEN.get(alert.kind)
    if not line:
        return None
    sym = "a stock" if hide or not alert.symbol else " ".join(alert.symbol)   # letters spelled: "N V D A"
    return line % sym


def speak(text: str) -> bool:
    """Say it with the Mac's built-in voice. The text is an argument, never shell input. True when the voice started."""
    try:
        subprocess.Popen([SAY, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError as e:
        log.warning("live: speech failed: %r", e)
        return False


def clock_min(hhmm: str) -> int:
    h, m = str(hhmm).split(":")
    return int(h) * 60 + int(m)


def market_open(now: dt.datetime) -> bool:
    """Weekdays 9:30-4:00 New York time, shut on market holidays, 1:00 PM on early-close days."""
    day = now.date().isoformat()
    if now.weekday() >= 5 or events.closed_all_day(day):
        return False
    return OPEN_MIN <= now.hour * 60 + now.minute < clock_min(events.close_time(day))


def private(alert: livealert.Alert) -> livealert.Alert:
    """The same alert with the ticker and prices left out, for the lock screen (notify_privacy setting)."""
    word = {"GO": "BUY CALL signal", "PUTGO": "BUY PUT signal", "SELL": "SELL signal"}.get(alert.kind, "New alert")
    return alert._replace(title="Trader Tracker: %s" % word, body="Open the Live Desk to see it.")


def health_alert(title: str, body: str) -> livealert.Alert:
    return livealert.Alert("", "HEALTH", title, body, False)


# ---------------------------------------------------------------- the desk's view of one stock
def _desk_info(sig: dict) -> dict:
    prev = None
    if sig.get("price") is not None and sig.get("change_pct") is not None:
        prev = round(sig["price"] / (1 + sig["change_pct"] / 100), 4)
    return {"source": sig.get("source", "watch"), "prev_close": prev, "headline": sig.get("headline", ""),
            "signal": sig.get("signal"), "board_price": sig.get("price"), "premarket": sig.get("premarket"),
            "plan_stop": sig.get("plan_stop") or (sig.get("levels") or {}).get("stop"),
            "entry": (sig.get("levels") or {}).get("entry"), "range": sig.get("range")}


def _desk_state(st: dict, lv: livealert.Levels, price: Optional[float]) -> str:
    if st.get("go"):
        return "CHASE" if st.get("chase") else "BUY"
    if lv.level is None:
        return "RANGE BUILDING"
    if st.get("above") and st.get("crossed") == st.get("bar"):
        return "CROSSING"
    if st.get("faded") is not None and st.get("faded") == st.get("bar"):
        return "FADED"
    return "WATCHING"


def _put_plan(lv: livealert.Levels, info: dict, pst: dict) -> dict:
    """The put side on the stock: trigger = range low, stop = range midpoint, target = 2R under the trigger."""
    mid = (info.get("range") or {}).get("mid")
    if lv.put_level is None:
        return {"put_level": None, "put_state": "RANGE BUILDING"}
    stop = mid if mid and mid > lv.put_level else None
    state = "BUY PUT" if pst.get("go") else "BREAKING" if pst.get("below") and pst.get("crossed") == pst.get("bar") else "WATCHING"
    return {"put_level": lv.put_level, "put_stop": stop, "put_state": state,
            "put_target": round(lv.put_level - 2 * (stop - lv.put_level), 2) if stop else None}


def _desk_row(sym: str, role: str, info: dict, last: Optional[tuple], ticks: list,
              lv: Optional[livealert.Levels] = None, exit_: Optional[livealert.Exit] = None, st: Optional[dict] = None,
              pst: Optional[dict] = None) -> dict:
    st = st or {}
    price = last[1] if last else info.get("board_price")
    row = {"symbol": sym, "role": role, "price": price, "tick_at": last[0] if last else None,
           "prev_close": info.get("prev_close"), "headline": info.get("headline", ""), "premarket": info.get("premarket"),
           "ticks": [[round(t), p] for t, p in ticks]}
    if exit_:
        return {**row, "state": "SELL" if st.get("sold") else "HOLDING", "stop": exit_.stop, "target": exit_.target,
                "entry": info.get("entry")}
    return {**row, "state": _desk_state(st, lv, price), "level": lv.level, "vwap": lv.vwap, "pm_high": lv.pm_high,
            "chase_limit": st.get("limit") or lv.limit or (round(lv.level * (1 + lv.chase_pct / 100), 2) if lv.level else None),
            "plan_stop": info.get("plan_stop"), **_put_plan(lv, info, pst or {})}


# ---------------------------------------------------------------- the watcher
class Watcher:
    """One thread: keeps the board's levels fresh, streams their prices, sends the alerts."""

    def __init__(self, cfg: Callable[[], tuple[dict, dict]], locked: Callable[[str], str],
                 send: Callable[[livealert.Alert], None] = notify) -> None:
        self._cfg, self._locked, self._send = cfg, locked, send
        self.levels: dict = {}
        self.states: dict = {}
        self.put_states: dict = {}   # the put side (breakdown under the range low), same stocks
        self.exits: dict = {}        # stocks you hold: stop and target
        self.exit_states: dict = {}
        self.info: dict = {}         # board details per stock for the desk (source, prev close, headline)
        self.ticks: dict = {}        # symbol -> deque of (epoch_s, price)
        self.prices: dict = {}       # symbol -> (epoch_s, price), the latest
        self.alerts: deque = deque(maxlen=ALERTS_KEPT)
        self._alert_id = 0
        self.status = {"state": "starting", "last_tick": None, "symbols": [], "error": ""}
        self.summary_day: Optional[str] = None
        self.selftest_day: Optional[str] = None
        self.stale_alarmed = False      # sent the "no live prices" notification; waiting for prices to return
        self.path_minute: Optional[int] = None   # last minute the held options' prices were recorded
        self.path_busy = threading.Event()       # set while a recording run is going (it reads option chains)
        self.finished_day: Optional[str] = None  # the day whose trades were saved with their full-day outcome

    def morning_summary(self, now: dt.datetime) -> None:
        """Once a weekday between 9:00 and the open: which board stocks gap the most."""
        today = now.date().isoformat()
        m = now.hour * 60 + now.minute
        if now.weekday() >= 5 or not SUMMARY_MIN <= m < OPEN_MIN or self.summary_day == today:
            return
        self.summary_day = today
        syms = [s for s, _ in monitor.board_symbols(today, monitor.positions(today))]
        text = premarket.summary([(s, premarket.for_symbol(s, today, now)) for s in syms])
        if text:
            self._fire([livealert.Alert("PRE", "PREMARKET", text[0], text[1], False)], today)

    def morning_checks(self, now: dt.datetime) -> None:
        """Once a weekday from 9:00: test candles, option prices and settings (a notification only if something
        is broken), back up trader/, and once a month check the outside package for security problems."""
        today = now.date().isoformat()
        if now.weekday() >= 5 or now.hour * 60 + now.minute < SUMMARY_MIN or self.selftest_day == today:
            return
        self.selftest_day = today
        from tracker import secure
        try:
            secure.backup()
        except OSError as e:
            log.warning("backup failed: %r", e)
        if events.closed_all_day(today):
            return
        try:
            failed = keylevels.morning(now)
        except Exception as e:  # noqa: BLE001 - levels are extra; the self-test below must still run
            failed = ["all (%r)" % e]
        if failed:
            log.warning("key levels unavailable for %s", ", ".join(failed))
        problems = health.self_test(health.default_checks())
        audit = health.package_audit()
        if not audit.get("ok", True):
            problems.append("A security problem was reported in an outside package: run  python3 track.py health")
        if problems:
            self._fire([health_alert("Trader Tracker: %d check(s) failed" % len(problems), "; ".join(problems)[:220])], today)

    def health_notice(self, title: str, body: str) -> None:
        """A health notice from another part of the app (the option-flow collector), logged like the others."""
        self._fire([health_alert(title, body)], clock.now_ny().date().isoformat())

    def check_health(self, now_s: Optional[float] = None) -> dict:
        """The desk's live dot; one notification when prices stop for ALARM_S, one when they're back."""
        now = clock.now_ny()
        h = health.stream_health(self.status, market_open(now), now_s)
        down_for = (now_s or time.time()) - (self.status.get("down_since") or time.time())
        stuck = (h["level"] == "stale" and (h["age_s"] or 0) >= health.ALARM_S) or (
            h["level"] == "down" and down_for >= health.ALARM_S)
        today = now.date().isoformat()
        if stuck and not self.stale_alarmed:
            self.stale_alarmed = True
            self._fire([health_alert("Live prices stopped", h["line"] + ". Alerts may be late: check your broker app.")], today)
        elif h["level"] == "ok" and self.stale_alarmed:
            self.stale_alarmed = False
            self._fire([health_alert("Live prices are back", h["line"])], today)
        return h

    def refresh_levels(self, now: dt.datetime) -> None:
        cfg, tcfg = self._cfg()
        chase = float(tcfg.get("chase_limit_pct", 1.0))
        sigs = monitor.board(now, cfg, tcfg)["signals"]
        fresh, exits = {}, {}
        self.info = {sig["symbol"]: _desk_info(sig) for sig in sigs}
        for sig in sigs:
            ex = livealert.exit_from_signal(sig)
            if ex:
                exits[ex.symbol] = ex
                if ex.symbol not in self.exit_states:
                    self.exit_states[ex.symbol] = livealert.exit_state(sig)
                continue
            lv = livealert.levels_from_signal(sig, chase)
            if lv:
                fresh[lv.symbol] = lv
                if lv.symbol not in self.states:
                    self.states[lv.symbol] = livealert.already_broke_out(sig)
                if lv.symbol not in self.put_states:
                    self.put_states[lv.symbol] = livealert.put_state(sig)
        self.levels, self.exits = fresh, exits
        self.status = {**self.status, "symbols": sorted(set(fresh) | set(exits))}

    def remember(self, tick: dict) -> None:
        sym, t, px = tick["symbol"], tick["epoch_s"], tick["price"]
        self.prices[sym] = (t, px)
        q = self.ticks.setdefault(sym, deque(maxlen=TICKS_KEPT))
        if q and t - q[-1][0] < TICK_EVERY_S:
            q[-1] = (q[-1][0], px)   # same slot: keep the latest price
        else:
            q.append((t, px))

    def handle(self, tick: dict, window_open: bool, today: str) -> None:
        self.remember(tick)
        ex = self.exits.get(tick["symbol"])
        if ex:
            st, alerts = livealert.on_exit_tick(self.exit_states.get(ex.symbol) or {}, ex, tick["price"])
            self.exit_states[ex.symbol] = st
            self.status = {**self.status, "last_tick": tick["epoch_s"]}
            self._fire(alerts, today)
            return
        lv = self.levels.get(tick["symbol"])
        if not lv:
            return
        st, alerts = livealert.on_tick(self.states.get(lv.symbol) or livealert.fresh_state(), lv,
                                       tick["price"], tick["epoch_s"], window_open, self._locked(today))
        self.states[lv.symbol] = st
        pst, put_alerts = livealert.on_put_tick(self.put_states.get(lv.symbol) or livealert.put_state(), lv,
                                                tick["price"], tick["epoch_s"], window_open, self._locked(today))
        self.put_states[lv.symbol] = pst
        self.status = {**self.status, "last_tick": tick["epoch_s"]}
        self._fire(alerts + put_alerts, today)

    def record_paths(self, now: dt.datetime) -> None:
        """Once a minute: the bid of each option you hold (and ones sold today) for your results. Runs on its own
        thread so slow option-chain reads never hold up a BUY or stop alert; skipped while the last run is going."""
        minute = int(now.timestamp() // 60)
        if self.path_minute == minute or self.path_busy.is_set():
            return
        self.path_minute = minute
        self.path_busy.set()

        def run() -> None:
            from tracker import liveapi   # here, not at the top: liveapi reads this module too
            try:
                liveapi.record_paths(now)
            except Exception as e:  # noqa: BLE001 - recording must never stop the live alerts
                log.warning("live: trade paths: %r", e)
            finally:
                self.path_busy.clear()
        threading.Thread(target=run, name="trade-paths", daemon=True).start()

    def finish_day(self, now: dt.datetime) -> None:
        """Once a weekday after 4:00 PM: today's closed trades go to the journal with their full-day outcome."""
        today = now.date().isoformat()
        if now.weekday() >= 5 or now.hour < 16 or self.finished_day == today:
            return
        self.finished_day = today
        from tracker import liveapi
        try:
            liveapi.finish_day(today, self._cfg()[0])
        except Exception as e:  # noqa: BLE001
            log.warning("live: finishing the day's trades: %r", e)

    def tick_clock(self, window_open: bool, today: str) -> None:
        now = clock.now_ny()
        self.record_paths(now)
        flat = clock_min(events.flat_by(today, self._cfg()[0].get("flat_by", "15:55")))
        self.check_health()
        for sym, ex in self.exits.items():
            st, alerts = livealert.on_flat_time(self.exit_states.get(sym) or {}, ex, now.hour * 60 + now.minute, flat)
            self.exit_states[sym] = st
            self._fire(alerts, today)
        now_s = time.time()
        for sym, lv in self.levels.items():
            st = self.states.get(sym)
            if st:
                st2, alerts = livealert.on_clock(st, lv, now_s, window_open, self._locked(today))
                self.states[sym] = st2
                self._fire(alerts, today)
            pst = self.put_states.get(sym)
            if pst:
                pst2, alerts = livealert.on_put_clock(pst, lv, now_s, window_open, self._locked(today))
                self.put_states[sym] = pst2
                self._fire(alerts, today)

    def fire(self, alerts: list) -> None:
        """Alerts from another part of the app (desk alerts), sent and logged like the watcher's own."""
        self._fire(alerts, clock.now_ny().date().isoformat())

    def _fire(self, alerts: list, today: str) -> None:
        tcfg = self._cfg()[1]
        hide, talk = bool(tcfg.get("notify_privacy")), tcfg.get("speak_alerts", True)
        for a in alerts:
            sent = self._send(private(a) if hide and a.kind != "HEALTH" else a)
            words = spoken(a, hide) if talk else None
            said = speak(words) if words else None
            # what happened, for the alerts list: banner True/False (None = not known), spoken None when not spoken
            rec = {"date": today, "at": dt.datetime.now(clock.NY).strftime("%H:%M:%S"), **a._asdict(),
                   "banner": sent if isinstance(sent, bool) else None, "spoken": said}
            append_jsonl(ALERT_LOG, rec)
            self._alert_id += 1
            self.alerts.append({**rec, "id": self._alert_id})

    def snapshot(self) -> dict:
        """Everything the Live Desk screen draws, as plain JSON."""
        now = clock.now_ny()
        rows = [_desk_row(sym, "held", self.info.get(sym, {}), self.prices.get(sym), list(self.ticks.get(sym, ())),
                          exit_=ex, st=self.exit_states.get(sym) or {}) for sym, ex in list(self.exits.items())]
        rows += [_desk_row(sym, self.info.get(sym, {}).get("source", "watch"), self.info.get(sym, {}),
                           self.prices.get(sym), list(self.ticks.get(sym, ())), lv=lv, st=self.states.get(sym) or {},
                           pst=self.put_states.get(sym) or {})
                 for sym, lv in list(self.levels.items())]
        if not rows:   # before the open: show who the agents will watch
            today = now.date().isoformat()
            rows = [{"symbol": s, "role": src, "state": "WAITING", "ticks": []}
                    for s, src in monitor.board_symbols(today, monitor.positions(today))]
        return {"now": now.strftime("%Y-%m-%d %H:%M:%S"), "epoch": time.time(), "stream": dict(self.status),
                "health": health.stream_health(self.status, market_open(now)),
                "events": events.on_day(now.date().isoformat()), "yahoo": netguard.status(),
                "locked": self._locked(now.date().isoformat()), "agents": rows, "alerts": list(self.alerts)}

    def _session(self, stop: threading.Event) -> None:
        """One connection, until it drops, the market closes or we're stopped."""
        from websockets.sync.client import connect
        with connect(URL, open_timeout=10, user_agent_header="Mozilla/5.0") as ws:
            subscribed: set = set()
            next_levels = 0.0
            while not stop.is_set():
                now = clock.now_ny()
                if not market_open(now):
                    return
                today = now.date().isoformat()
                if time.time() >= next_levels:
                    self.refresh_levels(now)
                    next_levels = time.time() + LEVELS_EVERY_S
                    want = set(self.levels) | set(self.exits)
                    if want - subscribed:
                        ws.send(json.dumps({"subscribe": sorted(bars.yahoo_symbol(s) for s in want - subscribed)}))
                    if subscribed - want:
                        ws.send(json.dumps({"unsubscribe": sorted(bars.yahoo_symbol(s) for s in subscribed - want)}))
                    subscribed = want
                    self.status = {**self.status, "state": "live", "error": "", "down_since": None}
                window_open = clock.window_state(now, self._cfg()[0])[0] == "open"
                try:
                    msg = json.loads(ws.recv(timeout=RECV_TIMEOUT_S))
                    tick = decode(msg.get("message", "")) if isinstance(msg, dict) else None
                    if tick:
                        self.handle(tick, window_open, today)
                except TimeoutError:
                    pass
                self.tick_clock(window_open, today)

    def run(self, stop: threading.Event) -> None:
        backoff, day = 1, None
        while not stop.is_set():
            now = clock.now_ny()
            if day != now.date():
                day, self.states, self.exit_states, self.put_states = now.date(), {}, {}, {}   # a new day: everything can alert again
            try:
                self.morning_summary(now)
            except Exception as e:  # noqa: BLE001 - a failed summary must not stop the live alerts
                log.warning("live: pre-market summary failed: %r", e)
            try:
                self.morning_checks(now)
            except Exception as e:  # noqa: BLE001 - a failed self-test must not stop the live alerts
                log.warning("live: morning checks failed: %r", e)
            if not market_open(now):
                self.finish_day(now)
                self.status = {**self.status, "state": "closed"}
                stop.wait(30)
                continue
            try:
                self._session(stop)
                backoff = 1
            except Exception as e:  # noqa: BLE001 - any stream failure: say so, wait, reconnect
                log.warning("live: stream dropped: %r", e)
                self.status = {**self.status, "state": "down", "error": str(e) or type(e).__name__,
                               "down_since": self.status.get("down_since") or time.time()}
                self.check_health()
                stop.wait(backoff)
                backoff = min(MAX_BACKOFF_S, backoff * 2)

    def start(self) -> threading.Event:
        stop = threading.Event()
        threading.Thread(target=self.run, args=(stop,), daemon=True, name="live-alerts").start()
        return stop
