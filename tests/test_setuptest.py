"""ORB vs VWAP reclaim: entries and the option exit ladder."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import setuptest  # noqa: E402


def bars(date, closes, spread=0.05):
    out = []
    for i, c in enumerate(closes):
        h, m = divmod(9 * 60 + 30 + 5 * i, 60)
        out.append({"t": "%sT%02d:%02d:00-05:00" % (date, h, m), "date": date, "open": c, "high": c + spread,
                    "low": c - spread, "close": c, "volume": 1000})
    return out


class EntryTests(unittest.TestCase):
    def test_orb_breaks_above_the_range_after_10(self):
        day = bars("2026-11-27", [100] * 6 + [100.1] * 2 + [100.3] + [100.3] * 69)
        e = setuptest.orb_entry(day)
        self.assertEqual((e["side"], e["i"]), ("call", 6))

    def test_orb_skips_a_chase(self):
        day = bars("2026-11-27", [100] * 6 + [102] + [102] * 71)
        self.assertIsNone(setuptest.orb_entry(day))

    def test_vwap_reclaim_after_two_closes_under(self):
        day = bars("2026-11-27", [100] * 6 + [99.6, 99.6, 99.6, 100.4] + [100.4] * 68)
        e = setuptest.vwap_entry(day)
        self.assertEqual((e["side"], e["i"]), ("call", 9))


class LadderTests(unittest.TestCase):
    def test_stop_loses_15_percent(self):
        day = bars("2026-11-27", [100, 99.0, 99.0])
        self.assertEqual(setuptest.simulate(day, {"i": 0, "side": "call", "price": 100}, 25),
                         {"pct": -15.0, "exit": "stop"})

    def test_half_at_30_then_trail_from_breakeven(self):
        # +1.3% (option +32.5%) sells half at +30; the drop back to the entry trails out the rest at breakeven or better
        day = bars("2026-11-27", [100, 101.3, 100.0, 100.0], spread=0.0)
        r = setuptest.simulate(day, {"i": 0, "side": "call", "price": 100}, 25)
        self.assertEqual(r["exit"], "trail")
        self.assertGreaterEqual(r["pct"], 15.0)

    def test_put_wins_when_the_stock_falls(self):
        day = bars("2026-11-27", [100, 98.0, 98.0], spread=0.0)
        self.assertGreater(setuptest.simulate(day, {"i": 0, "side": "put", "price": 100}, 25)["pct"], 30)


class RunTests(unittest.TestCase):
    def test_bad_ticker_is_reported_not_fatal(self):
        def fetch(sym):
            if sym == "BAD":
                raise RuntimeError("no data")
            return bars("2026-11-27", [100] * 6 + [100.1] * 2 + [100.3] * 70)
        r = setuptest.run(["SPY", "BAD"], fetch, order_usd=1000)
        self.assertEqual(r["days"], 1)
        self.assertEqual(r["setups"]["orb"]["trades"], 1)
        self.assertTrue(r["errors"][0].startswith("BAD"))



class BetterTests(unittest.TestCase):
    def test_a_near_tie_names_no_winner(self):
        out = {"orb": {"trades": 100, "avg_pct": 0.1}, "vwap": {"trades": 100, "avg_pct": 0.0}}
        self.assertIsNone(setuptest.better(out))
        out["vwap"]["avg_pct"] = 2.0
        self.assertEqual(setuptest.better(out), "vwap")
        out["vwap"]["trades"] = 5
        self.assertIsNone(setuptest.better(out))


if __name__ == "__main__":
    unittest.main()
