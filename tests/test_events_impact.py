"""The macro calendar: release kinds, impact levels, rule-made dates, the news filter and Next 24 hours."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import events, playfilters  # noqa: E402
from tracker.clock import NY  # noqa: E402


def kinds(day):
    return sorted(e["kind"] for e in events.on_day(day))


class CalendarTests(unittest.TestCase):
    def test_dec_23_pce_and_gdp_and_dec_24_claims(self):
        self.assertEqual(kinds("2026-12-23"), ["gdp", "pce"])
        self.assertEqual(kinds("2026-12-24"), ["early_close", "jobless_claims"])

    def test_official_dates(self):
        self.assertIn("ppi", kinds("2027-01-14"))
        self.assertIn("retail_sales", kinds("2027-01-15"))
        self.assertEqual(sorted(set(kinds("2027-01-28")) & {"gdp", "pce"}), ["gdp", "pce"])

    def test_rule_dates(self):
        self.assertEqual(kinds("2026-12-30"), ["fomc_minutes"])                  # Dec 9 decision + 3 weeks
        self.assertEqual(kinds("2027-01-04"), ["ism"])                           # Jan 1 is a holiday
        self.assertIn("jobless_claims", kinds("2027-11-24"))                    # Thanksgiving week: Wednesday
        self.assertNotIn("jobless_claims", kinds("2027-11-25"))

    def test_every_kind_has_why_and_impact(self):
        for k in events.KINDS:
            self.assertIn(k, events.WHY)
            self.assertIn(k, events.IMPACT)
        self.assertEqual(set(events.HIGH_IMPACT), {"fed", "cpi", "jobs", "pce", "gdp", "ppi"})

    def test_your_own_file_can_use_the_new_kinds(self):
        own = events.all_events([{"date": "2027-03-02", "time": "10:00", "kind": "ism", "label": "My ISM"}])
        self.assertIn("My ISM", [e["label"] for e in own if e["date"] == "2027-03-02"])


class FilterTests(unittest.TestCase):
    def test_high_impact_blocks_medium_only_tags(self):
        day = events.on_day("2026-12-30") + [{"date": "x", "time": "14:00", "kind": "ppi", "label": "PPI"}]
        self.assertIn("PPI", playfilters.news(day, 14 * 60 + 5) or "")
        only_minutes = events.on_day("2026-12-30")
        self.assertIsNone(playfilters.news(only_minutes, 14 * 60 + 5))
        self.assertIn("minutes", playfilters.news_tag(only_minutes, 14 * 60 + 5))
        self.assertIsNone(playfilters.news_tag(only_minutes, 15 * 60))
        self.assertIsNone(playfilters.news_tag(events.on_day("2026-12-24"), 8 * 60 + 35))   # claims: low, no tag


class NextHoursTests(unittest.TestCase):
    def test_next_24_hours(self):
        nx = events.next_hours(dt.datetime(2026, 12, 23, 18, 30, tzinfo=NY))
        self.assertEqual([(e["kind"], e["in_min"]) for e in nx], [("jobless_claims", 840), ("early_close", 1110)])
        self.assertEqual(nx[0]["impact"], "low")
        self.assertEqual(events.next_hours(dt.datetime(2026, 12, 24, 14, 0, tzinfo=NY)), [])   # Christmas next


if __name__ == "__main__":
    unittest.main()
