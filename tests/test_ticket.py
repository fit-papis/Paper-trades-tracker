"""The trade card: today's plan as the numbers you type into Robinhood."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import ticket  # noqa: E402

TODAY = "2026-10-27"
TCFG = {"chase_limit_pct": 1.0}
PLAN = {"date": TODAY, "symbol": "STX", "setup": "orb", "entry": 674.61, "stop": 661.0, "target": 701.83,
        "entry_time": "10:05 AM", "flat_by": "15:55", "reward_risk": 2.0, "stop_label": "opening-range midpoint"}
ORDERS = {"orders": [{"symbol": "STX", "qty": "1", "stop_loss_stop_price": "661.00", "take_profit_limit_price": "701.83"}]}
TM = {"mc": {"replays": 10000, "p_target": 0.1464, "p_stop": 0.377, "p_neither": 0.4766, "avg_R": 0.126},
      "verdict": "Leans toward the stop"}


def risk(verdict="PASS", reasons=(), date=TODAY, symbol="STX"):
    return {"date": date, "results": [{"index": 1, "symbol": symbol, "verdict": verdict, "reasons": list(reasons),
                                        "warnings": ["prices: the quote is older than 15 minutes"]}]}


class CardTests(unittest.TestCase):
    def test_passing_plan_is_go_with_robinhood_numbers(self):
        c = ticket.card(PLAN, ORDERS, risk(), TM, TCFG, TODAY)
        self.assertEqual(c["verdict"], "GO")
        self.assertEqual((c["shares"], c["entry"], c["stop"], c["target"]), (1, 674.61, 661.0, 701.83))
        self.assertEqual((c["max_loss"], c["max_gain"], c["max_entry"]), (13.61, 27.22, 681.36))
        self.assertEqual((c["odds"]["target"], c["odds"]["stop"], c["odds"]["neither"]), (15, 38, 48))
        self.assertEqual(c["warnings"], ["The quote is older than 15 minutes"])

    def test_blocked_plan_says_why_in_plain_words(self):
        c = ticket.card(PLAN, ORDERS, risk("BLOCK", ["window: the market is closed"]), TM, TCFG, TODAY)
        self.assertEqual(c["verdict"], "DON'T PLACE")
        self.assertEqual(c["reasons"], ["The market is closed"])

    def test_stale_or_mismatched_risk_check_is_not_go(self):
        for r in (risk(date="2026-10-26"), risk(symbol="TSLA"), {}):
            self.assertEqual(ticket.card(PLAN, ORDERS, r, TM, TCFG, TODAY)["verdict"], "DON'T PLACE")

    def test_no_sized_order_is_not_go(self):
        c = ticket.card(PLAN, {"orders": []}, risk(), TM, TCFG, TODAY)
        self.assertEqual((c["verdict"], c["shares"]), ("DON'T PLACE", 0))

    def test_yesterdays_plan_is_no_plan(self):
        self.assertEqual(ticket.card({**PLAN, "date": "2026-10-26"}, ORDERS, risk(), TM, TCFG, TODAY)["verdict"], "NO PLAN")
        self.assertEqual(ticket.card(None, None, None, None, TCFG, TODAY)["verdict"], "NO PLAN")

    def test_session_shows_only_for_this_plan(self):
        sess = {"date": TODAY, "symbol": "STX", "session": "open", "label": "Opening hour", "span": "9:30-10:30",
                "setup": "5-minute opening-range breakout", "notes": ["Gapped up 3.0%"]}
        c = ticket.card(PLAN, ORDERS, risk(), TM, TCFG, TODAY, sess)
        self.assertEqual(c["session"]["label"], "Opening hour")
        self.assertIn("[Opening hour]", ticket.text(c)[0])
        self.assertIsNone(ticket.card(PLAN, ORDERS, risk(), TM, TCFG, TODAY, {**sess, "symbol": "TSLA"})["session"])

    def test_a_stock_that_didnt_trigger_is_named_above_the_old_plan(self):
        entry = {"symbol": "GOOGL", "date": TODAY, "status": "waiting", "reason": "$1.54 under the range high"}
        c = ticket.card(PLAN, ORDERS, risk(), TM, TCFG, TODAY, entry=entry)
        self.assertEqual(c["last_try"]["symbol"], "GOOGL")
        self.assertIn("no breakout yet", c["last_try"]["why"])
        self.assertTrue(ticket.text(c)[0].startswith("NO TRADE on GOOGL"))
        self.assertIsNone(ticket.card(PLAN, ORDERS, risk(), TM, TCFG, TODAY, entry={**entry, "symbol": "STX"})["last_try"])
        self.assertIsNone(ticket.card(PLAN, ORDERS, risk(), TM, TCFG, TODAY, entry={**entry, "date": "2026-10-26"})["last_try"])

    def test_the_last_attempt_beats_the_entry_guess(self):
        entry = {"symbol": "STX", "date": TODAY, "status": "triggered"}
        attempt = {"symbol": "STX", "date": TODAY, "outcome": "chased", "why": "already 2.1% past it", "at": "10:40"}
        plan = {**PLAN, "symbol": "SKHY"}
        orders = {"orders": [{**ORDERS["orders"][0], "symbol": "SKHY"}]}
        c = ticket.card(plan, orders, risk(symbol="SKHY"), TM, TCFG, TODAY, entry=entry, attempt=attempt)
        self.assertEqual((c["last_try"]["symbol"], c["last_try"]["why"]), ("STX", "already 2.1% past it"))
        planned = {**attempt, "symbol": "SKHY", "outcome": "planned"}
        self.assertIsNone(ticket.card(plan, orders, risk(symbol="SKHY"), TM, TCFG, TODAY, entry=entry, attempt=planned)["last_try"])

    def test_triggered_but_unplanned_points_to_output(self):
        entry = {"symbol": "GOOGL", "date": TODAY, "status": "triggered"}
        self.assertIn("chase", ticket.card(None, None, None, None, TCFG, TODAY, entry=entry)["last_try"]["why"])

    def test_text_leads_with_the_verdict(self):
        lines = ticket.text(ticket.card(PLAN, ORDERS, risk("BLOCK", ["window: closed"]), None, TCFG, TODAY))
        self.assertTrue(lines[0].startswith("DON'T PLACE  STX: buy 1 share(s), limit $674.61"))
        self.assertIn("  Why not: Closed", lines)


if __name__ == "__main__":
    unittest.main()
