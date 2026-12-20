"""Calls and puts: the model, which contract, and what it's worth at your stop and target."""

import datetime as dt
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import options  # noqa: E402

NY = options.NY
NOW = dt.datetime(2026, 10, 27, 10, 30, tzinfo=NY)
FRI = dt.date(2026, 10, 30)
CFG = {"allow_options": True, "max_loss_per_trade_usd": 100, "max_order_usd": 1500, "flat_by": "15:55",
       "no_entries_before": "10:00", "no_entries_after": "15:30"}


def stamp(day):
    return int(dt.datetime.combine(day, dt.time(0), dt.timezone.utc).timestamp())


def contract(strike, kind="call", s=100.0, iv=0.4, exp=FRI, spread=0.04, oi=500):
    t = options.years_left(exp, NOW)
    mid = options.price(s, strike, t, iv, kind)
    return {"contractSymbol": "X%s%s" % (kind[0].upper(), strike), "strike": strike, "bid": round(mid - spread / 2, 2),
            "ask": round(mid + spread / 2, 2), "lastPrice": round(mid, 2), "openInterest": oi, "volume": 50,
            "impliedVolatility": iv}


def chain(kind="call", exp=FRI):
    return {"expiry": stamp(exp), "quote": {"regularMarketPrice": 100.0},
            "calls": [contract(k, "call", exp=exp) for k in range(90, 111)],
            "puts": [contract(k, "put", exp=exp) for k in range(90, 111)]}


SIG_BUY = {"symbol": "XYZ", "price": 100.0, "signal": "BUY", "range": {"high": 99.5, "low": 97.0, "mid": 98.25},
           "levels": {"trigger": 100.0, "stop": 98.25, "target": 103.5}}
SIG_AVOID = {"symbol": "XYZ", "price": 96.0, "signal": "AVOID", "range": {"high": 99.5, "low": 97.0, "mid": 98.25}, "levels": {}}


class ModelTests(unittest.TestCase):
    def test_call_above_its_floor_and_deep_put_keeps_intrinsic(self):
        t = 0.1
        c = options.price(100, 105, t, 0.3, "call")
        self.assertGreater(c, 100 - 105 * math.exp(-options.RATE * t))
        self.assertGreaterEqual(options.price(16.39, 30, 1.14, 0.05, "put"), 30 - 16.39 - 1e-9)

    def test_deep_in_the_money_put_has_delta_near_minus_one(self):
        t = 1.14
        iv = options.implied_vol(13.65, 16.39, 30, t, "put")
        self.assertLess(options.delta(16.39, 30, t, iv, "put"), -0.9)

    def test_implied_vol_round_trip(self):
        prem = options.price(100, 102, 0.05, 0.55, "call")
        self.assertAlmostEqual(options.implied_vol(prem, 100, 102, 0.05, "call"), 0.55, places=4)
        self.assertIsNone(options.implied_vol(1.0, 110, 100, 0.05, "call"))  # below intrinsic

    def test_deltas_have_the_right_sign(self):
        self.assertGreater(options.delta(100, 100, 0.05, 0.4, "call"), 0.4)
        self.assertLess(options.delta(100, 100, 0.05, 0.4, "put"), -0.4)


class ExpiryTests(unittest.TestCase):
    STAMPS = [stamp(d) for d in (dt.date(2026, 10, 27), FRI, dt.date(2026, 11, 6), dt.date(2027, 6, 18),
                                 dt.date(2027, 12, 17), dt.date(2028, 1, 21))]

    def test_weekly_skips_same_day_expiry(self):
        self.assertEqual(options.expiry_date(options.pick_expiry(self.STAMPS, NOW.date(), "weekly")), FRI)

    def test_weekly_days_out_picks_the_first_far_enough(self):
        pick = lambda n: options.expiry_date(options.pick_expiry(self.STAMPS, NOW.date(), "weekly", n))  # noqa: E731
        self.assertEqual(pick(0), FRI)
        self.assertEqual(pick(7), dt.date(2026, 11, 6))
        self.assertEqual(pick(3) >= NOW.date() + dt.timedelta(days=3), True)

    def test_leaps_is_first_a_year_out(self):
        self.assertEqual(options.expiry_date(options.pick_expiry(self.STAMPS, NOW.date(), "leaps")), dt.date(2027, 12, 17))


class LevelTests(unittest.TestCase):
    def test_calls_use_the_plan_then_the_breakout(self):
        plan = {"symbol": "XYZ", "entry": 100.1, "stop": 98.0, "target": 104.3}
        self.assertEqual(options.stock_levels("call", SIG_BUY, plan)["stop"], 98.0)
        lv = options.stock_levels("call", SIG_BUY, None)
        self.assertEqual((lv["stop"], lv["target"], lv["setup"]), (98.25, 103.5, True))

    def test_puts_mirror_the_breakdown(self):
        lv = options.stock_levels("put", SIG_AVOID, None)
        self.assertEqual((lv["stop"], lv["target"], lv["setup"]), (98.25, 91.5, True))
        self.assertIsNone(options.stock_levels("put", SIG_BUY, None)["stop"])


class CardTests(unittest.TestCase):
    def test_weekly_call_go_with_sized_contracts(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, CFG, NOW, True)
        self.assertEqual((c["verdict"], c["expiry"], c["dte"]), ("GO", "2026-10-30", 3))
        best = c["contracts"][c["pick"]]
        self.assertAlmostEqual(abs(best["delta"]), 0.6, delta=0.08)
        self.assertGreater(best["at_target"], best["premium"])
        self.assertLess(best["at_stop"], best["premium"])
        self.assertGreaterEqual(best["qty"], 1)
        self.assertLessEqual(best["qty"] * best["loss_each"], CFG["max_loss_per_trade_usd"])
        self.assertLess(best["theta_day"], 0)

    def test_put_on_breakdown_gains_when_stock_falls(self):
        c = options.card("XYZ", "put", "weekly", chain(), SIG_AVOID, None, CFG, NOW, True)
        best = c["contracts"][c["pick"]]
        self.assertLess(best["delta"], 0)
        self.assertGreater(best["at_target"], best["premium"])

    def test_rules_block_with_plain_reasons(self):
        cfg = {**CFG, "allow_options": False, "max_loss_per_trade_usd": 20}
        c = options.card("XYZ", "call", "weekly", chain(), {**SIG_BUY, "signal": "WAIT"}, None, cfg, NOW, False)
        self.assertEqual(c["verdict"], "DON'T PLACE")
        text = " | ".join(c["reasons"])
        for bit in ("allow_options", "No breakout", "entry window", "max loss"):
            self.assertIn(bit, text)

    def test_wide_spread_and_thin_open_interest_are_flagged(self):
        ch = chain()
        ch["calls"] = [contract(k, spread=1.5, oi=10) for k in range(90, 111)]
        best = options.card("XYZ", "call", "weekly", ch, SIG_BUY, None, CFG, NOW, True)["contracts"][0]
        self.assertTrue(any("spread" in i for i in best["issues"]))
        self.assertTrue(any("open contracts" in i for i in best["issues"]))

    def test_earnings_before_expiry_warns(self):
        q = {"earningsTimestamp": int(dt.datetime(2026, 10, 29, 16, 30, tzinfo=NY).timestamp())}
        self.assertIn("before this expires", options.earnings_warning(q, NOW, FRI))
        self.assertIsNone(options.earnings_warning(q, NOW, dt.date(2026, 10, 28)))
        just_out = {"earningsTimestamp": int(dt.datetime(2026, 10, 26, 16, 40, tzinfo=NY).timestamp())}
        self.assertIn("IV crush", options.earnings_warning(just_out, NOW, FRI))
        self.assertIsNone(options.earnings_warning({}, NOW, FRI))

    def test_untraded_strikes_are_not_suggested(self):
        ch = chain()
        ch["calls"] = [contract(k, oi=0 if k == 98 else 500) for k in range(90, 111)]
        for r in ch["calls"]:
            r["volume"] = 0 if r["strike"] == 98 else 5
        picks = options.card("XYZ", "call", "weekly", ch, SIG_BUY, None, CFG, NOW, True)["contracts"]
        self.assertNotIn(98, [r["strike"] for r in picks])

    def test_leaps_price_more_and_decay_slower(self):
        far = dt.date(2028, 1, 21)
        c = options.card("XYZ", "call", "leaps", chain(exp=far), SIG_BUY, None, {**CFG, "max_order_usd": 10000}, NOW, True)
        best = c["contracts"][c["pick"]]
        self.assertGreater(best["premium"], 1000)
        self.assertGreater(best["theta_day"], -10)


class RewardRiskTests(unittest.TestCase):
    def test_contracts_under_the_minimum_reward_risk_are_flagged(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, {**CFG, "min_reward_risk": 50}, NOW, True)
        self.assertTrue(all(any("Reward:risk" in i for i in r["issues"]) for r in c["contracts"]))
        self.assertEqual(c["verdict"], "DON'T PLACE")


class OrderTests(unittest.TestCase):
    def test_order_for_the_suggested_contract(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, CFG, NOW, True)
        best = c["contracts"][c["pick"]]
        o = options.order(c)
        self.assertEqual((o["symbol"], o["side"], o["type"], o["position_intent"]), (best["contract"], "buy", "limit", "buy_to_open"))
        self.assertEqual(o["limit_price"], "%.2f" % best["limit"])
        self.assertLess(o["plan"]["stop"], o["plan"]["entry"])
        self.assertGreater(o["plan"]["target"], o["plan"]["entry"])
        self.assertEqual(o["plan"]["stock_stop"], 98.25)

    def test_order_refuses_what_the_rules_refuse(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, {**CFG, "max_loss_per_trade_usd": 1}, NOW, True)
        with self.assertRaises(ValueError):
            options.order(c)
        with self.assertRaises(ValueError):
            options.order(options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, CFG, NOW, True), "NOPE")

    def test_order_refuses_a_card_that_says_dont_place(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, CFG, NOW, True)
        locked = {**c, "verdict": "DON'T PLACE", "reasons": ["2 losing trades today (your limit is 2). Done for the day."]}
        with self.assertRaises(ValueError) as e:
            options.order(locked)
        self.assertIn("2 losing trades today", str(e.exception))

    def test_order_refuses_a_card_without_a_go(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, CFG, NOW, True)
        for verdict in ("NO DATA", None):
            with self.assertRaises(ValueError):
                options.order({**c, "verdict": verdict, "reasons": []})


if __name__ == "__main__":
    unittest.main()


PCT = {**CFG, "options_take_profit_pct": 25, "options_stop_loss_pct": 15, "max_option_order_usd": 1000,
       "max_loss_per_option_trade_usd": None}


class OptionPriceExitTests(unittest.TestCase):
    def test_exact_dollars_from_percent_off_the_limit(self):
        e = options.premium_exits(4.00, {"take_profit_pct": 25, "stop_pct": 15})
        self.assertEqual((e["stop_px"], e["target_px"]), (3.40, 5.00))
        self.assertEqual((e["loss_each"], e["gain_each"]), (60.0, 100.0))

    def test_penny_option_stop_stays_under_the_entry(self):
        e = options.premium_exits(0.05, {"take_profit_pct": 25, "stop_pct": 15})
        self.assertLess(e["stop_px"], 0.05)

    def test_no_dollar_loss_cap_and_sized_by_max_cost(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, PCT, NOW, True)
        self.assertEqual(c["verdict"], "GO")
        best = c["contracts"][c["pick"]]
        self.assertEqual(best["exit_mode"], "option")
        self.assertEqual(best["qty"], int(1000 // best["cost_each"]))
        self.assertLessEqual(best["qty"] * best["cost_each"], 1000)
        self.assertAlmostEqual(best["loss_each"], round((best["limit"] - best["stop_px"]) * 100, 2))

    def test_contract_over_max_cost_is_dont_place(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, {**PCT, "max_option_order_usd": 50}, NOW, True)
        self.assertEqual(c["verdict"], "DON'T PLACE")
        self.assertIn("max for an option trade", " ".join(c["reasons"]))

    def test_order_uses_option_stop_and_target(self):
        c = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, PCT, NOW, True)
        best = c["contracts"][c["pick"]]
        plan = options.order(c)["plan"]
        self.assertEqual((plan["stop"], plan["target"], plan["exit_mode"]), (best["stop_px"], best["target_px"], "option"))

    def test_without_percents_exits_follow_the_stock(self):
        best = options.card("XYZ", "call", "weekly", chain(), SIG_BUY, None, CFG, NOW, True)["contracts"][0]
        self.assertEqual(best["exit_mode"], "stock")


class EarningsBlockTests(unittest.TestCase):
    def _chain_with_earnings(self):
        ch = chain()
        ch["quote"] = {**ch["quote"], "earningsTimestamp": int(dt.datetime(2026, 10, 29, 16, 30, tzinfo=NY).timestamp())}
        return ch

    def test_earnings_before_expiry_blocks_by_default(self):
        c = options.card("XYZ", "call", "weekly", self._chain_with_earnings(), SIG_BUY, None, CFG, NOW, True)
        self.assertEqual(c["verdict"], "DON'T PLACE")
        self.assertIn("options_block_earnings", " ".join(c["reasons"]))

    def test_earnings_only_warns_when_switched_off(self):
        cfg = {**CFG, "options_block_earnings": False}
        c = options.card("XYZ", "call", "weekly", self._chain_with_earnings(), SIG_BUY, None, cfg, NOW, True)
        self.assertEqual(c["verdict"], "GO")
        self.assertTrue(c["warnings"])
