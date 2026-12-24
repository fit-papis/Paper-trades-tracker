"""Market events, Yahoo back-off, indicators, journal insights, held options, health and privacy helpers."""
import datetime as dt
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import clock, events, health, held, indicators, insights, livestream, netguard, secure  # noqa: E402

NY = ZoneInfo("America/New_York")


def bar(day, hhmm, close, volume=100, high=None, low=None):
    return {"t": "%sT%s-05:00" % (day, hhmm), "date": day, "open": close, "high": high or close,
            "low": low or close, "close": close, "volume": volume}


class EventTests(unittest.TestCase):
    def test_fed_day_is_listed_with_its_time(self):
        ev = events.on_day("2026-12-09")
        self.assertEqual([e["kind"] for e in ev], ["fed"])
        self.assertEqual(ev[0]["time"], "14:00")

    def test_upcoming_counts_days_and_stays_in_range(self):
        up = events.upcoming("2026-12-01", 3)
        self.assertEqual([(e["date"], e["kind"], e["in_days"]) for e in up],
                         [("2026-12-01", "ism", 0), ("2026-12-03", "jobless_claims", 2), ("2026-12-03", "ism", 2),
                          ("2026-12-04", "jobs", 3)])
        self.assertNotIn("jobless_claims", [e["kind"] for e in events.upcoming("2026-12-01", 3, skip_low=True)])

    def test_holiday_and_early_close(self):
        self.assertTrue(events.closed_all_day("2026-12-25"))
        self.assertEqual(events.close_time("2026-12-24"), "13:00")
        self.assertEqual(events.flat_by("2026-12-24", "15:55"), "12:55")
        self.assertEqual(events.flat_by("2026-12-23", "15:55"), "15:55")

    def test_own_events_override_and_bad_ones_are_dropped(self):
        mine = [{"date": "2026-12-09", "time": "14:30", "kind": "fed", "label": "moved"},
                {"date": "2026-13-40", "kind": "cpi", "label": "bad"}, "junk",
                {"date": "2026-12-02", "time": "10:00", "kind": "nope", "label": "x"}]
        ev = [e for e in events.all_events(mine) if e["date"] == "2026-12-09"]
        self.assertEqual([(e["time"], e["label"]) for e in ev], [("14:30", "moved")])
        self.assertEqual(len(events.all_events(mine)), len(events.BUILT_IN))

    def test_trading_window_knows_holidays_and_early_close(self):
        cfg = {"no_entries_before": "09:45", "no_entries_after": "15:30", "flat_by": "15:55"}
        self.assertEqual(clock.window_state(dt.datetime(2026, 12, 25, 11, 0, tzinfo=NY), cfg)[0], "closed")
        state, line = clock.window_state(dt.datetime(2026, 12, 24, 12, 58, tzinfo=NY), cfg)
        self.assertEqual(state, "closing")
        self.assertIn("12:55", line)
        self.assertFalse(livestream.market_open(dt.datetime(2026, 12, 24, 13, 5, tzinfo=NY)))
        self.assertTrue(livestream.market_open(dt.datetime(2026, 12, 24, 12, 5, tzinfo=NY)))
        self.assertFalse(livestream.market_open(dt.datetime(2026, 12, 25, 11, 0, tzinfo=NY)))


class NetguardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "b.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_waits_double_then_cap_and_clear(self):
        now = time.time()
        self.assertEqual(netguard.pushed_back(429, self.path, now), 30)
        self.assertEqual(netguard.pushed_back(429, self.path, now), 60)
        for _ in range(5):
            w = netguard.pushed_back(503, self.path, now)
        self.assertEqual(w, netguard.MAX_WAIT_S)
        self.assertTrue(netguard.status(self.path)["cooling"])
        with self.assertRaises(netguard.Cooling):
            netguard.check("SPY", self.path)
        netguard.ok(self.path)
        self.assertFalse(netguard.status(self.path)["cooling"])
        netguard.check("SPY", self.path)

    def test_cooling_ends_on_its_own(self):
        netguard.pushed_back(429, self.path, time.time() - 31)
        self.assertFalse(netguard.status(self.path)["cooling"])


class IndicatorTests(unittest.TestCase):
    def test_rvol_compares_same_time_of_day(self):
        rows = [bar("2026-11-26", "09:30", 10, 100), bar("2026-11-26", "09:35", 10, 100), bar("2026-11-26", "15:00", 10, 9999),
                bar("2026-11-27", "09:30", 10, 100), bar("2026-11-27", "09:35", 10, 100),
                bar("2026-11-30", "09:30", 10, 300), bar("2026-11-30", "09:35", 10, 300)]
        r = indicators.rvol(rows, "2026-11-30", 9 * 60 + 40)
        self.assertEqual(r["rvol"], 3.0)
        self.assertEqual(r["word"], "busy")
        self.assertIsNone(indicators.rvol(rows, "2026-11-30", 9 * 60 + 30))

    def test_change_and_relative_strength(self):
        rows = [bar("2026-11-27", "15:55", 100), bar("2026-11-30", "10:00", 102)]
        self.assertEqual(indicators.change_pct(rows, "2026-11-30"), 2.0)
        rs = indicators.rel_strength(2.0, 0.5, 1.0)
        self.assertEqual((rs["vs_spy"], rs["vs_qqq"], rs["word"]), (1.5, 1.0, "stronger than the market"))
        self.assertEqual(indicators.rel_strength(-1.0, 0.5, None)["word"], "weaker than the market")
        self.assertIsNone(indicators.rel_strength(None, 0.5, 1.0))

    def test_expected_move_from_the_atm_straddle(self):
        chain = {"calls": [{"strike": 100, "bid": 2.0, "ask": 2.2, "impliedVolatility": 0.30},
                           {"strike": 105, "bid": 0.5, "ask": 0.6}],
                 "puts": [{"strike": 100, "bid": 1.8, "ask": 2.0, "impliedVolatility": 0.32}]}
        em = indicators.expected_move(chain, 101)
        self.assertEqual((em["move"], em["strike"], em["low"], em["high"], em["atm_iv"]), (4.0, 100, 97.0, 105.0, 31.0))
        self.assertIsNone(indicators.expected_move(chain, None))

    def test_iv_rank_builds_then_ranks(self):
        hist = {"2026-10-%02d" % d: 20 + d for d in range(1, 10)}
        self.assertIsNone(indicators.iv_rank(hist, 25)["rank"])
        hist = {"d%02d" % d: 20 + d for d in range(30)}   # 20..49
        r = indicators.iv_rank(hist, 49)
        self.assertEqual((r["rank"], r["word"]), (100, "options expensive"))
        self.assertEqual(indicators.iv_rank(hist, 20)["word"], "options cheap")

    def test_record_iv_keeps_one_number_a_day(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "iv.json"
            indicators.record_iv("SPY", "2026-11-30", 18.0, p)
            h = indicators.record_iv("SPY", "2026-11-30", 19.0, p)
            self.assertEqual(h, {"2026-11-30": 19.0})
            self.assertEqual(indicators.record_iv("SPY", "2026-12-01", None, p), h)

    def test_theta_per_hour(self):
        self.assertEqual(indicators.theta_per_hour(-24.0), -1.0)
        self.assertIsNone(indicators.theta_per_hour(None))


def trade(date, t, pnl, side=None):
    return {"date": date, "entry_time": t, "pnl": pnl, "side": side, "symbol": "SPY"}


class InsightTests(unittest.TestCase):
    TRADES = [trade("2026-11-02", "9:50", 100, "call"), trade("2026-11-02", "10:40", -50, "put"),
              trade("2026-11-02", "11:00", -40, "put"), trade("2026-11-03", "9:45", -30, "call"),
              trade("2026-11-03", "14:10", 200, "call")]

    def test_slices(self):
        r = insights.breakdown(self.TRADES)
        sides = {s["slice"]: (s["count"], s["pnl"]) for s in r["by_side"]}
        self.assertEqual(sides, {"call": (3, 270.0), "put": (2, -90.0)})
        nums = {s["slice"]: s["count"] for s in r["by_number"]}
        self.assertEqual(nums, {"trade 1 of the day": 2, "trade 2 of the day": 2, "trade 3+ of the day": 1})
        self.assertEqual(sum(s["count"] for s in r["by_time"]), 5)

    def test_streak_and_drawdown(self):
        r = insights.breakdown(self.TRADES)
        self.assertEqual((r["max_losses_in_a_row"], r["losses_in_a_row_now"]), (3, 0))
        self.assertEqual((r["max_drawdown"], r["drawdown_low_on"], r["running_pnl"]), (-120.0, "2026-11-03", 180.0))

    def test_skip_record_is_checked(self):
        now = dt.datetime(2026, 11, 30, 10, 5, tzinfo=NY)
        rec = insights.skip_record("nvda", "CALL", "180.5", "", "  too  late ", now)
        self.assertEqual((rec["symbol"], rec["side"], rec["level"], rec["reason"], rec["time"]),
                         ("NVDA", "call", None, "too late", "10:05"))
        for bad in (("NV DA", "call", 1), ("NVDA", "long", 1), ("NVDA", "put", "x"), ("NVDA", "put", -1)):
            with self.assertRaises(ValueError):
                insights.skip_record(*bad, None, "", now)

    def test_skip_outcome_your_way(self):
        rec = {"date": "2026-11-30", "time": "10:00", "side": "put", "price": 100.0}
        rows = [bar("2026-11-30", "09:55", 90, low=80), bar("2026-11-30", "10:05", 99, low=98),
                bar("2026-11-30", "10:10", 101, low=100.5)]
        out = insights.skip_outcome(rec, rows)
        self.assertEqual((out["best_pct"], out["close_pct"]), (2.0, -1.0))
        self.assertIn("cost you", out["verdict"])


class HeldTests(unittest.TestCase):
    CFG = {"options_take_profit_pct": 30, "options_stop_loss_pct": 15, "options_trail_pct": 15,
           "options_scale_step_pct": 25, "options_scale_step_share": 0.25}
    BUY = {"symbol": "SPY", "contract": "SPY261204C00680000", "kind": "call", "expiry": "2026-12-04",
           "strike": 680, "price": 2.00, "qty": 4, "label": "SPY 680C"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "held.json"
        self.now = dt.datetime(2026, 11, 30, 10, 0, tzinfo=NY)

    def tearDown(self):
        self.tmp.cleanup()

    def test_bad_inputs_are_refused(self):
        for bad in ({"contract": "SPY'; rm"}, {"kind": "put"}, {"qty": 0}, {"qty": "2.5"}, {"price": -1}):
            with self.assertRaises(ValueError):
                held.new_position({**self.BUY, **bad}, self.now)

    def test_before_the_first_sell(self):
        rec = held.add(self.BUY, self.now, self.path)
        p = held.plan(rec, 2.30, self.CFG, self.now, "15:55")
        self.assertEqual((p["stop_px"], p["next"]["at_px"], p["next"]["sell_qty"]), (1.7, 2.6, 2))
        self.assertEqual((p["pnl_pct"], p["pnl_usd"], p["progress"], p["minutes_left"]), (15.0, 120.0, 0.5, 355))
        self.assertFalse(p["hit_stop"])

    def test_after_selling_half_the_stop_trails(self):
        rec = held.add(self.BUY, self.now, self.path)
        after = held.sell(rec["id"], 2, 2.60, self.now, self.path)
        held.note_high(rec["id"], 3.00, self.path)
        rec2 = held.load(self.path)["open"][0]
        p = held.plan(rec2, 2.80, self.CFG, self.now, "15:55")
        self.assertEqual((after["qty_left"], p["stop_px"], p["next"]["at_px"], p["realized"]), (2, 2.55, 3.1, 120.0))

    def test_selling_everything_closes_it_and_too_many_is_refused(self):
        rec = held.add(self.BUY, self.now, self.path)
        with self.assertRaises(ValueError):
            held.sell(rec["id"], 5, 2.5, self.now, self.path)
        held.sell(rec["id"], 4, 2.5, self.now, self.path)
        book = held.load(self.path)
        self.assertEqual((len(book["open"]), len(book["closed"])), (0, 1))
        with self.assertRaises(ValueError):
            held.remove("../../x", self.path)


class HealthTests(unittest.TestCase):
    def test_stream_dot(self):
        now = 1000.0
        self.assertEqual(health.stream_health({}, False, now)["level"], "idle")
        self.assertEqual(health.stream_health({"state": "live", "last_tick": 990}, True, now)["level"], "ok")
        self.assertEqual(health.stream_health({"state": "live", "last_tick": 950}, True, now)["level"], "stale")
        self.assertEqual(health.stream_health({"state": "down", "error": "x"}, True, now)["level"], "down")

    def test_self_test_lists_only_failures(self):
        def boom():
            raise RuntimeError("no candles")
        self.assertEqual(health.self_test({"A": lambda: 1, "B": boom}), ["B: no candles"])

    def test_package_audit_runs_monthly(self):
        calls = []

        def q(pkg, ver):
            calls.append(pkg)
            return [{"id": "GHSA-1", "summary": "bad"}]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.json"
            with mock.patch.object(health, "installed", return_value="15.0.1"):
                r = health.package_audit(path=p, query=q)
                health.package_audit(path=p, query=q)
            self.assertEqual((r["ok"], len(calls)), (False, 1))

    def test_watcher_alarms_once_then_says_back(self):
        sent = []
        w = livestream.Watcher(lambda: ({}, {}), lambda d: "", send=sent.append)
        with mock.patch.object(livestream, "market_open", return_value=True), \
                mock.patch.object(livestream, "append_jsonl"):
            w.status = {"state": "live", "last_tick": time.time() - 90}
            w.check_health()
            w.check_health()
            w.status = {"state": "live", "last_tick": time.time()}
            w.check_health()
        self.assertEqual([a.title for a in sent], ["Live prices stopped", "Live prices are back"])

    def test_private_alert_hides_ticker_and_prices(self):
        a = livestream.livealert.Alert("NVDA", "GO", "BUY NVDA 180C", "NVDA $181.20 broke $180", True)
        p = livestream.private(a)
        self.assertNotIn("NVDA", p.title + p.body)
        self.assertIn("BUY CALL", p.title)
        self.assertTrue(p.loud)


class SecureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_keychain_is_never_touched_under_tests(self):
        self.assertIsNone(secure.keychain_get("lse_key"))
        self.assertFalse(secure.keychain_set("lse_key", "x"))

    def test_lock_down_makes_files_private(self):
        d = self.root / "trader"
        (d / "sub").mkdir(parents=True)
        f = d / "sub" / "j.json"
        f.write_text("{}")
        os.chmod(f, 0o644)
        self.assertTrue(secure.open_to_others((d,)))
        secure.lock_down((d,))
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((d / "sub").stat().st_mode), 0o700)
        self.assertEqual(secure.open_to_others((d,)), [])

    def test_audit_line_is_short_and_flat(self):
        p = self.root / "audit.jsonl"
        rec = secure.audit("POST /api/run", {"cmd": "x" * 500, "n": 3, "multi\nline": "a\nb"}, path=p)
        self.assertEqual(len(rec["detail"]["cmd"]), secure.AUDIT_VALUE_MAX)
        self.assertEqual(rec["detail"]["multi\nline"], "a b")
        self.assertEqual(json.loads(p.read_text())["action"], "POST /api/run")

    def test_backup_skips_caches_keeps_newest(self):
        src, dest = self.root / "trader", self.root / "bk"
        (src / "cache").mkdir(parents=True)
        (src / "journal.json").write_text("[]")
        (src / "cache" / "big.json").write_text("{}")
        for day in ("2026-11-01", "2026-11-02", "2026-11-03"):
            secure.backup(src, dest, day, keep=2)
        self.assertIsNone(secure.backup(src, dest, "2026-11-03", keep=2))
        files = sorted(p.name for p in dest.iterdir())
        self.assertEqual(files, ["trader-2026-11-02.tar.gz", "trader-2026-11-03.tar.gz"])
        with tarfile.open(dest / files[-1]) as t:
            names = t.getnames()
        self.assertIn("trader/journal.json", names)
        self.assertNotIn("trader/cache/big.json", names)
        self.assertEqual(stat.S_IMODE((dest / files[-1]).stat().st_mode), 0o600)
        self.assertEqual(secure.last_backup(dest), "2026-11-03")


if __name__ == "__main__":
    unittest.main()


class HeldToJournalTests(unittest.TestCase):
    def setUp(self):
        import datetime as dt
        import tempfile
        from tracker import held
        self.held = held
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "held.json"
        self.jpath = Path(self.tmp.name) / "journal.json"
        self.now = dt.datetime(2026, 11, 30, 10, 20)
        self.buy = {"symbol": "NVDA", "contract": "NVDA261204C00180000", "kind": "call", "expiry": "2026-12-04",
                    "strike": 180, "qty": 4, "price": 2.0, "why": "  clean   break on volume "}

    def tearDown(self):
        self.tmp.cleanup()

    def test_closed_position_lands_in_the_journal_with_reason_and_grade(self):
        import datetime as dt
        rec = self.held.add(self.buy, self.now, self.path)
        self.held.sell(rec["id"], 2, 2.6, dt.datetime(2026, 11, 30, 10, 40), self.path)
        done = self.held.sell(rec["id"], 2, 2.2, dt.datetime(2026, 11, 30, 11, 5), self.path, grade="b")
        t = self.held.to_journal(done, self.jpath)
        self.assertEqual((t["exit"], t["exit_time"], t["grade"], t["why"], t["side"]), (2.4, "11:05", "B", "clean break on volume", "call"))
        self.assertEqual(json.loads(self.jpath.read_text())["trades"][0]["id"], "held-" + rec["id"])

    def test_bad_grade_and_long_reason_are_refused(self):
        rec = self.held.add(self.buy, self.now, self.path)
        with self.assertRaises(ValueError):
            self.held.sell(rec["id"], 1, 2.0, self.now, self.path, grade="F")
        with self.assertRaises(ValueError):
            self.held.add({**self.buy, "why": "x" * 121}, self.now, self.path)


class SpokenAlertTests(unittest.TestCase):
    def test_action_alerts_are_spoken_and_privacy_hides_the_ticker(self):
        go = livestream.livealert.Alert("NVDA", "GO", "BUY NVDA 180C", "x", True)
        self.assertEqual(livestream.spoken(go), "N V D A, buy call")
        self.assertEqual(livestream.spoken(go, hide=True), "a stock, buy call")
        self.assertIsNone(livestream.spoken(livestream.health_alert("t", "b")))

    def test_speech_passes_text_as_an_argument(self):
        with mock.patch.object(livestream.subprocess, "Popen") as pop:
            livestream.speak("N V D A, buy call; rm -rf ~")
        self.assertEqual(pop.call_args[0][0], ["/usr/bin/say", "N V D A, buy call; rm -rf ~"])
