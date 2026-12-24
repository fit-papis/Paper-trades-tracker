"""Last close for the Desk outside market hours: which daily row counts as the last finished session."""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import bars, clock, liveapi, server  # noqa: E402

ROWS = [{"date": "2026-12-22", "close": 683.10}, {"date": "2026-12-23", "close": 683.30},
        {"date": "2026-12-24", "close": 680.56}]


def at(day: str, hhmm: str) -> dt.datetime:
    return dt.datetime.fromisoformat("%sT%s:00" % (day, hhmm)).replace(tzinfo=clock.NY)


class LastSessionTests(unittest.TestCase):
    def test_after_the_close_today_counts(self):
        out = liveapi.last_session(ROWS, "2026-12-24", "done")
        self.assertEqual(out, {"close": 680.56, "date": "2026-12-24", "change_pct": -0.4})

    def test_before_the_open_today_row_is_left_out(self):
        out = liveapi.last_session(ROWS, "2026-12-24", "before")
        self.assertEqual(out["date"], "2026-12-23")
        self.assertEqual(out["change_pct"], 0.03)

    def test_one_row_has_no_change_and_no_rows_is_none(self):
        self.assertIsNone(liveapi.last_session(ROWS[:1], "2026-12-24", "done")["change_pct"])
        self.assertIsNone(liveapi.last_session([], "2026-12-24", "done"))
        self.assertIsNone(liveapi.last_session([{"date": "2026-12-24", "close": 1.0}], "2026-12-24", "before"))

    def test_session_state_knows_early_close_weekend_and_open(self):
        self.assertEqual(liveapi._session_state(at("2026-12-24", "13:30")), "done")    # early close at 1:00 PM
        self.assertEqual(liveapi._session_state(at("2026-12-24", "12:59")), "open")
        self.assertEqual(liveapi._session_state(at("2026-12-23", "09:00")), "before")
        self.assertEqual(liveapi._session_state(at("2026-12-26", "12:00")), "before")  # Saturday


class LastClosePageTests(unittest.TestCase):
    def setUp(self):
        liveapi._context.clear()

    def tearDown(self):
        liveapi._context.clear()

    def _page(self, now, q, rows=ROWS):
        with mock.patch.object(liveapi.clock, "now_ny", return_value=now), \
                mock.patch.object(bars, "live_daily", return_value=rows) as read:
            code, body = liveapi.last_close_page(q)
            liveapi.last_close_page(q)
        return code, body, read

    def test_after_the_close_returns_todays_close_and_reads_bars_once(self):
        code, body, read = self._page(at("2026-12-24", "16:30"), {"symbols": "spy,QQQ"})
        self.assertEqual(code, 200)
        self.assertFalse(body["market_open"])
        self.assertEqual(body["closes"]["SPY"]["close"], 680.56)
        self.assertEqual(sorted(body["closes"]), ["QQQ", "SPY"])
        self.assertEqual(read.call_count, 2)   # one per ticker; the second ask came from memory

    def test_weekend_uses_the_last_trading_day(self):
        _, body, _ = self._page(at("2026-12-26", "11:00"), {"symbols": "SPY"})
        self.assertEqual(body["closes"]["SPY"]["date"], "2026-12-24")

    def test_mid_session_says_market_open(self):
        _, body, _ = self._page(at("2026-12-23", "11:00"), {"symbols": "SPY"})
        self.assertTrue(body["market_open"])
        self.assertEqual(body["closes"]["SPY"]["date"], "2026-12-22")

    def test_bad_input_and_unavailable_bars(self):
        code, _, read = self._page(at("2026-12-24", "16:30"), {"symbols": "S;PY"})
        self.assertEqual(code, 400)
        read.assert_not_called()
        with mock.patch.object(liveapi.clock, "now_ny", return_value=at("2026-12-24", "16:30")), \
                mock.patch.object(bars, "live_daily", side_effect=bars.BarsError("down")) as read:
            liveapi.last_close_page({"symbols": "SPY"})
            code, body = liveapi.last_close_page({"symbols": "SPY"})
        self.assertEqual(code, 200)
        self.assertIsNone(body["closes"]["SPY"])
        self.assertEqual(read.call_count, 2)   # a failure isn't kept

    def test_route_is_served(self):
        self.assertIn('"/api/last-close"', Path(server.__file__).read_text())


if __name__ == "__main__":
    unittest.main()
