"""Desk alerts: per-kind switches, the calendar lead time, a 15-minute throttle, and the checks for the new kinds.

    held_up      a held option first reaches +30% from entry (then +50%, +100%)
    key_level    SPY / QQQ / IWM within 0.2% of a key level (once per level a day)
    lean_flip    the index lean changes side (from delayed 5-minute bars)
    earnings     a stock on the board reports within the lead time
    release      a major economic release is within the lead time

Settings live in trader/tracker.json (written only by save_settings, which keeps every other key). Alerts that ask
for action now (BUY, SELL, stops, feed health) never go through the throttle. Sent keys are kept in
trader/state/desk_alerts.json so a restart doesn't send the same alert twice. Information only.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from typing import Callable, Optional

from tracker import clock, events, livealert
from tracker.skills import TRADER, read_json, write_json

log = logging.getLogger(__name__)

KINDS = ("plays_notify", "alert_held_up", "alert_key_level", "alert_lean_flip", "alert_earnings", "alert_release")
DEFAULTS = {"plays_notify": True, "alert_held_up": True, "alert_key_level": False, "alert_lean_flip": False,
            "alert_earnings": True, "alert_release": True, "alert_lead_hours": 4, "alert_board_only": False,
            "speak_alerts": True, "notify_privacy": False}
LEAD_CHOICES = (1, 4, 12, 24)
HELD_STEPS = (30, 50, 100)
NEAR_LEVEL_PCT = 0.2
LEVEL_SYMBOLS = ("SPY", "QQQ", "IWM")
LEVEL_NAMES = {"call_wall": "call wall", "put_wall": "put wall", "flip": "gamma flip", "max_pain": "max pain"}
THROTTLE_S = 15 * 60
NEVER_THROTTLED = ("GO", "PUTGO", "SELL", "CHASE", "HEALTH", "RELEASE")   # releases: each is its own event
CROSS_DAY = ("release|", "earnings|")   # dated events: sent once even when the lead crosses midnight
KEEP_DAYS = 2
TEST_SOUND = "Glass"


def state_path():
    return TRADER / "state" / "desk_alerts.json"


# ---------------------------------------------------------------- settings
def settings(cfg: dict) -> dict:
    out = {}
    for k, v in DEFAULTS.items():
        got = cfg.get(k, v)
        ok = isinstance(got, bool) if isinstance(v, bool) else (isinstance(got, int) and not isinstance(got, bool))
        out[k] = got if ok else v
    if out["alert_lead_hours"] not in LEAD_CHOICES:
        out["alert_lead_hours"] = DEFAULTS["alert_lead_hours"]
    return out


def validate(body: object) -> dict:
    """Only known keys, each of the right type; raises ValueError with a plain message."""
    if not isinstance(body, dict):
        raise ValueError("Send the settings as an object.")
    out = {}
    for k, v in body.items():
        if k not in DEFAULTS:
            raise ValueError("Unknown setting: %s" % str(k)[:40])
        if k == "alert_lead_hours":
            if isinstance(v, bool) or v not in LEAD_CHOICES:
                raise ValueError("Lead time must be 1, 4, 12 or 24 hours.")
        elif not isinstance(v, bool):
            raise ValueError("%s must be on or off." % k)
        out[k] = v
    return out


def save_settings(body: object, path=None) -> dict:
    clean = validate(body)
    path = path or TRADER / "tracker.json"
    current = read_json(path) or {}
    write_json(path, {**current, **clean})
    return settings({**current, **clean})


# ---------------------------------------------------------------- sent keys and the throttle
def load_sent(today: str, path=None) -> dict:
    data = read_json(path or state_path()) or {}
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=KEEP_DAYS)).isoformat()
    return {d: v for d, v in data.items() if isinstance(v, dict) and d > cutoff}


def throttled(last: dict, symbol: str, kind: str, now_ts: float) -> bool:
    """Same symbol and kind within 15 minutes. Action alerts never are."""
    if kind in NEVER_THROTTLED:
        return False
    return now_ts - float(last.get("%s|%s" % (symbol, kind), 0)) < THROTTLE_S


# ---------------------------------------------------------------- pure checks
def held_step(entry: float, mark: Optional[float], done: list[int]) -> Optional[int]:
    """The highest step reached above every step already sent (a jump to +105% sends +100% only)."""
    if not mark or not entry:
        return None
    gain = (mark / entry - 1) * 100
    hit = [s for s in HELD_STEPS if gain >= s and s > max(done, default=0)]
    return max(hit) if hit else None


def near_levels(spot: Optional[float], ladder: list[dict]) -> list[dict]:
    if not spot:
        return []
    return [r for r in ladder if r.get("key") in LEVEL_NAMES and r.get("price")
            and abs(r["price"] / spot - 1) * 100 <= NEAR_LEVEL_PCT]


def lead_due(at: dt.datetime, now: dt.datetime, lead_h: int) -> bool:
    return dt.timedelta(0) < at - now <= dt.timedelta(hours=lead_h)


def releases_due(evts: list[dict], now: dt.datetime, lead_h: int) -> list[dict]:
    """High-impact releases (CPI, jobs, Fed, PCE, GDP, PPI) and medium ones (retail sales, ISM) within the lead."""
    out = []
    for e in evts:
        if events.IMPACT.get(e["kind"]) not in ("high", "medium"):
            continue
        h, m = (int(x) for x in e["time"].split(":"))
        d = dt.date.fromisoformat(e["date"])
        at = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=clock.NY)
        if lead_due(at, now, lead_h):
            out.append({**e, "at": at})
    return out


def earnings_due(rows: list[dict], board: set, now: dt.datetime, lead_h: int) -> list[dict]:
    out = []
    for r in rows:
        if r.get("symbol") not in board:
            continue
        try:
            at = dt.datetime.fromisoformat(r["date"])
        except (KeyError, ValueError):
            continue
        at = at if at.tzinfo else at.replace(tzinfo=clock.NY)
        # a report date with no time is treated as the start of that day
        if lead_due(at, now, lead_h) or (at.date() == now.date() and at.time() == dt.time(0) and now.hour < 9):
            out.append(r)
    return out


def _when(at: dt.datetime, now: dt.datetime) -> str:
    mins = int((at - now).total_seconds() // 60)
    return "in %d min" % mins if mins < 90 else "in about %d hours" % round(mins / 60)


# ---------------------------------------------------------------- one pass
class Checker:
    """Runs every minute. Each source is optional: one that fails is logged and skipped."""

    def __init__(self, cfg: Callable[[], dict], send: Callable[[list], None], sources: dict):
        self.cfg, self.send, self.src = cfg, send, sources
        self.last_lean: Optional[tuple] = None   # (day, side)

    def run_once(self, now: dt.datetime) -> list[livealert.Alert]:
        s = settings(self.cfg())
        today = now.date().isoformat()
        sent = load_sent(today)
        day = dict(sent.get(today) or {})
        out: list[livealert.Alert] = []

        def fire(key: str, a: livealert.Alert) -> None:
            if key in day or (key.startswith(CROSS_DAY) and any(key in v for v in sent.values())) or throttled(day.get("_last") or {}, a.symbol, a.kind, now.timestamp()):
                return
            day[key] = round(now.timestamp())
            day["_last"] = {**(day.get("_last") or {}), "%s|%s" % (a.symbol, a.kind): now.timestamp()}
            out.append(a)

        for name, fn in (("alert_release", self._releases), ("alert_earnings", self._earnings),
                         ("alert_held_up", self._held), ("alert_key_level", self._levels),
                         ("alert_lean_flip", self._lean)):
            if not s[name]:
                continue
            try:
                fn(now, s, fire, day)
            except Exception as e:  # noqa: BLE001 - one failed source never stops the others
                log.info("desk alerts: %s: %r", name, e)
        if out:
            self.send(out)                                    # marked sent only once it went out
            write_json(state_path(), {**sent, today: day})
        return out

    def _releases(self, now, s, fire, day) -> None:
        lead = s["alert_lead_hours"]
        for e in releases_due(self.src["events"](), now, lead):
            fire("release|%s|%s|%d" % (e["date"], e["kind"], lead), livealert.Alert(
                "", "RELEASE", "Coming up: %s" % e["label"], "%s, %s" % (e["label"], _when(e["at"], now)), False))

    def _earnings(self, now, s, fire, day) -> None:
        board = set(self.src["board"]())
        for r in earnings_due(self.src["earnings"](), board, now, s["alert_lead_hours"]):
            fire("earnings|%s|%s" % (r["symbol"], r["date"][:10]), livealert.Alert(
                r["symbol"], "EARNINGS", "%s reports %s" % (r["symbol"], r["date"][:10]),
                "%s is on your board and reports %s%s." % (r["symbol"], r["date"][:10],
                                                           " (date estimated)" if r.get("estimate") else ""), False))

    def _held(self, now, s, fire, day) -> None:
        if not self.src["market_open"](now):
            return
        for rec in self.src["held"]():
            done = [int(k.rsplit("|", 1)[1]) for k in day if k.startswith("held|%s|" % rec["id"])]   # today's keys only
            step = held_step(float(rec.get("entry") or 0), self.src["mark"](rec), done)
            if step:
                fire("held|%s|%d" % (rec["id"], step), livealert.Alert(
                    rec["symbol"], "HELD_UP", "%s up %d%% from entry" % (rec.get("contract") or rec["symbol"], step),
                    "First time today at +%d%% on the bid. Check your plan." % step, False))

    def _levels(self, now, s, fire, day) -> None:
        if not self.src["market_open"](now):
            return
        for sym in LEVEL_SYMBOLS:
            card = self.src["levels"](sym, now) or {}
            for r in near_levels(card.get("spot"), card.get("ladder") or []):
                fire("level|%s|%s|%s" % (sym, r["key"], r["price"]), livealert.Alert(
                    sym, "KEY_LEVEL", "%s near its %s %.2f" % (sym, LEVEL_NAMES[r["key"]], r["price"]),
                    "%s %.2f is %.2f%% from the %s (estimated from open interest)." % (
                        sym, card["spot"], abs(r["pct"]), LEVEL_NAMES[r["key"]]), False))

    def _lean(self, now, s, fire, day) -> None:
        lean = self.src["lean"](now) or {}
        cur = (lean.get("now") or {}) if lean.get("live") else {}
        side = cur.get("lean")
        if not side:
            return
        today = now.date().isoformat()
        prev = self.last_lean[1] if self.last_lean and self.last_lean[0] == today else None
        self.last_lean = (today, side)
        if prev and prev != side:
            fire("lean|%s|%s" % (cur.get("time"), side), livealert.Alert(
                "", "LEAN", "Market lean now %s" % side,
                "Changed from %s at %s (SPY and QQQ 5-minute bars, delayed)." % (prev, cur.get("time")), False))


def test_sound(play: Callable[[str, int], None]) -> dict:
    """One fixed system sound, so you can hear what an alert sounds like. Nothing from the request is used."""
    play(TEST_SOUND, 1)
    return {"ok": True, "sound": TEST_SOUND, "at": time.strftime("%H:%M:%S")}
