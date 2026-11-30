"""Reading tickers out of a pasted watchlist, and when they expire."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import watchtext  # noqa: E402

UNIVERSE = {"NVDA", "TSLA", "AMD", "AAPL", "IT", "ON", "ALL", "AI", "BRK.B", "SOFI", "PLTR"}


def syms(text):
    return [f["symbol"] for f in watchtext.parse(text, UNIVERSE)["found"]]


class ParseTests(unittest.TestCase):
    def test_comma_and_newline_lists(self):
        self.assertEqual(syms("NVDA, TSLA, AMD"), ["NVDA", "TSLA", "AMD"])
        self.assertEqual(syms("- NVDA\n- TSLA\n• AMD"), ["NVDA", "TSLA", "AMD"])

    def test_lowercase_only_on_list_lines(self):
        self.assertEqual(syms("nvda tsla amd"), ["NVDA", "TSLA", "AMD"])
        self.assertEqual(syms("i like nvda a lot today"), [])

    def test_cashtags_always_count(self):
        self.assertEqual(syms("watching $pltr and $ZZZZ into earnings"), ["PLTR", "ZZZZ"])

    def test_everyday_words_need_a_dollar_sign(self):
        self.assertEqual(syms("IT is ON watch, ALL in on AI"), [])
        self.assertEqual(syms("$IT and $ON"), ["IT", "ON"])

    def test_prose_with_prices_keeps_the_note(self):
        out = watchtext.parse("NVDA breakout over 220, stop 214\nTSLA", UNIVERSE)["found"]
        self.assertEqual(out[0], {"symbol": "NVDA", "note": "NVDA breakout over 220, stop 214"})
        self.assertEqual(out[1], {"symbol": "TSLA", "note": ""})

    def test_unknown_caps_are_reported_not_added(self):
        out = watchtext.parse("XYZQ looks good, so does SOFI. Also SPY.", UNIVERSE)
        self.assertEqual([f["symbol"] for f in out["found"]], ["SOFI", "SPY"])
        self.assertEqual(out["skipped"], ["XYZQ"])

    def test_dot_class_shares_and_dedup(self):
        self.assertEqual(syms("BRK.B, $brk.b, NVDA NVDA"), ["BRK.B", "NVDA"])

    def test_too_long(self):
        with self.assertRaises(ValueError):
            watchtext.parse("A" * (watchtext.MAX_TEXT + 1), UNIVERSE)


class ExpiryTests(unittest.TestCase):
    TUE, SAT = dt.date(2026, 10, 27), dt.date(2026, 10, 31)

    def test_day_week_keep(self):
        self.assertEqual(watchtext.expiry("day", self.TUE), "2026-10-27")
        self.assertEqual(watchtext.expiry("week", self.TUE), "2026-10-30")
        self.assertIsNone(watchtext.expiry("keep", self.TUE))

    def test_weekend_looks_at_the_coming_week(self):
        self.assertEqual(watchtext.expiry("day", self.SAT), "2026-11-02")
        self.assertEqual(watchtext.expiry("week", self.SAT), "2026-11-06")

    def test_bad_span(self):
        with self.assertRaises(ValueError):
            watchtext.expiry("month", self.TUE)


if __name__ == "__main__":
    unittest.main()
