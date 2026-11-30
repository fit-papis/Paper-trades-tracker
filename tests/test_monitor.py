"""Your watchlist file and which symbols make the signal board."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import monitor  # noqa: E402


class WatchlistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(monitor, "MONITOR", Path(self.tmp.name) / "monitor.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_add_normalises_and_dedupes(self):
        monitor.add("$nvda")
        self.assertEqual(monitor.add("NVDA"), ["NVDA"])

    def test_remove(self):
        monitor.add("AAPL")
        monitor.add("KO")
        self.assertEqual(monitor.remove("aapl"), ["KO"])

    def test_rejects_bad_tickers_and_overflow(self):
        with self.assertRaises(ValueError):
            monitor.add("NOT A TICKER")
        for i in range(monitor.MAX_WATCH):
            monitor.add("Q" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[i])
        with self.assertRaises(ValueError):
            monitor.add("ZZZ")

    def test_day_entries_expire_and_week_entries_last_to_friday(self):
        tue, wed, sat = dt.date(2026, 10, 27), dt.date(2026, 10, 28), dt.date(2026, 10, 31)
        monitor.add_many([{"symbol": "NVDA", "note": "over 220"}], "day", tue)
        monitor.add_many([{"symbol": "TSLA"}], "week", tue)
        self.assertEqual(monitor.load("2026-10-27"), ["NVDA", "TSLA"])
        self.assertEqual(monitor.load(wed.isoformat()), ["TSLA"])
        self.assertEqual(monitor.load(sat.isoformat()), [])
        self.assertEqual(monitor.active("2026-10-27")[0]["note"], "over 220")

    def test_readding_extends_never_shortens(self):
        tue = dt.date(2026, 10, 27)
        monitor.add_many([{"symbol": "NVDA"}], "week", tue)
        res = monitor.add_many([{"symbol": "NVDA"}, {"symbol": "AMD"}], "day", tue)
        self.assertEqual((res["added"], res["extended"]), (["AMD"], ["NVDA"]))
        self.assertEqual(monitor.active("2026-10-27")[0]["until"], "2026-10-30")

    def test_old_symbols_file_is_kept_until_removed(self):
        monitor.write_json(monitor.MONITOR, {"symbols": ["KO"]})
        self.assertEqual(monitor.load("2030-01-01"), ["KO"])

    def test_clear(self):
        monitor.add("KO")
        self.assertEqual(monitor.clear(), [])
        self.assertEqual(monitor.load(), [])


class BoardSymbolsTests(unittest.TestCase):
    def test_held_then_plan_then_focus_then_watch_without_duplicates(self):
        files = {"plan.json": {"date": "2026-10-27", "symbol": "TSLA"},
                 "focus.json": {"date": "2026-10-27", "hits": [{"symbol": "TSLA"}, {"symbol": "SOFI"}]}}
        with mock.patch.object(monitor, "read_json", side_effect=lambda p: files.get(Path(p).name)), \
                mock.patch.object(monitor, "load", return_value=["SOFI", "KO"]):
            pairs = monitor.board_symbols("2026-10-27", {"AAPL": {}})
        self.assertEqual(pairs, [("AAPL", "held"), ("TSLA", "plan"), ("SOFI", "focus"), ("KO", "watch")])

    def test_an_old_focus_list_stays_off_the_board(self):
        files = {"focus.json": {"date": "2026-10-27", "hits": [{"symbol": "SOFI"}]}}
        with mock.patch.object(monitor, "read_json", side_effect=lambda p: files.get(Path(p).name)), \
                mock.patch.object(monitor, "load", return_value=["KO"]):
            self.assertEqual(monitor.board_symbols("2026-10-30", {}), [("KO", "watch")])

    def test_practice_mode_uses_your_real_watchlist(self):
        self.assertEqual(monitor.WATCHLIST_FILE, monitor.APP_ROOT / "trader" / "monitor.json")


if __name__ == "__main__":
    unittest.main()


class CalloutBoardTests(unittest.TestCase):
    DAY = {"handle": "@example_trader",
           "calls": [{"symbol": "STX", "above": 652, "up_targets": [], "below": None, "down_targets": [],
                      "condition": {"symbol": "SNDK", "dir": "up", "dollars": 100.0}, "text": "stx 652 only if sndk up 100"}],
           "notes": [{"text": "relax watch snkd", "mentions": ["STX"]}, {"text": "election today", "mentions": []}]}

    def test_attaches_levels_and_gates_on_the_other_ticker(self):
        results = [{"symbol": "STX", "price": 660.0, "change_pct": 2.0, "signal": "WAIT"},
                   {"symbol": "SNDK", "price": 1150.0, "change_pct": 4.5, "signal": "WAIT"},
                   {"symbol": "KO", "price": 70.0, "change_pct": 0.1, "signal": "WAIT"}]
        out = monitor.with_callouts(results, self.DAY)
        stx = out[0]["callout"]
        self.assertEqual((stx["state"], stx["on"]), ("OVER", False))  # SNDK up ~$49, not $100
        self.assertEqual(stx["post"], "stx 652 only if sndk up 100")
        self.assertEqual(stx["notes"], ["relax watch snkd"])
        self.assertEqual(out[0]["signal"], "WAIT")  # their levels never change your signal
        self.assertNotIn("callout", out[2])
        self.assertNotIn("callout", results[0])  # inputs untouched

    def test_callout_tickers_join_the_board(self):
        with mock.patch.object(monitor, "callout_day", return_value=self.DAY), \
             mock.patch.object(monitor, "load", return_value=["STX", "KO"]), \
             mock.patch.object(monitor, "read_json", return_value={}):
            pairs = monitor.board_symbols("2026-11-03", {})
        self.assertEqual(pairs, [("STX", "watch"), ("KO", "watch")])
        with mock.patch.object(monitor, "callout_day", return_value=self.DAY), \
             mock.patch.object(monitor, "load", return_value=[]), \
             mock.patch.object(monitor, "read_json", return_value={}):
            self.assertEqual(monitor.board_symbols("2026-11-03", {}), [("STX", "callout")])
