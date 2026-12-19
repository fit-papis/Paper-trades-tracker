"""Index lean timeline: sides per bar, rules R1-R6, segments and reads."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import bars, leanline, tradectx  # noqa: E402
from tracker.clock import NY  # noqa: E402

DAY = "2026-12-18"


def mk(closes, start="09:30", vol=1000):
    """5-minute bars with high/low 0.1 around each close."""
    h, m = map(int, start.split(":"))
    out = []
    for n, c in enumerate(closes):
        t = dt.datetime(2026, 12, 18, h, m, tzinfo=NY) + dt.timedelta(minutes=5 * n)
        out.append({"t": t.isoformat(), "open": c, "high": c + 0.1, "low": c - 0.1, "close": c, "volume": vol})
    return out


RANGE = [100.0, 100.5, 100.2, 99.8, 100.4, 100.1]     # 9:30-9:55: range 99.7-100.6


class RulesTests(unittest.TestCase):
    def test_each_rule(self):
        cases = {("up", "up"): "R1", ("up", "mixed"): "R2", ("down", "down"): "R3", ("mixed", "down"): "R4",
                 ("up", "down"): "R5", ("mixed", "mixed"): "R6"}
        for pair, rid in cases.items():
            self.assertEqual(tradectx.lean_from_sides(*pair)["rule_id"], rid, pair)
        self.assertEqual(tradectx.lean_from_sides("up", "mixed")["weight"], "half")
        self.assertEqual(tradectx.lean_from_sides("up", "down")["posture"], "sit_aside")
        self.assertIsNone(tradectx.lean_from_sides(None, "up")["lean"])


class SidesTests(unittest.TestCase):
    def test_nothing_before_the_range_is_set(self):
        self.assertEqual(leanline.sides(mk(RANGE[:4]), 30), {})

    def test_sides_after_the_range(self):
        s = leanline.sides(mk(RANGE + [101.5, 100.2, 98.0]), 30)
        self.assertEqual([s[m][1] for m in sorted(s)], ["up", "mixed", "down"])
        self.assertEqual(min(s), 10 * 60 + 5)        # the 10:00 bar closes at 10:05

    def test_forming_bar_is_left_out(self):
        s = leanline.sides(mk(RANGE + [101.5, 101.6]), 30, now_min=10 * 60 + 7)
        self.assertEqual(list(s), [10 * 60 + 5])


class TimelineTests(unittest.TestCase):
    def test_changes_segments_and_reads(self):
        spy = mk(RANGE + [101.5, 101.6, 101.7, 98.0])
        qqq = mk(RANGE + [100.2, 101.5, 101.6, 101.7])
        t = leanline.timeline(spy, qqq, 30)
        self.assertEqual([(c["time"], c["rule_id"]) for c in t["changes"]],
                         [("10:05", "R2"), ("10:10", "R1"), ("10:20", "R5")])
        self.assertEqual([(s["lean"], s["start"], s["end"]) for s in t["segments"]],
                         [("calls", 605, 610), ("calls", 610, 620), ("neither", 620, 620)])
        self.assertIn("10:20 · Neither · sit aside", t["changes"][-1]["read"])
        self.assertIn("half weight", t["changes"][0]["read"])
        self.assertEqual(t["now"]["rule_id"], "R5")

    def test_empty_before_ten(self):
        t = leanline.timeline(mk(RANGE[:3]), mk(RANGE[:3]), 30)
        self.assertEqual((t["changes"], t["now"]), ([], None))


class PageTests(unittest.TestCase):
    def setUp(self):
        leanline._cache.clear()

    def test_weekend_shows_last_session_as_stale(self):
        rows = mk(RANGE + [101.5, 101.6])
        sat = dt.datetime(2026, 12, 19, 10, 0, tzinfo=NY)
        out = leanline.page(30, sat, load=lambda s, d: rows)
        self.assertEqual((out["day"], out["live"], out["freshness"]["state"]), (DAY, False, "stale"))
        self.assertEqual(out["now"]["rule_id"], "R1")

    def test_bars_down_is_an_error_not_an_empty_lane(self):
        def boom(s, d):
            raise bars.BarsError("down")
        out = leanline.page(30, dt.datetime(2026, 12, 18, 11, 0, tzinfo=NY), load=boom)
        self.assertEqual(out["freshness"]["state"], "unavailable")
        self.assertIn("error", out)


if __name__ == "__main__":
    unittest.main()
