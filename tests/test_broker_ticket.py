"""trader-broker (skills/trader-broker/ticket.py): READY status, the yes-parser, fingerprints and fills.

Pure calls, and main() only against files in a temp folder. No network, no broker, no trader/ folder.
"""

import importlib.util
import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_skill(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / "skills" / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ticket = load_skill("trader_broker_ticket", "trader-broker/ticket.py")
check = load_skill("trader_risk_check_for_ticket", "trader-risk/check.py")

TODAY = "2026-11-30"
NOW_ET = check.to_eastern(check.parse_now("2026-11-30 10:30"))
CFG = {"budget": 5000, "max_daily_loss_usd": 300, "paper": True}
OPTION = "MU261202C00650000"
STOCK_ORDER = {"symbol": "TSLA", "side": "buy", "qty": "8", "type": "market", "time_in_force": "day",
               "order_class": "bracket", "take_profit_limit_price": "370.04", "stop_loss_stop_price": "358.32",
               "plan": {"entry": 364.18, "stop": 358.32, "target": 370.04}, "why": "orb"}


def risk_for(order, verdict="PASS", kind="entry", date=TODAY, reasons=()):
    return {"date": date, "results": [{"index": 1, "fingerprint": ticket.fingerprint(order), "verdict": verdict,
                                        "kind": kind, "reasons": list(reasons), "warnings": []}]}


def fill(sym, side, qty, price, at):
    return {"status": "filled", "date": TODAY, "at": "%sT%s:00-05:00" % (TODAY, at), "symbol": sym,
            "side": side, "qty": qty, "price": price}


TWO_LOSSES = {"orders": [fill("AAPL", "buy", "1", 100, "10:00"), fill("AAPL", "sell", "1", 99, "10:05"),
                         fill("NVDA", "buy", "1", 200, "10:06"), fill("NVDA", "sell", "1", 199, "10:10")]}


class LockedDayTests(unittest.TestCase):
    """A ticket that passed trader-risk earlier today is not READY once the day is locked."""

    def test_passed_entry_is_ready_on_a_clean_day(self):
        ready, label, _ = ticket.status_of(STOCK_ORDER, risk_for(STOCK_ORDER), {"orders": []}, TODAY, [])
        self.assertTrue(ready, label)

    def test_passed_entry_is_not_ready_once_locked(self):
        locked = ticket.day_lock_reasons(CFG, TWO_LOSSES, TODAY, NOW_ET)
        ready, label, _ = ticket.status_of(STOCK_ORDER, risk_for(STOCK_ORDER), TWO_LOSSES, TODAY, locked)
        self.assertFalse(ready)
        self.assertIn("LOCKED", label)
        self.assertIn("2 losing trades today", label)

    def test_option_entry_is_not_ready_on_a_sit_out_day(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "1", "type": "limit", "time_in_force": "day",
             "limit_price": "5.00", "position_intent": "buy_to_open"}
        locked = ticket.day_lock_reasons(CFG, None, TODAY, NOW_ET, sitout={"date": TODAY})
        self.assertFalse(ticket.status_of(o, risk_for(o), {"orders": []}, TODAY, locked)[0])

    def test_an_exit_stays_ready_when_locked(self):
        sell = {"symbol": "TSLA", "side": "sell", "qty": "8", "type": "market", "time_in_force": "day"}
        locked = ticket.day_lock_reasons(CFG, None, TODAY, NOW_ET, sitout={"date": TODAY})
        ready, label, _ = ticket.status_of(sell, risk_for(sell, kind="exit"), {"orders": []}, TODAY, locked)
        self.assertTrue(ready, label)

    def test_lock_matches_trader_risk_on_the_same_inputs(self):
        cases = [
            (None, None, None),
            (TWO_LOSSES, None, None),
            (None, {"date": TODAY, "reason": "tired"}, None),
            (None, None, {"date": TODAY, "locked": True, "why": "gave back half", "after": 2}),
            (None, None, {"date": TODAY, "locked": True, "why": "cool-down", "until": "10:15"}),
            (TWO_LOSSES, None, {"date": TODAY, "locked": False, "why": "", "after": 3}),
            ({"orders": [fill(OPTION, "buy", "1", 5.0, "10:00"), fill(OPTION, "sell", "1", 1.5, "10:20")]}, None, None),
        ]
        c = {**check.DEFAULTS, **CFG}
        for state, sitout, lock in cases:
            self.assertEqual(ticket.day_lock_reasons(CFG, state, TODAY, NOW_ET, sitout, lock),
                             check.day_lock_reasons(c, state, TODAY, NOW_ET, sitout, lock), (state, sitout, lock))


class ParseYesTests(unittest.TestCase):
    """Only an explicit yes for THIS one order counts (H4: the yes-parser had no tests)."""

    SYMS = ["TSLA", "AAPL"]

    def yes(self, reply, order=STOCK_ORDER):
        return ticket.parse_yes(reply, order, self.SYMS)[0]

    def test_plain_yes_counts(self):
        for reply in ("yes", "Yes", "y", "yes, place it", "YES TSLA", "yes 8 shares"):
            self.assertTrue(self.yes(reply), reply)

    def test_other_words_for_ok_do_not_count(self):
        for reply in ("", "   ", "ok", "sure", "go", "do it", "yep", "place it", "absolutely yes"):
            self.assertFalse(self.yes(reply), reply)

    def test_a_question_is_not_a_yes(self):
        self.assertFalse(self.yes("yes?"))

    def test_batch_yes_is_refused(self):
        for reply in ("yes to all", "yes all of them", "yes both", "yes, do everything", "yes the rest"):
            self.assertFalse(self.yes(reply), reply)

    def test_a_doubt_or_condition_is_refused(self):
        for reply in ("yes but wait", "yes if it dips", "yes, maybe", "yes no", "yes unless it gaps"):
            self.assertFalse(self.yes(reply), reply)

    def test_a_yes_naming_another_stock_in_the_batch_is_refused(self):
        ok, why = ticket.parse_yes("yes AAPL", STOCK_ORDER, self.SYMS)
        self.assertFalse(ok)
        self.assertIn("names AAPL", why)

    def test_a_yes_with_a_different_amount_is_refused(self):
        ok, why = ticket.parse_yes("yes 10 shares", STOCK_ORDER, self.SYMS)
        self.assertFalse(ok)
        self.assertIn("the reply says 10", why)

    def test_a_yes_with_the_orders_own_numbers_counts(self):
        for reply in ("yes 8", "yes 358.32", "yes, target 370.04"):
            self.assertTrue(self.yes(reply), reply)


class FingerprintAndStatusTests(unittest.TestCase):
    def test_both_skills_fingerprint_the_same_way(self):
        for o in (STOCK_ORDER, {"symbol": OPTION, "side": "buy", "qty": "1", "type": "limit", "limit_price": "5.00"}):
            self.assertEqual(ticket.fingerprint(o), check.fingerprint(o))

    def test_fields_we_never_send_do_not_change_the_fingerprint(self):
        self.assertEqual(ticket.fingerprint(STOCK_ORDER),
                         ticket.fingerprint({**STOCK_ORDER, "why": "other", "plan": {"entry": 1}}))

    def test_a_changed_order_is_not_ready(self):
        risk = risk_for(STOCK_ORDER)
        changed = {**STOCK_ORDER, "qty": "9"}
        ready, label, _ = ticket.status_of(changed, risk, {"orders": []}, TODAY)
        self.assertFalse(ready)
        self.assertIn("this exact order was not in the last risk check", label)

    def test_a_risk_check_from_another_day_is_not_ready(self):
        ready, label, _ = ticket.status_of(STOCK_ORDER, risk_for(STOCK_ORDER, date="2026-11-27"), {"orders": []}, TODAY)
        self.assertFalse(ready)
        self.assertIn("from 2026-11-27", label)

    def test_no_risk_check_is_not_ready(self):
        self.assertFalse(ticket.status_of(STOCK_ORDER, None, {"orders": []}, TODAY)[0])

    def test_a_blocked_order_is_not_ready_and_says_why(self):
        risk = risk_for(STOCK_ORDER, verdict="BLOCK", reasons=["loss: over your cap"])
        ready, label, _ = ticket.status_of(STOCK_ORDER, risk, {"orders": []}, TODAY)
        self.assertFalse(ready)
        self.assertIn("BLOCKED by trader-risk: loss: over your cap", label)

    def test_an_order_decided_today_is_not_ready_again(self):
        fp = ticket.fingerprint(STOCK_ORDER)
        for status, word in (("approved", "APPROVED"), ("placed", "DONE"), ("declined", "DONE")):
            state = {"orders": [{"fingerprint": fp, "date": TODAY, "status": status, "at": "x"}]}
            ready, label, _ = ticket.status_of(STOCK_ORDER, risk_for(STOCK_ORDER), state, TODAY)
            self.assertFalse(ready)
            self.assertTrue(label.startswith(word), label)

    def test_option_max_loss_is_x100(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "2", "type": "limit", "limit_price": "5.00",
             "plan": {"stop": 3.5}}
        self.assertEqual(ticket.max_loss(o), (300.0, 3.5))
        self.assertEqual(ticket.tool_name(o), "place_option_order")
        self.assertNotIn("plan", ticket.tool_input(o))


class FillTests(unittest.TestCase):
    """apply_fill writes only the portfolio path it is given (a temp file here)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pf = str(Path(self.tmp.name) / "portfolio.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_stock_buy_then_sell_moves_cash_and_shares(self):
        pf = ticket.apply_fill(self.pf, {"budget": 1000}, "aapl", "buy", "2", "100", TODAY)
        self.assertEqual((pf["cash"], pf["positions"][0]["shares"]), (800.0, 2.0))
        pf = ticket.apply_fill(self.pf, {}, "AAPL", "sell", "2", "110", TODAY)
        self.assertEqual((pf["cash"], pf["positions"]), (1020.0, []))

    def test_option_fill_costs_x100(self):
        pf = ticket.apply_fill(self.pf, {"budget": 1000}, OPTION, "buy", "1", "5.00", TODAY)
        self.assertEqual(pf["cash"], 500.0)

    def test_selling_more_than_held_is_refused(self):
        ticket.apply_fill(self.pf, {"budget": 1000}, "AAPL", "buy", "1", "100", TODAY)
        with self.assertRaises(ticket.TicketError):
            ticket.apply_fill(self.pf, {}, "AAPL", "sell", "2", "100", TODAY)

    def test_bad_qty_or_price_is_refused(self):
        for qty, price in (("0", "1"), ("1", "-1")):
            with self.assertRaises(ticket.TicketError):
                ticket.apply_fill(self.pf, {"budget": 1000}, "AAPL", "buy", qty, price, TODAY)


class ApproveUnderLockTests(unittest.TestCase):
    """approve goes through the files in a temp folder: a locked day records no yes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.write("orders.json", {"orders": [STOCK_ORDER]})
        self.write("config.json", CFG)
        self.write("risk.json", risk_for(STOCK_ORDER))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, doc):
        (self.d / name).write_text(json.dumps(doc))

    def argv(self, cmd, *extra):
        d = self.d
        return [cmd, "--orders", str(d / "orders.json"), "--config", str(d / "config.json"),
                "--risk", str(d / "risk.json"), "--state", str(d / "broker.json"),
                "--sitout", str(d / "sitout.json"), "--lock", str(d / "lock.json"),
                "--now", "2026-11-30 10:30"] + list(extra)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch("sys.stdout", out), unittest.mock.patch("sys.stderr", err):
            code = ticket.main(argv)
        return code, out.getvalue() + err.getvalue()

    def test_yes_is_recorded_on_a_clean_day(self):
        code, text = self.run_main(self.argv("approve", "--index", "1", "--reply", "yes"))
        self.assertEqual(code, 0, text)
        state = json.loads((self.d / "broker.json").read_text())
        self.assertEqual(state["orders"][-1]["status"], "approved")

    def test_sit_out_file_stops_the_yes(self):
        self.write("sitout.json", {"date": TODAY})
        code, text = self.run_main(self.argv("approve", "--index", "1", "--reply", "yes"))
        self.assertEqual(code, 1)
        self.assertIn("LOCKED", text)
        self.assertFalse((self.d / "broker.json").exists())

    def test_a_yes_to_all_is_not_recorded(self):
        code, text = self.run_main(self.argv("approve", "--index", "1", "--reply", "yes to all"))
        self.assertEqual(code, 1)
        self.assertIn("Not recorded", text)
        self.assertFalse((self.d / "broker.json").exists())

    def test_a_changed_order_cannot_be_approved(self):
        self.write("orders.json", {"orders": [{**STOCK_ORDER, "qty": "9"}]})
        code, text = self.run_main(self.argv("approve", "--index", "1", "--reply", "yes"))
        self.assertEqual(code, 1)
        self.assertIn("not ready", text)

    def test_tracker_lock_file_makes_show_not_ready(self):
        self.write("lock.json", {"date": TODAY, "locked": True, "why": "Today's losses reached your cap."})
        code, text = self.run_main(self.argv("show"))
        self.assertEqual(code, 1)
        self.assertIn("LOCKED today, no new entries: Today's losses reached your cap.", text)
        self.assertNotIn("Reply \"yes\"", text)


class AccountLabelTests(unittest.TestCase):
    """The paper/live label comes from trader/config.json, so it never claims the broker confirmed it."""

    def test_paper_ticket_says_config_paper_not_verified(self):
        text, _ = ticket.render(STOCK_ORDER, 1, 1, CFG, risk_for(STOCK_ORDER), {"orders": []}, TODAY)
        first = text.splitlines()[0]
        self.assertIn("paper per your config, not verified with the broker", first)
        self.assertNotIn("PAPER account,", first)

    def test_live_config_still_says_live_real_money(self):
        text, _ = ticket.render(STOCK_ORDER, 1, 1, {**CFG, "paper": False}, risk_for(STOCK_ORDER), {"orders": []}, TODAY)
        self.assertIn("LIVE ACCOUNT, REAL MONEY", text.splitlines()[0])

    def test_ticket_json_marks_paper_as_unverified(self):
        j = ticket.ticket_json(STOCK_ORDER, 1, CFG, risk_for(STOCK_ORDER), {"orders": []}, TODAY)
        self.assertEqual((j["paper"], j["paper_verified"]), (True, False))


if __name__ == "__main__":
    unittest.main()
