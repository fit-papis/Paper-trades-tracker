"""Buy/sell signals and volume flow from 5-minute bars."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import signals  # noqa: E402

NY = dt.timezone(dt.timedelta(hours=-4))
CFG = {"no_entries_before": "10:00", "no_entries_after": "15:30", "flat_by": "15:55"}
TCFG = {"or_minutes": 30, "chase_limit_pct": 1.0}
DAY, PREV = "2026-10-27", "2026-10-26"


def bar(date, hhmm, o, h, l, c, v=1000):
    return {"t": "%sT%s-04:00" % (date, hhmm), "date": date, "open": o, "high": h, "low": l, "close": c, "volume": v}


def opening(date=DAY):
    """9:30-10:00: range 99-101, quiet."""
    return [bar(date, t, 100, 101, 99, 100) for t in ("09:30", "09:35", "09:40", "09:45", "09:50", "09:55")]


def history():
    return [bar(PREV, "%02d:%02d" % divmod(570 + 5 * i, 60), 100, 100.5, 99.5, 100, 1000) for i in range(78)]


def at(hhmm):
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(2026, 10, 27, h, m, tzinfo=NY)


def run(rows, now, position=None):
    return signals.evaluate("TEST", history() + rows, at(now), CFG, TCFG, position)


class SignalTests(unittest.TestCase):
    def test_first_bar_still_forming_is_wait(self):
        s = run(opening()[:1], "09:34")
        self.assertEqual(s["signal"], "WAIT")

    def test_opening_hour_range_is_the_first_5_minutes(self):
        s = run(opening()[:3], "09:46")
        self.assertEqual((s["session"], s["range"]["end"]), ("open", "9:35"))
        self.assertEqual(s["signal"], "WAIT")

    def test_opening_hour_breakout_is_buy_when_the_window_allows(self):
        cfg = {**CFG, "no_entries_before": "09:35"}
        rows = opening()[:1] + [bar(DAY, "09:35", 100.5, 101.6, 100.4, 101.5, 5000)]
        s = signals.evaluate("TEST", history() + rows, at("09:40"), cfg, TCFG)
        self.assertEqual(s["signal"], "BUY")
        self.assertIn("Opening-hour", s["headline"])
        self.assertEqual(s["levels"]["stop"], 100.0)

    def test_midday_uses_the_30_minute_range(self):
        s = run(opening(), "10:35")
        self.assertEqual((s["session"], s["range"]), ("midday", {"high": 101, "low": 99, "mid": 100.0, "end": "10:00"}))
        self.assertEqual(s["signal"], "WAIT")

    def test_power_hour_breaks_the_days_high(self):
        day = opening() + [bar(DAY, "%02d:%02d" % divmod(600 + 5 * i, 60), 100, 102 if i == 10 else 100.8, 99.5, 100.4)
                           for i in range(60)]
        rows = day + [bar(DAY, "15:00", 100.5, 102.6, 100.4, 102.5, 9000)]
        s = signals.evaluate("TEST", history() + rows, at("15:05"), CFG, TCFG)
        self.assertEqual((s["session"], s["signal"]), ("power", "BUY"))
        self.assertIn("day's high before 15:00 $102.00", s["checks"][0]["text"])
        self.assertLess(s["levels"]["stop"], 102.0)

    def test_close_above_range_with_buy_flow_is_buy(self):
        rows = opening() + [bar(DAY, "10:00", 100.5, 101.6, 100.4, 101.5, 5000)]
        s = run(rows, "10:05")
        self.assertEqual(s["signal"], "BUY")
        self.assertEqual(s["levels"]["trigger"], 101.5)
        self.assertEqual(s["markers"][0]["kind"], "buy")
        self.assertTrue(all(c["ok"] for c in s["checks"]))

    def test_unfinished_bar_is_ignored(self):
        rows = opening() + [bar(DAY, "10:00", 100.5, 101.6, 100.4, 101.5, 5000)]
        self.assertEqual(run(rows, "10:03")["signal"], "WAIT")

    def test_far_past_trigger_is_chase(self):
        rows = opening() + [bar(DAY, "10:00", 100.5, 101.6, 100.4, 101.5, 5000),
                            bar(DAY, "10:05", 101.5, 103.2, 101.5, 103.0, 5000)]
        s = run(rows, "10:10")
        self.assertEqual(s["signal"], "CHASE")
        self.assertFalse(s["checks"][1]["ok"])

    def test_breakout_before_entry_window_waits(self):
        cfg = {**CFG, "no_entries_before": "10:30"}
        rows = opening() + [bar(DAY, "10:00", 100.5, 101.6, 100.4, 101.5, 5000)]
        s = signals.evaluate("TEST", history() + rows, at("10:05"), cfg, TCFG)
        self.assertEqual(s["signal"], "WAIT")

    def test_breakdown_under_vwap_is_avoid(self):
        rows = opening() + [bar(DAY, "10:00", 99.5, 99.6, 98.0, 98.2, 5000)]
        s = run(rows, "10:05")
        self.assertEqual(s["signal"], "AVOID")
        self.assertEqual(s["markers"][0]["kind"], "sell")

    def test_failed_breakout_waits(self):
        rows = opening() + [bar(DAY, "10:00", 100.5, 101.6, 100.4, 101.5, 5000),
                            bar(DAY, "10:05", 101.5, 101.5, 100.0, 100.2, 5000)]
        s = run(rows, "10:10")
        self.assertEqual(s["signal"], "WAIT")
        self.assertIn("failed breakout", s["headline"])

    def test_held_position_sells_at_stop_target_and_flat_by(self):
        rows = opening() + [bar(DAY, "10:00", 100.5, 101.6, 100.4, 101.5)]
        pos = {"entry": 101.5, "stop": 100.0, "target": 104.5}
        self.assertEqual(run(rows, "10:05", pos)["signal"], "HOLD")
        self.assertEqual(run(rows, "10:05", {**pos, "stop": 101.6})["signal"], "SELL")
        self.assertEqual(run(rows, "10:05", {**pos, "target": 101.0})["signal"], "SELL")
        late = rows + [bar(DAY, "15:50", 101.5, 101.6, 101.4, 101.5)]
        self.assertIn("Flat-by", run(late, "15:55", pos)["headline"])

    def test_closing_auction_print_is_not_a_bar(self):
        rows = opening() + [bar(DAY, "16:00", 100, 100, 100, 100, 9_000_000)]
        s = run(rows, "16:30")
        self.assertEqual(len(s["bars"]), 6)
        self.assertNotIn("16:00", [b["t"] for b in s["bars"]])

    def test_no_bars_after_open_is_no_data(self):
        self.assertEqual(signals.evaluate("X", [], at("11:00"), CFG, TCFG)["signal"], "NO DATA")
        self.assertEqual(signals.evaluate("X", [], at("09:00"), CFG, TCFG)["signal"], "WAIT")


class FlowTests(unittest.TestCase):
    def test_tick_rule_splits_volume(self):
        bars = [bar(DAY, "09:30", 10, 11, 9, 10.5, 100), bar(DAY, "09:35", 10.5, 11, 10, 10.2, 300),
                bar(DAY, "09:40", 10.2, 10.3, 10.1, 10.2, 50)]
        self.assertEqual(signals.flow_split(bars, prev_close=10.0), [(100, 0), (0, 300), (25, 25)])
        self.assertEqual(signals.buy_share(signals.flow_split(bars, 10.0)), 28)

    def test_vwap_weights_by_volume(self):
        bars = [bar(DAY, "09:30", 10, 10, 10, 10, 100), bar(DAY, "09:35", 20, 20, 20, 20, 300)]
        self.assertEqual(signals.vwap_series(bars), [10.0, 17.5])

    def test_relative_volume_compares_same_time_of_day(self):
        today = [bar(DAY, "09:30", 1, 1, 1, 1, 3000)]
        self.assertEqual(signals.relative_volume(today, [history()]), 3.0)

    def test_sort_puts_actionable_first(self):
        rows = [{"symbol": "A", "signal": "WAIT"}, {"symbol": "B", "signal": "SELL"}, {"symbol": "C", "signal": "BUY", "strength": 70}]
        self.assertEqual([s["symbol"] for s in sorted(rows, key=signals.sort_key)], ["B", "C", "A"])



class IndexTests(unittest.TestCase):
    def test_vwap_without_volume_is_the_average_bar_not_the_last_bar(self):
        rows = [{"high": h, "low": h, "close": h, "volume": 0} for h in (100.0, 102.0, 110.0)]
        self.assertEqual(signals.vwap_series(rows), [100.0, 101.0, 104.0])

    def test_index_names_go_to_yahoo_with_a_caret_and_come_back_without(self):
        from tracker import bars
        self.assertEqual([bars.yahoo_symbol(s) for s in ("NDX", "SPX", "BRK.B", "TSLA")], ["^NDX", "^SPX", "BRK-B", "TSLA"])
        self.assertEqual(bars.from_yahoo("^NDX"), "NDX")
        self.assertEqual(bars.from_yahoo("^VIX"), "^VIX")

if __name__ == "__main__":
    unittest.main()
