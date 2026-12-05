"""trader-risk (skills/trader-risk/check.py): the pre-trade limits and the bad-day lock.

Pure calls to check.check(); main() only against files in a temp folder. No network, no trader/ folder.
"""

import importlib.util
import json
import sys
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


check = load_skill("trader_risk_check", "trader-risk/check.py")

TODAY = "2026-11-30"                               # a Monday, not a holiday
NOW = check.parse_now("2026-11-30 10:30")          # New York time, inside the entry window
CFG = {"budget": 5000, "max_order_usd": 4000, "max_loss_per_trade_usd": 50, "max_daily_loss_usd": 300,
       "max_trades_per_day": 3, "min_reward_risk": 1.0, "allow_options": True,
       "max_option_order_usd": 1000, "max_loss_per_option_trade_usd": 200}
OPTION = "MU261202C00650000"


def buy(sym="AAPL", qty="10", limit="100.00", stop=99.0, target=102.0):
    return {"symbol": sym, "side": "buy", "qty": qty, "type": "limit", "time_in_force": "day",
            "limit_price": limit, "plan": {"entry": float(limit), "stop": stop, "target": target}}


def fill(sym, side, qty, price, at):
    return {"status": "filled", "date": TODAY, "at": "%sT%s:00-05:00" % (TODAY, at), "symbol": sym,
            "side": side, "qty": qty, "price": price}


def run(orders, cfg=None, state=None, now=NOW, **kw):
    return check.check(orders, cfg or CFG, None, {}, state, None, now, None, **kw)


def reasons(res, i=0):
    return " | ".join(res["results"][i]["reasons"])


class BadDayLockTests(unittest.TestCase):
    def test_clean_day_passes(self):
        res = run([buy()])
        self.assertEqual(res["results"][0]["verdict"], "PASS", reasons(res))

    def test_sit_out_today_blocks_an_entry_in_plain_words(self):
        res = run([buy()], sitout={"date": TODAY, "reason": "tired"})
        self.assertEqual(res["results"][0]["verdict"], "BLOCK")
        self.assertIn("lock: you chose to sit today out: tired", reasons(res))

    def test_sit_out_from_another_day_does_nothing(self):
        res = run([buy()], sitout={"date": "2026-11-27"})
        self.assertEqual(res["results"][0]["verdict"], "PASS", reasons(res))

    def test_two_losing_trades_from_todays_fills_lock_the_day(self):
        state = {"orders": [fill("AAPL", "buy", "1", 100, "10:00"), fill("AAPL", "sell", "1", 99, "10:05"),
                            fill("TSLA", "buy", "1", 200, "10:06"), fill("TSLA", "sell", "1", 199, "10:10")]}
        res = run([buy("NVDA")], state=state)
        self.assertEqual(res["results"][0]["verdict"], "BLOCK")
        self.assertIn("lock: 2 losing trades today (your limit is 2)", reasons(res))

    def test_scale_out_pieces_count_as_separate_losses_like_the_journal(self):
        state = {"orders": [fill("AAPL", "buy", "2", 100, "10:00"), fill("AAPL", "sell", "1", 99, "10:05"),
                            fill("AAPL", "sell", "1", 98, "10:08")]}
        self.assertIn("2 losing trades", reasons(run([buy("NVDA")], state=state)))

    def test_one_loss_does_not_lock(self):
        state = {"orders": [fill("AAPL", "buy", "1", 100, "10:00"), fill("AAPL", "sell", "1", 99, "10:05")]}
        res = run([buy("NVDA")], state=state)
        self.assertEqual(res["results"][0]["verdict"], "PASS", reasons(res))

    def test_option_loss_counts_x100_toward_the_daily_cap(self):
        state = {"orders": [fill(OPTION, "buy", "1", 5.0, "10:00"), fill(OPTION, "sell", "1", 1.5, "10:20")]}
        res = run([buy("NVDA")], state=state)
        self.assertIn("lock: today's closed losses $350 reached your $300 daily cap", reasons(res))

    def test_fills_from_other_days_do_not_count(self):
        old = [dict(f, date="2026-11-27", at="2026-11-27T10:00:00-05:00") for f in (
            fill("AAPL", "buy", "1", 100, "10:00"), fill("AAPL", "sell", "1", 90, "10:05"),
            fill("TSLA", "buy", "1", 100, "10:06"), fill("TSLA", "sell", "1", 90, "10:10"))]
        res = run([buy("NVDA")], state={"orders": old})
        self.assertEqual(res["results"][0]["verdict"], "PASS", reasons(res))

    def test_tracker_lock_for_today_blocks(self):
        lock = {"date": TODAY, "locked": True, "why": "You were up $200 today and gave back half or more (now $90)."}
        res = run([buy()], day_lock=lock)
        self.assertIn("lock: You were up $200 today", reasons(res))

    def test_tracker_lock_from_another_day_is_ignored(self):
        lock = {"date": "2026-11-27", "locked": True, "why": "old"}
        self.assertEqual(run([buy()], day_lock=lock)["results"][0]["verdict"], "PASS")

    def test_cooldown_lock_ends_at_its_until_time(self):
        lock = {"date": TODAY, "locked": True, "why": "Cool-down after a loss: no new trade until 10:40 (10 min).",
                "until": "10:40"}
        self.assertEqual(run([buy()], day_lock=lock)["results"][0]["verdict"], "BLOCK")
        later = check.parse_now("2026-11-30 10:41")
        self.assertEqual(run([buy()], day_lock=lock, now=later)["results"][0]["verdict"], "PASS")

    def test_tracker_loss_limit_is_used_for_the_fill_count(self):
        state = {"orders": [fill("AAPL", "buy", "1", 100, "10:00"), fill("AAPL", "sell", "1", 99, "10:05"),
                            fill("TSLA", "buy", "1", 200, "10:06"), fill("TSLA", "sell", "1", 199, "10:10")]}
        lock = {"date": TODAY, "locked": False, "why": "", "after": 3}
        res = run([buy("NVDA")], state=state, day_lock=lock)
        self.assertEqual(res["results"][0]["verdict"], "PASS", reasons(res))

    def test_an_exit_is_never_blocked_by_the_lock(self):
        pf = {"cash": 4000, "positions": [{"ticker": "AAPL", "shares": 10, "lots": [{"shares": 10, "cost": 1000}]}]}
        sell = {"symbol": "AAPL", "side": "sell", "qty": "10", "type": "market", "time_in_force": "day"}
        res = check.check([sell], CFG, pf, {"AAPL": 99.0}, None, None, NOW, None, sitout={"date": TODAY})
        r = res["results"][0]
        self.assertEqual((r["kind"], r["verdict"]), ("exit", "PASS"))
        self.assertEqual(r["reasons"], [])

    def test_option_entry_is_blocked_by_the_lock_too(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "1", "type": "limit", "time_in_force": "day",
             "limit_price": "5.00", "position_intent": "buy_to_open",
             "plan": {"entry": 5.0, "stop": 4.0, "target": 7.0}}
        self.assertEqual(run([o])["results"][0]["verdict"], "PASS", reasons(run([o])))
        res = run([o], sitout={"date": TODAY})
        self.assertIn("lock:", reasons(res))


class MainFilesTests(unittest.TestCase):
    """main() reads the sit-out and the tracker's lock from the paths it is given, and writes only --out."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name, doc in (("orders.json", {"orders": [buy()]}), ("config.json", CFG)):
            (self.dir / name).write_text(json.dumps(doc))

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, *extra):
        d = self.dir
        argv = ["--orders", str(d / "orders.json"), "--config", str(d / "config.json"),
                "--portfolio", str(d / "none.json"), "--prices", str(d / "none.json"),
                "--state", str(d / "none.json"), "--sitout", str(d / "sitout.json"),
                "--lock", str(d / "lock.json"), "--out", str(d / "risk.json"), "--now", "2026-11-30 10:30"]
        with unittest.mock.patch("sys.stdout"):
            return check.main(argv + list(extra))

    def test_no_lock_files_passes(self):
        self.assertEqual(self.main(), 0)
        self.assertEqual(json.loads((self.dir / "risk.json").read_text())["pass"], 1)

    def test_sitout_file_blocks(self):
        (self.dir / "sitout.json").write_text(json.dumps({"date": TODAY}))
        self.assertEqual(self.main(), 1)

    def test_lock_file_blocks(self):
        (self.dir / "lock.json").write_text(json.dumps({"date": TODAY, "locked": True, "why": "2 losing trades"}))
        self.assertEqual(self.main(), 1)
        res = json.loads((self.dir / "risk.json").read_text())
        self.assertIn("lock: 2 losing trades", " ".join(res["results"][0]["reasons"]))


if __name__ == "__main__":
    unittest.main()
