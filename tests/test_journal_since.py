"""Journal: "since I took it" beside "since the signal", the play link on a position, the 12-week activity grid."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import held, journalview  # noqa: E402
from tracker.clock import NY  # noqa: E402

NOW = dt.datetime(2026, 12, 23, 10, 0, tzinfo=NY)
BASE = {"symbol": "TSLA", "contract": "TSLA261224C00400000", "kind": "call", "expiry": "2026-12-24", "strike": 400,
        "qty": 2, "price": 2.40}


class SinceTests(unittest.TestCase):
    def test_both_measures(self):
        s = journalview.since(2.40, 3.00, 2.00)
        self.assertEqual((s["since_taken_pct"], s["since_signal_pct"]), (25.0, 50.0))
        self.assertIsNone(journalview.since(2.40, None, None)["since_signal_pct"])

    def test_position_keeps_its_play_and_the_journal_trade_carries_it(self):
        rec = held.new_position({**BASE, "play_id": "ab12cd34", "signal_entry": "2.00", "signal_at": "2026-12-23T09:51"}, NOW)
        self.assertEqual((rec["play_id"], rec["signal_entry"]), ("ab12cd34", 2.0))
        rec = {**rec, "sells": [{"qty": 2, "price": 3.0, "at": "2026-12-23T10:30"}]}
        self.assertEqual(held.as_trade(rec)["signal_entry"], 2.0)

    def test_bad_play_link_is_dropped_not_stored(self):
        for extra in ({"play_id": "../x", "signal_entry": 2}, {"play_id": "ab12cd34"}):
            self.assertNotIn("play_id", held.new_position({**BASE, **extra}, NOW))
        with self.assertRaises(ValueError):
            held.new_position({**BASE, "play_id": "ab12cd34", "signal_entry": "-1"}, NOW)


class ActivityTests(unittest.TestCase):
    def test_twelve_weeks_from_a_monday_with_opens_and_closes(self):
        trades = [{"date": "2026-12-22", "opened": "2026-12-22T09:45", "sells": [{"at": "2026-12-23T10:00"}]},
                  {"date": "2026-09-01"}]
        a = journalview.activity(trades, [{"date": "2026-12-23"}], dt.date(2026, 12, 23))
        self.assertEqual((a["start"], a["weeks"]), ("2026-10-05", 12))
        self.assertEqual(a["days"], {"2026-12-22": {"opened": 1, "closed": 0}, "2026-12-23": {"opened": 1, "closed": 1}})


if __name__ == "__main__":
    unittest.main()
