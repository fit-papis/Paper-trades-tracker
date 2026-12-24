"""Option premium flow: what traded between two looks at a chain, and what the page totals from it."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import flow, server  # noqa: E402


_AUTO_OFF = mock.patch.object(flow, "config", lambda: {"flow_auto": False})   # these tests cover your own list only


def setUpModule():
    _AUTO_OFF.start()


def tearDownModule():
    _AUTO_OFF.stop()


NY = flow.NY
DAY = dt.date(2026, 11, 13)
EXPIRY = 1794528000


def at(hh, mm, ss=0):
    return dt.datetime(2026, 11, 13, hh, mm, ss, tzinfo=NY)


def row(strike, volume, last, bid, ask, traded=None):
    return {"strike": strike, "volume": volume, "lastPrice": last, "bid": bid, "ask": ask,
            "lastTradeDate": int((traded or at(10, 0)).timestamp())}


def chain(calls, puts, spot=162.0):
    return {"expiry": EXPIRY, "expirations": [EXPIRY, EXPIRY + 604800], "quote": {"regularMarketPrice": spot},
            "calls": calls, "puts": puts}


class BuyShareTests(unittest.TestCase):
    def test_last_at_the_ask_is_all_buying(self):
        self.assertEqual(flow.buy_share(1.10, 1.00, 1.10, None), 1.0)

    def test_last_at_the_bid_is_all_selling(self):
        self.assertEqual(flow.buy_share(1.00, 1.00, 1.10, None), 0.0)

    def test_last_at_the_middle_splits_evenly(self):
        self.assertAlmostEqual(flow.buy_share(1.05, 1.00, 1.10, None), 0.5)

    def test_last_outside_the_quote_is_clamped(self):
        self.assertEqual(flow.buy_share(1.30, 1.00, 1.10, None), 1.0)
        self.assertEqual(flow.buy_share(0.80, 1.00, 1.10, None), 0.0)

    def test_without_a_quote_the_price_change_decides(self):
        self.assertEqual(flow.buy_share(1.2, 0, 0, 1.0), 1.0)
        self.assertEqual(flow.buy_share(0.9, 0, 0, 1.0), 0.0)
        self.assertEqual(flow.buy_share(1.0, 0, 0, 1.0), 0.5)
        self.assertEqual(flow.buy_share(1.0, 0, 0, None), 0.5)


class DiffTests(unittest.TestCase):
    def test_new_volume_times_last_price_times_100(self):
        out = flow.diff({"C165": [100, 2.0, 1.9, 2.1]}, {"C165": [150, 2.1, 1.9, 2.1]})
        self.assertEqual(out, {"C165": [10500, 0]})

    def test_unchanged_volume_is_left_out(self):
        self.assertEqual(flow.diff({"C165": [100, 2.0, 1.9, 2.1]}, {"C165": [100, 2.0, 1.9, 2.1]}), {})

    def test_contract_first_seen_counts_all_its_volume(self):
        self.assertEqual(flow.diff({}, {"P160": [10, 1.0, 1.0, 1.2]}), {"P160": [0, 1000]})

    def test_volume_that_went_backwards_is_a_stale_copy_and_counts_nothing(self):
        self.assertEqual(flow.diff({"C165": [900, 2.0, 1.9, 2.1]}, {"C165": [5, 2.0, 1.9, 2.1]}), {})

    def test_saved_snapshot_keeps_the_higher_volume(self):
        prev = {"C165": [900, 2.0, 1.9, 2.1], "P160": [10, 1.0, 0.9, 1.1]}
        cur = {"C165": [5, 2.0, 1.9, 2.1], "P160": [12, 1.0, 0.9, 1.1], "C170": [1, 0.5, 0.4, 0.6]}
        self.assertEqual(flow.merged(prev, cur), {"C165": [900, 2.0, 1.9, 2.1], "P160": [12, 1.0, 0.9, 1.1],
                                                  "C170": [1, 0.5, 0.4, 0.6]})


class SnapshotTests(unittest.TestCase):
    def test_keys_and_spot_and_newest_trade_time(self):
        snap = flow.snapshot(chain([row(165, 10, 2.0, 1.9, 2.1, at(10, 5, 7))], [row(162.5, 4, 1.0, 0.9, 1.1)]), DAY)
        self.assertEqual(snap["contracts"], {"C165": [10, 2.0, 1.9, 2.1], "P162.5": [4, 1.0, 0.9, 1.1]})
        self.assertEqual((snap["spot"], snap["as_of"], snap["expiry"]), (162.0, "10:05:07", EXPIRY))

    def test_contract_last_traded_yesterday_is_skipped(self):
        stale = row(165, 5000, 2.0, 1.9, 2.1, at(15, 59) - dt.timedelta(days=1))
        self.assertEqual(flow.snapshot(chain([stale], []), DAY)["contracts"], {})


class TmpFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [mock.patch.object(flow, "FLOW_DIR", root / "flow"),
                        mock.patch.object(flow, "LIST_PATH", root / "flow.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class RecordTests(TmpFlow):
    def test_first_look_is_only_a_starting_point_and_the_next_is_the_difference(self):
        self.assertIsNone(flow.record("NVDA", chain([row(165, 100, 2.0, 1.9, 2.1)], []), at(10, 1)))
        second = flow.record("NVDA", chain([row(165, 130, 2.1, 1.9, 2.1, at(10, 1, 40))], []), at(10, 2))
        self.assertEqual((second["t"], second["d"]), ("10:01:40", {"C165": [6300, 0]}))
        ticks = flow.read_ticks(flow.FLOW_DIR / "2026-11-13" / ("NVDA-%d.jsonl" % EXPIRY))
        self.assertEqual(len(ticks), 1)

    def test_nothing_traded_writes_no_line(self):
        c = chain([row(165, 100, 2.0, 1.9, 2.1)], [])
        flow.record("NVDA", c, at(10, 1))
        self.assertIsNone(flow.record("NVDA", c, at(10, 2)))

    def test_a_second_collector_seconds_later_does_not_count_twice(self):
        flow.record("NVDA", chain([row(165, 100, 2.0, 1.9, 2.1)], []), at(10, 1))
        again = flow.record("NVDA", chain([row(165, 150, 2.0, 1.9, 2.1)], []), at(10, 1, 5))
        self.assertIsNone(again)
        later = flow.record("NVDA", chain([row(165, 150, 2.0, 1.9, 2.1)], []), at(10, 2))
        self.assertEqual(later["d"], {"C165": [5000, 5000]})

    def test_stale_copy_then_fresh_copy_counts_the_trades_once(self):
        flow.record("NVDA", chain([row(165, 100, 2.0, 1.9, 2.1)], []), at(10, 1))
        self.assertIsNone(flow.record("NVDA", chain([row(165, 40, 2.0, 1.9, 2.1)], []), at(10, 2)))
        back = flow.record("NVDA", chain([row(165, 110, 2.0, 1.9, 2.1)], []), at(10, 3))
        self.assertEqual(back["d"], {"C165": [1000, 1000]})

    def test_after_a_long_pause_the_gap_is_not_dumped_into_one_minute(self):
        flow.record("NVDA", chain([row(165, 100, 2.0, 1.9, 2.1)], []), at(10, 1))
        flow.record("NVDA", chain([row(165, 110, 2.0, 1.9, 2.1)], []), at(10, 2))
        self.assertIsNone(flow.record("NVDA", chain([row(165, 9000, 2.0, 1.9, 2.1)], []), at(13, 0)))
        after = flow.record("NVDA", chain([row(165, 9010, 2.0, 1.9, 2.1)], []), at(13, 1))
        self.assertEqual(after["d"], {"C165": [1000, 1000]})

    def test_a_pause_before_any_trades_restarts_tracking_from_now(self):
        flow.record("NVDA", chain([], []), at(8, 0))
        flow.record("NVDA", chain([row(165, 5000, 2.0, 1.9, 2.1, at(11, 0))], []), at(11, 0, 30))
        state = flow.read_json(flow.FLOW_DIR / "2026-11-13" / ("NVDA-%d.last.json" % EXPIRY))
        self.assertEqual(state["since"], "11:00:00")

    def test_a_snapshot_file_in_the_wrong_shape_is_treated_as_missing(self):
        path = flow.FLOW_DIR / "2026-11-13" / ("NVDA-%d.last.json" % EXPIRY)
        path.parent.mkdir(parents=True)
        path.write_text('{"contracts": {}}')
        self.assertIsNone(flow.record("NVDA", chain([row(165, 100, 2.0, 1.9, 2.1)], []), at(10, 1)))

    def test_half_written_or_misshapen_lines_are_ignored(self):
        path = flow.FLOW_DIR / "x.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text('{"t":"10:00:00","spot":1,"d":{}}\n[1,2]\n{"t":"x","d":{}}\n{"t":"10:01')
        self.assertEqual(len(flow.read_ticks(path)), 1)

    def test_old_days_are_pruned(self):
        for name in ("2026-10-20", "2026-11-12"):
            (flow.FLOW_DIR / name).mkdir(parents=True)
        flow.prune(DAY)
        self.assertEqual([p.name for p in flow.FLOW_DIR.iterdir()], ["2026-11-12"])


TICKS = [
    {"t": "09:45:00", "spot": 161.0, "d": {"C165": [1000, 3000], "P160": [500, 100]}},
    {"t": "10:00:00", "spot": 162.0, "d": {"C165": [200, 100], "C170": [50, 0]}},
    {"t": "10:02:00", "spot": 163.0, "d": {"C165": [100, 400], "P160": [300, 0], "P157.5": [0, 20]}},
]


class ViewTests(unittest.TestCase):
    def test_short_window_sums_only_recent_lines(self):
        v = flow.view(TICKS, 1, 7)
        self.assertEqual(v["totals"]["call"], {"buy": 100, "sell": 400, "net": -300, "ratio": 0.25})
        self.assertEqual(v["totals"]["put"], {"buy": 300, "sell": 20, "net": 280, "ratio": 15.0})
        self.assertEqual((v["updated"], v["spot"]), ("10:02:00", 163.0))

    def test_day_window_sums_everything(self):
        self.assertEqual(flow.view(TICKS, 15, 7)["totals"]["call"]["buy"], 350)
        self.assertEqual(flow.view(TICKS, 0, 7)["totals"]["call"]["buy"], 1350)

    def test_rows_are_strikes_around_the_price_highest_first(self):
        v = flow.view(TICKS, 0, 1)
        self.assertEqual([r["strike"] for r in v["rows"]], [165.0, 160.0])
        self.assertEqual(v["rows"][0], {"strike": 165.0, "call": [1300, 3500], "put": [0, 0]})

    def test_totals_cover_strikes_that_are_not_shown(self):
        self.assertEqual(flow.view(TICKS, 0, 1)["totals"]["call"]["buy"], 1350)

    def test_rewinding_stops_at_that_time(self):
        v = flow.view(TICKS, 5, 7, at="10:00")
        self.assertEqual((v["updated"], v["spot"]), ("10:00:00", 162.0))
        self.assertEqual(v["totals"]["call"]["net"], 150)

    def test_no_selling_gives_no_ratio(self):
        self.assertIsNone(flow.view(TICKS[1:2], 0, 7)["totals"]["put"]["ratio"])

    def test_running_net_adds_up_through_the_day(self):
        self.assertEqual(flow.view(TICKS, 0, 7)["series"][1:],
                         [{"t": "10:00:00", "call": -1850, "put": 400}, {"t": "10:02:00", "call": -2150, "put": 680}])

    def test_no_lines_is_empty(self):
        v = flow.view([], 3, 7)
        self.assertTrue(v["empty"])
        self.assertEqual(v["rows"], [])


class ListTests(TmpFlow):
    def test_add_remove_and_no_duplicates(self):
        flow.add("$nvda")
        flow.add("NVDA")
        flow.add("tsla")
        self.assertEqual([i["symbol"] for i in flow.tracked()], ["NVDA", "TSLA"])
        self.assertEqual([i["symbol"] for i in flow.remove("nvda")], ["TSLA"])

    def test_bad_tickers_are_refused(self):
        for bad in ("../etc", "NVDA; rm", "", "TOOLONGX"):
            with self.assertRaises(flow.FlowError):
                flow.add(bad)

    def test_list_is_capped(self):
        for i in range(flow.MAX_SYMBOLS):
            flow.add("A" + chr(65 + i))
        with self.assertRaises(flow.FlowError):
            flow.add("ZZ")

    def test_add_many_takes_a_pasted_list(self):
        out = flow.add_many("nvda, $TSLA  spy;amd\nNVDA")
        self.assertEqual(out["added"], ["NVDA", "TSLA", "SPY", "AMD"])
        self.assertEqual([i["symbol"] for i in flow.tracked()], ["NVDA", "TSLA", "SPY", "AMD"])
        self.assertEqual(out["skipped"], [])

    def test_add_many_says_what_it_skipped(self):
        flow.add("NVDA")
        out = flow.add_many("NVDA ../etc QQQ")
        self.assertEqual(out["added"], ["QQQ"])
        self.assertEqual(out["skipped"], [{"symbol": "NVDA", "why": "already tracked"},
                                          {"symbol": "../ETC", "why": "not a ticker"}])

    def test_add_many_stops_at_the_cap(self):
        flow.add_many(" ".join("A" + chr(65 + i) for i in range(flow.MAX_SYMBOLS - 1)))
        out = flow.add_many("ZZ YY")
        self.assertEqual(out["added"], ["ZZ"])
        self.assertEqual(out["skipped"], [{"symbol": "YY", "why": "list is full (%d max)" % flow.MAX_SYMBOLS}])

    def test_add_many_with_nothing_typed_is_refused(self):
        with self.assertRaises(flow.FlowError):
            flow.add_many("  , ")

    def test_passed_expiry_falls_back_to_nearest(self):
        self.assertIsNone(flow.wanted_expiry({"symbol": "NVDA", "expiry": EXPIRY}, DAY + dt.timedelta(days=1)))
        self.assertEqual(flow.wanted_expiry({"symbol": "NVDA", "expiry": EXPIRY}, DAY), EXPIRY)


class PageAndCollectorTests(TmpFlow):
    def test_page_reads_what_the_collector_recorded(self):
        flow.add("NVDA")
        chains = iter([chain([row(165, 100, 2.0, 1.9, 2.1)], [row(160, 10, 1.0, 1.0, 1.2)]),
                       chain([row(165, 130, 2.1, 1.9, 2.1, at(10, 1, 40))], [row(160, 10, 1.0, 1.0, 1.2)])])
        clock_at = iter([at(10, 1), at(10, 2)])
        col = flow.Collector(fetch=lambda s, e, age: next(chains), now=lambda: next(clock_at))
        self.assertEqual(col.poll(), [])
        wrote = col.poll()
        self.assertEqual(wrote[0]["symbol"], "NVDA")
        page = flow.page("NVDA", 3, 7, None, None, at(10, 3))
        self.assertTrue(page["market_open"])
        self.assertEqual(page["view"]["totals"]["call"]["net"], 6300)
        self.assertEqual((page["view"]["date"], page["view"]["expiry"]), ("2026-11-13", EXPIRY))
        self.assertEqual(flow.page("NVDA", 0, 7, None, None, at(10, 3))["view"]["totals"]["put"]["sell"], 0)
        self.assertEqual(flow.page("NVDA", 0, 7, None, None, at(10, 3))["view"]["since"], "10:00:00")

    def test_a_failed_fetch_is_reported_then_cleared(self):
        flow.add("NVDA")

        def boom(s, e, age):
            raise AttributeError("Yahoo answered 429 with a list")   # any error: the collector must survive
        col = flow.Collector(fetch=boom, now=lambda: at(10, 1))
        self.assertEqual(col.poll(), [])
        self.assertIn("429", col.errors["NVDA"])
        col._fetch = lambda s, e, age: chain([row(165, 100, 2.0, 1.9, 2.1)], [])
        col.poll()
        self.assertEqual(col.errors, {})

    def test_five_minutes_without_a_good_read_sends_one_notice_then_one_back(self):
        flow.add("NVDA")
        notes, now = [], [at(10, 1)]

        def boom(s, e, age):
            raise OSError("dns")
        col = flow.Collector(fetch=boom, now=lambda: now[0], on_health=lambda t, b: notes.append(t))
        for m in range(1, 9):          # 10:01 .. 10:08, all failing
            now[0] = at(10, m)
            col.poll()
        self.assertEqual(notes, ["Option flow stopped: NVDA"])
        col._fetch = lambda s, e, age: chain([row(165, 100, 2.0, 1.9, 2.1)], [])
        now[0] = at(10, 9)
        col.poll()
        self.assertEqual(notes, ["Option flow stopped: NVDA", "Option flow is back: NVDA"])

    def test_a_long_pause_between_passes_is_reported_once(self):
        notes = []
        col = flow.Collector(fetch=lambda s, e, age: {}, on_health=lambda t, b: notes.append(t))
        self.assertIsNone(col.check_jump(at(11, 8)))
        self.assertIsNone(col.check_jump(at(11, 9)))
        self.assertEqual(col.check_jump(at(12, 55)), ("11:09", "12:55"))
        self.assertIsNone(col.check_jump(at(12, 56)))
        self.assertEqual(notes, ["Option flow paused 11:09–12:55"])

    def test_quiet_but_reading_is_not_a_stall(self):
        flow.add("NVDA")
        notes, now = [], [at(10, 1)]
        col = flow.Collector(fetch=lambda s, e, age: chain([row(165, 100, 2.0, 1.9, 2.1)], []), now=lambda: now[0],
                             on_health=lambda t, b: notes.append(t))
        for m in range(1, 12):
            now[0] = at(10, m)
            col.poll()
        self.assertEqual(notes, [])

    def test_page_refuses_bad_input(self):
        flow.add("NVDA")
        for args in (("NVDA", 7, 7, None, None), ("NVDA", 3, 99, None, None), ("NVDA", 3, 7, "noon", None),
                     ("NVDA", 3, 7, None, "../../x"), ("TSLA", 3, 7, None, None)):
            with self.assertRaises(flow.FlowError):
                flow.page(*args, at(10, 3))

    def test_empty_list_has_no_view(self):
        self.assertNotIn("view", flow.page(None, 3, 7, None, None, at(10, 3)))

    def test_collects_only_in_market_hours(self):
        self.assertFalse(flow.collecting(at(9, 29)))
        self.assertTrue(flow.collecting(at(16, 10)))
        self.assertFalse(flow.collecting(at(16, 20)))
        self.assertFalse(flow.collecting(dt.datetime(2026, 11, 14, 11, 0, tzinfo=NY)))


class ServerFlowTests(TmpFlow):
    def test_change_validates_and_polls_the_new_ticker(self):
        class RunNow:   # run the background read right away so the test can see it
            def __init__(self, target, daemon):
                self.target = target

            def start(self):
                self.target()

        with mock.patch.object(server.COLLECTOR, "poll") as poll, mock.patch.object(server.threading, "Thread", RunNow):
            out = server.flow_change({"op": "add", "symbol": "nvda"})
            poll.assert_called_once_with(only="NVDA")
            self.assertEqual(out["symbols"], [{"symbol": "NVDA", "expiry": None}])
            poll.reset_mock()
            out = server.flow_change({"op": "add", "symbol": "nvda, amd ../x"})
            poll.assert_called_once_with(only="AMD")
        self.assertEqual(out["added"], ["AMD"])
        self.assertEqual([k["why"] for k in out["skipped"]], ["already tracked", "not a ticker"])
        with self.assertRaises(server.BadInput):
            server.flow_change({"op": "explode", "symbol": "NVDA"})
        with self.assertRaises(server.BadInput):
            server.flow_change(["add", "NVDA"])
        with self.assertRaises(flow.FlowError):
            server.flow_change({"op": "remove", "symbol": "NVDA;x"})

    def test_page_suggests_watchlist_tickers_not_tracked_yet(self):
        flow.add("TSLA")
        with mock.patch.object(server.monitor, "load", return_value=["TSLA", "META", "MU"]):
            self.assertEqual(server.flow_suggestions(server.clock.now_ny()), ["META", "MU"])
        with mock.patch.object(server.monitor, "load", side_effect=OSError("gone")):
            self.assertEqual(server.flow_suggestions(server.clock.now_ny()), [])

    def test_page_numbers_must_be_numbers(self):
        with self.assertRaises(server.BadInput):
            server.flow_page({"window": "3; x"})


class YahooOnlyTests(TmpFlow):
    """Broker sign-in was removed: option chains come only from the free Yahoo source."""

    def test_fetch_chain_reads_the_yahoo_option_chain(self):
        with mock.patch.object(flow.optchain, "chain", return_value={"expiry": 1}) as yahoo:
            self.assertEqual(flow.fetch_chain("NVDA", 123, 30), {"expiry": 1})
        yahoo.assert_called_once_with("NVDA", 123, 30)

    def test_page_carries_no_broker_sign_in_state(self):
        out = flow.page(None, 3, 7, None, None, at(10, 3))
        self.assertEqual(set(out), {"symbols", "auto", "auto_skipped", "market_open", "windows"})

    def test_no_broker_module_ships(self):
        import importlib.util
        self.assertIsNone(importlib.util.find_spec("tracker." + "schw" + "ab"))
        self.assertFalse(hasattr(flow, "LIVE_POLL_S"))

    def test_cli_has_no_broker_sign_in_command(self):
        import track
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            track.build_parser().parse_args(["schw" + "ab", "status"])


if __name__ == "__main__":
    unittest.main()
