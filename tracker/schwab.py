"""Live option chains from your Schwab account (Trader API, Market Data only). Read-only: nothing here can trade.

Schwab signs you in through its own web page (OAuth). The sign-in lasts 7 days; after that
`python3 track.py schwab login` is needed again, and until then the flow tracker falls back to Yahoo.
The app key and secret live in ~/.config/trader-tracker/schwab.json and the sign-in tokens in
schwab_token.json beside it, both readable only by you.

chain() answers in the same shape as tracker/optchain.py, so tracker/flow.py reads either source.
"""

from __future__ import annotations

import base64
import datetime as dt
import http.client
import json
import os
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from zoneinfo import ZoneInfo

from tracker import secure
from tracker.bars import SYMBOL_RE
from tracker.optchain import ChainError

CONFIG_DIR = Path.home() / ".config" / "trader-tracker"
APP_FILE = CONFIG_DIR / "schwab.json"
TOKEN_FILE = CONFIG_DIR / "schwab_token.json"
KEYCHAIN_APP = "schwab_app"         # Keychain names (service trader-tracker) for the app key and the sign-in
KEYCHAIN_TOKEN = "schwab_token"
AUTH_URL = "https://api.schwabapi.com/v1/oauth/authorize"
TOKEN_URL = "https://api.schwabapi.com/v1/oauth/token"
CHAINS_URL = "https://api.schwabapi.com/marketdata/v1/chains"
DEFAULT_CALLBACK = "https://127.0.0.1"
REFRESH_LIFE_S = 7 * 86400          # Schwab's rule: sign in again every 7 days
ACCESS_MARGIN_S = 60                # renew the 30-minute access token a minute early
EXPIRATIONS_TTL_S = 6 * 3600
TIMEOUT_S = 20
MAX_EXPIRATIONS = 12

_lock = threading.Lock()
_expirations: dict = {}             # symbol -> (fetched_at, [date strings])


class SchwabError(ChainError):
    """Schwab couldn't answer (network, bad symbol, their side)."""


class SignInNeeded(SchwabError):
    """No app key yet, never signed in, or the 7-day sign-in ran out."""


# ---------------------------------------------------------------- private files

def _read(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _write_private(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        json.dump(doc, fh)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


# The app key, secret and sign-in tokens live in the macOS Keychain. Where there is no Keychain (not a Mac, or
# under the tests) they fall back to the private files above. A file left from an older version moves into the
# Keychain the first time it is read, and stays behind renamed .bak (mode 600) until you delete it.

def _load(name: str, path: Path) -> dict:
    raw = secure.keychain_get(name)
    if raw:
        try:
            doc = json.loads(base64.b64decode(raw.encode()).decode())
        except ValueError:
            doc = None
        if isinstance(doc, dict):
            return doc
    doc = _read(path)
    if doc and path.exists() and _keychain_save(name, doc):
        _retire(path)
    return doc


def _save(name: str, path: Path, doc: dict) -> str:
    """Where it went: "the macOS Keychain" or the private file's path."""
    if _keychain_save(name, doc):
        if path.exists():
            _retire(path)
        return "the macOS Keychain"
    _write_private(path, doc)
    return str(path)


def _keychain_save(name: str, doc: dict) -> bool:
    return secure.keychain_set(name, base64.b64encode(json.dumps(doc).encode()).decode())


def _retire(path: Path) -> None:
    bak = path.with_name(path.name + ".bak")
    os.replace(path, bak)
    os.chmod(bak, stat.S_IRUSR | stat.S_IWUSR)


def save_app(app_key: str, app_secret: str, callback: str = DEFAULT_CALLBACK) -> str:
    """Saves the app key and secret; returns where they went (the Keychain, or the private file without one)."""
    key, secret, callback = app_key.strip(), app_secret.strip(), callback.strip() or DEFAULT_CALLBACK
    if not key or not secret or any(c.isspace() for c in key + secret):
        raise ValueError("that doesn't look like an app key and secret")
    if not callback.startswith("https://"):
        raise ValueError("the callback URL must start with https://")
    return _save(KEYCHAIN_APP, APP_FILE, {"app_key": key, "app_secret": secret, "callback": callback})


def _app() -> dict:
    app = _load(KEYCHAIN_APP, APP_FILE)
    if not app.get("app_key") or not app.get("app_secret"):
        raise SignInNeeded("Schwab isn't set up yet. Run: python3 track.py schwab setup")
    return app


def status(now: Optional[float] = None) -> dict:
    """{"state": "off" | "login" | "expired" | "ok", "days_left"}: off = no app key saved."""
    now = time.time() if now is None else now
    if not _load(KEYCHAIN_APP, APP_FILE).get("app_key"):
        return {"state": "off", "days_left": 0}
    token = _load(KEYCHAIN_TOKEN, TOKEN_FILE)
    if not token.get("refresh_token"):
        return {"state": "login", "days_left": 0}
    left = float(token.get("refresh_expires") or 0) - now
    if left <= 0:
        return {"state": "expired", "days_left": 0}
    return {"state": "ok", "days_left": round(left / 86400, 1)}


def live() -> bool:
    return status()["state"] == "ok"


# ---------------------------------------------------------------- HTTP

def _http(req: urllib.request.Request) -> tuple[int, bytes]:
    from tracker import safeurl
    safeurl.check(req.full_url)
    try:
        with safeurl.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        raise SchwabError("could not reach Schwab: %s" % e)


Http = Callable[[urllib.request.Request], "tuple[int, bytes]"]


def _json(body: bytes) -> dict:
    try:
        doc = json.loads(body)
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


# ---------------------------------------------------------------- sign-in

def login_url() -> str:
    app = _app()
    return AUTH_URL + "?" + urllib.parse.urlencode({"client_id": app["app_key"], "redirect_uri": app["callback"]})


def _token_request(form: dict, http: Http, now: float) -> dict:
    app = _app()
    basic = base64.b64encode(("%s:%s" % (app["app_key"], app["app_secret"])).encode()).decode()
    req = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Authorization": "Basic " + basic,
                                          "Content-Type": "application/x-www-form-urlencoded"})
    code, body = http(req)
    doc = _json(body)
    if code != 200 or not doc.get("access_token"):
        # never echo Schwab's body: it can carry token fragments
        raise SignInNeeded("Schwab refused the sign-in (status %d). Run: python3 track.py schwab login" % code)
    return {"access_token": doc["access_token"], "access_expires": now + float(doc.get("expires_in") or 1800),
            "refresh_token": doc.get("refresh_token")}


def finish_login(pasted: str, http: Http = _http, now: Optional[float] = None) -> dict:
    """Trade the address Schwab sent the browser to (it holds a one-time code) for a 7-day sign-in."""
    now = time.time() if now is None else now
    app = _app()
    query = urllib.parse.parse_qs(urllib.parse.urlparse(pasted.strip()).query)
    code = (query.get("code") or [""])[0]
    if not code:
        raise ValueError("that address has no sign-in code in it; copy the whole address bar after Schwab redirects you")
    token = _token_request({"grant_type": "authorization_code", "code": code, "redirect_uri": app["callback"]}, http, now)
    if not token["refresh_token"]:
        raise SignInNeeded("Schwab sent no sign-in token; try the login again")
    _save(KEYCHAIN_TOKEN, TOKEN_FILE, {**token, "refresh_expires": now + REFRESH_LIFE_S})
    return status(now)


def access_token(http: Http = _http, now: Optional[float] = None) -> str:
    """A working 30-minute token, renewed from the 7-day one when it's about to run out."""
    now = time.time() if now is None else now
    with _lock:
        token = _load(KEYCHAIN_TOKEN, TOKEN_FILE)
        if not token.get("refresh_token") or float(token.get("refresh_expires") or 0) <= now:
            raise SignInNeeded("Schwab sign-in has run out. Run: python3 track.py schwab login")
        if token.get("access_token") and float(token.get("access_expires") or 0) - ACCESS_MARGIN_S > now:
            return token["access_token"]
        fresh = _token_request({"grant_type": "refresh_token", "refresh_token": token["refresh_token"]}, http, now)
        _save(KEYCHAIN_TOKEN, TOKEN_FILE, {**token, **fresh, "refresh_token": fresh["refresh_token"] or token["refresh_token"]})
        return fresh["access_token"]


# ---------------------------------------------------------------- option chains

def _get(params: dict, http: Http, now: float) -> dict:
    req = urllib.request.Request(CHAINS_URL + "?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": "Bearer " + access_token(http, now), "Accept": "application/json"})
    code, body = http(req)
    if code == 401:
        raise SignInNeeded("Schwab turned the sign-in down. Run: python3 track.py schwab login")
    doc = _json(body)
    if code != 200 or str(doc.get("status", "SUCCESS")).upper() != "SUCCESS":
        raise SchwabError("Schwab answered %d for %s options" % (code, params.get("symbol")))
    return doc


def _unix(date: str) -> int:
    """Midnight UTC of an expiration date: the same number Yahoo uses, so both sources share files."""
    return int(dt.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())


def _dates(doc: dict) -> list[str]:
    keys = set()
    for name in ("callExpDateMap", "putExpDateMap"):
        section = doc.get(name)
        keys |= {str(k).split(":", 1)[0] for k in section} if isinstance(section, dict) else set()
    return sorted(keys)


def expirations(symbol: str, http: Http = _http, now: Optional[float] = None) -> list[str]:
    """Upcoming expiration dates ("2026-11-13"), nearest first; remembered for a few hours."""
    now = time.time() if now is None else now
    hit = _expirations.get(symbol)
    if hit and now - hit[0] < EXPIRATIONS_TTL_S:
        return hit[1]
    dates = _dates(_get({"symbol": symbol, "contractType": "CALL", "strikeCount": 1}, http, now))
    if not dates:
        raise SchwabError("Schwab has no options for %s" % symbol)
    _expirations[symbol] = (now, dates)
    return dates


def _rows(section: object, date: str) -> list[dict]:
    rows = []
    if not isinstance(section, dict):
        return rows
    for exp_key, strikes in section.items():
        if str(exp_key).split(":", 1)[0] != date or not isinstance(strikes, dict):
            continue
        for contracts in strikes.values():
            c = contracts[0] if isinstance(contracts, list) and contracts and isinstance(contracts[0], dict) else None
            if not c or c.get("nonStandard"):
                continue
            rows.append({"strike": c.get("strikePrice"), "lastPrice": c.get("last"), "bid": c.get("bid"),
                         "ask": c.get("ask"), "volume": c.get("totalVolume"),
                         "lastTradeDate": int((c.get("tradeTimeInLong") or 0) / 1000)})
    return rows


def chain(symbol: str, expiry: Optional[int] = None, http: Http = _http, now: Optional[float] = None) -> dict:
    """One expiration's calls and puts in optchain's shape, plus "source": "schwab".
    expiry (unix, as Yahoo numbers them) None means the nearest expiration from today on."""
    now = time.time() if now is None else now
    if not SYMBOL_RE.fullmatch(symbol):
        raise SchwabError("bad ticker %r" % symbol)
    dates = expirations(symbol, http, now)
    today = dt.datetime.fromtimestamp(now, ZoneInfo("America/New_York")).date().isoformat()
    ahead = [d for d in dates if d >= today] or dates
    wanted = next((d for d in ahead if _unix(d) == expiry), ahead[0])
    doc = _get({"symbol": symbol, "contractType": "ALL", "includeUnderlyingQuote": "true",
                "fromDate": wanted, "toDate": wanted}, http, now)
    under = doc.get("underlying") if isinstance(doc.get("underlying"), dict) else {}
    spot = under.get("last") or doc.get("underlyingPrice")
    return {"source": "schwab", "expiry": _unix(wanted), "expirations": [_unix(d) for d in ahead[:MAX_EXPIRATIONS]],
            "quote": {"regularMarketPrice": spot}, "calls": _rows(doc.get("callExpDateMap"), wanted),
            "puts": _rows(doc.get("putExpDateMap"), wanted)}
