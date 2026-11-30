"""Bars from London Strategic Edge (LSE Data 3.0, https://londonstrategicedge.com/api-documentation/).

The key is read from the LSE_KEY environment variable, else the macOS Keychain, else KEY_FILE (one line, chmod 600).
It is only ever sent in the X-API-Key header, never in a URL or a log line.

Free plan limits that shape this module: 60 calls a minute and one download at a time per key,
so every call goes through one lock. A refusal raises LSEError; bars.py then falls back to Yahoo.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from tracker import safeurl

BASE = "https://download.londonstrategicedge.com/v3"
KEY_FILE = Path.home() / ".config" / "trader-tracker" / "lse_key"
MARKET = "us_stocks"
TIMEOUT_S = 20
NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
SESSION_OPEN = dt.time(9, 30)
SESSION_CLOSE = dt.time(16, 0)  # bars starting at or after this are after-hours

BUSY_CODES = ("connections-exhausted", "exports-busy")  # another process holds the key's one download
BUSY_RETRIES = 2
BUSY_WAIT_S = 1.5

_lock = threading.Lock()


class LSEError(RuntimeError):
    def __init__(self, message: str, status: int = 0, code: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code


_KEYCHAIN_NAME = "lse_key"
_cached_key: list = []   # [key or None] once looked up: the Keychain is asked once per process


def api_key() -> Optional[str]:
    """The key from LSE_KEY, else the macOS Keychain, else KEY_FILE."""
    key = os.environ.get("LSE_KEY", "").strip()
    if key:
        return key
    if not _cached_key:
        from tracker import secure
        _cached_key.append(secure.keychain_get(_KEYCHAIN_NAME))
    if _cached_key[0]:
        return _cached_key[0]
    try:
        key = KEY_FILE.read_text().strip()
    except OSError:
        return None
    return key or None


def save_key(key: str) -> Path:
    """Saves to the Keychain when it can (and removes the old file), else to KEY_FILE (chmod 600)."""
    key = key.strip()
    if not key or any(c.isspace() for c in key):
        raise ValueError("that doesn't look like an API key")
    from tracker import secure
    if secure.keychain_set(_KEYCHAIN_NAME, key) and secure.keychain_get(_KEYCHAIN_NAME) == key:  # read back before removing the file
        _cached_key[:] = [key]
        if KEY_FILE.exists():
            KEY_FILE.unlink()
        return Path("macOS Keychain (trader-tracker / lse_key)")
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        fh.write(key + "\n")
    os.chmod(KEY_FILE, stat.S_IRUSR | stat.S_IWUSR)
    return KEY_FILE


def enabled() -> bool:
    return api_key() is not None


def _get(call: str, params: dict) -> tuple[str, bytes]:
    key = api_key()
    if not key:
        raise LSEError("no LSE key set", code="key-missing")
    url = "%s/%s?%s" % (BASE, call, urllib.parse.urlencode(params))
    req = urllib.request.Request(safeurl.check(url), headers={"X-API-Key": key, "User-Agent": "trader-tracker/1.0"})
    with _lock:
        for attempt in range(BUSY_RETRIES + 1):
            try:
                return _open(req)
            except LSEError as e:
                if e.code not in BUSY_CODES or attempt == BUSY_RETRIES:
                    raise
                time.sleep(BUSY_WAIT_S)
    raise LSEError("unreachable")


def _open(req: urllib.request.Request) -> tuple[str, bytes]:
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # nosec B310: URL passed safeurl.check (https allowlist)
            if resp.status == 202:
                raise LSEError("LSE queued the file as a job instead of sending it", 202, "job")
            return resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as e:
        raise _refusal(e) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LSEError("could not reach LSE: %s" % e) from None


def _refusal(e: urllib.error.HTTPError) -> LSEError:
    try:
        body = json.loads(e.read() or b"{}")
    except ValueError:
        body = {}
    code = body.get("code", "")
    msg = body.get("message") or e.reason
    return LSEError("LSE %s %s: %s" % (e.code, code, msg), e.code, code)


def get_json(call: str, params: Optional[dict] = None) -> dict:
    _, raw = _get(call, params or {})
    try:
        return json.loads(raw)
    except ValueError:
        raise LSEError("LSE sent something that isn't JSON") from None


def usage() -> dict:
    return get_json("usage")


def _parse_time(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.strip().replace("Z", "")[:19]).replace(tzinfo=UTC)


def _csv_rows(raw: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))


def _num(row: dict, field: str) -> Optional[float]:
    val = row.get(field)
    if val in (None, "", "\\N"):
        return None
    return float(val)


def _bar(when: dt.datetime, date: str, row: dict) -> Optional[dict]:
    o, h, l, c = (_num(row, f) for f in ("open", "high", "low", "close"))
    if None in (o, h, l, c):
        return None
    return {"t": when.isoformat(timespec="minutes"), "date": date,
            "open": round(o, 4), "high": round(h, 4), "low": round(l, 4), "close": round(c, 4),
            "volume": int(_num(row, "volume") or 0)}


def to_intraday(raw_rows: list[dict]) -> list[dict]:
    """Regular-session bars only (9:30-16:00 New York), the same shape Yahoo's chart gives."""
    out = []
    for row in raw_rows:
        when = _parse_time(row["time"]).astimezone(NY)
        if not SESSION_OPEN <= when.time() < SESSION_CLOSE:
            continue
        bar = _bar(when, when.date().isoformat(), row)
        if bar:
            out.append(bar)
    return out


def daily_from_intraday(bars: list[dict]) -> list[dict]:
    """Regular-session daily bars (9:30-16:00) from intraday bars. LSE's own 1d candle runs
    04:00-20:00, so its close is the after-hours price, not the 4 pm close."""
    days: dict[str, dict] = {}
    for b in bars:
        d = days.get(b["date"])
        if d is None:
            when = dt.datetime.combine(dt.date.fromisoformat(b["date"]), SESSION_OPEN, NY)
            days[b["date"]] = {"t": when.isoformat(timespec="minutes"), "date": b["date"], "open": b["open"],
                               "high": b["high"], "low": b["low"], "close": b["close"], "volume": b["volume"]}
            continue
        days[b["date"]] = {**d, "high": max(d["high"], b["high"]), "low": min(d["low"], b["low"]),
                           "close": b["close"], "volume": d["volume"] + b["volume"]}
    return [days[k] for k in sorted(days)]


def candles(symbol: str, timeframe: str, start: dt.date, end: dt.date) -> list[dict]:
    """Raw candle rows (time in UTC) for exchange trading days start..end, both included."""
    params = {"market": MARKET, "symbol": symbol, "timeframe": timeframe,
              "from": start.isoformat(), "to": end.isoformat(), "format": "csv", "adjusted": 1}
    try:
        ctype, raw = _get("export", params)
    except LSEError as e:
        if e.code == "data-unavailable":
            return []
        raise
    if "csv" not in ctype and not raw.lstrip().startswith(b'"time"'):
        raise LSEError("LSE answered %s instead of CSV" % (ctype or "nothing"))
    return _csv_rows(raw)
