"""The calendar strip, Released / Upcoming rows, the next release, earnings on the board."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import calview  # noqa: E402
from tracker.clock import NY  # noqa: E402

EVTS = [{"date": "2026-12-23", "time": "08:30", "kind": "pce", "label": "PCE 8:30 AM"},
        {"date": "2026-12-23", "time": "10:00", "kind": "gdp", "label": "GDP 10:00 AM"},
        {"date": "2026-12-24", "time": "08:30", "kind": "jobless_claims", "label": "Claims 8:30 AM"},
        {"date": "2026-12-25", "time": "00:00", "kind": "holiday", "label": "Market closed: Christmas"}]
EARN = [{"symbol": "NVDA", "date": "2026-12-28T16:05:00-05:00"}, {"symbol": "AMD", "date": "2026-12-28T16:05:00-05:00"}]


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.d = calview.page(dt.datetime(2026, 12, 23, 9, 0, tzinfo=NY), EVTS, EARN, {"NVDA"})

    def test_strip_skips_weekends_and_holidays_and_counts(self):
        self.assertEqual([s["label"] for s in self.d["strip"]], ["Wed 23", "Thu 24", "Mon 28", "Tue 29", "Wed 30"])
        wed = self.d["strip"][0]
        self.assertEqual((wed["events"], wed["high"], wed["today"]), (2, 2, True))
        self.assertTrue(self.d["strip"][3]["quiet"])
        self.assertEqual(self.d["strip"][2]["earnings"], 1)                 # board only: AMD left out

    def test_released_and_upcoming_and_next(self):
        rows = self.d["days"]["2026-12-23"]["releases"]
        self.assertEqual([r["status"] for r in rows], ["released", "upcoming"])
        self.assertEqual((self.d["next"]["kind"], self.d["next"]["in_min"]), ("gdp", 60))
        self.assertNotIn("holiday", [r["kind"] for d in self.d["days"].values() for r in d["releases"]])


if __name__ == "__main__":
    unittest.main()
