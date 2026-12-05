"""Builds trader/dashboard.html from the files the 11 skills write. Static, local, no network."""

from __future__ import annotations

import datetime as dt
import re
from html import escape
from pathlib import Path
from typing import Any, Optional

from tracker import clock, follows, journal
from tracker.skills import TRADER, read_json, read_jsonl

OUT = TRADER / "dashboard.html"
REFRESH_S = 60
MAX_NEWS = 12
MAX_FILINGS = 8
FRESH_SIGNAL_MIN = 15  # a breakout older than this is a late entry


def e(v: Any) -> str:
    return escape("" if v is None else str(v))


def money(v: Optional[float]) -> str:
    return "" if v is None else ("-$%.2f" % -v if v < 0 else "$%.2f" % v)


def pct(v: Optional[float], digits: int = 1) -> str:
    return "" if v is None else ("%." + str(digits) + "f%%") % v


def card(title: str, body: str, source: str = "", wide: bool = False) -> str:
    cls = "card wide" if wide else "card"
    src = '<span class="src">%s</span>' % e(source) if source else ""
    return '<section class="%s"><h2>%s %s</h2>%s</section>' % (cls, e(title), src, body)


def table(head: list[str], rows: list[list[str]], empty: str) -> str:
    if not rows:
        return '<p class="muted">%s</p>' % e(empty)
    th = "".join("<th>%s</th>" % e(h) for h in head)
    tr = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return '<div class="scroll"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (th, tr)


def meter(label: str, used: float, limit: float, fmt: str = "%g") -> str:
    share = 0 if not limit else min(1.0, used / limit)
    tone = "bad" if share >= 1 else "warn" if share >= 0.67 else "ok"
    return ('<div class="meter"><div class="mlabel"><span>%s</span><b>%s / %s</b></div>'
            '<div class="track"><div class="fill %s" style="width:%.0f%%"></div></div></div>'
            % (e(label), fmt % used, fmt % limit, tone, share * 100))


# ---------------------------------------------------------------- sections

def section_today(now: dt.datetime, cfg: dict) -> str:
    state, sentence = clock.window_state(now, cfg)
    orders = (read_json(TRADER / "state" / "broker.json") or {}).get("orders", [])
    today = now.date().isoformat()
    placed = [o for o in orders if o.get("date") == today and o.get("status") == "placed" and o.get("kind") == "entry"]
    loss = sum(o.get("max_loss") or 0 for o in placed)
    body = '<p class="window %s">%s</p>' % (e(state), e(sentence))
    body += meter("Trades today", len(placed), cfg["max_trades_per_day"])
    body += meter("Daily loss at risk ($)", round(loss, 2), cfg["max_daily_loss_usd"], "%.0f")
    body += ('<ul class="rules"><li>Max loss a trade <b>%s</b></li><li>No entries before <b>%s</b> or after <b>%s</b></li>'
             '<li>Flat by <b>%s</b>, no overnight holds</li><li>Reward:risk at least <b>%s</b></li>'
             '<li>Account <b>%s</b>, budget %s</li></ul>'
             % (money(cfg["max_loss_per_trade_usd"]), e(cfg["no_entries_before"]), e(cfg["no_entries_after"]),
                e(cfg["flat_by"]), e(cfg["min_reward_risk"]), "paper (per config, not verified)" if cfg.get("paper", True) else "LIVE",
                money(cfg["budget"])))
    return card("Today", body, "trader-risk limits")


def section_plan(now: dt.datetime) -> str:
    plan = read_json(TRADER / "plan.json")
    if not plan:
        return card("Trade plan", '<p class="muted">No plan yet. Run <code>track.py plan SYMBOL</code> once a chart triggers.</p>', "trader-exit")
    stale = plan.get("date") != now.date().isoformat()
    body = '<p class="big">%s <span class="muted">%s%s</span></p>' % (
        e(plan["symbol"]), e(plan["date"]), " (old plan)" if stale else "")
    body += table(["", "price", "rule"], [
        ["Entry", money(plan["entry"]), e(plan.get("entry_time"))],
        ["Stop", money(plan["stop"]), e(plan.get("stop_label"))],
        ["Target", money(plan["target"]), e(plan.get("target_label"))],
        ["Risk a share", money(plan["risk_per_share"]), "reward:risk %s" % e(plan.get("reward_risk"))],
    ], "")
    body += section_timemachine(plan)
    return card("Trade plan", body, "trader-exit + trader-timemachine")


def section_timemachine(plan: dict) -> str:
    tm = read_json(TRADER / "timemachine.json") or {}
    mc = tm.get("mc") or {}
    tm_plan = tm.get("plan") or {}
    if not mc or tm_plan.get("symbol") != plan.get("symbol") or tm_plan.get("entry") != plan.get("entry"):
        return '<p class="muted">Time machine not run on this plan.</p>'
    parts = [("target first", mc["p_target"], "ok"), ("stop first", mc["p_stop"], "bad"), ("neither", mc["p_neither"], "mid")]
    bar = "".join('<div class="seg %s" style="width:%.1f%%" title="%s %.1f%%"></div>' % (c, p * 100, e(n), p * 100)
                  for n, p, c in parts)
    legend = " · ".join("%s %.1f%%" % (n, p * 100) for n, p, _ in parts)
    hist = tm.get("history") or {}
    return ('<div class="odds">%s</div><p class="small">%s · avg %+.2fR · seed %s</p>'
            '<p class="small">History: fired %s of %s sessions: %s target, %s stop, avg %+.2fR.</p>'
            '<p class="verdict">%s</p>'
            % (bar, e(legend), mc.get("avg_R") or 0, e(mc.get("seed")), e(hist.get("triggered")),
               e(hist.get("sessions")), e(hist.get("target")), e(hist.get("stop")), hist.get("avg_R") or 0,
               e(tm.get("verdict"))))


def section_orders(now: dt.datetime) -> str:
    orders = (read_json(TRADER / "orders.json") or {}).get("orders", [])
    risk = read_json(TRADER / "state" / "risk.json") or {}
    verdicts = {r["index"]: r for r in risk.get("results", [])} if risk.get("date") == now.date().isoformat() else {}
    rows = []
    for n, o in enumerate(orders, 1):
        v = verdicts.get(n, {})
        verdict = v.get("verdict", "not checked")
        tone = "ok" if verdict == "PASS" else "bad" if verdict == "BLOCK" else "muted"
        rows.append(["%s %s %s" % (e(o["side"]).upper(), e(o.get("qty") or o.get("notional")), e(o["symbol"])),
                     money(float(o["stop_loss_stop_price"])) if o.get("stop_loss_stop_price") else "",
                     money(float(o["take_profit_limit_price"])) if o.get("take_profit_limit_price") else "",
                     money(v.get("max_loss")), '<span class="%s">%s</span>' % (tone, e(verdict)),
                     e("; ".join(v.get("reasons", [])))])
    body = table(["order", "stop", "target", "max loss", "risk", "why blocked"], rows, "No proposed order.")
    body += '<p class="small">Placing is never automatic: say "place order 1" in Claude. trader-broker asks your yes, then Allow once.</p>'
    return card("Order ticket", body, "trader-budget + trader-risk + trader-broker")


OPTION_RE = re.compile(r"^([A-Z]{1,5})(\d{2})(\d{2})(\d{2})([CP])(\d{8})$")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def plain_symbol(symbol: str) -> tuple[str, str]:
    """(group, readable name): STX261030C00750000 -> ("STX", "STX $750 call, expires Oct 30")."""
    m = OPTION_RE.match(symbol or "")
    if not m:
        return symbol, "%s stock" % symbol
    under, _yy, mm, dd, cp, strike = m.groups()
    k = int(strike) / 1000
    return under, "%s $%s %s, expires %s %d" % (under, ("%g" % k), "call" if cp == "C" else "put", MONTHS[int(mm) - 1], int(dd))


def alert_sentence(r: dict, name: str) -> str:
    t, price = r["type"], r.get("price")
    if t in ("above", "target"):
        return "%s is at <b>%s or higher</b>" % (e(name), money(price))
    if t in ("below", "stop"):
        return "%s is at <b>%s or lower</b>" % (e(name), money(price))
    if t == "pct_move":
        return "%s moves <b>%s%%</b> or more from yesterday's close" % (e(name), e("%g" % r["pct"]))
    if t == "opening_bell":
        return "the market opens (9:30 AM New York)"
    if t == "time":
        return "it is <b>%s</b> New York time" % e(r.get("at"))
    return e(t)


def _rang_today(rung_at: Optional[str], today: str) -> bool:
    """Alert state is stored in UTC; anything rung in the last 24 hours of today's session counts."""
    if not rung_at:
        return False
    t = dt.datetime.fromisoformat(str(rung_at).replace("Z", "+00:00"))
    return t.astimezone(clock.NY).date().isoformat() == today


def section_actions(now: dt.datetime) -> str:
    """One place for 'what do I do now': sell signals first, then buy signals, then what is being watched."""
    today = now.date().isoformat()
    rules = (read_json(TRADER / "alerts.json") or {}).get("rules", [])
    rung = (read_json(TRADER / "state" / "alerts.json") or {}).get("rung", {})
    sells = []
    for r in rules:
        if r["type"] in ("opening_bell", "pct_move") or not _rang_today(rung.get(r["id"]), today):
            continue
        _, name = plain_symbol(r.get("symbol") or "")
        text = r.get("label") if r["type"] == "time" else r.get("note")
        sells.append("<li><b>%s</b> %s</li>" % (e(name if r.get("symbol") else "Reminder"), e(text or alert_sentence(r, name))))
    buys = []
    risk = read_json(TRADER / "state" / "risk.json") or {}
    if risk.get("date") == today:
        for v in risk.get("results", []):
            if v.get("verdict") == "PASS" and v.get("kind") == "entry":
                buys.append("<li><b>%s</b>: buy %s passed all your rules (max loss %s). Step 5: Robinhood steps, or say "
                            "\"place order 1\" for Alpaca.</li>" % (e(v["symbol"]), e(v.get("amount")), money(v.get("max_loss"))))
    sig = read_json(TRADER / "signals.json") or {}
    sig_today = sig.get("date") == today
    entries = sig.get("entries", []) if sig_today else []
    planned = {(read_json(TRADER / "plan.json") or {}).get("symbol")} if risk.get("date") == today else set()
    now_min = now.hour * 60 + now.minute
    fresh = []
    for x in entries:
        if x["status"] != "triggered" or x["symbol"] in planned:
            continue
        age = now_min - (journal.parse_hhmm(x.get("time")) or now_min)
        fresh.append((age, x))
    for age, x in sorted(fresh, key=lambda p: p[0]):
        if age <= FRESH_SIGNAL_MIN:
            buys.append("<li><b>%s</b> broke out at %s, %s (%d min ago). Possible buy: press <b>Plan it</b> (step 4) to check it "
                        "against your rules and the chase limit first.</li>" % (e(x["symbol"]), e(x.get("time")), money(x.get("price")), age))
        else:
            buys.append('<li class="muted"><b>%s</b> broke out at %s, %s: <b>%d min ago, late</b>. The price has likely moved on; '
                        'buying now is the chase. Skip unless Plan it says the chase check passed.</li>'
                        % (e(x["symbol"]), e(x.get("time")), money(x.get("price")), age))
    waiting = [x["symbol"] for x in entries if x["status"] == "waiting"]
    state, sentence = clock.window_state(now, read_json(TRADER / "config.json") or {})
    body = '<p class="window %s">%s</p>' % (e(state), e(sentence))
    body += '<h3 class="acct sell">Sell signals</h3>'
    body += ('<ul class="actions">%s</ul>' % "".join(sells)) if sells else '<p class="muted">None right now.</p>'
    body += '<h3 class="acct buy">Buy signals</h3>'
    if buys:
        body += '<ul class="actions">%s</ul>' % "".join(buys)
    elif state in ("open",):
        body += '<p class="muted">None right now. That is normal: most of the day is waiting for a clean breakout.</p>'
    else:
        body += '<p class="muted">None. New buy signals can only appear between your entry window times on a market day.</p>'
    if waiting:
        body += '<p class="small">Watching (no breakout yet): %s. Checked %s.</p>' % (e(", ".join(waiting)), e(sig.get("at")))
    elif not sig_today:
        body += '<p class="small">The focus list hasn\'t been checked today. During the market, turn on Auto-watch or press "Check each one".</p>'
    body += ('<p class="small">A signal means a chart matched your rules, not that it will go up. '
             'Nothing is bought or sold until you do it (Robinhood) or say yes (Alpaca).</p>')
    return card("What to do now", body, "signals from your rules", wide=True)


def section_alerts(now: dt.datetime) -> str:
    rules = (read_json(TRADER / "alerts.json") or {}).get("rules", [])
    rung = (read_json(TRADER / "state" / "alerts.json") or {}).get("rung", {})
    prices = (read_json(TRADER / "prices.json") or {}).get("prices", {})
    today = now.date().isoformat()
    live = [r for r in rules if not r.get("date") or r["date"] >= today]  # yesterday's one-day alerts are done
    groups: dict = {}
    for r in live:
        sym = r.get("symbol") or ""
        group, name = plain_symbol(sym) if sym else ("Reminders", "")
        last = prices.get(sym)
        when = ("on %s" % r["date"][5:].replace("-", "/")) if r.get("date") else "any day"
        fired = rung.get(r["id"])
        status = ('<span class="bad">rang %s</span>' % e(str(fired)[:16].replace("T", " ") + " UTC")) if fired else '<span class="muted">waiting</span>'
        what = (e(r.get("label")) if r["type"] == "time" else e(r.get("note") or ""))
        groups.setdefault(group, []).append(
            "<li><div>Rings when %s, %s.%s</div><div class=\"small\">%s%s · %s</div></li>"
            % (alert_sentence(r, name), when, (" <b>%s</b>" % what) if what and r["type"] == "time" else "",
               (what + " · ") if what and r["type"] != "time" else "",
               ("last price %s" % money(last)) if last is not None else "no price yet", status))
    if not groups:
        return card("Alerts", '<p class="muted">No alerts set.</p>', "trader-alerts")
    order = sorted(groups, key=lambda g: (g == "Reminders", g))
    body = ('<p class="small">An alert is a notification: it tells you when a price or a time is reached. '
            'It never buys or sells anything. You act on it yourself (or say "place order 1" for Alpaca). '
            'Prices are free and delayed, checked when the app or auto-watch runs.</p>')
    body += "".join('<h3 class="acct">%s</h3><ul class="alerts">%s</ul>' % (e(g), "".join(groups[g])) for g in order)
    return card("Alerts: what will notify you", body, "trader-alerts", wide=True)


def section_focus() -> str:
    f = read_json(TRADER / "focus.json") or {}
    wl = read_json(TRADER / "watchlist.json") or {}
    rows = [[e(h["symbol"]), money(h.get("price")), e(", ".join(h.get("setups") or []) or h.get("why")), e(h.get("rsi"))]
            for h in f.get("hits", [])]
    note = '<p class="small">From %s scanner hits over %s scanned charts (%s). Priced so your budget buys 3+ shares. A hit matched a rule; it is not a buy.</p>' % (
        e(len(wl.get("hits", []))), e(wl.get("scanned")), e(wl.get("as_of")))
    return card("Focus list", table(["symbol", "price", "setup", "RSI"], rows, "Run track.py morning.") + note, "trader-scanner")


def section_follows() -> str:
    ideas = (read_json(TRADER / "follows.json") or {}).get("ideas", [])
    rows = [[e(i["at"][5:16].replace("T", " ")), e(i["handle"]), e(i["symbol"]), money(i.get("price_seen")),
             pct((i.get("checks") or {}).get("moved_pct"), 2), '<span class="st-%s">%s</span>' % (e(i["status"]), e(i["status"])),
             e((i.get("checks") or {}).get("reason") or i.get("note"))] for i in reversed(ideas[-15:])]
    per = "".join("<li>%s: %d ideas, %d chases, %d triggered</li>" % (e(r["handle"]), r["ideas"], r["chasing"], r["triggered"])
                  for r in follows.by_handle(ideas))
    body = table(["seen", "who", "symbol", "price then", "moved", "status", "why"], rows,
                 'No ideas yet. Log one: track.py follow add @handle TSLA "note"')
    if per:
        body += '<ul class="rules">%s</ul>' % per
    return card("Ideas from people you follow", body, "X/Twitter, typed in", wide=True)


def section_accounts() -> str:
    accs = (read_json(TRADER / "accounts.json") or {}).get("accounts", [])
    if not accs:
        return ""
    cards = read_json(TRADER / "scorecards.json") or {}
    ideas = (read_json(TRADER / "follows.json") or {}).get("ideas", [])
    body = ""
    for acc in accs:
        h = acc["handle"]
        sc = cards.get(h) or {}
        c = sc.get("card") or {}
        mine = [i for i in ideas if i["handle"].lower() == h.lower()]
        body += '<h3 class="acct"><a href="%s" target="_blank" rel="noopener">%s</a> <span class="muted">%d call(s) logged</span></h3>' % (
            e(acc["url"]), e(h), len(mine))
        if c.get("scored"):
            body += ('<div class="kpis"><div><b>%s</b><span>up after 1 day</span></div><div><b>%s</b><span>avg 5-day move</span></div>'
                     '<div><b>%s / %s</b><span>their target / stop hit first</span></div><div><b>%s</b><span>avg result when they exited</span></div></div>'
                     % (pct(c.get("up_1d_pct"), 0) or "n/a", pct(c.get("avg_5d"), 2) or "n/a", c.get("target_first", 0),
                        c.get("stop_first", 0), pct(c.get("avg_realized"), 2) or "n/a"))
            body += '<p class="small">Scored %s of %s calls, as of %s. Measured from their price; you would usually get in later.</p>' % (
                e(c.get("scored")), e(c.get("calls")), e(str(sc.get("as_of"))[:16].replace("T", " ")))
        else:
            body += '<p class="muted">No scorecard yet: paste a few posts with the time they were posted, then press Score.</p>'
        scored = {x.get("id"): x for x in sc.get("calls", [])}
        rows = []
        for i in reversed(mine[-8:]):
            x = scored.get(i["id"], i)
            rows.append([e(str(i.get("posted_at") or i["at"])[5:16].replace("T", " ")), e(i["symbol"]),
                         e((i.get("side") or "?") + (" (options)" if i.get("options") else "")),
                         money(i.get("price_posted")), money(i.get("stop")), money(i.get("target")),
                         pct(x.get("move_1d"), 2), pct(x.get("move_5d"), 2), e(x.get("first_hit") or ""),
                         money(i.get("exit_price")) if i.get("closed_at") else ""])
        body += table(["posted", "symbol", "call", "price then", "their stop", "their target", "1 day", "5 days", "hit first", "their exit"],
                      rows, "Nothing logged yet.")
    return card("Accounts you copy", body, "posts pasted from X, prices from Yahoo", wide=True)


def section_journal(cfg: dict) -> str:
    s = journal.stats((read_json(TRADER / "journal.json") or {}).get("trades", []), cfg)
    o = s["overall"]
    if not o["count"]:
        return card("Journal: your timing", '<p class="muted">No trades logged. Add past trades with track.py journal add, so this can show when you trade best.</p>', "journal", wide=True)
    top = '<p>%d trades · win %s%% · avg %sR · P&amp;L %s</p>' % (o["count"], e(o["win_rate"]), e(o["avg_R"]), money(o["pnl"]))
    peak = max([abs(b["avg_R"] or 0) for b in s["by_bucket"]] + [1])
    bars = "".join(
        '<div class="brow"><span>%s</span><div class="btrack"><div class="bar %s" style="width:%.0f%%"></div></div><b>%s</b><small>%d trades</small></div>'
        % (e(b["bucket"]), "ok" if (b["avg_R"] or 0) >= 0 else "bad", abs(b["avg_R"] or 0) / peak * 100,
           "%+.2fR" % b["avg_R"] if b["avg_R"] is not None else "", b["count"]) for b in s["by_bucket"])
    coach = "".join("<li>%s</li>" % e(line) for line in journal.coaching(s, cfg))
    recent = [[e(t["date"]), e(t["symbol"]), e(t.get("entry_time")), e(t["bucket"]), money(t["entry"]), money(t.get("exit")),
               pct(t["chase_pct"], 2), e("%+.2f" % t["R"] if t["R"] is not None else ""), money(t["pnl"])]
              for t in reversed(s["trades"][-10:])]
    body = top + '<div class="buckets">%s</div><ul class="rules">%s</ul>' % (bars, coach)
    body += table(["date", "symbol", "in at", "time bucket", "entry", "exit", "chase", "R", "P&L"], recent, "")
    return card("Journal: your timing", body, "average R by entry time", wide=True)


def section_news() -> str:
    data = read_json(TRADER / "news_latest.json") or {}
    moves = " ".join('<span class="chip %s">%s %+.2f%%</span>' % ("warn" if m.get("moving") else "", e(m["ticker"]), m["pct"])
                     for m in data.get("moves", []) if m.get("pct") is not None)
    items = sorted(data.get("items", []), key=lambda i: (not i.get("tags"), str(i.get("time"))), reverse=False)[:MAX_NEWS]
    rows = ['<li><b>%s</b> <a href="%s" target="_blank" rel="noopener">%s</a> <span class="muted">%s %s</span></li>'
            % (e(i.get("ticker")), e(i.get("link")), e(i.get("title")), e(str(i.get("time"))[:16].replace("T", " ")),
               e(",".join(i.get("tags") or []))) for i in items]
    body = ('<p>%s</p>' % moves if moves else "") + ('<ul class="news">%s</ul>' % "".join(rows) if rows else '<p class="muted">No news fetched yet.</p>')
    return card("News", body + '<p class="small">Headlines are leads, not facts. Times UTC.</p>', "trader-news", wide=True)


def section_congress() -> str:
    rows = [[e(r.get("filed")), e(r.get("name")), e(r.get("district")),
             '<a href="%s" target="_blank" rel="noopener">%s</a>' % (e(r.get("url")), e(r.get("doc_id")))]
            for r in (read_json(TRADER / "pelosi_latest.json") or [])[:MAX_FILINGS]]
    body = table(["filed", "member", "district", "report"], rows, "No filings loaded.")
    body += '<p class="small">Public STOCK Act reports, filed up to 45 days after the trade. Not a signal.</p>'
    return card("Congress trades", body, "trader-pelosi")


def section_earnings() -> str:
    rows = [[e(c["ticker"]), e(c.get("period_end")), pct(c.get("revenue_growth_yoy")), pct(c.get("eps_growth_yoy")),
             pct(c.get("gross_margin")), pct(c.get("net_margin"))]
            for c in (read_json(TRADER / "metrics.json") or {}).get("companies", [])]
    return card("Last reported quarter", table(["ticker", "quarter end", "revenue y/y", "EPS y/y", "gross", "net"], rows,
                                               "Run track.py earnings TICKER."), "trader-analyst, SEC filings")


# ---------------------------------------------------------------- page

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#16181d;--muted:#667085;--line:#e4e7ec;--ok:#12805c;--bad:#c4321f;--warn:#b26a00;--mid:#98a2b3;--accent:#2f5bea}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0e1014;--card:#171a20;--ink:#e8eaee;--muted:#98a2b3;--line:#2a2f38;--ok:#3ccf91;--bad:#ff6b57;--warn:#f5b041;--mid:#5b6472;--accent:#7a9bff}}
:root[data-theme="dark"]{--bg:#0e1014;--card:#171a20;--ink:#e8eaee;--muted:#98a2b3;--line:#2a2f38;--ok:#3ccf91;--bad:#ff6b57;--warn:#f5b041;--mid:#5b6472;--accent:#7a9bff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
header{padding:20px 16px 8px;max-width:1200px;margin:auto}header h1{margin:0;font-size:22px}header p{margin:4px 0 0;color:var(--muted)}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px;padding:12px 16px 40px;max-width:1200px;margin:auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;min-width:0}.card.wide{grid-column:1/-1}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.04em;margin:0 0 10px;display:flex;justify-content:space-between;gap:8px}
.src{font-weight:400;text-transform:none;color:var(--muted);font-size:12px}
.muted{color:var(--muted)}.small{font-size:12px;color:var(--muted)}.ok{color:var(--ok)}.bad{color:var(--bad)}
.big{font-size:22px;font-weight:600;margin:0 0 8px}code{background:var(--bg);padding:1px 5px;border-radius:4px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:5px 8px 5px 0;border-bottom:1px solid var(--line);white-space:nowrap}
th{font-size:11px;color:var(--muted);font-weight:500}td:last-child{white-space:normal}
.window{font-weight:600;padding:8px 10px;border-radius:8px;background:var(--bg)}.window.no-trade{color:var(--bad)}.window.open{color:var(--ok)}.window.closing{color:var(--warn)}
.meter{margin:10px 0}.mlabel{display:flex;justify-content:space-between;font-size:12px}.track,.btrack{height:8px;background:var(--bg);border-radius:4px;overflow:hidden;flex:1}
.fill,.bar{height:100%;border-radius:4px}.fill.ok,.bar.ok{background:var(--ok)}.fill.warn{background:var(--warn)}.fill.bad,.bar.bad{background:var(--bad)}
.rules{padding-left:18px;margin:8px 0}.odds{display:flex;height:14px;border-radius:6px;overflow:hidden;margin-top:10px}
.seg.ok{background:var(--ok)}.seg.bad{background:var(--bad)}.seg.mid{background:var(--mid)}.verdict{font-weight:600}
.brow{display:grid;grid-template-columns:150px 1fr 60px 64px;gap:8px;align-items:center;margin:4px 0;font-size:12px}
.chip{display:inline-block;padding:2px 8px;border-radius:10px;background:var(--bg);margin:2px;font-size:12px}.chip.warn{color:var(--warn);font-weight:600}
.news{padding-left:16px;margin:0}.news li{margin:4px 0}a{color:var(--accent)}
.st-chasing,.st-expired{color:var(--bad)}.st-triggered{color:var(--ok)}.st-waiting{color:var(--warn)}
.acct{font-size:15px;margin:6px 0}.actions{padding-left:18px;margin:4px 0 8px}.actions li{margin:4px 0}.acct.sell{color:var(--bad)}.acct.buy{color:var(--ok)}.alerts{list-style:none;padding:0;margin:0 0 6px}.alerts li{padding:6px 0;border-bottom:1px solid var(--line)}.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin:8px 0}
.kpis div{background:var(--bg);border-radius:8px;padding:8px 10px}.kpis b{display:block;font-size:18px}.kpis span{font-size:12px;color:var(--muted)}
footer{max-width:1200px;margin:auto;padding:0 16px 30px;color:var(--muted);font-size:12px}
@media (max-width:520px){main{grid-template-columns:1fr}.brow{grid-template-columns:110px 1fr 54px}.brow small{display:none}}
"""


def section_habits(now: dt.datetime, cfg: dict) -> str:
    """The 8 habits scorecard and today's lockout, from the journal (fills not synced yet are counted too)."""
    from tracker import habits
    hcfg = {**cfg, **(read_json(TRADER / "tracker.json") or {})}
    fresh = journal.trades_from_broker(read_json(TRADER / "state" / "broker.json") or {},
                                       read_jsonl(TRADER / "history" / "plans.jsonl"))
    raw, _ = journal.merge_trades((read_json(TRADER / "journal.json") or {}).get("trades", []), fresh)
    trades = [journal.enrich(t, cfg.get("no_entries_before")) for t in raw]
    sc = habits.scorecard(trades, hcfg)
    today = now.date().isoformat()
    lock = habits.lockout([t for t in trades if t.get("date") == today], hcfg, read_json(TRADER / "sitout.json"), today)
    icon = {"good": "&#10003;", "warn": "&#9888;", "none": "&middot;"}
    rows = "".join('<li class="hb-%s">%s <b>%s</b>: %s</li>' % (r["status"], icon[r["status"]], e(r["title"]), e(r["line"]))
                   for r in sc["rows"])
    head = ('<p class="bad"><b>LOCKED today:</b> %s</p>' % e(lock["why"]) if lock["locked"] else
            '<p>%d of 8 look good · %d loss(es) today, lockout at %d · max risk %s a trade</p>'
            % (sc["good"], lock["losses"], lock["after"], money(habits.risk_cap(hcfg, option=True))))
    from tracker import insights
    ins = insights.breakdown(trades)
    if ins["overall"]["closed"]:
        head += ('<p>Worst losing streak: <b>%d in a row</b>%s · deepest drawdown: <b>%s</b>%s</p>'
                 % (ins["max_losses_in_a_row"],
                    ' (<span class="bad">%d right now</span>)' % ins["losses_in_a_row_now"] if ins["losses_in_a_row_now"] >= 2 else "",
                    money(ins["max_drawdown"]), " on " + e(ins["drawdown_low_on"]) if ins["drawdown_low_on"] else ""))
    return card("Habits: what lasting traders do", head + '<ul class="rules" style="list-style:none;padding-left:2px">%s</ul>' % rows,
                "track.py habits", wide=True)


def panels_html(now: dt.datetime) -> str:
    """Every section as one HTML fragment (the app embeds it; build() wraps it in a page)."""
    cfg = read_json(TRADER / "config.json") or {}
    sections = [section_actions(now), section_today(now, cfg), section_plan(now), section_orders(now), section_alerts(now),
                section_focus(), section_earnings(), section_congress(), section_accounts(), section_habits(now, cfg), section_journal(cfg),
                section_follows(), section_news()]
    return "".join(sections)


def build(now: dt.datetime) -> Path:
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="refresh" content="%d"><title>Trader Tracker</title><style>%s</style></head><body>'
            '<header><h1>Trader Tracker</h1><p>Built %s New York · rebuild with <code>python3 track.py dashboard</code></p></header>'
            '<main>%s</main><footer>Education and tooling, not financial advice. Free Yahoo quotes are delayed and unofficial. '
            'Nothing here places an order.</footer></body></html>'
            % (REFRESH_S, CSS, e(now.strftime("%a %Y-%m-%d %H:%M")), panels_html(now)))
    OUT.write_text(html)
    return OUT
