"""Shadow plays: what the finder's filters cost, and a random baseline to beat.

Blocked bursts are tracked like plays but never shown as plays or alerted:
- shadow: a burst a filter blocked. Every reason that would have blocked it is kept (`reasons`), so a filter's
  cost can be read on the bursts it ALONE blocked. Pick rule (fixed, so it can't be tuned after the fact): the
  first PER_REASON blocked bursts per reason per day, one per contract per day, at most the daily cap.
- baseline: each time a play posts, the at-the-money call and put of the same ticker and expiry at that minute.
  If the finder adds nothing, posted plays should do no better than these.

Each record stores how far out of the money it was (`otm_pct`), because at-the-money contracts move less in %
than the cheaper ones the finder tends to post. Files: trader/shadows/<day>.json (plays.json is left alone).
Prices: the bid-ask midpoint once a minute inside the session, from chains the play pass already read plus at most
MAX_NEW_CHAINS more per pass. Records are priced until expiry or TRACK_DAYS calendar days, whichever comes first.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import secrets
import threading
from pathlib import Path
from typing import Callable, Optional

from tracker import events, plays, skills

log = logging.getLogger(__name__)

PER_REASON = 20          # blocked bursts kept per reason per day
MAX_PER_DAY = 150        # all shadows and baseline records on one day (setting: shadow_max_per_day)
MAX_NEW_CHAINS = 10      # chain reads per pass beyond the ones the play pass already made
TRACK_DAYS = 7           # calendar days a record is priced (swings beyond this stop)
KEEP_DAYS = 45
PICK_RULE = "first %d blocked bursts per reason per day, one per contract" % PER_REASON
_lock = threading.Lock()

# (key, label, how the finder words it): the order is the order the finder checks them
REASONS = (
    ("straddle", "Paired call + put", re.compile(r"^paired call \+ put")),
    ("chart", "Chart read", re.compile(r"^chart ")),
    ("market", "Market read", re.compile(r"^market ")),
    ("strength", "Strength vs SPY", re.compile(r"^strength ")),
    ("news", "News window", re.compile(r"^news window")),
    ("reach", "Beyond the expected move", re.compile(r"^strike beyond")),
    ("gamma_late", "SPY positive gamma late", re.compile(r"^SPY positive gamma")),
    ("wall", "Wall in the way", re.compile(r"wall \$[\d.]+ in the way")),
    ("rvol", "Quiet stock", re.compile(r"^quiet stock")),
    ("chase", "Already past the range", re.compile(r"^stock already")),
    ("late", "No same-day plays after 3:15", re.compile(r"^no new same-day plays")),
    ("lunch", "Lunch: Prime only", re.compile(r"^lunch hours")),
)
LABELS = {k: label for k, label, _ in REASONS}


def reason_key(why: Optional[str]) -> Optional[str]:
    """The filter behind a block message; None for blocks that aren't filters (bad quote, time window, repeats)."""
    for key, _, rx in REASONS:
        if why and rx.search(why):
            return key
    return None


def otm_pct(kind: str, strike: float, spot: Optional[float]) -> Optional[float]:
    """How far out of the money, in % of the stock price (negative = in the money)."""
    if not spot:
        return None
    return round(((strike / spot - 1) if kind == "call" else (1 - strike / spot)) * 100, 2)


# ---------------------------------------------------------------- storage

def folder() -> Path:
    return skills.TRADER / "shadows"


def _file(day: str) -> Path:
    dt.date.fromisoformat(day)          # refuse anything that isn't a date
    return folder() / ("%s.json" % day)


def load(day: str) -> list[dict]:
    try:
        data = json.loads(_file(day).read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        log.warning("shadows: %s unreadable: %r", day, e)
        return []
    return [x for x in data if isinstance(x, dict) and x.get("id")] if isinstance(data, list) else []


def save(day: str, items: list[dict]) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    skills.write_json(_file(day), items)


def prune(today: dt.date) -> int:
    if not folder().exists():
        return 0
    cut = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    gone = 0
    for f in folder().glob("*.json"):
        if f.stem < cut:
            f.unlink(missing_ok=True)
            gone += 1
    return gone


# ---------------------------------------------------------------- adding

def _cap(cfg: Optional[dict]) -> int:
    try:
        return max(0, int((cfg or {}).get("shadow_max_per_day", MAX_PER_DAY)))
    except (TypeError, ValueError):
        return MAX_PER_DAY


def wants(day: str, reason: str, contract: str, cfg: Optional[dict] = None) -> bool:
    """Is there room for one more shadow blocked by `reason` on this contract today? Cheap: one file read."""
    items = load(day)
    if len(items) >= _cap(cfg) or any(x.get("contract") == contract for x in items):
        return False
    return sum(1 for x in items if x.get("blocked_by") == reason) < PER_REASON


def _record(sym: str, kind: str, strike: float, expiry: str, entry: float, now: dt.datetime, contract: str,
            spot: Optional[float], **extra) -> dict:
    ts = now.timestamp()
    return {"id": secrets.token_hex(4), "symbol": sym, "kind": kind, "strike": float(strike), "expiry": expiry,
            "contract": contract, "alert_at": now.isoformat(timespec="seconds"), "alert_ts": ts,
            "date": now.date().isoformat(), "entry": round(float(entry), 4), "path": [[round(ts), round(float(entry), 4)]],
            "spot": spot, "otm_pct": otm_pct(kind, strike, spot), "status": "open", **extra}


def add_blocked(sym: str, expiry: str, b: dict, row: Optional[dict], spot: Optional[float], now: dt.datetime,
                reasons: list[str], cfg: Optional[dict] = None) -> Optional[dict]:
    """A shadow for a blocked burst. reasons: every block message that applied, the first being the one that
    stopped it. Returns the record, or None when there's no room, no price, or no filter among the reasons."""
    keys = list(dict.fromkeys(k for k in (reason_key(r) for r in reasons) if k))
    px = plays.mid(row) if row else None
    if not keys or not px:
        return None
    contract = (row or {}).get("contractSymbol") or plays.occ(sym, expiry, b["kind"], b["strike"])
    day = now.date().isoformat()
    with _lock:
        if not wants(day, keys[0], contract, cfg):
            return None
        rec = _record(sym, b["kind"], b["strike"], expiry, px, now, contract, spot, shadow=True,
                      blocked_by=keys[0], reasons=keys, why=[str(r)[:120] for r in reasons][:12],
                      premium=round(float(b.get("premium") or 0)), side=b.get("side"), pick=PICK_RULE)
        save(day, load(day) + [rec])
    return rec


def atm_rows(ch: dict, spot: Optional[float]) -> dict:
    """{"call": row, "put": row}: the priced strike nearest the stock on each side of the chain."""
    out = {}
    if not spot:
        return out
    for kind, key in (("call", "calls"), ("put", "puts")):
        rows = [r for r in ch.get(key) or [] if r.get("strike") and plays.mid(r)]
        if rows:
            out[kind] = min(rows, key=lambda r: (abs(float(r["strike"]) - spot), float(r["strike"])))
    return out


def add_baseline(play: dict, ch: dict, spot: Optional[float], now: dt.datetime, cfg: Optional[dict] = None) -> list[dict]:
    """The at-the-money call and put on the same ticker and expiry as a play that just posted."""
    day, made = now.date().isoformat(), []
    with _lock:
        items = load(day)
        for kind, row in atm_rows(ch, spot).items():
            contract = row.get("contractSymbol") or plays.occ(play["symbol"], play["expiry"], kind, row["strike"])
            if len(items) >= _cap(cfg) or any(x.get("contract") == contract and x.get("baseline") for x in items):
                continue
            rec = _record(play["symbol"], kind, float(row["strike"]), play["expiry"], plays.mid(row), now, contract,
                          spot, baseline=True, of_play=play.get("id"))
            items = items + [rec]
            made.append(rec)
        if made:
            save(day, items)
    return made


# ---------------------------------------------------------------- pricing

def _alive(x: dict, today: dt.date) -> bool:
    return x.get("status") == "open" and x["expiry"] >= today.isoformat()


def track(now: dt.datetime, chain_for: Callable, have: Optional[dict] = None) -> int:
    """One pass: a midpoint for every open record of the last TRACK_DAYS days. have: {(symbol, expiry_ts): chain}
    already read this minute by the play pass. Returns how many records got a price."""
    if not events.tradable(now):
        return 0
    have = dict(have or {})
    days = [(now.date() - dt.timedelta(days=k)).isoformat() for k in range(TRACK_DAYS)]
    with _lock:
        loaded = {d: load(d) for d in days}
    groups = sorted({(x["symbol"], x["expiry"]) for d in days for x in loaded[d] if _alive(x, now.date())})
    prices, fetched = {}, 0
    for sym, expiry in groups:
        key = (sym, plays.expiry_ts(expiry))
        if key not in have:
            if fetched >= MAX_NEW_CHAINS:
                continue
            fetched += 1
            try:
                have[key] = chain_for(sym, key[1])
            except Exception as e:  # noqa: BLE001 - try again next minute
                log.warning("shadows: pricing %s %s: %r", sym, expiry, e)
                continue
        for d in days:
            for x in loaded[d]:
                if (x["symbol"], x["expiry"]) == (sym, expiry) and _alive(x, now.date()):
                    row = plays.chain_row(have[key], x["kind"], x["strike"])
                    px = plays.mid(row) if row else None
                    if px:
                        prices[x["id"]] = px
    ts = now.timestamp()
    with _lock:      # re-read: a record may have been added while chains were loading
        for d in days:
            items = load(d)
            if not items:
                continue
            out = [_finish(plays.with_price(x, ts, prices[x["id"]]) if x["id"] in prices else x, now.date())
                   for x in items]
            if out != items:
                save(d, out)
    return len(prices)


def _finish(x: dict, today: dt.date) -> dict:
    return {**x, "status": "expired"} if x.get("status") == "open" and x["expiry"] < today.isoformat() else x


def recent(today: dt.date, days: int = KEEP_DAYS) -> list[dict]:
    """Every record kept, newest day last."""
    out = []
    for k in range(days, -1, -1):
        out += load((today - dt.timedelta(days=k)).isoformat())
    return out
