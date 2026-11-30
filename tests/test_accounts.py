"""Parsing pasted posts into calls, and scoring calls against daily bars."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import accounts, server  # noqa: E402


def bar(date, close, high=None, low=None):
    return {"date": date, "close": close, "high": high if high is not None else close, "low": low if low is not None else close}


class ParseTests(unittest.TestCase):
    def test_single_ticker_with_levels(self):
        calls = accounts.parse_post("Starter in $NVDA @ 218.5, stop 214, pt 228")
        self.assertEqual(calls, [{"symbol": "NVDA", "side": "long", "options": False, "entry": 218.5, "stop": 214.0, "target": 228.0}])

    def test_several_tickers_get_no_prices(self):
        calls = accounts.parse_post("Took profits on $TSLA and $AMD at 400")
        self.assertEqual([(c["symbol"], c["side"], c["entry"]) for c in calls], [("TSLA", "exit", None), ("AMD", "exit", None)])

    def test_watch_is_not_a_buy(self):
        self.assertEqual(accounts.parse_post("Watching $AMD for a push, calls if it breaks")[0]["side"], "watch")

    def test_options_flagged(self):
        self.assertTrue(accounts.parse_post("$SPY 580c 11/1")[0]["options"])
        self.assertFalse(accounts.parse_post("Long $KO here")[0]["options"])

    def test_duplicate_cashtags_once_and_empty_text_refused(self):
        self.assertEqual(len(accounts.parse_post("$KO $ko $KO")), 1)
        with self.assertRaises(ValueError):
            accounts.parse_post("   ")

    def test_handles(self):
        self.assertEqual(accounts.norm_handle("https://x.com/example_copier"), "@example_copier")
        self.assertEqual(accounts.norm_handle("example_copier"), "@example_copier")
        with self.assertRaises(ValueError):
            accounts.norm_handle("https://evil.com/x")

    def test_posted_time_not_in_future(self):
        now = dt.datetime(2026, 10, 27, 12, 0)
        self.assertEqual(accounts.parse_posted("2026-10-27 09:41", now), "2026-10-27T09:41")
        with self.assertRaises(ValueError):
            accounts.parse_posted("2026-10-28 09:41", now)


class ScoreTests(unittest.TestCase):
    BARS = [bar("2026-10-19", 100), bar("2026-10-20", 102, high=103, low=99), bar("2026-10-21", 104, high=106, low=101),
            bar("2026-10-22", 103), bar("2026-10-23", 105), bar("2026-10-26", 107)]

    def call(self, **kw):
        base = {"symbol": "X", "side": "long", "posted_at": "2026-10-19T10:00", "price_posted": 100.0, "stop": 98.0, "target": 105.0}
        return {**base, **kw}

    def test_moves_and_target_first(self):
        r = accounts.score_call(self.call(), self.BARS)
        self.assertTrue(r["scored"])
        self.assertEqual((r["move_1d"], r["move_5d"], r["move_20d"]), (2.0, 7.0, None))
        self.assertEqual(r["best_5d"], 7.0)
        self.assertEqual(r["worst_5d"], -1.0)
        self.assertEqual(r["first_hit"], "target")

    def test_stop_first_when_a_day_touches_both(self):
        r = accounts.score_call(self.call(stop=99.5, target=102.5), self.BARS)
        self.assertEqual(r["first_hit"], "stop")

    def test_levels_that_dont_fit_the_price(self):
        self.assertEqual(accounts.score_call(self.call(target=90.0), self.BARS)["first_hit"], "levels don't fit the price")

    def test_only_clear_buys_are_scored(self):
        for side in ("watch", "exit", None, "short"):
            self.assertFalse(accounts.score_call(self.call(side=side), self.BARS)["scored"])

    def test_realized_from_their_exit(self):
        self.assertEqual(accounts.score_call(self.call(exit_price=104.0), self.BARS)["realized_pct"], 4.0)

    def test_scorecard_and_entry_mismatch(self):
        rows = [accounts.score_call(self.call(), self.BARS), accounts.score_call(self.call(side="watch"), self.BARS)]
        c = accounts.scorecard(rows)
        self.assertEqual((c["calls"], c["scored"], c["up_1d_pct"], c["target_first"]), (2, 1, 100.0, 1))
        self.assertEqual(accounts.entry_mismatch({"entry": 188.2, "price_posted": 345.0}), -45.45)
        self.assertIsNone(accounts.entry_mismatch({"entry": 101.0, "price_posted": 100.0}))


class ServerAccountTests(unittest.TestCase):
    def test_paste_text_is_one_argument_and_cannot_be_a_flag(self):
        args = server.build_args("account_paste", {"handle": "example_copier", "text": "--posted x $NVDA", "posted": "2026-10-27 09:41"})
        self.assertEqual(args[:3], ["account", "paste", "@example_copier"])
        self.assertEqual(args[3], "--text=--posted x $NVDA")
        with self.assertRaises(server.BadInput):
            server.build_args("account_paste", {"handle": "a", "text": "x" * 1001})


if __name__ == "__main__":
    unittest.main()
