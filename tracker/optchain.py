"""Option chains from Yahoo's free endpoint (delayed, unofficial). Read-only: nothing here can trade.

Yahoo wants a session cookie plus a "crumb" token for options; both are anonymous and fetched fresh
per run. Chains are cached for CHAIN_TTL_S so the app's refreshes don't hammer Yahoo.
"""

from __future__ import annotations

import http.client
import http.cookiejar
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

from tracker import netguard, safeurl
from tracker.bars import SYMBOL_RE, yahoo_symbol
from tracker.skills import TRADER, read_json, write_json

CHAIN_URL = "https://query2.finance.yahoo.com/v7/finance/options/%s?crumb=%s%s"
COOKIE_URL = "https://fc.yahoo.com"
CRUMB_URL = "https://query2.finance.yahoo.com/v1/test/getcrumb"
HEADERS = {"User-Agent": "Mozilla/5.0 (trader-tracker)"}
CHAIN_TTL_S = 60
TIMEOUT_S = 20


class ChainError(RuntimeError):
    pass


class _Session:
    def __init__(self) -> None:
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.crumb = ""

    def get(self, url: str) -> bytes:
        req = urllib.request.Request(safeurl.check(url), headers=HEADERS)
        with self.opener.open(req, timeout=TIMEOUT_S) as resp:
            return resp.read()

    def start(self) -> None:
        try:
            self.get(COOKIE_URL)
        except urllib.error.HTTPError:
            pass  # fc.yahoo.com answers 404 but still sets the cookie
        self.crumb = self.get(CRUMB_URL).decode().strip()
        if not self.crumb or "<" in self.crumb:
            raise ChainError("Yahoo didn't hand out an options session; try again in a minute")


_SESSION: Optional[_Session] = None
_SESSION_LOCK = threading.Lock()   # the app and the flow collector share one Yahoo session


def _fetch(symbol: str, expiry: Optional[int]) -> dict:
    with _SESSION_LOCK:
        return _fetch_locked(symbol, expiry)


def _fetch_locked(symbol: str, expiry: Optional[int]) -> dict:
    global _SESSION
    try:
        netguard.check(symbol + " options")
    except netguard.Cooling as e:
        raise ChainError(str(e))
    try:
        if _SESSION is None:
            _SESSION = _Session()
            _SESSION.start()
        url = CHAIN_URL % (urllib.parse.quote(yahoo_symbol(symbol)), _SESSION.crumb, "&date=%d" % expiry if expiry else "")
        doc = json.loads(_SESSION.get(url))
    except urllib.error.HTTPError as e:
        _SESSION = None
        if e.code in netguard.PUSHBACK_CODES:
            netguard.pushed_back(e.code)
        raise ChainError("Yahoo answered %s for %s options" % (e.code, symbol))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        _SESSION = None
        raise ChainError("could not read %s options from Yahoo: %s" % (symbol, e))
    netguard.ok()
    if not isinstance(doc, dict):
        raise ChainError("Yahoo sent something unexpected for %s options" % symbol)
    result = ((doc.get("optionChain") or {}).get("result") or [None])[0]
    if not result:
        raise ChainError("Yahoo has no options for %s" % symbol)
    return result


def chain(symbol: str, expiry: Optional[int] = None, max_age_s: int = CHAIN_TTL_S) -> dict:
    """{"expirations": [unix], "quote": {...}, "expiry": unix, "calls": [...], "puts": [...]}.
    expiry=None gives the nearest expiration (and the list of all of them).
    max_age_s: how old a cached chain may be before Yahoo is asked again."""
    if not SYMBOL_RE.fullmatch(symbol):
        raise ChainError("bad ticker %r" % symbol)
    path = TRADER / "cache" / ("%s-opt-%s.json" % (symbol, expiry or "next"))
    hit = read_json(path) or {}
    if time.time() - hit.get("at", 0) < max_age_s:
        return hit["chain"]
    res = _fetch(symbol, expiry)
    opts = (res.get("options") or [{}])[0]
    out = {"expirations": res.get("expirationDates") or [], "quote": res.get("quote") or {},
           "expiry": opts.get("expirationDate"), "calls": opts.get("calls") or [], "puts": opts.get("puts") or []}
    write_json(path, {"at": time.time(), "chain": out})
    return out
