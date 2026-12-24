"""Session recap: which day, tiles, trades by band, SPY levels touched."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import recap, tradestats  # noqa: E402
from tracker.clock import NY  # noqa: E402
from tests.test_tradestats import CFG, PATH, SOLD, trade  # noqa: E402


def rows():
    stopped = {**tradestats._row(trade(sells=SOLD), "aaaa0001", "closed"),
               "outcome": tradestats.outcome(trade(sells=SOLD), PATH, CFG), "pnl": 40.0}
    unpriced = {**tradestats._row(trade("bbbb0002", "2026-12-18T11:30-05:00"), "bbbb0002", "open"),
                "outcome": None, "pnl": None, "context": {"window": "closing", "cost": 2000, "max_order": 1000}}
    old = {**tradestats._row(trade("cccc0003", "2026-12-17T10:30-05:00"), "cccc0003", "closed"), "outcome": None, "pnl": -50.0}
    return [old, stopped, unpriced]


ORB = {"day": "2026-12-18", "candles": [["2026-12-18T09:30-05:00", 100, 101, 99.5, 100.5, 1],
                                        ["2026-12-18T09:35-05:00", 100.5, 102.2, 100.4, 102, 1]],
       "range": {"high": 101, "low": 99.5}, "prev_close": 99.0, "levels": {"flip": 95, "call_wall": 102, "put_wall": None}}


class RecapTests(unittest.TestCase):
    def test_which_day(self):
        fri_close = dt.datetime(2026, 12, 18, 16, 6, tzinfo=NY)
        self.assertEqual(recap.recap_day(fri_close), "2026-12-18")
        self.assertEqual(recap.recap_day(dt.datetime(2026, 12, 18, 15, 0, tzinfo=NY)), "2026-12-17")
        self.assertEqual(recap.recap_day(dt.datetime(2026, 12, 19, 10, 0, tzinfo=NY)), "2026-12-18")
        self.assertEqual(recap.recap_day(fri_close, "2026-12-01"), "2026-12-01")

    def test_build(self):
        out = recap.build(rows(), CFG, "2026-12-18", ORB)
        self.assertEqual(out["tiles"], {"trades": 2, "wins": 1, "closed": 1, "pnl": 40.0, "rules_broken": 1})
        self.assertEqual([g["band"] for g in out["groups"]], ["stopped", "unpriced"])
        hits = {t["level"]: t["at"] for t in out["spy"]["touched"]}
        self.assertEqual(hits, {"Range high": "09:30", "Range low": "09:30", "Previous close": None,
                                "Gamma flip": None, "Call wall": "09:35"})
        self.assertIsNone(out["spy_note"])

    def test_no_spy_bars_for_old_days(self):
        out = recap.build(rows(), CFG, "2026-12-17", ORB)
        self.assertIsNone(out["spy"])
        self.assertIn("aren't available", out["spy_note"])
        self.assertEqual(out["tiles"]["pnl"], -50.0)

    def test_page_survives_a_chart_failure(self):
        def boom(*a):
            raise RuntimeError("down")
        out = recap.page(CFG, None, dt.datetime(2026, 12, 18, 16, 10, tzinfo=NY), lambda cfg: rows(), boom)
        self.assertEqual((out["day"], out["final"], out["tiles"]["trades"]), ("2026-12-18", True, 2))
        self.assertEqual(out["close"], "16:00")
        self.assertEqual(out["coverage"]["spy"]["state"], "unavailable")
        self.assertTrue(out["coverage"]["spy"]["reason"])
        self.assertEqual(out["coverage"]["session"]["state"], "observed")

    def test_open_session_is_pending(self):
        out = recap.page(CFG, "2026-12-18", dt.datetime(2026, 12, 18, 11, 0, tzinfo=NY), lambda cfg: rows(), lambda *a: ORB)
        self.assertEqual(out["coverage"]["session"]["state"], "pending")


if __name__ == "__main__":
    unittest.main()
