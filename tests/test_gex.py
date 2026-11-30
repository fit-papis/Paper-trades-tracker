"""Dealer positioning estimate: gamma, walls, flip and the wall-in-the-way warning."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import gex  # noqa: E402

TODAY = dt.date(2026, 11, 30)
EXP = int(dt.datetime(2026, 12, 4, 21, tzinfo=dt.timezone.utc).timestamp())


def leg(strike, oi, iv=0.3):
    return {"strike": strike, "openInterest": oi, "impliedVolatility": iv}


class GexTests(unittest.TestCase):
    def test_gamma_peaks_at_the_money(self):
        self.assertGreater(gex.gamma(100, 100, 0.05, 0.3), gex.gamma(100, 110, 0.05, 0.3))
        self.assertEqual(gex.gamma(100, 100, 0, 0.3), 0.0)

    def test_walls_are_the_biggest_call_and_put_strikes(self):
        ch = {"expiry": EXP, "calls": [leg(105, 9000), leg(110, 500)], "puts": [leg(95, 8000), leg(90, 300)]}
        g = gex.levels([ch], 100.0, TODAY)
        self.assertEqual((g["call_wall"], g["put_wall"]), (105, 95))

    def test_call_heavy_chain_is_positive_and_put_heavy_negative(self):
        calls = {"expiry": EXP, "calls": [leg(100, 10000)], "puts": [leg(100, 100)]}
        puts = {"expiry": EXP, "calls": [leg(100, 100)], "puts": [leg(100, 10000)]}
        self.assertEqual(gex.levels([calls], 100.0, TODAY)["regime"], "positive")
        self.assertEqual(gex.levels([puts], 100.0, TODAY)["regime"], "negative")

    def test_flip_sits_between_put_and_call_heavy_strikes(self):
        ch = {"expiry": EXP, "calls": [leg(104, 10000)], "puts": [leg(96, 10000)]}
        flip = gex.levels([ch], 100.0, TODAY)["flip"]
        self.assertIsNotNone(flip)
        self.assertTrue(96 < flip < 104)

    def test_no_open_interest_is_an_error_not_a_crash(self):
        self.assertIn("error", gex.levels([{"expiry": EXP, "calls": [], "puts": []}], 100.0, TODAY))

    def test_wall_in_the_way_of_a_call_target(self):
        g = {"price": 100.0, "call_wall": 103, "put_wall": 95}
        self.assertIn("Call wall", gex.wall_in_the_way(g, "call", 105))
        self.assertIsNone(gex.wall_in_the_way(g, "call", 102))
        self.assertIsNone(gex.wall_in_the_way({"error": "x"}, "call", 105))


if __name__ == "__main__":
    unittest.main()
