"""Plays: alerts flagged from the flow (or typed in) and how each one did afterwards."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import chartwait, flow, playedge, playfilters, playreads, plays, playscan, playspage, server, shadows  # noqa: E402

_SHADOW_DIR = tempfile.TemporaryDirectory()
_SHADOW_PATCH = mock.patch.object(shadows, "folder", lambda: Path(_SHADOW_DIR.name))
_WAIT_PATCH = mock.patch.object(chartwait, "path", lambda: Path(_SHADOW_DIR.name) / "chart_wait.json")


def setUpModule():      # the finder also writes shadow plays and the chart-wait list: keep them out of trader/
    _SHADOW_PATCH.start()
    _WAIT_PATCH.start()


def tearDownModule():
    _WAIT_PATCH.stop()
    _SHADOW_PATCH.stop()
    _SHADOW_DIR.cleanup()

NY = plays.NY
DAY = dt.date(2026, 12, 2)
EXP = "2026-12-04"


def at(hh, mm):
    return dt.datetime(2026, 12, 2, hh, mm, tzinfo=NY)


def ts(hh, mm):
    return at(hh, mm).timestamp()


def intc(path_points):
    """The INTC 61C from the screenshot: entry $0.975 at 10:55 ET."""
    p = plays.new_play("INTC", "call", 61, EXP, 0.975, at(10, 55), "flow")
    return {**p, "path": [[ts(h, m), px] for h, m, px in path_points]}


SCREENSHOT = [(10, 55, 0.975), (11, 26, 0.855), (11, 40, 1.22), (12, 10, 1.47), (14, 50, 1.95), (14, 56, 1.96), (15, 13, 1.89)]


def bar(hh, mm, o, h, l, c, v=1000):
    return {"t": at(hh, mm).isoformat(timespec="minutes"), "date": DAY.isoformat(), "open": o, "high": h, "low": l,
            "close": c, "volume": v}


def chain(rows_c=(), rows_p=(), expiry=plays.expiry_ts(EXP)):
    return {"expiry": expiry, "expirations": [expiry], "quote": {"regularMarketPrice": 61.5},
            "calls": list(rows_c), "puts": list(rows_p)}


def opt(strike, bid, ask, name="INTC261204C00061000"):
    return {"strike": strike, "bid": bid, "ask": ask, "lastPrice": ask, "contractSymbol": name, "volume": 900,
            "openInterest": 4000, "impliedVolatility": 0.6}


class OutcomeTests(unittest.TestCase):
    def test_screenshot_numbers(self):
        o = plays.outcome(intc(SCREENSHOT))
        self.assertEqual(o["now_pct"], 93.8)
        self.assertEqual(o["peak_pct"], 101.0)
        self.assertEqual(o["peak_at"], "14:56")
        self.assertEqual(o["low_pct"], -12.3)
        self.assertEqual(o["low_at"], "11:26")
        self.assertEqual(o["ratio"], 8.2)          # (1.96 - 0.975) / (0.975 - 0.855)
        self.assertEqual(o["to_peak_min"], 241)
        self.assertEqual([s["at"] for s in o["milestones"]], ["11:40", "12:10", "14:50"])
        self.assertTrue(all(s["before_stop"] for s in o["milestones"]))
        self.assertFalse(o["stop_first"])

    def test_stop_crossed_before_peak_is_flagged(self):
        o = plays.outcome(intc([(10, 55, 1.0), (11, 0, 0.80), (12, 0, 1.30)]))
        self.assertTrue(o["stop_first"])
        self.assertEqual(o["stop_at"], "11:00")
        self.assertTrue(o["milestones"][0]["reached"])
        self.assertFalse(o["milestones"][0]["before_stop"])

    def test_never_up_has_no_peak_gain_or_ratio(self):
        o = plays.outcome(intc([(10, 55, 0.975), (11, 0, 0.95), (11, 5, 0.9)]))
        self.assertEqual(o["peak_pct"], 0.0)
        self.assertIsNone(o["ratio"])
        self.assertEqual(o["best_milestone"], 0)

    def test_points_before_the_alert_are_ignored(self):
        o = plays.outcome(intc([(10, 0, 5.0), (10, 55, 0.975), (11, 0, 1.0)]))
        self.assertEqual(o["peak"], 1.0)

    def test_momentum_labels(self):
        self.assertEqual(plays.momentum(plays.outcome(intc(SCREENSHOT)))["tag"], "Momentum holding")
        faded = plays.outcome(intc([(10, 55, 1.0), (11, 0, 1.6), (11, 30, 1.1)]))
        self.assertEqual(plays.momentum(faded)["tag"], "Fading")
        stopped = plays.outcome(intc([(10, 55, 1.0), (11, 0, 0.8)]))
        self.assertEqual(plays.momentum(stopped)["tag"], "Stopped")

    def test_stats_count_stop_first_and_clean_hits(self):
        good, bad = intc(SCREENSHOT), intc([(10, 55, 1.0), (11, 0, 0.8), (12, 0, 1.3)])
        s = plays.stats([good, bad])
        self.assertEqual((s["plays"], s["hit_25"], s["clean_25"], s["hit_100"], s["stop_first"]), (2, 2, 1, 1, 1))

    def test_follow_through_needs_enough_history(self):
        self.assertIsNone(plays.follow_through([intc(SCREENSHOT)] * 4))
        f = plays.follow_through([intc(SCREENSHOT)] * 3 + [intc([(10, 55, 1.0), (11, 0, 1.3)])] * 2)
        self.assertEqual((f["hit"], f["base"]), (3, 5))


class ParseTests(unittest.TestCase):
    def test_common_shapes(self):
        self.assertEqual(plays.parse("INTC 61C 12/4 @0.98", DAY),
                         {"symbol": "INTC", "kind": "call", "strike": 61.0, "expiry": EXP, "entry": 0.98})
        self.assertEqual(plays.parse("$spy 711p 0dte", DAY)["expiry"], DAY.isoformat())
        self.assertEqual(plays.parse("MRVL 155 call Dec 5", DAY)["expiry"], "2026-12-05")
        self.assertEqual(plays.parse("SNDK 91.25C", DAY)["expiry"], None)
        self.assertEqual(plays.parse("AAPL 200C 1/16", DAY)["expiry"], "2027-01-16")

    def test_bad_input(self):
        for text in ("", "INTC", "INTC 61", "TOOLONGX 61C", "INTC 61C 2026-11-01", "INTC 61C 2/30", "INTC 61C @abc"):
            with self.assertRaises(plays.PlayError, msg=text):
                plays.parse(text, DAY)


class SizingTests(unittest.TestCase):
    def test_loss_cap_limits_contracts(self):
        cfg = {"max_option_order_usd": 1000, "options_stop_loss_pct": 15, "options_take_profit_pct": 30,
               "options_scale_step_pct": 25, "options_scale_step_share": 0.25}
        s = plays.sizing(1.89, cfg, 20)
        self.assertEqual(s["qty"], 0)                      # 15% of $189 is $28 > $20
        s = plays.sizing(1.89, cfg, 150)
        self.assertEqual((s["qty"], s["limited_by"], s["stop_px"]), (5, "max cost", 1.61))

    def test_occ_name(self):
        self.assertEqual(plays.occ("INTC", EXP, "call", 61), "INTC261204C00061000")
        self.assertEqual(plays.occ("SNDK", EXP, "call", 91.25), "SNDK261204C00091250")


OR_BARS = [bar(9, 30, 61, 61.7, 60.9, 61.5), bar(9, 35, 61.5, 61.74, 61.2, 61.6), bar(9, 40, 61.6, 61.7, 61.3, 61.6)]


def agree_reads(kind="call", price=61.9, tide="with"):
    """A playreads.snapshot stand-in where all four reads agree with a call."""
    return {"chart": {"ok": True, "word": "supportive"}, "market": {"ok": True, "lean": "calls", "tide": tide},
            "strength": {"ok": True, "gap": 1.2}, "range": {"high": 61.74, "low": 60.9}, "price": price,
            "trigger": {"text": "Close above 15-minute opening range ($61.74)", "level": 61.74, "state": "pending"}}


def fresh_opt(strike, bid, ask, volume=900, oi=4000, traded=None):
    return {**opt(strike, bid, ask), "volume": volume, "openInterest": oi,
            "lastTradeDate": int(traded or ts(10, 54))}


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.path = root / "plays.json"
        self.patches = [mock.patch.object(playscan, "cfg", return_value={}),
                        mock.patch.object(playscan, "context_data", return_value={"rvol": 2.0}),   # no network in tests
                        mock.patch.object(plays, "FILE", self.path),
                        mock.patch.object(playscan, "BURSTS", root / "bursts.json"),
                        mock.patch.object(playscan, "LOG_DIR", root / "log"),
                        mock.patch.object(flow, "FLOW_DIR", root / "flow"),
                        mock.patch.object(flow, "LIST_PATH", root / "flow.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def wrote(self, d, sym="INTC"):
        return [{"symbol": sym, "expiry": plays.expiry_ts(EXP), "tick": {"t": "10:55:00", "spot": 61.6, "d": d}}]

    def run_flag(self, d, when, row=None, reads=None, notify=None):
        row = row or fresh_opt(61, 0.95, 1.0)
        return playscan.flag(self.wrote(d), when, self.path, lambda s, e: chain([row]),
                             lambda *a: reads or agree_reads(), notify)

    def test_side_and_bursts(self):
        self.assertEqual(playscan.side_of(80, 20), "ask")
        self.assertEqual(playscan.side_of(10, 90), "bid")
        self.assertEqual(playscan.side_of(50, 50), "mixed")
        tick = {"spot": 61.6, "d": {"C61": [65000, 5000], "C62": [20000, 0], "P61": [5000, 60000], "C90": [99000, 0]}}
        self.assertEqual([(b["key"], b["side"]) for b in playscan.bursts(tick)], [("C61", "ask"), ("P61", "bid")])

    def test_score_doubles_per_flag(self):
        self.assertEqual(playscan.score(30000, {"ask": True, "opening": True, "repeat": False}), 120000)

    def test_quote_hygiene(self):
        newest = int(ts(10, 54))
        self.assertIsNone(playscan.quote_problem(fresh_opt(61, 0.95, 1.0), newest))
        self.assertIn("spread", playscan.quote_problem(fresh_opt(61, 0.70, 1.0), newest))
        self.assertIn("no bid", playscan.quote_problem(fresh_opt(61, 0, 1.0), newest))
        self.assertIn("stale", playscan.quote_problem(fresh_opt(61, 0.95, 1.0, traded=ts(10, 20)), newest))

    def test_posts_a_prime_play_with_flags(self):
        sent = []
        made = self.run_flag({"C61": [65000, 5000]}, at(10, 55), fresh_opt(61.5, 0.98, 1.0, volume=5000, oi=4000),
                             notify=sent.append)
        self.assertEqual(made, [])   # the burst was on C61, the chain only has 61.5: not in the chain
        made = self.run_flag({"C61": [65000, 5000]}, at(10, 56), fresh_opt(61, 0.98, 1.0, volume=5000, oi=4000),
                             notify=sent.append)
        p = made[0]
        self.assertEqual((p["entry"], p["side"], p["flags"]["opening"], p["prime"]), (0.99, "ask", True, True))
        self.assertEqual(p["conviction"], 4)              # ask, opening, past the range, with the lean
        self.assertIn("$70K", p["thesis"])
        self.assertEqual(len(sent), 1)

    def test_bid_side_still_posts_but_is_not_prime(self):
        p = self.run_flag({"C61": [5000, 60000]}, at(10, 55))[0]
        self.assertEqual(p["side"], "bid")
        self.assertFalse(p["prime"])
        self.assertIn("bid-side", p["thesis"])

    def test_gate_blocks_when_a_read_disagrees_and_logs_why(self):
        r = {**agree_reads(), "strength": {"ok": False, "gap": -0.4}}
        self.assertEqual(self.run_flag({"C61": [65000, 0]}, at(10, 55), reads=r), [])
        s = playscan.log_summary("2026-12-02")
        self.assertEqual((s["looked"], s["posted"]), (1, 0))
        self.assertIn("strength", s["why_not"][0][0])

    def test_flow_only_gate(self):
        r = {**agree_reads(), "strength": {"ok": False, "gap": -0.4}}
        with mock.patch.object(playscan, "cfg", return_value={"plays_gate": "flow"}):
            self.assertEqual(len(self.run_flag({"C61": [65000, 0]}, at(10, 55), reads=r)), 1)

    def test_too_early_too_small_or_too_far_out(self):
        self.assertEqual(self.run_flag({"C61": [65000, 0]}, at(9, 40)), [])
        self.assertEqual(self.run_flag({"C61": [20000, 0]}, at(10, 55)), [])
        far = [{"symbol": "INTC", "expiry": plays.expiry_ts("2027-01-15"), "tick": {"t": "10:55:00", "spot": 61.6, "d": {"C61": [65000, 0]}}}]
        self.assertEqual(playscan.flag(far, at(10, 55), self.path, lambda s, e: chain([fresh_opt(61, 0.95, 1.0)]),
                                       lambda *a: agree_reads()), [])

    def test_repeats_and_stacks_fold_into_one_play(self):
        self.run_flag({"C61": [65000, 0]}, at(10, 55))
        self.run_flag({"C61": [70000, 0]}, at(10, 57))
        self.run_flag({"C62": [70000, 0]}, at(11, 5), fresh_opt(62, 0.6, 0.62))
        self.run_flag({"C62": [70000, 0]}, at(11, 20), fresh_opt(62, 0.6, 0.62))   # 25 min after: a new play
        items = plays.load(self.path)
        self.assertEqual(len(items), 2)
        first = items[0]
        self.assertEqual((first["alerts"], first["contracts"], first["stack"]), (["10:55", "10:57", "11:05"], ["C61", "C62"], "high"))

    def test_repeat_flag_needs_three_hits_in_five_minutes(self):
        mem = [["INTC", "C61", "ask", ts(10, 51), 1], ["INTC", "C61", "ask", ts(10, 53), 1], ["INTC", "C61", "ask", ts(10, 55), 1]]
        self.assertEqual(playscan.repeats(mem, "INTC", "C61", "ask", ts(10, 55)), 3)
        self.assertEqual(playscan.repeats(mem, "INTC", "C61", "ask", ts(10, 57)), 2)

    def test_prime_parts(self):
        b = {"kind": "call", "strike": 61.5}
        f = {"ask": True, "opening": False, "repeat": True}
        checks = playscan.prime_checks(b, f, agree_reads(price=62.5), fresh_opt(61.5, 0.97, 1.0), 61.6)
        self.assertFalse(checks["early move"])           # 1.2% past the range high: extended
        self.assertTrue(all(v for k, v in checks.items() if k != "early move"))

    def test_track_adds_prices_and_trigger(self):
        self.run_flag({"C61": [65000, 0]}, at(10, 55))
        rows = OR_BARS + [bar(10, 55, 61.6, 61.9, 61.5, 61.8)]
        n = playscan.track(at(11, 1), self.path, lambda s, e: chain([fresh_opt(61, 1.2, 1.3)]), lambda s: rows)
        self.assertEqual(n, 1)
        p = plays.load(self.path)[0]
        self.assertEqual(p["path"][-1][1], 1.25)
        self.assertEqual((p["trigger"]["state"], p["trigger"]["at"]), ("confirmed", "10:55"))

    def test_failed_chain_read_keeps_the_play(self):
        self.run_flag({"C61": [65000, 0]}, at(10, 55))

        def boom(s, e):
            raise RuntimeError("yahoo down")
        self.assertEqual(playscan.track(at(11, 1), self.path, boom, lambda s: []), 0)
        self.assertEqual(len(plays.load(self.path)), 1)

    def test_typed_play(self):
        fetch = lambda s, e: chain([opt(61, 0.95, 1.0)])  # noqa: E731
        p = playscan.add_typed("INTC 61C 12/4", at(10, 55), self.path, fetch, lambda *a: agree_reads())
        self.assertEqual((p["source"], p["entry"], p["reads"]["flow"], p["prime"]), ("typed", 0.975, None, False))
        with self.assertRaises(plays.PlayError):
            playscan.add_typed("INTC 61C 12/4", at(11, 0), self.path, fetch, lambda *a: agree_reads())

    def test_expired_plays_finish(self):
        p = {**intc(SCREENSHOT), "expiry": "2026-12-01", "date": "2026-11-30"}
        self.assertEqual(plays.tidy([p], DAY)[0]["status"], "expired")

    def test_page_and_detail(self):
        plays.save([intc(SCREENSHOT)], self.path)
        pid = plays.load(self.path)[0]["id"]
        with mock.patch.object(playspage, "levels", return_value={}), \
                mock.patch.object(playspage, "lean_now", return_value=None):   # would read real bars from trader/cache
            out = playspage.page(at(15, 13), "peak", pid, self.path)
        self.assertEqual(out["today"][0]["peak_pct"], 101.0)
        d = out["detail"]
        self.assertEqual(d["momentum"]["tag"], "Momentum holding")
        self.assertEqual(len(d["swing_plan"]), 3)
        self.assertEqual([e["kind"] for e in d["playback"]], ["entry", "low", "stone", "stone", "stone", "peak", "now"])
        self.assertEqual(d["playback"][-2]["after"], 241)
        with self.assertRaises(plays.PlayError):
            playspage.page(at(15, 13), "random", None, self.path)


class EarlyLabelTests(unittest.TestCase):
    def test_press_zone(self):
        o = plays.outcome(intc([(10, 55, 0.975), (11, 5, 1.3), (11, 10, 1.25)]))
        self.assertEqual(plays.momentum(o)["tag"], "Press zone")

    def test_air_pocket(self):
        o = plays.outcome(intc([(10, 55, 0.975), (11, 2, 1.25), (11, 10, 0.95)]))
        self.assertEqual(plays.momentum(o)["tag"], "Air-pocket watch")

    def test_time_stop(self):
        o = plays.outcome(intc([(10, 55, 0.975), (11, 5, 1.0), (11, 20, 0.96)]))
        self.assertEqual(plays.momentum(o)["tag"], "Time-stop watch")


class ReadsTests(unittest.TestCase):
    ROWS = OR_BARS + [bar(11, 0, 61.6, 61.9, 61.5, 61.8)]

    def test_confirm_then_invalidate(self):
        t = playreads.trigger("call", self.ROWS, ts(10, 55))
        self.assertEqual((t["state"], t["at"]), ("confirmed", "11:00"))
        t = playreads.trigger("call", self.ROWS + [bar(11, 5, 61.8, 61.8, 61.5, 61.6)], ts(10, 55))
        self.assertEqual((t["state"], t["lost_at"]), ("invalidated", "11:05"))

    def test_put_level_and_waiting(self):
        self.assertEqual(playreads.trigger("put", self.ROWS, ts(10, 55))["level"], 60.9)
        self.assertEqual(playreads.trigger("call", self.ROWS[:2], ts(9, 36))["state"], "waiting")

    def test_only_completed_bars(self):
        self.assertEqual(len(playreads.done(self.ROWS, ts(11, 3))), 3)
        self.assertEqual(len(playreads.done(self.ROWS, ts(11, 5))), 4)

    def test_chart_needs_vwap_and_open(self):
        self.assertEqual(playreads.chart("call", self.ROWS)["word"], "supportive")
        self.assertEqual(playreads.chart("put", self.ROWS)["word"], "against")

    def test_strength_two_bars(self):
        spy = [bar(9, 30, 100, 100, 100, 100), bar(9, 35, 100, 100, 100, 100.1), bar(9, 40, 100, 100, 100, 100.1), bar(11, 0, 100, 100, 100, 100.2)]
        self.assertTrue(playreads.strength("call", self.ROWS, spy)["ok"])
        self.assertFalse(playreads.strength("put", self.ROWS, spy)["ok"])

    def test_market_lean_and_tide(self):
        up = [bar(9, 30, 100, 101, 99, 100.5), bar(9, 35, 100.5, 102, 100, 101.8)]
        m = playreads.market("call", {"SPY": up, "QQQ": up}, 250000)
        self.assertEqual((m["ok"], m["lean"], m["tide"]), (True, "calls", "with"))
        m = playreads.market("put", {"SPY": up, "QQQ": up}, -250000)
        self.assertEqual((m["ok"], m["lean"], m["tide"]), (False, "mixed", "neutral"))


class FilterTests(unittest.TestCase):
    def burst(self, key, side, premium=50000):
        return {"key": key, "kind": "call" if key[0] == "C" else "put", "strike": float(key[1:]), "side": side, "premium": premium}

    def test_news_window(self):
        fed = [{"kind": "fed", "time": "14:00", "label": "Fed"}]
        self.assertIsNone(playfilters.news(fed, 13 * 60 + 50))
        self.assertIn("news", playfilters.news(fed, 13 * 60 + 56))
        self.assertIn("news", playfilters.news(fed, 14 * 60 + 40))
        self.assertIsNone(playfilters.news(fed, 14 * 60 + 46))

    def test_pairing(self):
        b = self.burst("C61", "ask")
        self.assertEqual(playfilters.pairing(b, [self.burst("P61", "ask")]), "straddle")
        self.assertEqual(playfilters.pairing(b, [self.burst("C63", "bid")]), "vertical")
        self.assertEqual(playfilters.pairing(b, [self.burst("P58", "bid")]), "risk reversal")
        self.assertIsNone(playfilters.pairing(b, [self.burst("P61", "ask", premium=500000)]))   # sizes too different

    def test_reach_and_walls(self):
        em = {"move": 1.5}
        self.assertIsNone(playfilters.reach("call", 62, 61.0, em))
        self.assertIn("expected move", playfilters.reach("call", 63, 61.0, em))
        self.assertIn("wall", playfilters.wall_between("call", 61.0, {"call_wall": 62}, em))
        self.assertIsNone(playfilters.wall_between("call", 61.0, {"call_wall": 65}, em))

    def test_time_gamma_rvol_chase(self):
        self.assertIn("3:15", playfilters.time_rule(15 * 60 + 20, 0, True))
        self.assertIn("lunch", playfilters.time_rule(12 * 60, 2, False))
        self.assertIsNone(playfilters.time_rule(12 * 60, 2, True))
        self.assertIn("gamma", playfilters.gamma_late("positive", 14 * 60 + 40))
        self.assertIsNone(playfilters.gamma_late("negative", 14 * 60 + 40))
        self.assertIn("quiet", playfilters.rvol_block(0.8))
        self.assertIn("past", playfilters.chase(1.4))
        self.assertTrue(playfilters.half_risk(playfilters.risk_tags(12.0, None)))

    def test_scanner_applies_filters_and_tags(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        with mock.patch.object(playscan, "cfg", return_value={}), mock.patch.object(playscan, "BURSTS", root / "b.json"), \
                mock.patch.object(playscan, "LOG_DIR", root / "log"), mock.patch.object(plays, "FILE", root / "p.json"):
            wrote = [{"symbol": "INTC", "expiry": plays.expiry_ts(EXP), "tick": {"t": "10:55:00", "spot": 61.6, "d": {"C61": [65000, 0]}}}]
            fetch = lambda s, e: chain([fresh_opt(61, 0.98, 1.0)])  # noqa: E731
            quiet = lambda *a: {"rvol": 0.7}  # noqa: E731
            self.assertEqual(playscan.flag(wrote, at(10, 55), root / "p.json", fetch, lambda *a: agree_reads(), ctx_for=quiet), [])
            busy = lambda *a: {"rvol": 2.0, "vix_change": 12.0, "spy_regime": "negative"}  # noqa: E731
            p = playscan.flag(wrote, at(10, 56), root / "p.json", fetch, lambda *a: agree_reads(), ctx_for=busy)[0]
            self.assertEqual(p["risk"], "half")
            self.assertIn("VIX spike", p["tags"])
            self.assertIn("SPY negative gamma", p["tags"])
            self.assertTrue(p["prime_checks"]["busy stock"])
        tmp.cleanup()


class EdgeTests(unittest.TestCase):
    @mock.patch.object(plays, "MAX_GAP_MIN", 10 ** 6)   # sparse made-up paths: this test is about grouping
    def test_groups_and_shrinkage(self):
        win = {**intc(SCREENSHOT), "prime": True, "side": "ask", "status": "expired"}
        lose = {**intc([(10, 55, 0.975), (11, 0, 0.8)]), "prime": False, "side": "bid", "status": "expired"}
        items = [{**x, "id": "%08x" % i} for i, x in enumerate([win] * 3 + [lose] * 3)]
        r = playedge.report(items, today=DAY)
        self.assertEqual(r["all"]["n"], 6)
        prime = next(f for f in r["features"] if f["name"] == "Prime")
        top = prime["groups"][0]
        self.assertEqual((top["value"], top["clean_25"], top["thin"]), ("Prime", 100, True))
        self.assertLess(top["shrunk_25"], 100)          # 3 plays: pulled toward the 50% overall rate
        self.assertGreater(top["shrunk_25"], 50)


class ServerTests(unittest.TestCase):
    def test_bad_id_and_unknown_change_are_refused(self):
        with self.assertRaises(server.BadInput):
            server.plays_page({"id": "../etc"})
        with self.assertRaises(server.BadInput):
            server.plays_change({"op": "explode"})


if __name__ == "__main__":
    unittest.main()
