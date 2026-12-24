"""IV by expiration: rows, the 30-day IV and the front-expiry note."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import ivterm  # noqa: E402
from tracker.clock import NY  # noqa: E402

NOW = dt.datetime(2026, 12, 23, 11, 0, tzinfo=NY)


def unix(day):
    """Day n counted from Dec 1, 2026 (day 23 = Dec 23, day 31 + 22 = Jan 22)."""
    d = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc) + dt.timedelta(days=day - 1)
    return int(d.timestamp())


def chain(day, iv, mid=2.0):
    leg = {"strike": 100.0, "bid": mid - 0.05, "ask": mid + 0.05, "impliedVolatility": iv}
    return {"expiry": unix(day), "calls": [leg], "puts": [dict(leg)]}


class TermTests(unittest.TestCase):
    def test_rows_and_30_day_interpolation(self):
        rs = ivterm.rows([chain(30, 0.40), chain(23, 2.10), chain(31 + 29, 0.30)], 100.0, NOW.date())
        self.assertEqual([(r["days"], r["iv"], r["today"]) for r in rs], [(0, 210.0, True), (7, 40.0, False), (37, 30.0, False)])
        self.assertEqual(ivterm.iv_at(rs, 30), 32.3)                 # 40 + (23/30) * (30 - 40)
        s = ivterm.summary(rs)
        self.assertIn("Front (today) IV 210.0% is 177.7 pts above the 30-day 32.3%", s["note"])
        self.assertIn("Expires today", s["flag"])

    def test_far_above_flag_and_short_chain(self):
        rs = [{"expiry": "2026-12-26", "days": 3, "iv": 60.0, "today": False},
              {"expiry": "2027-01-29", "days": 37, "iv": 30.0, "today": False}]
        self.assertIn("far above", ivterm.summary(rs)["flag"])
        self.assertIsNone(ivterm.summary(rs[:1])["iv_30d"])
        self.assertEqual(ivterm.summary([])["flag"], None)

    def test_build_reads_each_expiration_once_and_bad_ticker_is_refused(self):
        calls = []

        def fetch(sym, exp=None):
            calls.append(exp)
            first = {**chain(26, 0.5), "quote": {"regularMarketPrice": 100.0}, "expirations": [unix(26), unix(31 + 22), unix(31 + 200)]}
            return first if exp is None else chain(31 + 22, 0.35)
        out = ivterm.build("TSLA", NOW, fetch)
        self.assertEqual(calls, [None, unix(31 + 22)])                # the 200-day one is past 60 days
        self.assertEqual(len(out["rows"]), 2)
        self.assertIn("error", ivterm.get("../x"))


if __name__ == "__main__":
    unittest.main()
