"""Option premium flow: dollars going into calls and puts, per strike, through the day. Read-only.

Once a minute the collector reads each tracked ticker's option chain (tracker/optchain.py, Yahoo, free,
about 15 minutes behind) and compares it with the minute before. New volume on a contract times its last
price times 100 is the premium that traded. Where that last price sits between the bid and the ask
splits it into "buy" (at the ask: the buyer paid up) and "sell" (at the bid: the seller took less).
That split is an estimate from quotes, not the exchange's trade tape.

Each minute with trades is one line in trader/flow/<date>/<SYMBOL>-<expiry>.jsonl:
    {"t": "09:31:51", "spot": 162.8, "d": {"C165": [buy_usd, sell_usd], "P160": [...]}}
The first look of a day is only a starting point: what traded before tracking began can't be split into
buys and sells after the fact, so the day's totals run from the first minute tracked.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from tracker import clock, events, flowaudit, freshness, netguard, optchain
from tracker.bars import SYMBOL_RE
from tracker.skills import TRADER, read_json, write_json

NY = clock.NY
FLOW_DIR = TRADER / "flow"
LIST_PATH = TRADER / "flow.json"
MULTIPLIER = 100            # shares per contract
MAX_SYMBOLS = 12
MAX_PASTE = 40            # words read from one paste; the rest are ignored
POLL_S = 60                 # Yahoo: its data only moves about once a minute
MIN_GAP_S = 10              # two collectors (app + CLI) must not count the same trades twice
MAX_GAP_S = 3 * POLL_S      # after a longer pause (sleep, restart) the gap can't be pinned to one minute: start over
STALL_S = 300               # no good read for this long while collecting: one health notice
CHAIN_MAX_AGE_S = 30        # the collector wants a fresh chain, not the app's 60-second cache
OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60 + 20   # Yahoo runs ~15 min behind, so keep reading past 4:00
KEEP_DAYS = 10
MAX_EXPIRATIONS = 6
WINDOWS = (1, 3, 5, 15, 30, 60, 0)   # minutes; 0 = the whole day
MAX_STRIKES = 30
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
TIME_RE = re.compile(r"\d{2}:\d{2}(:\d{2})?")
KEY_RE = re.compile(r"[CP]\d+(\.\d+)?")


log = logging.getLogger("tracker.flow")


class FlowError(ValueError):
    pass


# ---------------------------------------------------------------- one snapshot, one minute's difference

def key(kind: str, strike: float) -> str:
    return ("C" if kind == "call" else "P") + ("%g" % strike)


def snapshot(chain: dict, today: dt.date) -> dict:
    """{"expiry", "spot", "as_of", "contracts": {key: [volume, last, bid, ask]}} from one chain.
    A contract that hasn't traded today still shows yesterday's volume on Yahoo; it counts as zero."""
    contracts, newest = {}, 0
    for kind in ("call", "put"):
        for row in chain.get(kind + "s") or []:
            strike, last = row.get("strike"), row.get("lastPrice")
            traded = int(row.get("lastTradeDate") or 0)
            if not strike or not last or dt.datetime.fromtimestamp(traded, NY).date() != today:
                continue
            newest = max(newest, traded)
            contracts[key(kind, strike)] = [int(row.get("volume") or 0), float(last),
                                            float(row.get("bid") or 0), float(row.get("ask") or 0)]
    spot = (chain.get("quote") or {}).get("regularMarketPrice")
    return {"expiry": chain.get("expiry"), "spot": float(spot) if spot else None,
            "as_of": dt.datetime.fromtimestamp(newest, NY).strftime("%H:%M:%S") if newest else None,
            "expirations": list(chain.get("expirations") or [])[:MAX_EXPIRATIONS], "contracts": contracts,
            "source": chain.get("source") or "yahoo"}


def buy_share(last: float, bid: float, ask: float, prev_last: Optional[float]) -> float:
    """0..1: how much of the trading at `last` was buyers lifting the ask. At the ask 1, at the bid 0.
    With no usable quote, an uptick from the last look reads as buying, a downtick as selling."""
    if 0 < bid < ask:
        return min(1.0, max(0.0, (last - bid) / (ask - bid)))
    if prev_last is None or last == prev_last:
        return 0.5
    return 1.0 if last > prev_last else 0.0


def diff(prev: dict, cur: dict) -> dict:
    """{key: [buy_usd, sell_usd]} traded between two `contracts` maps. Volume only climbs within a day,
    so a lower number is Yahoo serving an older copy: nothing new traded as far as we can tell."""
    out = {}
    for k, (volume, last, bid, ask) in cur.items():
        before = prev.get(k)
        traded = volume - (before[0] if before else 0)
        if traded <= 0:
            continue
        premium = traded * last * MULTIPLIER
        share = buy_share(last, bid, ask, before[1] if before else None)
        out[k] = [round(premium * share), round(premium * (1 - share))]
    return out


# ---------------------------------------------------------------- files

def merged(prev: dict, cur: dict) -> dict:
    """The snapshot to save: the newest look, except where Yahoo's volume went backwards (keep the higher one)."""
    return {**prev, **{k: v for k, v in cur.items() if k not in prev or v[0] >= prev[k][0]}}


def _name(symbol: str, expiry: int) -> str:
    return "%s-%d" % (symbol, expiry)


def _day_dir(date: str) -> Path:
    return FLOW_DIR / date


def read_ticks(path: Path) -> list[dict]:
    """Every complete line; a line still being written by the collector is skipped."""
    if not path.exists():
        return []
    ticks = []
    for line in path.read_text().splitlines():
        try:
            tick = json.loads(line)
        except ValueError:
            continue
        if isinstance(tick, dict) and TIME_RE.fullmatch(str(tick.get("t"))) and isinstance(tick.get("d"), dict):
            ticks.append(tick)
    return ticks


def record(symbol: str, chain: dict, now: dt.datetime) -> Optional[dict]:
    """Compare this chain with the last one saved for the day, append what traded, save the new one.
    Returns the line written, or None when nothing traded (or another collector just did this)."""
    return record_info(symbol, chain, now)[0]


def record_info(symbol: str, chain: dict, now: dt.datetime) -> tuple[Optional[dict], dict]:
    """record(), plus what the audit needs: {"counts": how traded rows were sided, "reset": totals restarted,
    "skipped": another collector had just looked}."""
    cur = snapshot(chain, now.date())
    if not cur["expiry"]:
        raise FlowError("no expiration in %s's option chain" % symbol)
    folder = _day_dir(now.strftime("%Y-%m-%d"))
    state_path = folder / (_name(symbol, cur["expiry"]) + ".last.json")
    lines_path = folder / (_name(symbol, cur["expiry"]) + ".jsonl")
    prev = _state(read_json(state_path))
    had_state = prev is not None
    gap = (now - dt.datetime.fromisoformat(prev["polled"])).total_seconds() if prev else 0
    if prev and gap < MIN_GAP_S:
        return None, {"counts": {}, "reset": False, "skipped": True, "expiry": cur["expiry"], "had_state": True}
    reset = bool(prev and (gap > MAX_GAP_S or prev.get("source", "yahoo") != cur["source"]))
    if reset:
        # a long pause, or a switch of data source: volumes don't line up
        prev = {**prev, "contracts": cur["contracts"]} if lines_path.exists() else None
    traded = diff(prev["contracts"], cur["contracts"]) if prev else {}
    counts = flowaudit.quote_counts(prev["contracts"], cur["contracts"]) if prev else {}
    tick = None
    if traded:
        tick = {"t": cur["as_of"] or now.strftime("%H:%M:%S"), "spot": cur["spot"], "d": traded}
        folder.mkdir(parents=True, exist_ok=True)
        with lines_path.open("a") as f:
            f.write(json.dumps(tick, separators=(",", ":")) + "\n")
    since = prev["since"] if prev else (cur["as_of"] or now.strftime("%H:%M:%S"))
    contracts = merged(prev["contracts"], cur["contracts"]) if prev else cur["contracts"]
    write_json(state_path, {**cur, "contracts": contracts, "polled": now.isoformat(), "since": since})
    return tick, {"counts": counts, "reset": reset, "skipped": False, "expiry": cur["expiry"], "had_state": had_state}


def audit(symbol: str, now: dt.datetime, ok: bool, source: Optional[str] = None, info: Optional[dict] = None,
          error: Optional[str] = None) -> None:
    """Add one look (or a failed one) to the ticker's audit for the day."""
    folder = _day_dir(now.strftime("%Y-%m-%d"))
    apath = flowaudit.path(folder, symbol)
    doc = flowaudit._clean(read_json(apath)) if apath.exists() else None
    info = info or {}
    expiry = info.get("expiry")
    seen = expiry is not None and doc is not None and str(expiry) in doc["expiries"]
    # this expiration was being recorded today before its audit existed: earlier minutes can't be checked
    restarted = not seen and bool(info.get("had_state"))
    write_json(apath, flowaudit.note(doc, now, ok, expiry=expiry, source=source, counts=info.get("counts"),
                                     reset=info.get("reset", False), error=error, restarted=restarted))


def _state(doc: object) -> Optional[dict]:
    """A saved snapshot, or None if the file is missing or not in the shape record() writes."""
    if not isinstance(doc, dict) or not isinstance(doc.get("contracts"), dict):
        return None
    try:
        dt.datetime.fromisoformat(str(doc.get("polled")))
    except ValueError:
        return None
    return {**doc, "since": doc.get("since")}


def prune(today: dt.date) -> None:
    """Drop day folders older than KEEP_DAYS."""
    if not FLOW_DIR.exists():
        return
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for folder in FLOW_DIR.iterdir():
        if folder.is_dir() and DATE_RE.fullmatch(folder.name) and folder.name < cutoff:
            shutil.rmtree(folder)


# ---------------------------------------------------------------- the list of tickers you track

def norm(symbol: object) -> str:
    s = str(symbol or "").strip().upper().lstrip("$")
    if not SYMBOL_RE.fullmatch(s):
        raise FlowError("ticker must look like NVDA or BRK.B")
    return s


def tracked() -> list[dict]:
    """Your own list: [{"symbol", "expiry"}]; expiry None means the nearest expiration."""
    doc = read_json(LIST_PATH) or {}
    return [{"symbol": i["symbol"], "expiry": i.get("expiry")} for i in doc.get("symbols") or []
            if isinstance(i, dict) and SYMBOL_RE.fullmatch(str(i.get("symbol", "")))]


def removed() -> list[str]:
    """Tickers you took off with x: the automatic part of the list never brings them back (adding one by hand
    does). Seeded once from the audit log for lists saved before this was kept."""
    doc = read_json(LIST_PATH) or {}
    if isinstance(doc.get("removed"), list):
        return [s for s in doc["removed"] if SYMBOL_RE.fullmatch(str(s))]
    return _removed_from_audit({i["symbol"] for i in tracked()})


def _removed_from_audit(have: set) -> list[str]:
    last: dict = {}
    try:
        lines = (TRADER / "audit.jsonl").read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        d = r.get("detail") if isinstance(r, dict) else None
        if r.get("action") == "POST /api/flow" and isinstance(d, dict) and d.get("op") in ("add", "remove"):
            for s in re.split(r"[\s,;]+", str(d.get("symbol") or "").upper()):
                if SYMBOL_RE.fullmatch(s):
                    last[s] = d["op"]
    return sorted(s for s, op in last.items() if op == "remove" and s not in have)


def _save(items: list[dict], gone: Optional[list[str]] = None) -> list[dict]:
    keep = removed() if gone is None else gone
    mine = {i["symbol"] for i in items}
    write_json(LIST_PATH, {"symbols": items, "removed": sorted(s for s in set(keep) if s not in mine)})
    return items


def add(symbol: object) -> list[dict]:
    s, items = norm(symbol), tracked()
    if any(i["symbol"] == s for i in items):
        return items
    if len(items) >= MAX_SYMBOLS:
        raise FlowError("you can track %d tickers; remove one first" % MAX_SYMBOLS)
    return _save(items + [{"symbol": s, "expiry": None}])


def add_many(text: object) -> dict:
    """Add every ticker in pasted text ("NVDA, TSLA spy"). Returns {"symbols", "added", "skipped": [{symbol, why}]}."""
    words = [w for w in re.split(r"[\s,;]+", str(text or "")) if w]
    if not words:
        raise FlowError("type a ticker, or several separated by commas or spaces")
    items, added, skipped = tracked(), [], []
    for w in words[:MAX_PASTE]:
        try:
            sym = norm(w)
        except FlowError:
            skipped.append({"symbol": w.strip().upper()[:12], "why": "not a ticker"})
            continue
        if any(i["symbol"] == sym for i in items):
            if sym not in added:
                skipped.append({"symbol": sym, "why": "already tracked"})
            continue
        if len(items) >= MAX_SYMBOLS:
            skipped.append({"symbol": sym, "why": "list is full (%d max)" % MAX_SYMBOLS})
            continue
        items = items + [{"symbol": sym, "expiry": None}]
        added.append(sym)
    if added:
        _save(items)
    return {"symbols": items, "added": added, "skipped": skipped}


def remove(symbol: object) -> list[dict]:
    s = norm(symbol)
    return _save([i for i in tracked() if i["symbol"] != s], removed() + [s])


# ---------------------------------------------------------------- the automatic part of the list

INDEX_SYMBOLS = ("SPY", "QQQ", "IWM")
PUSHBACK_HOLD_S = 15 * 60          # after Yahoo pushes back, only your own list is read for this long
MAX_AUTO_TOTAL = 30


def config() -> dict:
    return {**(read_json(TRADER / "config.json") or {}), **(read_json(TRADER / "tracker.json") or {})}


def max_total(cfg: dict) -> int:
    try:
        return max(1, min(MAX_AUTO_TOTAL, int(cfg.get("flow_max", MAX_SYMBOLS))))
    except (TypeError, ValueError):
        return MAX_SYMBOLS


def board_for(today: str) -> list[tuple[str, str]]:
    """Your board, in priority order: held, plan, focus, watchlist, callouts. [] if it can't be read."""
    from tracker import monitor      # monitor is heavy; read it only when the list is built
    try:
        return monitor.board_symbols(today, monitor.positions(today))
    except Exception as e:  # noqa: BLE001 - a broken board file must not stop flow
        log.warning("flow: board unavailable: %r", e)
        return []


def poll_list(board, cfg: dict, limited: bool = False) -> tuple[list[dict], list[dict]]:
    """(items to read, skipped). Your list first (never cut), then SPY/QQQ/IWM, then the board, up to flow_max in
    all, leaving out what you removed. "flow_auto": false reads only your list. limited (Yahoo pushed back):
    only your list; the rest are returned as skipped. board: [(symbol, source)] or a callable returning it
    (called only when the automatic part is on)."""
    mine = [{**i, "source": "yours"} for i in tracked()]
    if cfg.get("flow_auto") is False:
        return mine, []
    board = board() if callable(board) else board
    gone, seen = set(removed()), {i["symbol"] for i in mine}
    auto = []
    for sym, src in [(s, "index") for s in INDEX_SYMBOLS] + list(board):
        if sym in seen or sym in gone or not SYMBOL_RE.fullmatch(str(sym)):
            continue
        seen.add(sym)
        auto.append({"symbol": sym, "expiry": None, "source": src})
    room = max(0, max_total(cfg) - len(mine))
    take, over = auto[:room], auto[room:]
    if limited:
        return mine, [{"symbol": i["symbol"], "why": "Yahoo pushed back: reading only your list for now"} for i in take]
    return mine + take, [{"symbol": i["symbol"], "why": "over the %d-ticker limit" % max_total(cfg)} for i in over]


def set_expiry(symbol: object, expiry: Optional[int]) -> list[dict]:
    s = norm(symbol)
    if expiry is not None and not 0 < expiry < 2 ** 33:
        raise FlowError("bad expiration")
    return _save([{**i, "expiry": expiry} if i["symbol"] == s else i for i in tracked()])


def wanted_expiry(item: dict, today: dt.date) -> Optional[int]:
    """The expiration you picked, unless it has passed (then back to the nearest one)."""
    exp = item.get("expiry")
    if exp and dt.datetime.fromtimestamp(exp, dt.timezone.utc).date() >= today:
        return exp
    return None


# ---------------------------------------------------------------- what the page shows

def _secs(hms: str) -> int:
    parts = [int(p) for p in hms.split(":")] + [0]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def _side(buy: float, sell: float) -> dict:
    return {"buy": buy, "sell": sell, "net": buy - sell, "ratio": round(buy / sell, 2) if sell else None}


def view(ticks: list[dict], window_min: int, strikes: int, at: Optional[str] = None) -> dict:
    """Totals, the strike ladder and the day's running net for one ticker's lines.
    window_min 0 is the whole day since tracking began; `at` rewinds the clock."""
    ticks = sorted(ticks, key=lambda t: _secs(t["t"]))
    times = [t["t"] for t in ticks]
    end = _secs(at) if at else (_secs(times[-1]) if times else 0)
    start = end - window_min * 60 if window_min else -1
    upto = [t for t in ticks if _secs(t["t"]) <= end]
    chosen = [t for t in upto if _secs(t["t"]) > start]

    sums: dict = {}
    for t in chosen:
        for k, (buy, sell) in t["d"].items():
            b, s = sums.get(k, (0, 0))
            sums[k] = (b + buy, s + sell)
    totals = {side: _side(sum(v[0] for k, v in sums.items() if k[0] == letter),
                          sum(v[1] for k, v in sums.items() if k[0] == letter))
              for side, letter in (("call", "C"), ("put", "P"))}

    spot = next((t["spot"] for t in reversed(upto) if t.get("spot")), None)
    known = sorted({float(k[1:]) for t in ticks for k in t["d"] if KEY_RE.fullmatch(k)})
    if spot is not None:
        above, below = [x for x in known if x > spot], [x for x in known if x <= spot]
        known = below[-strikes:] + above[:strikes]
    rows = [{"strike": x, "call": list(sums.get(key("call", x), (0, 0))),
             "put": list(sums.get(key("put", x), (0, 0)))} for x in reversed(known)]

    series, call_net, put_net = [], 0, 0
    for t in ticks:
        call_net += sum(b - s for k, (b, s) in t["d"].items() if k[0] == "C")
        put_net += sum(b - s for k, (b, s) in t["d"].items() if k[0] == "P")
        series.append({"t": t["t"], "call": call_net, "put": put_net})
    return {"updated": upto[-1]["t"] if upto else None, "spot": spot, "window": window_min, "totals": totals,
            "rows": rows, "series": series, "times": times, "empty": not chosen}


def dates_for(symbol: str) -> list[str]:
    """Days with recorded flow for this ticker, newest first."""
    if not FLOW_DIR.exists():
        return []
    return sorted((d.name for d in FLOW_DIR.iterdir()
                   if d.is_dir() and DATE_RE.fullmatch(d.name) and any(d.glob(symbol + "-*.last.json"))), reverse=True)


def _expiry_on(folder: Path, symbol: str, wanted: Optional[int]) -> Optional[int]:
    """The expiration recorded that day: the one you picked if it's there, else the nearest."""
    have = sorted(int(p.name[len(symbol) + 1:-len(".last.json")]) for p in folder.glob(symbol + "-*.last.json"))
    if not have:
        return None
    return wanted if wanted in have else have[0]


def page(symbol: Optional[str], window_min: int, strikes: int, at: Optional[str], date: Optional[str],
         now: dt.datetime) -> dict:
    """Everything the Flow page needs for one ticker (the first tracked one when none is named)."""
    if window_min not in WINDOWS or not 1 <= strikes <= MAX_STRIKES:
        raise FlowError("bad window or strike count")
    if (at and not TIME_RE.fullmatch(at)) or (date and not DATE_RE.fullmatch(date)):
        raise FlowError("bad time or date")
    mine = tracked()
    auto_items, skipped = poll_list(lambda: board_for(now.date().isoformat()), config())
    auto = [i for i in auto_items if i["source"] != "yours"]
    items = mine + auto
    out = {"symbols": mine, "auto": auto, "auto_skipped": skipped, "market_open": collecting(now),
           "windows": list(WINDOWS)}
    if not items:
        return out
    item = next((i for i in items if i["symbol"] == norm(symbol)), None) if symbol else items[0]
    if not item:
        raise FlowError("%s is not on your flow list" % norm(symbol))
    days = dates_for(item["symbol"])
    day = date if date in days else (days[0] if days else None)
    body = {"symbol": item["symbol"], "dates": days, "date": day, "picked_expiry": item["expiry"]}
    if day:
        folder = _day_dir(day)
        expiry = _expiry_on(folder, item["symbol"], wanted_expiry(item, now.date()))
        state = read_json(folder / (_name(item["symbol"], expiry) + ".last.json")) or {}
        ticks = read_ticks(folder / (_name(item["symbol"], expiry) + ".jsonl"))
        polled = state.get("polled")
        try:
            polled_at = dt.datetime.fromisoformat(polled) if polled else None
        except ValueError:
            polled_at = None
        live = day == now.date().isoformat() and collecting(now)
        body = {**body, **view(ticks, window_min, strikes, at), "expiry": expiry,
                "expirations": state.get("expirations") or [], "polled": polled,
                "since": state.get("since"), "source": state.get("source") or "yahoo",
                "audit": flowaudit.summary(read_json(flowaudit.path(folder, item["symbol"])), now, day, expiry,
                                           _close_min(day)),
                "freshness": freshness.stamp("Yahoo option chains (about 15 min behind)", polled_at, now,
                                             freshness.FLOW_STALE_S, delayed=True,
                                             reason=None if live else freshness.CLOSED_REASON)}
        if body["spot"] is None:
            body = {**body, "spot": state.get("spot")}
        from tracker import flownames
        body = {**body, "basis": flownames.basis(window_min, body.get("since"), body.get("updated"), at),
                "coverage_line": flownames.coverage_line(body.get("audit"), live)}
    return {**out, "view": body}


# ---------------------------------------------------------------- the collector

def _close_min(day: str) -> int:
    h, m = events.close_time(day).split(":")
    return int(h) * 60 + int(m)


def fetch_chain(symbol: str, expiry: Optional[int], max_age_s: int) -> dict:
    """The option chain from Yahoo (free, about 15 minutes behind)."""
    return optchain.chain(symbol, expiry, max_age_s)


def collecting(now: dt.datetime) -> bool:
    """Weekdays 9:30 to 4:20 New York (holidays just record nothing)."""
    return now.weekday() < 5 and OPEN_MIN <= now.hour * 60 + now.minute < CLOSE_MIN


class Collector:
    """Polls every tracked ticker during market hours, once a minute. `errors` holds the last failure per
    ticker so the page can show it instead of going quietly stale."""

    def __init__(self, fetch: Callable[..., dict] = fetch_chain,
                 now: Callable[[], dt.datetime] = clock.now_ny,
                 on_health: Optional[Callable[[str, str], None]] = None) -> None:
        self._fetch, self._now = fetch, now
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self.errors: dict = {}
        self.on_health = on_health       # (title, body): one notice when a ticker stops, one when it's back
        self.last_ok: dict = {}          # symbol -> epoch of the last good read (or of the first try)
        self.stalled: set = set()
        self.last_pass: Optional[float] = None   # epoch of the last pass, to notice when the Mac slept
        self.skipped: list = []                  # automatic tickers not read in the last pass, and why
        self.pushback_until = 0.0
        self.board: Callable[[str], list] = board_for

    def poll(self, only: Optional[str] = None) -> list[dict]:
        """One pass. Returns [{"symbol", "tick"}] for tickers that had trades. One ticker failing, for
        any reason, is logged and shown on the page; it never stops the others or the collector."""
        wrote = []
        t0 = time.time()        # the hold is wall-clock time; the board is read only when the automatic part is on
        if netguard.status()["cooling"]:
            self.pushback_until = t0 + PUSHBACK_HOLD_S
        items, self.skipped = poll_list(lambda: self.board(clock.now_ny().date().isoformat()), config(),
                                        limited=t0 < self.pushback_until)
        for item in items:
            s = item["symbol"]
            if only and s != only:
                continue
            with self._lock:   # per ticker, so adding one on the page never waits for a whole pass
                now = self._now()
                try:
                    chain = self._fetch(s, wanted_expiry(item, now.date()), CHAIN_MAX_AGE_S)
                    tick, info = record_info(s, chain, now)
                    self._audit(s, now, True, chain.get("source") or "yahoo", info)
                    self.errors = {k: v for k, v in self.errors.items() if k != s}
                    self._seen(s, now, True)
                    if tick:
                        wrote.append({"symbol": s, "expiry": chain.get("expiry"), "tick": tick})
                except Exception as e:  # noqa: BLE001 - a bad Yahoo reply must not kill the collector thread
                    log.warning("flow: reading %s failed: %r", s, e)
                    if isinstance(e, netguard.Cooling) or netguard.status()["cooling"]:
                        self.pushback_until = time.time() + PUSHBACK_HOLD_S
                    self.errors = {**self.errors, s: str(e) or type(e).__name__}
                    self._audit(s, now, False, error=self.errors[s])
                    self._seen(s, now, False)
        return wrote

    def check_jump(self, now: dt.datetime) -> Optional[tuple[str, str]]:
        """A pass that comes STALL_S or more after the last one, inside the session, means the app wasn't running
        (usually the Mac slept). One notice with the missed minutes. Returns (from, to) when it fired."""
        t, last = now.timestamp(), self.last_pass
        self.last_pass = t
        if last is None or t - last < STALL_S or not events.tradable(now):
            return None
        start = dt.datetime.fromtimestamp(last, now.tzinfo)
        if start.date() != now.date():
            return None
        span = (start.strftime("%H:%M"), now.strftime("%H:%M"))
        self._health("Option flow paused %s–%s" % span,
                     "The app wasn't reading (the Mac may have slept). Flow and plays have no prices for those minutes.")
        return span

    def _seen(self, symbol: str, now: dt.datetime, ok: bool) -> None:
        """Health: a ticker with no good read for STALL_S during collecting hours sends one notice (and one when it
        comes back). Measured from good reads, not trades: a quiet contract is normal."""
        t = now.timestamp()
        if ok:
            self.last_ok = {**self.last_ok, symbol: t}
            if symbol in self.stalled:
                self.stalled = self.stalled - {symbol}
                self._health("Option flow is back: %s" % symbol, "Reading again from %s." % now.strftime("%H:%M"))
            return
        first = self.last_ok.get(symbol)
        if first is None or dt.datetime.fromtimestamp(first, now.tzinfo).date() != now.date():
            first = t      # the clock starts at today's first try, not at yesterday's last read
            self.last_ok = {**self.last_ok, symbol: t}
        if t - first >= STALL_S and symbol not in self.stalled and events.tradable(now):
            self.stalled = self.stalled | {symbol}
            self._health("Option flow stopped: %s" % symbol,
                         "No good read since %s (%s). Flow and plays may be missing minutes." % (
                             dt.datetime.fromtimestamp(first, now.tzinfo).strftime("%H:%M"), self.errors.get(symbol, "")[:80]))

    def _health(self, title: str, body: str) -> None:
        log.warning("flow: %s. %s", title, body)
        if self.on_health:
            try:
                self.on_health(title, body)
            except Exception as e:  # noqa: BLE001 - a failed notice must never stop the collector
                log.warning("flow: health notice failed: %r", e)

    @staticmethod
    def _audit(symbol: str, now: dt.datetime, ok: bool, source: Optional[str] = None, info: Optional[dict] = None,
               error: Optional[str] = None) -> None:
        try:
            audit(symbol, now, ok, source, info, error)
        except Exception as e:  # noqa: BLE001 - the audit must never stop the flow itself
            log.warning("flow: audit for %s not saved: %r", symbol, e)

    def wake(self) -> None:
        self._wake.set()

    def run(self, stop: threading.Event, on_poll: Optional[Callable[[list[dict]], None]] = None) -> None:
        pruned = None
        while not stop.is_set():
            woken = self._wake.is_set()
            self._wake.clear()
            try:
                today = self._now().date()
                if pruned != today:
                    prune(today)
                    pruned = today
                if woken or collecting(self._now()):
                    self.check_jump(self._now())
                    wrote = self.poll()
                    if on_poll:
                        on_poll(wrote)
            except Exception as e:  # noqa: BLE001 - keep collecting; the next minute may work
                log.warning("flow: collector pass failed: %r", e)
            self._wake.wait(POLL_S)

    def start(self, on_poll: Optional[Callable[[list[dict]], None]] = None) -> threading.Event:
        stop = threading.Event()
        threading.Thread(target=self.run, args=(stop, on_poll), daemon=True).start()
        return stop
