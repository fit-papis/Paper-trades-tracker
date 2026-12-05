"""The 8 habits: risk cap, scale-out plan, bad-day lockout, scorecard and checklist."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import habits, journal  # noqa: E402

CFG = {"budget": 2000, "max_loss_per_trade_usd": 100, "max_loss_per_option_trade_usd": None,
       "max_risk_pct": 7.5, "max_daily_loss_usd": 300, "lockout_after_losses": 2, "my_setups": ["orb"]}


def trade(date, time, entry, exit_, qty=1, stop=None, setup="orb", kind="stock", note=""):
    t = {"id": "%s-%s" % (date, time), "date": date, "symbol": "X", "entry_time": time, "entry": entry,
         "exit": exit_, "qty": qty, "stop": stop, "setup": setup, "kind": kind, "note": note}
    return journal.enrich(t, "10:00")


class RiskCapTests(unittest.TestCase):
    def test_option_cap_comes_from_budget_percent_when_dollar_cap_is_null(self):
        self.assertEqual(habits.risk_cap(CFG, option=True), 150.0)

    def test_stock_cap_keeps_the_lower_dollar_cap(self):
        self.assertEqual(habits.risk_cap(CFG), 100.0)

    def test_no_caps_means_none(self):
        self.assertIsNone(habits.risk_cap({}))

    def test_option_risk_counts_the_100_multiplier(self):
        self.assertEqual(habits.risk_usd({"entry": 2.0, "stop": 1.7, "qty": 2, "kind": "option"}), 60.0)


class PressPlanTests(unittest.TestCase):
    def test_four_contracts_sell_two_and_runner_stop_at_breakeven(self):
        p = habits.press_plan(2.00, 4, 25, 15)
        self.assertEqual((p["at_px"], p["sell_qty"], p["runner_qty"], p["runner_stop_px"]), (2.5, 2, 2, 2.0))
        self.assertEqual(p["first_trail_px"], 2.12)

    def test_ten_contracts_sell_half_at_30_then_a_quarter_every_25_more(self):
        p = habits.press_plan(4.00, 10, 30, 15, step_pct=25, step_share=0.25)
        self.assertEqual([(r["pct"], r["at_px"], r["sell_qty"]) for r in p["ladder"]],
                         [(30, 5.2, 5), (55, 6.2, 3), (80, 7.2, 2)])
        self.assertEqual((p["at_px"], p["sell_qty"], p["runner_qty"]), (5.2, 5, 5))

    def test_four_contracts_ladder_sells_one_at_each_step(self):
        p = habits.press_plan(2.00, 4, 30, 15, step_pct=25)
        self.assertEqual([r["sell_qty"] for r in p["ladder"]], [2, 1, 1])

    def test_unknown_count_still_lists_the_sell_prices(self):
        p = habits.press_plan(4.00, 0, 30, 15, step_pct=25)
        self.assertEqual([r["at_px"] for r in p["ladder"]], [5.2, 6.2, 7.2, 8.2])

    def test_no_step_keeps_the_single_take_profit(self):
        self.assertEqual(len(habits.press_plan(4.00, 10, 30)["ladder"]), 1)

    def test_bad_step_is_refused(self):
        with self.assertRaises(ValueError):
            habits.press_plan(4.00, 10, 30, step_pct=25, step_share=0)

    def test_one_contract_is_not_split(self):
        p = habits.press_plan(1.00, 1, 25)
        self.assertEqual((p["sell_qty"], p["runner_qty"]), (0, 1))

    def test_trail_never_drops_below_breakeven(self):
        self.assertEqual(habits.trail_stop(2.0, 2.1, 15), 2.0)
        self.assertEqual(habits.trail_stop(2.0, 3.0, 15), 2.55)

    def test_bad_inputs_raise(self):
        with self.assertRaises(ValueError):
            habits.press_plan(0, 1, 25)


class LockoutTests(unittest.TestCase):
    def test_two_losses_lock_the_day(self):
        day = [trade("2026-11-30", "10:05", 10, 9), trade("2026-11-30", "10:40", 10, 9.5)]
        self.assertTrue(habits.lockout(day, CFG, None, "2026-11-30")["locked"])

    def test_one_loss_does_not_lock(self):
        lock = habits.lockout([trade("2026-11-30", "10:05", 10, 9)], CFG, None, "2026-11-30")
        self.assertFalse(lock["locked"])
        self.assertEqual(lock["losses"], 1)

    def test_daily_loss_cap_locks(self):
        big = trade("2026-11-30", "10:05", 5.0, 1.5, qty=1, kind="option")  # -$350
        self.assertIn("daily cap", habits.lockout([big], CFG, None, "2026-11-30")["why"])

    def test_sit_out_only_counts_for_its_own_day(self):
        self.assertTrue(habits.lockout([], CFG, {"date": "2026-11-30"}, "2026-11-30")["locked"])
        self.assertFalse(habits.lockout([], CFG, {"date": "2026-11-29"}, "2026-11-30")["locked"])


class LockRecordTests(unittest.TestCase):
    """The lock the tracker writes for trader-risk (trader/state/lock.json)."""

    def test_locked_day_record_says_why(self):
        day = [trade("2026-11-30", "10:05", 10, 9), trade("2026-11-30", "10:40", 10, 9.5)]
        rec = habits.lock_record(habits.lockout(day, CFG, None, "2026-11-30"), "2026-11-30")
        self.assertEqual((rec["date"], rec["locked"], rec["after"]), ("2026-11-30", True, 2))
        self.assertIn("2 losing trades", rec["why"])
        self.assertNotIn("until", rec)

    def test_cooldown_record_carries_its_end_time(self):
        loss = trade("2026-11-30", "10:50", 10, 9.9)
        rec = habits.lock_record(habits.lockout([loss], CFG, None, "2026-11-30", now_min=10 * 60 + 55), "2026-11-30")
        self.assertTrue(rec["locked"])
        self.assertEqual(rec["until"], "11:05")

    def test_open_day_record_is_unlocked(self):
        rec = habits.lock_record(habits.lockout([], CFG, None, "2026-11-30"), "2026-11-30")
        self.assertEqual((rec["locked"], rec["why"]), (False, ""))


class CooldownAndGivebackTests(unittest.TestCase):
    def loss_at(self, exit_time):
        t = trade("2026-11-30", "10:05", 10, 9)
        return {**t, "exit_time": exit_time}

    def test_a_loss_starts_a_15_minute_cool_down(self):
        lock = habits.lockout([self.loss_at("10:50")], CFG, None, "2026-11-30", now_min=10 * 60 + 55)
        self.assertTrue(lock["locked"])
        self.assertEqual(lock["cooldown"], {"until": "11:05", "left_min": 10})

    def test_cool_down_ends_on_time_and_needs_the_clock(self):
        self.assertFalse(habits.lockout([self.loss_at("10:50")], CFG, None, "2026-11-30", now_min=11 * 60 + 5)["locked"])
        self.assertFalse(habits.lockout([self.loss_at("10:50")], CFG, None, "2026-11-30")["locked"])

    def test_cool_down_can_be_turned_off(self):
        cfg = {**CFG, "cooldown_after_loss_min": 0}
        self.assertFalse(habits.lockout([self.loss_at("10:50")], cfg, None, "2026-11-30", now_min=10 * 60 + 51)["locked"])

    def test_giving_back_half_of_a_good_day_locks_it(self):
        win = {**trade("2026-11-30", "10:05", 2.0, 4.0, kind="option"), "exit_time": "10:30"}       # +$200
        loss = {**trade("2026-11-30", "11:00", 2.0, 0.9, kind="option"), "exit_time": "11:20"}      # -$110
        lock = habits.lockout([win, loss], CFG, None, "2026-11-30", now_min=13 * 60)
        self.assertTrue(lock["locked"])
        self.assertEqual(lock["giveback"], {"peak": 200.0, "now": 90.0})

    def test_small_days_never_trip_the_give_back_lock(self):
        win = {**trade("2026-11-30", "10:05", 2.0, 3.0, kind="option"), "exit_time": "10:30"}       # +$100
        loss = {**trade("2026-11-30", "11:00", 2.0, 1.4, kind="option"), "exit_time": "11:20"}      # -$60
        self.assertIsNone(habits.lockout([win, loss], CFG, None, "2026-11-30", now_min=13 * 60).get("giveback"))


class ScorecardTests(unittest.TestCase):
    def test_empty_journal_has_eight_rows_and_none_good(self):
        sc = habits.scorecard([], CFG)
        self.assertEqual(len(sc["rows"]), 8)
        self.assertEqual(sc["good"], 0)

    def test_expectancy_in_dollars_and_R(self):
        rows = [trade("2026-11-02", "10:30", 10, 12, 10, stop=9), trade("2026-11-03", "10:30", 10, 9, 10, stop=9)]
        e = habits.expectancy(rows)
        self.assertEqual((e["usd"], e["R"], e["win_rate"], e["payoff"]), (5.0, 0.5, 50.0, 2.0))

    def test_loser_past_the_stop_is_flagged(self):
        rows = [trade("2026-11-02", "10:30", 10, 8, 10, stop=9)]  # -2R
        cut = next(r for r in habits.scorecard(rows, CFG)["rows"] if r["key"] == "cut")
        self.assertEqual(cut["status"], habits.WARN)

    def test_trading_after_two_losses_is_flagged(self):
        d = "2026-11-02"
        rows = [trade(d, "10:05", 10, 9), trade(d, "10:20", 10, 9), trade(d, "11:00", 10, 11)]
        row = next(r for r in habits.scorecard(rows, CFG)["rows"] if r["key"] == "sitout")
        self.assertEqual(row["status"], habits.WARN)

    def test_off_setup_trade_is_flagged(self):
        rows = [trade("2026-11-02", "10:30", 10, 11, setup="dip")]
        row = next(r for r in habits.scorecard(rows, CFG)["rows"] if r["key"] == "setups")
        self.assertEqual(row["status"], habits.WARN)

    def test_journal_row_wants_a_stop_and_a_setup_or_note(self):
        rows = [trade("2026-11-02", "10:30", 10, 11, stop=9)]
        row = next(r for r in habits.scorecard(rows, CFG, unsynced=0)["rows"] if r["key"] == "journal")
        self.assertEqual(row["status"], habits.GOOD)
        row = next(r for r in habits.scorecard(rows, CFG, unsynced=1)["rows"] if r["key"] == "journal")
        self.assertEqual(row["status"], habits.WARN)


class ChecklistTests(unittest.TestCase):
    def test_passes_when_every_auto_check_is_ok(self):
        c = habits.checklist(CFG, {"locked": False, "losses": 0, "after": 2}, "orb", 120.0, True, True)
        self.assertTrue(c["passed"])
        self.assertEqual(len(c["manual"]), 4)

    def test_risk_over_cap_fails(self):
        c = habits.checklist(CFG, {"locked": False}, "orb", 151.0, True, True)
        self.assertFalse(c["passed"])

    def test_lockout_and_wrong_setup_fail(self):
        self.assertFalse(habits.checklist(CFG, {"locked": True, "why": "x"}, "orb", 50, True, True)["passed"])
        self.assertFalse(habits.checklist(CFG, {"locked": False}, "dip", 50, True, True)["passed"])


class JournalOptionTests(unittest.TestCase):
    def test_option_trade_pnl_is_times_100(self):
        t = journal.manual_trade("NVDA", "2026-11-02", "10:30", 2.0, 2.5, 2, stop=1.7, setup="ORB", option=True)
        self.assertEqual((journal.pnl(t), t["setup"], t["kind"]), (100.0, "orb", "option"))


if __name__ == "__main__":
    unittest.main()
