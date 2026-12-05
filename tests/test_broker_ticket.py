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

    def test_tracker_lock_file_makes_show_not_ready(self):
        self.write("lock.json", {"date": TODAY, "locked": True, "why": "Today's losses reached your cap."})
        code, text = self.run_main(self.argv("show"))
        self.assertEqual(code, 1)
        self.assertIn("LOCKED today, no new entries: Today's losses reached your cap.", text)
        self.assertNotIn("Reply \"yes\"", text)


if __name__ == "__main__":
    unittest.main()
