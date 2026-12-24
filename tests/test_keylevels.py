"""Key levels: max pain, corridor, flip distance, ladder, expected-move expiry, freshness and the daily store."""

import datetime as dt
import json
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


FIXTURE = json.loads((Path(__file__).resolve().parent / "fixtures" / "index_chain.json").read_text())


def chain(expiry, spot=FIXTURE["spot"]):
    return {"expiry": expiry, "expirations": [E0, E1, E7], "quote": {"regularMarketPrice": spot},
            "calls": FIXTURE["calls"], "puts": FIXTURE["puts"]}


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


class LevelsFreshnessTests(unittest.TestCase):
    def test_weekend_shows_last_session_as_stale(self):
        fri_close = dt.datetime(2026, 12, 18, 16, 0, tzinfo=NY)
        sat = dt.datetime(2026, 12, 19, 10, 19, tzinfo=NY)
        f = keylevels.levels_freshness(fri_close, sat, sat)
        self.assertEqual((f["state"], f["as_of"]), ("stale", "2026-12-18T16:00:00-05:00"))

    def test_worked_out_this_trading_morning_is_fresh(self):
        f = keylevels.levels_freshness(NOW - dt.timedelta(hours=17), NOW, NOW)
        self.assertEqual(f["state"], "fresh")

    def test_yesterdays_card_is_stale(self):
        f = keylevels.levels_freshness(NOW, NOW, NOW + dt.timedelta(days=1))
        self.assertEqual(f["state"], "stale")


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

    @staticmethod
    def price(symbol, now):
        return 100.0, now

    def test_saved_once_a_day_and_refresh_reads_again(self):
        self.calls = 0
        a = keylevels.get("spy", NOW, fetch=self.fetch, price=self.price)
        n = self.calls
        b = keylevels.get("SPY", NOW + dt.timedelta(hours=1), fetch=self.fetch, price=self.price)
        self.assertEqual(self.calls, n)
        self.assertEqual(a["call_wall"], b["call_wall"])
        keylevels.get("SPY", NOW, refresh=True, fetch=self.fetch, price=self.price)
        self.assertGreater(self.calls, n)

    def test_card_saved_by_an_older_version_is_worked_out_again(self):
        from tracker.skills import write_json
        write_json(keylevels._path(NOW.date().isoformat()), {"QQQ": {"symbol": "QQQ", "call_wall": 1.0, "freshness": {}}})
        self.calls = 0
        out = keylevels.get("QQQ", NOW, fetch=self.fetch, price=self.price)
        self.assertGreater(self.calls, 0)
        self.assertIn("built", out)

    def test_saved_card_is_measured_from_the_live_price(self):
        self.calls = 0
        keylevels.get("SPY", NOW, fetch=self.fetch, price=self.price)
        later = NOW + dt.timedelta(hours=2)
        out = keylevels.get("SPY", later, fetch=self.fetch, price=lambda sym, now: (101.5, now))
        self.assertEqual(out["spot"], 101.5)
        self.assertEqual(out["corridor"]["status"], "above call wall")
        self.assertEqual(out["ladder"][0]["key"], "spot")
        self.assertEqual(out["price_freshness"]["state"], "fresh")

    def test_no_live_price_keeps_saved_card(self):
        self.calls = 0
        out = keylevels.get("SPY", NOW, fetch=self.fetch, price=lambda sym, now: (None, None))
        self.assertEqual(out["spot"], 100.0)

    def test_failed_read_is_not_cached(self):
        def boom(symbol, expiry=None):
            raise optchain.ChainError("down")
        self.assertIn("error", keylevels.get("SPY", NOW, fetch=boom, price=self.price))
        self.calls = 0
        self.assertNotIn("error", keylevels.get("SPY", NOW, fetch=self.fetch, price=self.price))

    def test_failed_refresh_keeps_the_good_card(self):
        def boom(symbol, expiry=None):
            raise optchain.ChainError("down")
        self.calls = 0
        good = keylevels.get("SPY", NOW, fetch=self.fetch, price=self.price)
        out = keylevels.get("SPY", NOW + dt.timedelta(hours=1), refresh=True, fetch=boom, price=self.price)
        self.assertNotIn("error", out)
        self.assertEqual(out["call_wall"], good["call_wall"])
        self.assertIn("Refresh failed", out["freshness"]["reason"])
        again = keylevels.get("SPY", NOW + dt.timedelta(hours=2), fetch=self.fetch, price=self.price)
        self.assertEqual(again["built"], good["built"])     # the saved card was not overwritten

    def test_late_rebuild_carries_the_morning_regime(self):
        self.calls = 0
        morning = NOW.replace(hour=9, minute=1)
        first = keylevels.get("SPY", morning, fetch=self.fetch, price=self.price)
        late = keylevels.get("SPY", NOW.replace(hour=14, minute=5), refresh=True, fetch=self.fetch, price=self.price)
        self.assertEqual(late["premarket"]["regime"], first["regime"])
        self.assertTrue(late["premarket"]["built"].startswith(morning.date().isoformat() + "T09:01"))

    def test_retry_only_missing_or_failed_cards_in_hours(self):
        from tracker.skills import write_json
        day = NOW.replace(hour=10, minute=0)
        write_json(keylevels._path(day.date().isoformat()),
                   {"SPY": {"symbol": "SPY", "built": day.isoformat()}, "QQQ": {"symbol": "QQQ", "error": "x"}})
        self.assertEqual(keylevels.needs_retry(day), ["QQQ", "IWM"])
        self.assertEqual(keylevels.needs_retry(day.replace(hour=8, minute=59)), [])
        self.assertEqual(keylevels.needs_retry(day.replace(hour=16, minute=0)), [])
        self.calls = 0
        self.assertEqual(keylevels.retry_missing(day, fetch=self.fetch), [])
        self.assertEqual(keylevels.needs_retry(day), [])

    def test_bad_ticker(self):
        self.assertIn("error", keylevels.get("../x", NOW))


if __name__ == "__main__":
    unittest.main()
