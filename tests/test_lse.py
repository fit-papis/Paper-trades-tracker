"""London Strategic Edge bars: key handling, CSV parsing, session filter, Yahoo fallback."""

import datetime as dt
import io
import os
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import bars, lse  # noqa: E402

CSV_5M = (b'"time","open","high","low","close","volume","trades"\n'
          b'"2026-10-30 13:25:00",10,10.5,9.9,10.2,500,5\n'      # 09:25 NY: pre-market, dropped
          b'"2026-10-30 13:30:00",10.2,10.6,10.1,10.5,900,9\n'   # 09:30 NY
          b'"2026-10-30 19:55:00",11,11.2,10.9,11.1,1200,12\n'   # 15:55 NY
          b'"2026-10-30 20:00:00",11.1,11.3,11,11.2,300,3\n')    # 16:00 NY: after-hours, dropped
CSV_1D = (b'"time","open","high","low","close","volume","trades"\n'
          b'"2026-10-01 04:02:00",334.18,334.83,325.82,330.79,15666143,265910\n')


class FakeResp(io.BytesIO):
    def __init__(self, body, status=200, ctype="text/csv; charset=utf-8"):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Type": ctype}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(status, body):
    return urllib.error.HTTPError("u", status, "x", {}, io.BytesIO(body))


class KeyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keyfile = Path(self.tmp.name) / "sub" / "lse_key"
        self.patches = [mock.patch.object(lse, "KEY_FILE", self.keyfile),
                        mock.patch.dict(os.environ, {}, clear=False)]
        for p in self.patches:
            p.start()
        os.environ.pop("LSE_KEY", None)
        lse._cached_key.clear()

    def tearDown(self):
        lse._cached_key.clear()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_no_key_means_disabled(self):
        self.assertFalse(lse.enabled())

    def test_saved_key_is_private_and_read_back(self):
        lse.save_key("  abc123\n")
        self.assertEqual(lse.api_key(), "abc123")
        self.assertEqual(stat.S_IMODE(self.keyfile.stat().st_mode), 0o600)

    def test_env_key_wins(self):
        lse.save_key("filekey")
        os.environ["LSE_KEY"] = "envkey"
        self.assertEqual(lse.api_key(), "envkey")

    def test_rejects_blank_or_spaced_key(self):
        for bad in ("", "   ", "two words"):
            with self.assertRaises(ValueError):
                lse.save_key(bad)

    def test_key_goes_in_header_not_url(self):
        lse.save_key("secret")
        with mock.patch("tracker.safeurl.urlopen", return_value=FakeResp(CSV_5M)) as op:
            lse.candles("NVDA", "5m", dt.date(2026, 10, 30), dt.date(2026, 10, 30))
        req = op.call_args[0][0]
        self.assertNotIn("secret", req.full_url)
        self.assertEqual(req.get_header("X-api-key"), "secret")


class ParseTests(unittest.TestCase):
    def test_intraday_keeps_regular_session_in_new_york_time(self):
        rows = lse.to_intraday(lse._csv_rows(CSV_5M))
        self.assertEqual([r["t"] for r in rows], ["2026-10-30T09:30-04:00", "2026-10-30T15:55-04:00"])
        self.assertEqual(rows[0]["close"], 10.5)
        self.assertEqual(rows[0]["volume"], 900)

    def test_daily_is_built_from_regular_session_only(self):
        rows = lse.daily_from_intraday(lse.to_intraday(lse._csv_rows(CSV_5M)))
        self.assertEqual(len(rows), 1)
        d = rows[0]
        self.assertEqual((d["open"], d["high"], d["low"], d["close"], d["volume"]), (10.2, 11.2, 10.1, 11.1, 2100))
        self.assertEqual(d["t"], "2026-10-30T09:30-04:00")

    def test_null_prices_are_skipped(self):
        raw = [{"time": "2026-10-30 14:00:00", "open": "\\N", "high": "1", "low": "1", "close": "1", "volume": "1"}]
        self.assertEqual(lse.to_intraday(raw), [])


class RefusalTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(lse, "api_key", return_value="k")
        p.start()
        self.addCleanup(p.stop)

    def test_refusal_carries_code(self):
        err = http_error(429, b'{"code": "calls-exhausted", "message": "60 a minute"}')
        with mock.patch("tracker.safeurl.urlopen", side_effect=err):
            with self.assertRaises(lse.LSEError) as cm:
                lse.candles("NVDA", "5m", dt.date(2026, 10, 30), dt.date(2026, 10, 30))
        self.assertEqual((cm.exception.status, cm.exception.code), (429, "calls-exhausted"))

    def test_no_rows_is_empty_not_error(self):
        err = http_error(404, b'{"code": "data-unavailable", "message": "none"}')
        with mock.patch("tracker.safeurl.urlopen", side_effect=err):
            self.assertEqual(lse.candles("NVDA", "5m", dt.date(2026, 10, 30), dt.date(2026, 10, 30)), [])

    def test_job_answer_is_an_error(self):
        with mock.patch("tracker.safeurl.urlopen", return_value=FakeResp(b"{}", 202, "application/json")):
            with self.assertRaises(lse.LSEError):
                lse.candles("NVDA", "5m", dt.date(2026, 10, 30), dt.date(2026, 10, 30))


class BarsSourceTests(unittest.TestCase):
    YAHOO_ROW = [{"t": "y", "date": "d", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]

    def test_yahoo_first_even_with_lse_key(self):
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles") as lse_call, \
             mock.patch.object(bars, "_fetch", return_value={}), \
             mock.patch.object(bars, "_rows", return_value=self.YAHOO_ROW):
            self.assertEqual(bars._load("NVDA", "5d", "5m"), self.YAHOO_ROW)
        lse_call.assert_not_called()
        self.assertEqual(bars.last_source["name"], "yahoo")

    def test_lse_backs_up_a_yahoo_failure(self):
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", return_value=lse._csv_rows(CSV_5M)), \
             mock.patch.object(bars, "_fetch", side_effect=bars.BarsError("Yahoo answered 429 for NVDA")):
            rows = bars._load("NVDA", "5d", "5m")
        self.assertEqual(len(rows), 2)
        self.assertEqual(bars.last_source["name"], "lse")
        self.assertIn("429", bars.last_source["error"])

    def test_lse_daily_backup_uses_regular_session_30m_bars(self):
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", return_value=lse._csv_rows(CSV_5M)) as lse_call, \
             mock.patch.object(bars, "_fetch", side_effect=bars.BarsError("down")):
            rows = bars._load("NVDA", "1y", "1d")
        self.assertEqual(lse_call.call_args[0][1], "30m")
        self.assertEqual(rows[0]["close"], 11.1)

    def test_both_failing_raises(self):
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", side_effect=lse.LSEError("LSE 503")), \
             mock.patch.object(bars, "_fetch", side_effect=bars.BarsError("Yahoo down")):
            with self.assertRaises(bars.BarsError) as cm:
                bars._load("NVDA", "5d", "5m")
        self.assertIn("LSE", str(cm.exception))

    def test_yahoo_failure_without_key_raises(self):
        with mock.patch.object(lse, "enabled", return_value=False), \
             mock.patch.object(bars, "_fetch", side_effect=bars.BarsError("Yahoo down")):
            with self.assertRaises(bars.BarsError):
                bars._load("NVDA", "5d", "5m")

    def test_bad_ticker_never_reaches_network(self):
        with mock.patch.object(lse, "candles") as lse_call, mock.patch.object(bars, "_fetch") as yahoo:
            with self.assertRaises(bars.BarsError):
                bars._load("../etc", "5d", "5m")
        lse_call.assert_not_called()
        yahoo.assert_not_called()


class LongHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(bars, "TRADER", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        (Path(self.tmp.name) / "cache").mkdir()

    def test_old_date_comes_from_lse_and_is_kept(self):
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", return_value=lse._csv_rows(CSV_5M)) as lse_call, \
             mock.patch.object(bars, "_fetch") as yahoo:
            first = bars.intraday("NVDA", "2026-01-15")
            again = bars.intraday("NVDA", "2026-01-15")
        yahoo.assert_not_called()
        self.assertEqual(lse_call.call_count, 1)
        self.assertEqual(first, again)
        self.assertEqual(lse_call.call_args[0][3], dt.date(2026, 1, 15))

    def test_old_date_without_key_says_how_to_fix(self):
        with mock.patch.object(lse, "enabled", return_value=False):
            with self.assertRaises(bars.BarsError) as cm:
                bars.intraday("NVDA", "2026-01-15")
        self.assertIn("lse key", str(cm.exception))

    def test_recent_past_date_stays_on_yahoo(self):
        recent = (dt.datetime.now(bars.NY).date() - dt.timedelta(days=10)).isoformat()
        with mock.patch.object(lse, "candles") as lse_call, \
             mock.patch.object(bars, "_load", return_value=[]) as load:
            bars.intraday("NVDA", recent)
        load.assert_called_once_with("NVDA", "60d", "5m")
        lse_call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
