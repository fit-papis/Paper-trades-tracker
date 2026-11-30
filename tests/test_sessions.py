"""Which part of the day it is, and each part's levels."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import sessions  # noqa: E402

DAY = "2026-10-28"


def bar(hhmm, o, h, l, c, v=1000):
    return {"t": "%sT%s-04:00" % (DAY, hhmm), "date": DAY, "open": o, "high": h, "low": l, "close": c, "volume": v}


def day_until(minute, high_at=None):
    out = []
    for m in range(570, minute, 5):
        h = 105.0 if m == high_at else 101.0
        out.append(bar("%02d:%02d" % divmod(m, 60), 100, h, 99, 100.5))
    return out


class SessionTests(unittest.TestCase):
    def test_session_boundaries(self):
        self.assertEqual([sessions.session_at(m) for m in (570, 629, 630, 899, 900, 955)],
                         ["open", "open", "midday", "midday", "power", "power"])

    def test_or_minutes_per_session(self):
        tcfg = {"or_minutes": 30, "open_or_minutes": 5}
        self.assertEqual((sessions.or_minutes("open", tcfg), sessions.or_minutes("midday", tcfg)), (5, 30))


class PowerTests(unittest.TestCase):
    def test_level_is_the_high_before_15_and_stop_sits_under_it(self):
        bars = day_until(900, high_at=720)
        pw = sessions.power_levels(bars, [100.2] * len(bars))
        self.assertEqual(pw["level"], 105.0)
        self.assertEqual((pw["stop"], pw["stop_why"]), (100.2, "VWAP"))

    def test_stop_falls_back_to_the_late_low_when_vwap_is_above_the_level(self):
        bars = day_until(900, high_at=720)
        pw = sessions.power_levels(bars, [106.0] * len(bars))
        self.assertEqual((pw["stop"], pw["stop_why"]), (99.0, "the 14:30-15:00 low"))

    def test_no_levels_before_the_morning_is_done(self):
        bars = day_until(880)
        self.assertIsNone(sessions.power_levels(bars, [100.0] * len(bars)))


class OpenTests(unittest.TestCase):
    def test_gap_up_holding_and_fading(self):
        held = [bar("09:30", 103, 104, 102.5, 103.5), bar("09:35", 103.5, 104.2, 103.2, 104)]
        self.assertIn("gap-and-go", sessions.open_context(held, 100.0)[0])
        faded = held + [bar("09:40", 104, 104, 102, 102.2)]
        self.assertIn("fade", sessions.open_context(faded, 100.0)[0])

    def test_gap_down_and_no_gap(self):
        self.assertIn("Gapped down", sessions.open_context([bar("09:30", 97, 98, 96, 97.5)], 100.0)[0])
        self.assertIn("no real gap", sessions.open_context([bar("09:30", 100.5, 101, 100, 100.8)], 100.0)[0])

    def test_describe_adds_todays_context(self):
        d = sessions.describe("open", [bar("09:30", 103, 104, 102.5, 103.5)], [103.3], 100.0)
        self.assertEqual(d["label"], "Opening hour")
        self.assertIn("First 5-min bar: high $104.00", " ".join(d["notes"]))


if __name__ == "__main__":
    unittest.main()
