"""Brief catalysts with a fake option chain: the report's expiry, timing only when confirmed, no zeros."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import briefcat  # noqa: E402
from tracker.clock import NY  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 9, 0, tzinfo=NY)   # a Monday
UTC = dt.timezone.utc


def unix(y, m, d, h=0, tz=UTC):
    return int(dt.datetime(y, m, d, h, tzinfo=tz).timestamp())


EXPS = [unix(2026, 12, 15), unix(2026, 12, 17), unix(2026, 12, 18)]


def fake_chain(report, estimate=False, bid=1.0):
    def chain(sym, expiry=None):
        opts = [{"strike": 100.0, "bid": bid, "ask": bid + 0.2, "lastPrice": 3.0}, {"strike": 105.0, "bid": bid, "ask": bid + 0.2}]
        return {"expirations": EXPS, "expiry": expiry or EXPS[0], "calls": opts, "puts": opts, "asked": expiry,
                "quote": {"earningsTimestampStart": report, "isEarningsDateEstimate": estimate, "regularMarketPrice": 100.0}}
    return chain


class CatalystTests(unittest.TestCase):
    def test_after_close_report_uses_the_next_expiry(self):
        r = briefcat.one("XYZ", NOW, fake_chain(unix(2026, 12, 17, 16, NY)))
        self.assertEqual((r["date"], r["timing"], r["move"]["expiry"]), ("2026-12-17", "after the close", "2026-12-18"))
        self.assertEqual(r["move"]["move"], 2.2)

    def test_before_open_report_uses_that_days_expiry(self):
        r = briefcat.one("XYZ", NOW, fake_chain(unix(2026, 12, 17, 7, NY)))
        self.assertEqual((r["timing"], r["move"]["expiry"]), ("before the open", "2026-12-17"))

    def test_estimated_date_has_no_timing(self):
        r = briefcat.one("XYZ", NOW, fake_chain(unix(2026, 12, 16, 16, NY), estimate=True))
        self.assertEqual((r["estimate"], r["timing"]), (True, None))

    def test_unknown_time_skips_the_report_days_own_expiry(self):
        r = briefcat.one("XYZ", NOW, fake_chain(unix(2026, 12, 17, 7, NY), estimate=True))
        self.assertEqual((r["timing"], r["move"]["expiry"]), (None, "2026-12-18"))

    def test_no_bid_means_unavailable_not_zero(self):
        r = briefcat.one("XYZ", NOW, fake_chain(unix(2026, 12, 16, 7, NY), bid=0))
        self.assertIsNone(r["move"])
        self.assertIn("unavailable", r["move_note"])

    def test_far_reports_are_left_out(self):
        self.assertIsNone(briefcat.one("XYZ", NOW, fake_chain(unix(2027, 1, 20, 16, NY))))

    def test_next_release_comes_from_the_calendar(self):
        self.assertEqual(briefcat.next_release("2026-12-19")["kind"], "pce")      # Dec 23 PCE: high impact
        self.assertEqual(briefcat.next_release("2026-12-24")["date"], "2027-01-08")   # jobs; claims/ISM skipped
        self.assertEqual(briefcat.next_release("2026-12-23", "08:00")["kind"], "pce")
        self.assertEqual(briefcat.next_release("2026-12-23", "19:44")["date"], "2027-01-08")   # today's has passed


class FundsTests(unittest.TestCase):
    def test_index_funds_are_named_not_checked(self):
        out = briefcat.page(["SPY", "QQQ", "IWM"], NOW, lambda *a, **k: (_ for _ in ()).throw(AssertionError("no chain")))
        self.assertEqual((out["checked"], out["funds"]), ([], ["SPY", "QQQ", "IWM"]))


if __name__ == "__main__":
    unittest.main()
