"""The Friday review and the P&L calendar data."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import review  # noqa: E402

CFG = {"no_entries_before": "10:00", "no_entries_after": "15:30", "max_trades_per_day": 3}


def t(date, time, entry, exit_, **kw):
    return {"id": date + time, "date": date, "entry_time": time, "symbol": kw.pop("symbol", "NVDA"), "entry": entry,
            "exit": exit_, "qty": 1, "kind": "option", "side": "call", **kw}


class DailyTests(unittest.TestCase):
    def test_days_add_up_and_drawdown_is_measured_from_the_best(self):
        days = review.daily_pnl([t("2026-11-24", "10:05", 2, 3), t("2026-11-25", "10:05", 2, 1.5),
                                 t("2026-11-25", "11:00", 2, 2.2), t("2026-11-26", "10:10", 2, 2.6)])
        self.assertEqual([(d["pnl"], d["total"], d["drawdown"]) for d in days],
                         [(100.0, 100.0, 0.0), (-30.0, 70.0, -30.0), (60.0, 130.0, 0.0)])


class WeekTests(unittest.TestCase):
    def test_week_runs_monday_to_friday(self):
        self.assertEqual(review.week_of(dt.date(2026, 11, 29)), ("2026-11-23", "2026-11-27"))
        self.assertEqual(review.week_of(dt.date(2026, 12, 4)), ("2026-11-30", "2026-12-04"))

    def test_rules_broken_finds_early_chase_grade_c_and_too_many(self):
        trades = [t("2026-11-30", "9:50", 2, 2.5), t("2026-11-30", "10:20", 2.1, 2.0, trigger=2.0, grade="C"),
                  t("2026-11-30", "11:00", 2, 2.2), t("2026-11-30", "12:00", 2, 2.2)]
        rules = [b["rule"] for b in review.rules_broken(trades, CFG)]
        self.assertIn("entered before 10:00", rules)
        self.assertIn("chased 5.0% past the trigger", rules)
        self.assertIn("you graded it C", rules)
        self.assertIn("trade 4 of the day (limit 3)", rules)

    def test_review_keeps_only_this_weeks_trades_and_costly_skips(self):
        trades = [t("2026-11-23", "10:05", 2, 3, why="clean break"), t("2026-11-26", "10:05", 2, 1.6),
                  t("2026-11-30", "10:05", 2, 9)]
        skips = [{"date": "2026-11-24", "time": "10:30", "symbol": "AMD", "side": "call", "reason": "late",
                  "outcome": {"verdict": "it ran your way: the skip cost you", "best_pct": 2.1}},
                 {"date": "2026-11-24", "time": "11:30", "symbol": "TSLA", "side": "put", "reason": "x",
                  "outcome": {"verdict": "it went against you: good skip", "best_pct": 0.1}}]
        r = review.week_review(trades, skips, CFG, dt.date(2026, 11, 27))
        self.assertEqual((r["summary"]["count"], r["summary"]["pnl"]), (2, 60.0))
        self.assertEqual(r["best"][0]["why"], "clean break")
        self.assertEqual(r["worst"][0]["pnl"], -40.0)
        self.assertEqual([k["symbol"] for k in r["costly_skips"]], ["AMD"])
        self.assertIn("call trades paid best", r["repeat"])


if __name__ == "__main__":
    unittest.main()
