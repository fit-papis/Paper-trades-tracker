"""Live Desk data: the candles endpoint and the plan numbers each card draws (trigger, buy limit, stop)."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import bars, livealert, livestream, server  # noqa: E402

ROWS = [{"t": "2026-11-27T09:30-05:00", "date": "2026-11-27", "open": 10.0, "high": 10.5, "low": 9.9, "close": 10.4, "volume": 1200},
        {"t": "2026-11-27T09:35-05:00", "date": "2026-11-27", "open": 10.4, "high": 10.6, "low": 10.3, "close": 10.5, "volume": 900}]


class CandlesEndpointTests(unittest.TestCase):
    def setUp(self):
        server._candles.clear()

    def test_returns_epoch_rows_and_caches_the_yahoo_read(self):
        with mock.patch.object(bars, "session_5m", return_value=ROWS) as read:
            code, body = server.candles_page({"symbol": "nvda"})
            server.candles_page({"symbol": "NVDA"})
        self.assertEqual(code, 200)
        self.assertEqual(body["bars"][0], [1795789800, 10.0, 10.5, 9.9, 10.4, 1200])
        self.assertEqual(body["bars"][1][0] - body["bars"][0][0], 300)
        self.assertEqual(read.call_count, 1)

    def test_latest_trade_row_at_an_odd_minute_joins_its_candle(self):
        rows = ROWS + [{"t": "2026-11-27T09:37-05:00", "date": "2026-11-27", "open": 10.7, "high": 10.7, "low": 10.7, "close": 10.7, "volume": 0}]
        out = server._five_minute(rows)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[1][2:5], [10.7, 10.3, 10.7])

    def test_rejects_a_bad_ticker_without_calling_yahoo(self):
        with mock.patch.object(bars, "session_5m") as read:
            code, body = server.candles_page({"symbol": "NV;DA"})
        self.assertEqual(code, 400)
        read.assert_not_called()

    def test_yahoo_failure_says_so_and_keeps_old_candles(self):
        server._candles["AMD"] = (0, {"symbol": "AMD", "bars": [[1, 2, 3, 1, 2, 5]]})
        with mock.patch.object(bars, "session_5m", side_effect=bars.BarsError("429")):
            code, body = server.candles_page({"symbol": "AMD"})
        self.assertEqual(code, 502)
        self.assertEqual(body["bars"], [[1, 2, 3, 1, 2, 5]])
        self.assertIn("Yahoo", body["error"])



CARD = {"kind": "call", "verdict": "DON'T PLACE", "reasons": ["No breakout"], "expiry": "2026-12-02", "dte": 2, "price": 640.0,
        "levels": {"entry": 640.0}, "pick": 1,
        "contracts": [{"contract": "X1", "strike": 630, "limit": 40.0},
                      {"contract": "MU261202C00650000", "strike": 650.0, "limit": 27.7, "stop_px": 23.55, "target_px": 34.6,
                       "delta": 0.51, "live_quote": False, "press": {"trail_pct": 15.0}, "issues": ["a", "b", "c", "d"]}]}


EXAMPLE_RULES = json.loads((Path(__file__).resolve().parent.parent / "examples" / "trader" / "config.json").read_text())


class DeskOptionsTests(unittest.TestCase):
    """Never reads your real trader/config.json: the rules are the example ones."""

    def setUp(self):
        server._desk_opts.clear()
        patcher = mock.patch.object(server, "rules", return_value=dict(EXAMPLE_RULES))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rules_without_any_order_cap_use_the_example_option_cap(self):
        from tracker import options
        bare = {k: v for k, v in EXAMPLE_RULES.items() if k not in ("max_order_usd", "max_option_order_usd")}
        with mock.patch.object(server, "rules", return_value=bare), \
                mock.patch.object(server, "run_quick", return_value=""):
            code, body = server.desk_options_page({"symbol": "AMD"})
        self.assertEqual(code, 200)
        self.assertEqual(body["limits"]["max_order"], options.DEFAULT_MAX_OPTION_ORDER_USD)
        self.assertEqual(options.DEFAULT_MAX_OPTION_ORDER_USD, float(EXAMPLE_RULES["max_option_order_usd"]))

    def test_limits_carry_the_stop_percent_for_the_size_calculator(self):
        with mock.patch.object(server, "run_quick", return_value=""):
            _, body = server.desk_options_page({"symbol": "AMD"})
        want = float(EXAMPLE_RULES.get("options_stop_loss_pct") or 15)
        self.assertEqual(body["limits"]["stop_pct"], want)
        server._desk_opts.clear()
        bare = {k: v for k, v in EXAMPLE_RULES.items() if k not in ("options_stop_loss_pct", "options_take_profit_pct")}
        with mock.patch.object(server, "rules", return_value=bare), mock.patch.object(server, "run_quick", return_value=""):
            _, body = server.desk_options_page({"symbol": "AMD"})
        self.assertEqual(body["limits"]["stop_pct"], 15)

    def test_gives_the_picked_call_and_put_with_buy_sell_and_stop(self):
        import json
        with mock.patch.object(server, "run_quick", return_value=json.dumps(CARD)) as run:
            code, body = server.desk_options_page({"symbol": "mu"})
            server.desk_options_page({"symbol": "MU"})
        self.assertEqual(code, 200)
        c = body["call"]
        self.assertEqual((c["contract"], c["limit"], c["target_px"], c["stop_px"], c["trail_pct"]),
                         ("MU261202C00650000", 27.7, 34.6, 23.55, 15.0))
        self.assertEqual(len(c["issues"]), 3)
        self.assertEqual(run.call_count, 2)   # call + put once; the second read is cached
        self.assertIn("--kind", run.call_args_list[1][0][0])

    def test_bad_ticker_runs_nothing(self):
        with mock.patch.object(server, "run_quick") as run:
            code, _ = server.desk_options_page({"symbol": "MU;rm"})
        self.assertEqual(code, 400)
        run.assert_not_called()

    def test_unreadable_output_says_no_data(self):
        with mock.patch.object(server, "run_quick", return_value=""):
            _, body = server.desk_options_page({"symbol": "NDX"})
        self.assertEqual(body["put"]["verdict"], "NO DATA")

class DeskRowTests(unittest.TestCase):
    def test_watch_row_has_plan_stop_and_a_buy_limit_before_any_breakout(self):
        info = livestream._desk_info({"symbol": "NVDA", "price": 150.0, "change_pct": 1.0, "plan_stop": 148.2})
        lv = livealert.Levels("NVDA", 150.0, 149.0, 1.0)
        row = livestream._desk_row("NVDA", "watch", info, (1.0, 149.5), [], lv=lv)
        self.assertEqual((row["plan_stop"], row["chase_limit"]), (148.2, 151.5))

    def test_watch_row_has_the_put_side_trigger_stop_and_target(self):
        info = livestream._desk_info({"symbol": "NVDA", "price": 150.0, "range": {"low": 148.0, "mid": 149.0, "high": 150.0}})
        lv = livealert.Levels("NVDA", 150.0, 149.0, 1.0, put_level=148.0)
        row = livestream._desk_row("NVDA", "watch", info, None, [], lv=lv, pst={"go": True})
        self.assertEqual((row["put_level"], row["put_stop"], row["put_target"], row["put_state"]), (148.0, 149.0, 146.0, "BUY PUT"))

    def test_held_row_carries_entry_for_the_sell_range(self):
        info = livestream._desk_info({"symbol": "TSLA", "levels": {"entry": 390.0, "stop": 380.0, "target": 410.0}})
        row = livestream._desk_row("TSLA", "held", info, None, [], exit_=livealert.Exit("TSLA", 380.0, 410.0))
        self.assertEqual((row["entry"], row["stop"], row["target"]), (390.0, 380.0, 410.0))


if __name__ == "__main__":
    unittest.main()
