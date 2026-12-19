"""Workspace chart data: previous close, range, chase limit, levels and freshness."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import bars, orbdata  # noqa: E402
from tracker.clock import NY  # noqa: E402


def mk(day, closes, start=(9, 30)):
    y, m, d = map(int, day.split("-"))
    out = []
    for n, c in enumerate(closes):
        t = dt.datetime(y, m, d, *start, tzinfo=NY) + dt.timedelta(minutes=5 * n)
        out.append({"t": t.isoformat(), "open": c, "high": c + 0.1, "low": c - 0.1, "close": c, "volume": 100})
    return out


ROWS = mk("2026-12-17", [99.0, 98.5]) + mk("2026-12-18", [100.0, 100.5, 100.2, 99.8, 100.4, 100.1, 101.5])
LEVELS = {"flip": 98.0, "call_wall": 102.0, "put_wall": 99.0, "max_pain": {"price": 97.0},
          "freshness": {"state": "fresh"}}


class OrbDataTests(unittest.TestCase):
    def test_prev_close_is_the_day_before(self):
        self.assertEqual(orbdata.prev_close(ROWS, "2026-12-18"), 98.5)
        self.assertIsNone(orbdata.prev_close(ROWS, "2026-12-17"))

    def test_compose_after_the_session(self):
        now = dt.datetime(2026, 12, 19, 10, 0, tzinfo=NY)
        d = orbdata.compose("SPY", ROWS, "2026-12-18", False, 30, 1.0, LEVELS, now)
        self.assertEqual((d["range"]["high"], d["range"]["low"]), (100.6, 99.7))
        self.assertEqual(d["chase_limit"], round(100.6 * 1.01, 2))
        self.assertEqual(len(d["candles"]), len(d["vwap"]))
        self.assertEqual(d["levels"]["max_pain"], 97.0)
        self.assertEqual(d["freshness"]["state"], "stale")
        self.assertEqual(d["close"], "16:00")
        self.assertEqual(orbdata.compose("SPY", [], "2026-12-24", False, 30, 1.0, {}, now)["close"], "13:00")

    def test_live_leaves_out_future_bars_and_missing_levels_are_none(self):
        now = dt.datetime(2026, 12, 18, 9, 47, tzinfo=NY)
        d = orbdata.compose("SPY", ROWS, "2026-12-18", True, 30, 1.0, {"error": "x"}, now)
        self.assertEqual(len(d["candles"]), 4)                 # 9:30, 9:35, 9:40, 9:45 (forming)
        self.assertIsNone(d["range"])                          # range builds until 10:00
        self.assertIsNone(d["chase_limit"])
        self.assertEqual(d["levels"], {"flip": None, "call_wall": None, "put_wall": None, "max_pain": None})
        self.assertEqual(d["levels_state"], "unavailable")

    def test_page_errors(self):
        now = dt.datetime(2026, 12, 18, 11, 0, tzinfo=NY)
        self.assertIn("error", orbdata.page("../x", 30, 1.0, now))

        def boom(s, d):
            raise bars.BarsError("down")
        out = orbdata.page("SPY", 30, 1.0, now, load=boom, get_levels=lambda s, n: {})
        self.assertEqual(out["freshness"]["state"], "unavailable")

    def test_page_shows_last_session_on_weekend(self):
        sat = dt.datetime(2026, 12, 19, 10, 0, tzinfo=NY)
        out = orbdata.page("SPY", 30, 1.0, sat, load=lambda s, d: ROWS, get_levels=lambda s, n: LEVELS)
        self.assertEqual((out["day"], out["live"]), ("2026-12-18", False))


if __name__ == "__main__":
    unittest.main()
