"""Add an option trade you closed by hand, or many from a CSV, to your journal: for trades the Desk didn't see
(placed from the broker app, or from before the tracker). Long calls and puts only, matching your rules.

Each trade gets an id made from what it is (day, time, contract, size, prices), so importing the same file twice
adds nothing the second time. These trades have no recorded bid path: Results lists them as "unpriced"."""

import csv
import datetime as dt
import hashlib
import io
import re
import threading
from pathlib import Path
from typing import Optional

from tracker import clock, journal, plays, tradereview
from tracker.skills import read_json, write_json

SYMBOL_RE = re.compile(r"^[A-Z][A-Z.]{0,5}$")
TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COLUMNS = ("date", "entry_time", "symbol", "side", "strike", "expiry", "contracts", "entry", "exit", "exit_time", "why", "grade")
REQUIRED = ("date", "entry_time", "symbol", "side", "strike", "expiry", "contracts", "entry", "exit")
TEMPLATE = ",".join(COLUMNS) + "\n2026-12-18,10:42,NVDA,call,140,2026-12-19,2,1.85,2.40,11:15,Range break on volume,A\n"
MAX_ROWS = 500
MAX_CONTRACTS = 500
MAX_PRICE = 10000.0
EARLIEST, LATEST = dt.time(4, 0), dt.time(20, 0)   # extended hours, in case a fill was outside 9:30-4:00
_LOCK = threading.Lock()


def _num(v: object, name: str, lo: float, hi: float) -> float:
    try:
        x = float(str(v).strip().lstrip("$"))
    except ValueError:
        raise ValueError("%s must be a number" % name) from None
    if not lo < x <= hi:
        raise ValueError("%s must be more than %g and at most %g" % (name, lo, hi))
    return x


def _date(v: object, name: str) -> dt.date:
    s = str(v or "").strip()
    try:
        if not DATE_RE.fullmatch(s):
            raise ValueError
        return dt.date.fromisoformat(s)
    except ValueError:
        raise ValueError("%s must look like 2026-12-18" % name) from None


def _time(v: object, name: str) -> dt.time:
    s = str(v or "").strip()
    try:
        if not TIME_RE.fullmatch(s):
            raise ValueError
        t = dt.time.fromisoformat(s.zfill(5))
    except ValueError:
        raise ValueError("%s must be 24-hour ET like 10:42" % name) from None
    if not EARLIEST <= t <= LATEST:
        raise ValueError("%s must be between 4:00 and 20:00 ET" % name)
    return t


def build(p: dict, today: dt.date, stop_pct: float, source: str = "manual") -> dict:
    """One journal trade from the form or a CSV row. Raises ValueError with a plain reason."""
    missing = [k for k in REQUIRED if str(p.get(k) or "").strip() == ""]
    if missing:
        raise ValueError("missing " + ", ".join(missing))
    symbol = str(p["symbol"]).strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        raise ValueError("symbol must be a ticker like NVDA")
    side = str(p["side"]).strip().lower()
    if side not in ("call", "put"):
        raise ValueError("side must be call or put (long only)")
    day, expiry = _date(p["date"], "date"), _date(p["expiry"], "expiry")
    if day > today:
        raise ValueError("date is in the future")
    if expiry < day:
        raise ValueError("expiry is before the trade date")
    t_in = _time(p["entry_time"], "entry time")
    t_out = _time(p["exit_time"], "exit time") if str(p.get("exit_time") or "").strip() else None
    if t_out and t_out < t_in:
        raise ValueError("exit time is before the entry time")
    strike = _num(p["strike"], "strike", 0, 100000)
    qty = _num(p["contracts"], "contracts", 0, MAX_CONTRACTS)
    if qty != int(qty):
        raise ValueError("contracts must be a whole number")
    entry, exit_ = _num(p["entry"], "entry price", 0, MAX_PRICE), _num(p["exit"], "exit price", 0, MAX_PRICE)
    hhmm, out_hhmm = t_in.strftime("%H:%M"), (t_out or t_in).strftime("%H:%M")
    base = journal.manual_trade(symbol, day.isoformat(), hhmm, entry, exit_, int(qty),
                                stop=round(entry * (1 - stop_pct / 100), 2), exit_time=t_out and out_hhmm, source=source,
                                note=str(p.get("why") or ""), option=True, side=side, why=str(p.get("why") or ""),
                                grade=str(p.get("grade") or "").strip() or None)
    contract = plays.occ(symbol, expiry.isoformat(), side, strike)
    opened = dt.datetime.combine(day, t_in, clock.NY).isoformat(timespec="seconds")
    closed = dt.datetime.combine(day, t_out or t_in, clock.NY).isoformat(timespec="seconds")
    key = "|".join([day.isoformat(), hhmm, contract, str(int(qty)), "%.4f" % entry, "%.4f" % exit_])
    return {**base, **tradereview.clean(p), "id": "%s-%s" % (source, hashlib.sha1(key.encode()).hexdigest()[:12]), "contract": contract,
            "label": plays.label({"symbol": symbol, "expiry": expiry.isoformat(), "kind": side, "strike": strike}),
            "expiry": expiry.isoformat(), "strike": strike, "qty_start": int(qty), "opened": opened,
            "sells": [{"qty": int(qty), "price": exit_, "at": closed}]}


def _save(path: Path, new: list) -> tuple[int, int]:
    """Adds the trades whose id isn't in the journal yet. (added, already there)."""
    with _LOCK:
        trades = (read_json(path) or {}).get("trades", [])
        have = {t.get("id") for t in trades}
        fresh = [t for t in new if t["id"] not in have]
        fresh = list({t["id"]: t for t in fresh}.values())   # the same row twice in one file counts once
        if fresh:
            rows = sorted(trades + fresh, key=lambda x: (x["date"], x.get("entry_time") or ""))
            write_json(path, {"trades": rows})
    return len(fresh), len(new) - len(fresh)


def add_one(p: dict, path: Path, stop_pct: float, today: Optional[dt.date] = None) -> dict:
    t = build(p, today or clock.now_ny().date(), stop_pct)
    added, _ = _save(path, [t])
    return {"added": added, "trade": {k: t[k] for k in ("id", "label", "date", "entry_time")},
            "note": None if added else "That trade is already in your journal."}


def import_csv(text: str, path: Path, stop_pct: float, today: Optional[dt.date] = None) -> dict:
    """Rows from a CSV with the template's columns. Nothing is written when the header is wrong."""
    today = today or clock.now_ny().date()
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    head = [h.strip().lower() for h in (reader.fieldnames or [])]
    lost = [c for c in REQUIRED if c not in head]
    if lost:
        raise ValueError("the header row needs these columns: %s (missing %s)" % (", ".join(COLUMNS), ", ".join(lost)))
    good, rejected = [], []
    for n, row in enumerate(reader, start=2):
        if n - 1 > MAX_ROWS:
            raise ValueError("at most %d rows in one file" % MAX_ROWS)
        clean = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if not any(clean.values()):
            continue
        try:
            good.append(build(clean, today, stop_pct, source="csv"))
        except ValueError as e:
            rejected.append({"line": n, "why": str(e)})
    added, skipped = _save(path, good) if good else (0, 0)
    return {"added": added, "skipped": skipped, "rejected": rejected}
