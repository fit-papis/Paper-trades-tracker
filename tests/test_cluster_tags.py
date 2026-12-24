"""Opposite-side alerts within 5 minutes and several same-side alerts within 5 minutes."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import plays, playscan  # noqa: E402
from tracker.clock import NY  # noqa: E402


def at(hh, mm):
    return dt.datetime(2026, 12, 23, hh, mm, tzinfo=NY)


class ClusterTests(unittest.TestCase):
    def test_opposite_side_within_5_minutes_tags_both(self):
        call = plays.new_play("TSLA", "call", 390, "2026-12-23", 1.0, at(10, 0), "flow")
        put = plays.new_play("TSLA", "put", 385, "2026-12-23", 1.0, at(10, 4), "flow")
        new, items = playscan.cluster_tags(put, [call])
        self.assertIn(playscan.OPPOSITE_TAG, new["tags"])
        self.assertIn(playscan.OPPOSITE_TAG, items[0]["tags"])
        self.assertNotIn("tags", call)                                       # the stored play wasn't changed in place

    def test_far_apart_or_other_ticker_is_not_tagged(self):
        call = plays.new_play("TSLA", "call", 390, "2026-12-23", 1.0, at(10, 0), "flow")
        late = plays.new_play("TSLA", "put", 385, "2026-12-23", 1.0, at(10, 9), "flow")
        other = plays.new_play("NVDA", "put", 135, "2026-12-23", 1.0, at(10, 2), "flow")
        for p in (late, other):
            new, _ = playscan.cluster_tags(p, [call])
            self.assertNotIn(playscan.OPPOSITE_TAG, new.get("tags") or [])

    def test_a_repeat_within_5_minutes_marks_a_cluster(self):
        p = plays.new_play("TSLA", "call", 390, "2026-12-23", 1.0, at(10, 0), "flow")
        b = {"key": "C392.5", "kind": "call", "strike": 392.5, "premium": 90000, "side": "ask"}
        near = playscan._fold(p, b, at(10, 3), False)
        self.assertIn(playscan.SAME_SIDE_TAG, near["tags"])
        far = playscan._fold(p, b, at(10, 12), False)
        self.assertNotIn(playscan.SAME_SIDE_TAG, far.get("tags") or [])


if __name__ == "__main__":
    unittest.main()
