"""playstats: target before the stop, low-before-peak and time-to-peak buckets, swing holding days, stop table."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker import playstats  # noqa: E402
from test_plays_close_cap import D, minutes, play, ts  # noqa: E402


def dip_then_rip(dip, peak, pid, kind="call"):
    """Falls to 1 - dip by 10:30, then climbs to 1 + peak by 15:00."""
    down = minutes(D, (9, 47), (10, 30), lambda k: 1 - dip * k / 43)
    up = minutes(D, (10, 31), (15, 0), lambda k: (1 - dip) + (dip + peak) * k / 269)
    return {**play(D, down + up), "id": pid, "kind": kind, "status": "closed"}


class BucketTests(unittest.TestCase):
    def test_edges(self):
        self.assertEqual(playstats.bucket(-5, playstats.LOW_BUCKETS, below=True), "0 to -10%")
        self.assertEqual(playstats.bucket(-25, playstats.LOW_BUCKETS, below=True), "-20 to -30%")
        self.assertEqual(playstats.bucket(-80, playstats.LOW_BUCKETS, below=True), "-50% or worse")
        self.assertEqual(playstats.bucket(3, playstats.PEAK_BUCKETS), "0-5 min")
        self.assertEqual(playstats.bucket(300, playstats.PEAK_BUCKETS), "2 h+")


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.items = [dip_then_rip(0.05, 1.0, "a0000001"), dip_then_rip(0.25, 1.0, "a0000002"),
                      dip_then_rip(0.60, 1.0, "a0000003", "put")]
        self.r = playstats.report(self.items, 15, 30, date(2026, 12, 24))

    def test_target_first_only_counts_what_beat_the_stop(self):
        day = self.r["horizons"][0]
        allcut = day["cuts"][0]
        self.assertEqual((day["key"], allcut["n"], allcut["reached_25"], allcut["target_first"]), ("day", 3, 3, 1))
        self.assertEqual([b["n"] for b in allcut["low_before_peak"]], [1, 0, 1, 0, 1])
        self.assertEqual(allcut["time_to_peak"][-1]["n"], 3)          # every peak came 2 h+ after the alert
        self.assertEqual([c["cut"] for c in day["cuts"]], ["All", "Calls", "Puts", "Not Prime", "Index"])

    def test_wider_stops_keep_more_winners(self):
        stops = {r["stop"]: r["hits"][0] for r in self.r["horizons"][0]["stops"]}
        self.assertEqual(stops, {10: 1, 15: 1, 20: 1, 30: 2, 50: 2})

    def test_open_plays_mark_outcomes_in_progress_and_horizons_stay_apart(self):
        swing = {**dip_then_rip(0.05, 1.0, "b0000001"), "expiry": "2027-01-08"}
        nxt = minutes("2026-12-24", (9, 30), (12, 0), lambda k: 3.0 + k * 0.001)
        swing = {**swing, "path": swing["path"] + nxt, "status": "open"}
        r = playstats.report(self.items + [swing], 15, 30, date(2026, 12, 26))
        self.assertTrue(r["in_progress"])
        self.assertEqual([h["key"] for h in r["horizons"]], ["day", "swing"])
        held = r["horizons"][1]["cuts"][0]["held_to_peak"]
        self.assertEqual({b["label"]: b["n"] for b in held}["D+1"], 1)


if __name__ == "__main__":
    unittest.main()
