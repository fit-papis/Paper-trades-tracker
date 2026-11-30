"""15-minute trend and trend-or-chop day."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import regime  # noqa: E402


def bar(date, minute, close, high=None, low=None, vol=1000):
    h, m = divmod(minute, 60)
    return {"t": "%sT%02d:%02d-05:00" % (date, h, m), "date": date, "open": close, "high": high or close + 0.1,
            "low": low or close - 0.1, "close": close, "volume": vol}


def day(date, closes, start=9 * 60 + 30, spread=0.1):
    return [bar(date, start + 5 * i, c, c + spread, c - spread) for i, c in enumerate(closes)]


class Trend15Tests(unittest.TestCase):
    def test_rising_closes_point_up_and_forming_bar_is_ignored(self):
        rows = day("2026-11-27", [100 + i * 0.1 for i in range(78)])
        t = regime.trend_15m(rows)
        self.assertEqual(t["side"], "up")
        self.assertEqual(len(regime.bars_15m(rows)), 26)
        today = day("2026-11-30", [100, 100.1])
        self.assertEqual(len(regime.bars_15m(today, now_min=9 * 60 + 40, today="2026-11-30")), 0)

    def test_too_few_bars_gives_nothing(self):
        self.assertIsNone(regime.trend_15m(day("2026-11-27", [100] * 30)))


class DayTypeTests(unittest.TestCase):
    def test_wide_first_hour_with_few_vwap_crosses_is_a_trend_day(self):
        past = day("2026-11-27", [100] * 78, spread=0.1)
        today = day("2026-11-30", [100 + i * 0.2 for i in range(24)], spread=0.1)
        d = regime.day_type(past + today, "2026-11-30", 11 * 60 + 30)
        self.assertEqual(d["type"], "trend")
        self.assertLessEqual(d["crosses"], 3)

    def test_narrow_choppy_first_hour_is_a_chop_day(self):
        past = day("2026-11-27", [100 + (i % 2) * 2 for i in range(78)], spread=0.5)
        today = day("2026-11-30", [100 + (0.05 if i % 2 else -0.05) for i in range(24)], spread=0.05)
        self.assertEqual(regime.day_type(past + today, "2026-11-30", 11 * 60 + 30)["type"], "chop")

    def test_nothing_before_the_first_hour_ends(self):
        self.assertIsNone(regime.day_type(day("2026-11-30", [100] * 6), "2026-11-30", 10 * 60))


if __name__ == "__main__":
    unittest.main()
