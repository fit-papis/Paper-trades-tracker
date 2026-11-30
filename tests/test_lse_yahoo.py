"""LSE answers in Yahoo's chart format for the trader-* skills."""

import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import lse, lse_yahoo  # noqa: E402


def bar(date, hhmm, o, h, l, c, v=100):
    return {"t": "%sT%s-04:00" % (date, hhmm), "date": date, "open": o, "high": h, "low": l, "close": c, "volume": v}


BARS = [bar("2026-10-28", "15:55", 9, 9, 9, 9.0),
        bar("2026-10-29", "09:30", 10, 11, 9.5, 10.5, 300), bar("2026-10-29", "15:55", 10.5, 10.8, 10.2, 10.4, 200),
        bar("2026-10-30", "09:30", 10.4, 12, 10.3, 11.5, 500), bar("2026-10-30", "09:35", 11.5, 11.9, 11.0, 11.2, 400)]
TODAY = dt.date(2026, 10, 30)
NOW = dt.datetime(2026, 10, 30, 9, 45, tzinfo=lse.NY).timestamp()


class RequestTests(unittest.TestCase):
    def test_reads_symbol_range_interval(self):
        self.assertEqual(lse_yahoo.chart_request("https://query2.finance.yahoo.com/v8/finance/chart/NVDA?range=5d&interval=5m"),
                         ("NVDA", "5d", "5m"))

    def test_refuses_what_it_cant_serve(self):
        for url in ("/v7/finance/spark?symbols=A,B&range=1d&interval=5m",   # spark batch
                    "/v8/finance/chart/%5EGSPC?range=1d&interval=5m",          # index
                    "/v8/finance/chart/BRK-B?range=1d&interval=5m",            # class share
                    "/v8/finance/chart/NVDA?range=1d&interval=60m",            # hour bars start 9:00 on LSE
                    "/v8/finance/chart/NVDA?range=max&interval=1d"):
            self.assertIsNone(lse_yahoo.chart_request(url), url)


class BuildTests(unittest.TestCase):
    def test_one_day_of_five_minute_bars(self):
        r = lse_yahoo.build_chart("NVDA", "1d", "5m", BARS, NOW, TODAY)["chart"]["result"][0]
        m = r["meta"]
        self.assertEqual(len(r["timestamp"]), 2)
        self.assertEqual(r["indicators"]["quote"][0]["close"], [11.5, 11.2])
        self.assertEqual((m["regularMarketPrice"], m["previousClose"], m["chartPreviousClose"]), (11.2, 10.4, 10.4))
        self.assertEqual((m["regularMarketDayHigh"], m["regularMarketDayLow"], m["regularMarketVolume"]), (12, 10.3, 900))
        self.assertEqual(m["dataGranularity"], "5m")
        self.assertEqual(m["regularMarketTime"], int(dt.datetime(2026, 10, 30, 9, 40, tzinfo=lse.NY).timestamp()))

    def test_market_time_never_ahead_of_now(self):
        early = dt.datetime(2026, 10, 30, 9, 37, tzinfo=lse.NY).timestamp()
        m = lse_yahoo.build_chart("NVDA", "1d", "5m", BARS, early, TODAY)["chart"]["result"][0]["meta"]
        self.assertEqual(m["regularMarketTime"], int(early))

    def test_five_days_keeps_chart_previous_close_before_window(self):
        r = lse_yahoo.build_chart("NVDA", "5d", "5m", BARS, NOW, TODAY)["chart"]["result"][0]
        self.assertEqual(len(r["timestamp"]), 5)
        self.assertIsNone(r["meta"]["chartPreviousClose"])

    def test_daily_bars(self):
        r = lse_yahoo.build_chart("NVDA", "5d", "1d", BARS, NOW, TODAY)["chart"]["result"][0]
        self.assertEqual(r["indicators"]["quote"][0]["close"], [9.0, 10.4, 11.2])
        self.assertEqual(r["indicators"]["quote"][0]["high"], [9, 11, 12])

    def test_past_day_hides_later_sessions(self):
        r = lse_yahoo.build_chart("NVDA", "1d", "5m", BARS, NOW, dt.date(2026, 10, 29))["chart"]["result"][0]
        self.assertEqual(r["meta"]["regularMarketPrice"], 10.4)
        self.assertEqual(r["meta"]["previousClose"], 9.0)

    def test_no_sessions_is_none(self):
        self.assertIsNone(lse_yahoo.build_chart("NVDA", "1d", "5m", [], NOW, TODAY))


class FallbackTests(unittest.TestCase):
    URL = "/v8/finance/chart/NVDA?range=1d&interval=5m"

    def test_yahoo_answer_wins(self):
        with mock.patch.object(lse_yahoo, "chart_text") as backup:
            self.assertEqual(lse_yahoo.fetch_with_lse(self.URL, lambda: "yahoo"), "yahoo")
        backup.assert_not_called()

    def test_lse_answers_when_yahoo_fails(self):
        def down():
            raise RuntimeError("HTTP 429")
        with mock.patch.object(lse_yahoo, "chart_text", return_value="lse"):
            self.assertEqual(lse_yahoo.fetch_with_lse(self.URL, down), "lse")

    def test_yahoo_error_stands_when_lse_cant_help(self):
        def down():
            raise RuntimeError("HTTP 429")
        with mock.patch.object(lse_yahoo, "chart_text", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "429"):
                lse_yahoo.fetch_with_lse(self.URL, down)

    def test_trader_data_yahoo_turns_lse_off(self):
        with mock.patch.dict("os.environ", {"TRADER_DATA": "yahoo"}), \
             mock.patch.object(lse, "enabled", return_value=True), mock.patch.object(lse, "candles") as call:
            self.assertIsNone(lse_yahoo.chart_text(self.URL))
            self.assertIsNone(lse_yahoo.chart_for_day("NVDA", "5m", TODAY))
        call.assert_not_called()

    def test_lse_refusal_is_none(self):
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", side_effect=lse.LSEError("429")):
            self.assertIsNone(lse_yahoo.chart_text(self.URL))

    def test_chart_for_day_ends_on_that_day(self):
        raw = [{"time": "2026-01-14 20:55:00", "open": "1", "high": "1", "low": "1", "close": "1", "volume": "1"},
               {"time": "2026-01-15 14:30:00", "open": "2", "high": "2", "low": "2", "close": "2", "volume": "1"}]
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", return_value=raw) as call:
            doc = json.loads(lse_yahoo.chart_for_day("BRK-B", "5m", dt.date(2026, 1, 15)) or "null")
        self.assertIsNone(doc)  # class shares aren't served
        with mock.patch.object(lse, "enabled", return_value=True), \
             mock.patch.object(lse, "candles", return_value=raw) as call:
            doc = json.loads(lse_yahoo.chart_for_day("NVDA", "5m", dt.date(2026, 1, 15)))
        self.assertEqual(call.call_args[0][3], dt.date(2026, 1, 15))
        self.assertEqual(doc["chart"]["result"][0]["meta"]["regularMarketPrice"], 2.0)


if __name__ == "__main__":
    unittest.main()
