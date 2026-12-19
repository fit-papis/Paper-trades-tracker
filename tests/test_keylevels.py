"""Key levels: max pain, corridor, flip distance, ladder, expected-move expiry, freshness and the daily store."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import freshness, gex, indicators, keylevels, optchain  # noqa: E402
from tracker.clock import NY  # noqa: E402

NOW = dt.datetime(2026, 12, 21, 9, 0, tzinfo=NY)
TODAY = NOW.date()


def exp(day):
    return int(dt.datetime(day.year, day.month, day.day, 21, tzinfo=dt.timezone.utc).timestamp())


def leg(strike, oi, iv=0.2, bid=None, ask=None):
    return {"strike": strike, "openInterest": oi, "impliedVolatility": iv, "bid": bid, "ask": ask}


E0, E1, E7 = exp(TODAY), exp(TODAY + dt.timedelta(days=1)), exp(TODAY + dt.timedelta(days=7))


def chain(expiry, spot=100.0):
    return {"expiry": expiry, "expirations": [E0, E1, E7], "quote": {"regularMarketPrice": spot},
            "calls": [leg(100, 200, bid=1.9, ask=2.1), leg(101, 9000, bid=0.9, ask=1.1), leg(105, 500)],
            "puts": [leg(100, 150, bid=1.9, ask=2.1), leg(99, 8000, bid=0.4, ask=0.6), leg(95, 600)]}


class MaxPainTests(unittest.TestCase):
    def test_strike_that_pays_holders_least(self):
        ch = {"calls": [leg(100, 10), leg(110, 10)], "puts": [leg(90, 10), leg(100, 5)]}
        self.assertEqual(gex.max_pain(ch), 100)

    def test_no_open_interest_is_none_not_zero(self):
        self.assertIsNone(gex.max_pain({"calls": [leg(100, 0)], "puts": []}))


class CorridorTests(unittest.TestCase):
    def test_status_and_width(self):
        c = gex.corridor(728.41, 728.0, 727.0)
        self.assertEqual((c["status"], c["width"], c["width_pct"]), ("above call wall", 1.0, 0.14))
        self.assertEqual(gex.corridor(727.5, 728.0, 727.0)["status"], "inside")
        self.assertEqual(gex.corridor(726.0, 728.0, 727.0)["status"], "below put wall")

    def test_missing_wall_is_none(self):
        self.assertIsNone(gex.corridor(100.0, None, 99.0))


class LadderTests(unittest.TestCase):
    def test_highest_first_and_beyond_scale_flag(self):
        rows = keylevels.ladder(728.41, [("call_wall", 728.0), ("max_pain", 710.0), ("flip", None)])
        self.assertEqual([r["key"] for r in rows], ["spot", "call_wall", "max_pain"])
        cw, mp = rows[1], rows[2]
        self.assertEqual(cw["pct"], -0.06)
        self.assertFalse(cw["beyond"])
        self.assertTrue(mp["beyond"])
        self.assertEqual(mp["bar"], 1.0)

    def test_nearest_above_and_below(self):
        rows = keylevels.ladder(100.0, [("call_wall", 102.0), ("put_wall", 97.0), ("flip", 99.0)])
        n = keylevels.nearest(100.0, rows)
        self.assertEqual((n["above"]["key"], n["below"]["key"]), ("call_wall", "flip"))


class WeekExpiryTests(unittest.TestCase):
    def test_closest_to_seven_days_never_today(self):
        self.assertEqual(keylevels.week_expiry([E0, E1, E7], TODAY), E7)
        self.assertIsNone(keylevels.week_expiry([E0], TODAY))


class ComposeTests(unittest.TestCase):
    def test_full_card_from_fixture_chains(self):
        out = keylevels.compose("SPY", [chain(E0), chain(E1)], chain(E7), 100.0, TODAY, NOW, NOW)
        self.assertEqual((out["call_wall"], out["put_wall"]), (101, 99))
        self.assertEqual(out["corridor"]["status"], "inside")
        self.assertIn(out["regime"], ("positive", "negative"))
        self.assertEqual(out["max_pain"]["expiry"], TODAY.isoformat())
        em = out["expected_move"]
        self.assertEqual((em["move"], em["days"], em["low"], em["high"]), (4.0, 7, 96.0, 104.0))
        self.assertEqual(out["freshness"]["state"], "fresh")
        if out["flip"]:
            self.assertEqual(out["to_flip"]["usd"], round(out["flip"] - 100.0, 2))

    def test_flip_found_between_put_and_call_heavy_strikes(self):
        out = keylevels.compose("SPY", [chain(E0)], None, 100.0, TODAY, NOW, NOW)
        self.assertIsNotNone(out["flip"])
        self.assertTrue(95 < out["flip"] < 105)
        self.assertIsNone(out["expected_move"])

    def test_no_chain_is_unavailable_not_zero(self):
        out = keylevels.compose("SPY", [], None, None, TODAY, None, NOW)
        self.assertIn("error", out)
        self.assertEqual(out["freshness"]["state"], "unavailable")
        self.assertIsNone(out["spot"])


class FreshnessTests(unittest.TestCase):
    def test_states(self):
        self.assertEqual(freshness.stamp("x", NOW, NOW + dt.timedelta(minutes=5), 60)["state"], "stale")
        self.assertEqual(freshness.stamp("x", NOW, NOW + dt.timedelta(seconds=30), 60)["state"], "fresh")
        self.assertEqual(freshness.stamp("x", None, NOW, 60)["state"], "unavailable")
        self.assertEqual(freshness.same_day("x", NOW - dt.timedelta(days=1), NOW)["state"], "stale")


class IvRankTests(unittest.TestCase):
    def test_rank_matches_worked_example(self):
        hist = {"d%03d" % i: v for i, v in enumerate([28.5, 80.1] + [50.0] * 40)}
        self.assertEqual(indicators.iv_rank(hist, 51.0)["rank"], 44)   # (51-28.5)/(80.1-28.5) = 43.6


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(keylevels, "STORE", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def fetch(self, symbol, expiry=None):
        self.calls += 1
        return chain(expiry or E0)

    def test_saved_once_a_day_and_refresh_reads_again(self):
        self.calls = 0
        a = keylevels.get("spy", NOW, fetch=self.fetch)
        n = self.calls
        b = keylevels.get("SPY", NOW + dt.timedelta(hours=1), fetch=self.fetch)
        self.assertEqual(self.calls, n)
        self.assertEqual(a["call_wall"], b["call_wall"])
        keylevels.get("SPY", NOW, refresh=True, fetch=self.fetch)
        self.assertGreater(self.calls, n)

    def test_failed_read_is_not_cached(self):
        def boom(symbol, expiry=None):
            raise optchain.ChainError("down")
        self.assertIn("error", keylevels.get("SPY", NOW, fetch=boom))
        self.calls = 0
        self.assertNotIn("error", keylevels.get("SPY", NOW, fetch=self.fetch))

    def test_bad_ticker(self):
        self.assertIn("error", keylevels.get("../x", NOW))


if __name__ == "__main__":
    unittest.main()
