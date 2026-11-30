"""Pre-market numbers (gap, high, low), the 9:00 summary, and the pre-market-high alert."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import livealert as la  # noqa: E402
from tracker import premarket as pm  # noqa: E402

T0 = 1_796_000_400


def row(date, hhmm, o, h, l, c):
    return {"t": "%sT%s-05:00" % (date, hhmm), "date": date, "open": o, "high": h, "low": l, "close": c, "volume": 0}


ROWS = [row("2026-11-27", "15:55", 100, 101, 99.5, 100.0),
        row("2026-11-27", "16:30", 100, 100.2, 99.9, 100.1),        # after hours: not the previous close
        row("2026-11-30", "04:00", 101, 102.5, 100.8, 102.0),
        row("2026-11-30", "09:25", 102, 103.4, 101.9, 103.0),
        row("2026-11-30", "09:30", 103, 104, 102.5, 103.5)]         # regular session: not pre-market


class SummarizeTests(unittest.TestCase):
    def test_gap_high_low_from_pre_market_bars_only(self):
        p = pm.summarize(ROWS, "2026-11-30")
        self.assertEqual((p["high"], p["low"], p["last"], p["prev_close"]), (103.4, 100.8, 103.0, 100.0))
        self.assertEqual(p["gap_pct"], 3.0)
        self.assertEqual(p["as_of"], "09:25")

    def test_latest_day_by_default_and_none_without_bars(self):
        self.assertEqual(pm.summarize(ROWS)["date"], "2026-11-30")
        self.assertIsNone(pm.summarize(ROWS, "2026-12-01"))
        self.assertIsNone(pm.summarize([]))

    def test_summary_puts_the_biggest_gap_first(self):
        title, body = pm.summary([("SPY", {"gap_pct": 0.5, "high": 700}), ("MU", {"gap_pct": -4.2, "high": 600}),
                                  ("X", None)])
        self.assertIn("MU -4.2%", title)
        self.assertTrue(body.startswith("MU -4.2%"))
        self.assertIsNone(pm.summary([("X", None)]))


class PreMarketHighAlertTests(unittest.TestCase):
    LV = la.Levels("MU", None, None, 1.0, pm_high=650.0)

    def run_ticks(self, prices, window=False):
        st, kinds = la.fresh_state(), []
        for i, px in enumerate(prices):
            st, alerts = la.on_tick(st, self.LV, px, T0 + i * 10, window)
            kinds += [a.kind for a in alerts]
        return kinds

    def test_break_from_below_pings_once(self):
        self.assertEqual(self.run_ticks([648, 649, 651, 649, 652]), ["PMHIGH"])

    def test_opening_above_does_not_ping(self):
        self.assertEqual(self.run_ticks([655, 656]), [])

    def test_no_range_level_means_no_breakout_alerts(self):
        self.assertEqual(self.run_ticks([648, 651, 652], window=True), ["PMHIGH"])

    def test_levels_from_signal_keeps_pm_high_while_range_builds(self):
        lv = la.levels_from_signal({"symbol": "MU", "signal": "WAIT", "premarket": {"high": 650.4}}, 1.0)
        self.assertEqual((lv.level, lv.pm_high), (None, 650.4))


if __name__ == "__main__":
    unittest.main()
