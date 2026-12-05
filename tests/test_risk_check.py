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


class LimitTests(unittest.TestCase):
    """The day-trade limits on an entry (H4: these had no tests)."""

    def test_loss_at_the_stop_over_the_per_trade_cap_blocks(self):
        res = run([buy(qty="60")])                       # 60 x $1 = $60 > $50
        self.assertIn("loss: 60 shares x 1.00 risk a share = $60", reasons(res))

    def test_option_loss_is_x100_against_the_option_cap(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "2", "type": "limit", "time_in_force": "day",
             "limit_price": "5.00", "plan": {"entry": 5.0, "stop": 3.5, "target": 9.0}}
        res = run([o])                                   # 2 x 1.50 x 100 = $300 > $200
        r = res["results"][0]
        self.assertEqual(r["max_loss"], 300.0)
        self.assertIn("over your $200 max loss per trade", reasons(res))

    def test_option_order_value_is_x100_against_the_option_max(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "3", "type": "limit", "time_in_force": "day",
             "limit_price": "4.00", "plan": {"entry": 4.0, "stop": 3.8, "target": 4.5}}
        res = run([o])                                   # 3 x 4.00 x 100 = $1,200 > $1,000
        self.assertIn("size: $1,200 is over your $1,000 max for an option trade", reasons(res))

    def test_options_off_blocks_any_option(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "1", "type": "limit", "time_in_force": "day",
             "limit_price": "1.00", "plan": {"entry": 1.0, "stop": 0.9, "target": 1.2}}
        res = run([o], cfg={**CFG, "allow_options": False})
        self.assertIn("options are off", reasons(res))

    def test_option_market_entry_blocks(self):
        o = {"symbol": OPTION, "side": "buy", "qty": "1", "type": "market", "time_in_force": "day",
             "plan": {"entry": 1.0, "stop": 0.9, "target": 1.2}}
        self.assertIn("use a limit order", reasons(run([o])))

    def test_daily_loss_counts_entries_placed_today(self):
        placed = {"orders": [{"status": "placed", "date": TODAY, "symbol": "AMD", "side": "buy", "kind": "entry",
                              "max_loss": 45}] * 1}
        cfg = {**CFG, "max_daily_loss_usd": 50}
        res = run([buy()], cfg=cfg, state=placed)        # $45 + $10 > $50
        self.assertIn("daily loss: $45 already at risk today plus $10", reasons(res))

    def test_daily_loss_adds_up_across_a_batch(self):
        cfg = {**CFG, "max_daily_loss_usd": 15}
        res = run([buy("AAPL"), buy("MSFT")], cfg=cfg)
        self.assertEqual([r["verdict"] for r in res["results"]], ["PASS", "BLOCK"])
        self.assertIn("daily loss", reasons(res, 1))

    def test_trades_a_day_limit_blocks_the_next_entry(self):
        placed = {"orders": [{"status": "placed", "date": TODAY, "symbol": s, "side": "buy", "kind": "entry",
                              "max_loss": 1} for s in ("A", "B", "C")]}
        self.assertIn("trades: 3 entries placed today", reasons(run([buy()], state=placed)))

    def test_entries_placed_on_other_days_do_not_count(self):
        placed = {"orders": [{"status": "placed", "date": "2026-11-27", "symbol": s, "side": "buy", "kind": "entry",
                              "max_loss": 100} for s in ("A", "B", "C")]}
        self.assertEqual(run([buy()], state=placed)["results"][0]["verdict"], "PASS")

    def test_window_blocks_before_the_first_entry_time(self):
        res = run([buy()], now=check.parse_now("2026-11-30 09:35"))
        self.assertIn("window: no new entries before 09:45", reasons(res))

    def test_window_blocks_on_a_weekend_and_a_holiday(self):
        self.assertIn("weekend", reasons(run([buy()], now=check.parse_now("2026-11-28 10:30"))))
        self.assertIn("Thanksgiving", reasons(run([buy()], now=check.parse_now("2026-11-26 10:30"))))

    def test_window_blocks_after_the_last_entry_time(self):
        res = run([buy()], now=check.parse_now("2026-11-30 15:45"))
        self.assertIn("window: no new entries after 15:30", reasons(res))

    def test_no_stop_blocks_while_a_stop_is_required(self):
        o = buy()
        o["plan"] = {"entry": 100.0, "target": 102.0}
        self.assertIn("stop: no stop", reasons(run([o])))

    def test_reward_risk_under_the_minimum_blocks(self):
        self.assertIn("reward:risk: 0.50", reasons(run([buy(target=100.5)])))

    def test_blocked_ticker_and_max_order(self):
        self.assertIn("blocked: GME", reasons(run([buy("GME")], cfg={**CFG, "blocked": ["gme"]})))
        self.assertIn("size: $5,000 is over your $4,000 max order",
                      reasons(run([buy(qty="50", stop=99.9, target=101)])))

    def test_fingerprint_changes_when_any_sent_field_changes(self):
        base = buy()
        self.assertEqual(check.fingerprint(base), check.fingerprint(dict(base, why="notes are not sent")))
        for k, v in (("qty", "11"), ("limit_price", "100.01"), ("symbol", "MSFT"), ("side", "sell")):
            self.assertNotEqual(check.fingerprint(base), check.fingerprint(dict(base, **{k: v})), k)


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


class AccountLabelTests(unittest.TestCase):
    def test_report_says_paper_comes_from_the_config_and_is_not_verified(self):
        out = check.report(run([buy()]))
        self.assertIn("paper per your config, not verified with the broker", out)
        self.assertFalse(run([buy()])["paper_verified"])


if __name__ == "__main__":
    unittest.main()
