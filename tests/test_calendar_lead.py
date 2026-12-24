"""Release and earnings alerts inside the lead time (1, 4, 12 or 24 hours)."""
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import deskalerts as da  # noqa: E402
from tracker.clock import NY  # noqa: E402

CPI = {"date": "2026-12-24", "time": "08:30", "kind": "cpi", "label": "CPI inflation 8:30 AM"}
CLAIMS = {"date": "2026-12-24", "time": "08:30", "kind": "jobless_claims", "label": "Weekly jobless claims 8:30 AM"}


def at(day, hh, mm):
    return dt.datetime(2026, 12, day, hh, mm, tzinfo=NY)


class LeadTests(unittest.TestCase):
    def test_release_inside_the_lead_only(self):
        self.assertEqual(da.releases_due([CPI], at(24, 5, 0), 4)[0]["kind"], "cpi")
        self.assertEqual(da.releases_due([CPI], at(24, 4, 0), 4), [])          # 4.5 hours out
        self.assertEqual(len(da.releases_due([CPI], at(23, 9, 0), 24)), 1)
        self.assertEqual(da.releases_due([CPI], at(24, 8, 31), 24), [])         # already out
        self.assertEqual(da.releases_due([CLAIMS], at(24, 8, 0), 4), [])        # low impact is left out

    def test_earnings_only_for_the_board(self):
        rows = [{"symbol": "NVDA", "date": "2026-12-24T16:05:00-05:00"}, {"symbol": "AMD", "date": "2026-12-24T16:05:00-05:00"}]
        self.assertEqual([r["symbol"] for r in da.earnings_due(rows, {"NVDA"}, at(24, 13, 0), 4)], ["NVDA"])
        self.assertEqual(da.earnings_due(rows, {"NVDA"}, at(24, 10, 0), 4), [])


class SentOnceTests(unittest.TestCase):
    def test_a_release_is_sent_once_per_lead_and_kept_two_days(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "s.json"
            with mock.patch.object(da, "state_path", return_value=state):
                sent = []
                src = {"events": lambda: [CPI], "board": lambda: [], "earnings": lambda: [], "held": lambda: [],
                       "mark": lambda r: None, "market_open": lambda n: False, "levels": lambda s, n: None, "lean": lambda n: {}}
                c = da.Checker(lambda: {"alert_lead_hours": 24}, sent.extend, src)
                c.run_once(at(23, 9, 0))
                c.run_once(at(23, 20, 0))
                c.run_once(at(24, 7, 0))                                         # past midnight: still the same key
                self.assertEqual(len(sent), 1)
                self.assertEqual(sent[0].kind, "RELEASE")
                self.assertIn("in about 24 hours", sent[0].body)
                self.assertEqual(sorted(da.load_sent("2026-12-27")), [])


if __name__ == "__main__":
    unittest.main()
