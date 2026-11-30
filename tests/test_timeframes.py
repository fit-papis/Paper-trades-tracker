"""5-minute and 15-minute views: candles, trend, RSI and head-and-shoulders patterns."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import timeframes as tf  # noqa: E402

DAY = "2026-10-28"


def bar(minute, o, h, l, c, v=1000, day=DAY):
    return {"t": "%sT%02d:%02d-04:00" % (day, minute // 60, minute % 60), "date": day,
            "open": o, "high": h, "low": l, "close": c, "volume": v}


def from_lows(lows, highs, start=570, step=15):
    """Bars with these lows and highs; closes just under the highs."""
    return [bar(start + step * i, (h + l) / 2, h, l, h - 0.005) for i, (l, h) in enumerate(zip(lows, highs))]


# An ACHR-like inverse head and shoulders on 15-min bars: left shoulder 3.85, head 3.80, right shoulder 3.88,
# bounce highs (the neckline) about 3.93.
LOWS = [3.90, 3.88, 3.85, 3.87, 3.89, 3.86, 3.82, 3.80, 3.83, 3.86, 3.89, 3.90, 3.88, 3.89, 3.90]
HIGHS = [3.93, 3.92, 3.89, 3.91, 3.93, 3.90, 3.86, 3.84, 3.88, 3.91, 3.93, 3.92, 3.91, 3.915, 3.92]


class BarTests(unittest.TestCase):
    def test_aggregate_builds_complete_15_min_bars(self):
        five = [bar(570 + 5 * i, 10 + i, 11 + i, 9 + i, 10.5 + i, 100) for i in range(7)]
        out = tf.aggregate(five, 15)
        self.assertEqual(len(out), 2)  # the 10:00 bar has 1 of 3 parts: still forming
        self.assertEqual((out[0]["open"], out[0]["high"], out[0]["low"], out[0]["close"], out[0]["volume"]),
                         (10, 13, 9, 12.5, 300))
        self.assertTrue(out[1]["t"].endswith("09:45-04:00"))

    def test_ema_and_rsi(self):
        self.assertAlmostEqual(tf.ema([10] * 30, 9)[-1], 10)
        self.assertEqual(tf.rsi(list(range(1, 30))), 100.0)
        self.assertLess(tf.rsi(list(range(30, 1, -1))), 1)
        self.assertIsNone(tf.rsi([1, 2, 3]))

    def test_chart_bars_regroup_the_5_min_rows(self):
        rows = [{"t": "9:%02d" % m, "o": 1, "h": 2 + m / 100, "l": 0.5, "c": 1.5, "v": 10, "vw": 1.2, "up": True, "cd": m}
                for m in (30, 35, 40, 45)]
        out = tf.chart_bars(rows)
        self.assertEqual([(r["t"], r["v"], r["cd"]) for r in out], [("9:30", 30, 40), ("9:45", 10, 45)])


class PatternTests(unittest.TestCase):
    def test_finds_the_inverse_head_and_shoulders_forming(self):
        p = tf.patterns(from_lows(LOWS, HIGHS))
        self.assertEqual((p["kind"], p["bias"], p["status"]), ("inverse head and shoulders", "bullish", "forming"))
        self.assertEqual(p["head"], 3.80)
        self.assertAlmostEqual(p["neckline"], 3.93, delta=0.01)
        self.assertGreater(p["target"], p["neckline"])

    def test_close_above_the_neckline_is_a_breakout(self):
        p = tf.patterns(from_lows(LOWS + [3.92], HIGHS + [3.98]))
        self.assertEqual(p["status"], "broke out")

    def test_head_and_shoulders_top_is_bearish(self):
        mirrored = from_lows([8 - h for h in HIGHS], [8 - l for l in LOWS])
        p = tf.patterns(mirrored)
        self.assertEqual((p["kind"], p["bias"]), ("head and shoulders", "bearish"))
        self.assertLess(p["target"], p["neckline"])

    def test_a_plain_uptrend_has_no_pattern(self):
        self.assertIsNone(tf.patterns(from_lows([10 + i * 0.1 for i in range(20)], [10.2 + i * 0.1 for i in range(20)])))


class AnalyzeTests(unittest.TestCase):
    def test_both_timeframes_up_agree(self):
        five = [bar(570 + 5 * i, 10 + i * 0.05, 10.1 + i * 0.05, 9.95 + i * 0.05, 10.08 + i * 0.05) for i in range(60)]
        a = tf.analyze(five)
        self.assertEqual((a["5m"]["trend"], a["15m"]["trend"], a["agree"]), ("up", "up", True))
        self.assertIn("5-min: uptrend", a["5m"]["text"])

    def test_5_min_against_15_min_disagrees(self):
        down = [bar(570 + 5 * i, 20 - i * 0.1, 20.05 - i * 0.1, 19.85 - i * 0.1, 19.9 - i * 0.1) for i in range(57)]
        bounce = [bar(570 + 5 * (57 + i), 14.3 + i * 0.12, 14.45 + i * 0.12, 14.28 + i * 0.12, 14.42 + i * 0.12) for i in range(12)]
        a = tf.analyze(down + bounce)
        self.assertEqual((a["5m"]["trend"], a["15m"]["trend"], a["agree"]), ("up", "down", False))

    def test_too_few_bars(self):
        self.assertIsNone(tf.analyze([bar(570, 1, 1, 1, 1)])["agree"])


if __name__ == "__main__":
    unittest.main()
