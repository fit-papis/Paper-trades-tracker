"""Trade-card context tags and held-option pace notes."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import held, tradectx  # noqa: E402
from tracker.clock import NY  # noqa: E402

TODAY = dt.date(2026, 12, 21)


def sig(price, vwap, hi, lo):
    return {"price": price, "vwap": vwap, "range": {"high": hi, "low": lo}}


class OneDayMoveTests(unittest.TestCase):
    def test_scaled_by_square_root_of_days(self):
        self.assertEqual(tradectx.one_day_move({"move": 8.0}, TODAY + dt.timedelta(days=4), TODAY), 4.0)
        self.assertEqual(tradectx.one_day_move({"move": 3.0}, TODAY, TODAY), 3.0)
        self.assertIsNone(tradectx.one_day_move(None, TODAY, TODAY))


class RoomTightTests(unittest.TestCase):
    def test_call_wall_closer_than_half_a_day(self):
        t = tradectx.room_tight("call", 100.0, 101.0, 95.0, 4.0)
        self.assertEqual(t["tag"], "ROOM TIGHT")

    def test_room_enough_or_wall_behind(self):
        self.assertIsNone(tradectx.room_tight("call", 100.0, 103.0, 95.0, 4.0))
        self.assertIsNone(tradectx.room_tight("call", 100.0, 99.0, 95.0, 4.0))

    def test_put_uses_put_wall_below(self):
        self.assertIsNotNone(tradectx.room_tight("put", 100.0, 101.0, 99.5, 4.0))
        self.assertIsNone(tradectx.room_tight("put", 100.0, 101.0, None, 4.0))


class StretchedTests(unittest.TestCase):
    def test_outside_the_one_day_band(self):
        self.assertEqual(tradectx.stretched(105.0, 100.0, 4.0)["tag"], "STRETCHED")
        self.assertEqual(tradectx.stretched(95.5, 100.0, 4.0)["tag"], "STRETCHED")
        self.assertIsNone(tradectx.stretched(103.0, 100.0, 4.0))
        self.assertIsNone(tradectx.stretched(103.0, None, 4.0))


class LeanTests(unittest.TestCase):
    def test_both_up_is_calls_both_down_is_puts(self):
        up, down = sig(101, 100, 100.5, 99), sig(98, 99, 100, 98.5)
        self.assertEqual(tradectx.index_lean(up, up)["lean"], "calls")
        self.assertEqual(tradectx.index_lean(down, down)["lean"], "puts")

    def test_disagree_is_sit_aside(self):
        out = tradectx.index_lean(sig(101, 100, 100.5, 99), sig(98, 99, 100, 98.5))
        self.assertEqual((out["lean"], out["posture"]), ("neither", "sit_aside"))

    def test_range_not_set_is_unknown(self):
        self.assertIsNone(tradectx.index_lean({"price": 1, "vwap": 1, "range": None}, sig(1, 1, 1, 1))["lean"])

    def test_counter_trend(self):
        self.assertEqual(tradectx.counter_trend("call", {"lean": "puts", "rule": "x."})["tag"], "COUNTER-TREND")
        self.assertIsNone(tradectx.counter_trend("call", {"lean": "calls"}))
        self.assertIsNone(tradectx.counter_trend("put", {"lean": "neither"}))


class BadgeTests(unittest.TestCase):
    def test_exp_today_and_order(self):
        tags = tradectx.badges("call", 105.0, 100.0, {"call_wall": 105.5}, 4.0, {"lean": "puts", "rule": "r"},
                               TODAY.isoformat(), TODAY)
        self.assertEqual([t["tag"] for t in tags], ["ROOM TIGHT", "STRETCHED", "COUNTER-TREND", "EXP TODAY"])

    def test_good_tags_when_inside_and_with_lean(self):
        tags = tradectx.badges("call", 101.0, 100.0, {}, 4.0, {"lean": "calls", "rule": "r"}, "2026-12-24", TODAY)
        self.assertEqual([t["tag"] for t in tags], ["INSIDE EM", "WITH LEAN"])
        self.assertIn("25%", tags[0]["why"])

    def test_nothing_applies_without_data(self):
        self.assertEqual(tradectx.badges("call", 100.0, None, {}, None, {"lean": None}, "2026-12-24", TODAY), [])


class PaceTests(unittest.TestCase):
    OPEN = "2026-12-21T10:05"

    def at(self, minutes):
        return dt.datetime(2026, 12, 21, 10, 5, tzinfo=NY) + dt.timedelta(minutes=minutes)

    def tag(self, mark, peak, minutes):
        out = held.pace(1.00, mark, peak, self.OPEN, self.at(minutes).replace(tzinfo=None))
        return out and out["tag"]

    def test_each_note(self):
        self.assertEqual(self.tag(0.89, 1.02, 5), "Drawdown watch")
        self.assertEqual(self.tag(1.04, 1.22, 12), "Air-pocket watch")
        self.assertEqual(self.tag(1.25, 1.30, 10), "Press zone")
        self.assertEqual(self.tag(1.03, 1.08, 31), "Time-stop watch")

    def test_quiet_cases(self):
        self.assertIsNone(self.tag(1.03, 1.08, 20))
        self.assertIsNone(self.tag(1.12, 1.15, 40))
        self.assertIsNone(held.pace(1.0, None, None, self.OPEN, self.at(5)))

    def test_press_zone_needs_to_be_near_the_best(self):
        self.assertNotEqual(self.tag(1.22, 1.50, 10), "Press zone")


if __name__ == "__main__":
    unittest.main()


class HeldPlanTests(unittest.TestCase):
    def test_milestones_best_and_time_in_trade(self):
        rec = {"id": "a", "symbol": "NVDA", "label": "NVDA 142C", "kind": "call", "entry": 1.00, "qty_left": 8,
               "qty_start": 8, "sells": [], "high": None, "peak": 1.60, "opened": "2026-12-21T10:05-05:00"}
        cfg = {"options_take_profit_pct": 30, "options_scale_step_pct": 25, "options_scale_step_share": 0.25}
        now = dt.datetime(2026, 12, 21, 10, 27, tzinfo=NY)
        out = held.plan(rec, 1.41, cfg, now, "15:55")
        self.assertEqual([m["hit"] for m in out["milestones"]], [True, True, False])
        self.assertEqual([m["pct"] for m in out["milestones"]], [30, 55, 80])
        self.assertEqual((out["best_pct"], out["held_min"]), (60.0, 22))


class SellPriceTests(unittest.TestCase):
    def test_bid_is_what_you_get(self):
        from tracker import liveapi
        self.assertEqual(liveapi.sell_price({"bid": 1.41, "ask": 1.55, "lastPrice": 1.5}), 1.41)
        self.assertEqual(liveapi.sell_price({"bid": 0, "ask": 0.05, "lastPrice": 0.1}), 0.0)
        self.assertEqual(liveapi.sell_price({"bid": 0, "ask": 0, "lastPrice": 0.9}), 0.9)
        self.assertIsNone(liveapi.sell_price({}))
