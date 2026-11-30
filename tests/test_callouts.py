"""Reading an account's daily level shorthand, and where price sits against it."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import callouts  # noqa: E402

UNIVERSE = {"SNDK", "LITE", "MRVL", "MU", "PLTR", "AAPL", "COIN", "ARM", "AMD", "INTC", "AMAT", "NET", "CRWD", "STX"}


def one(line, price=None):
    calls = callouts.parse(line, UNIVERSE)["calls"]
    return callouts.finish(calls[0], price) if calls else None


class ParseTests(unittest.TestCase):
    def test_over_target_under(self):
        c = one("smartertrader: coin 143 151 under 129", 138)
        self.assertEqual((c["above"], c["up_targets"], c["below"], c["down_targets"]), (143, [151], 129, []))

    def test_under_is_target_and_stretch_after_if(self):
        c = one("amd earnings today no idea what real amd 509 532 under 452 is 391 they goon make 2 bucks x 4 is 8 x 30 pe is 240 if rils 581 poss", 467)
        self.assertEqual((c["above"], c["up_targets"], c["below"], c["down_targets"], c["stretch"]), (509, [532], 452, [391], 581))

    def test_up_and_down_words(self):
        c = one("mu 891 up 832 doens", 834)
        self.assertEqual((c["above"], c["below"]), (891, 832))

    def test_both_under_price_is_downside(self):
        c = one("pltr 151 132", 178)
        self.assertEqual((c["above"], c["below"], c["down_targets"]), (None, 151, [132]))

    def test_no_price_reads_first_number_as_over(self):
        c = one("pltr 151 132")
        self.assertEqual((c["above"], c["below"]), (151, 132))

    def test_typo_alias_and_filler_words(self):
        c = one("snkd nees 1200 to be good then 1332 under 1000 is 932", 1075)
        self.assertEqual(c["symbol"], "SNDK")
        self.assertEqual((c["above"], c["up_targets"], c["below"], c["down_targets"]), (1200, [1332], 1000, [932]))

    def test_condition_on_another_ticker(self):
        c = one("stx 652 BUT ONLY works if sndk up 100", 594)
        self.assertEqual(c["above"], 652)
        self.assertEqual(c["condition"], {"symbol": "SNDK", "dir": "up", "dollars": 100.0})

    def test_option_strike_and_premium(self):
        c = one("net love 300 at under 2", 265)
        self.assertEqual(c["option"], {"strike": 300.0, "max_premium": 2.0})
        self.assertIsNone(c["above"])

    def test_ratios_far_from_price_are_dropped(self):
        c = one("lite is 4.5 x mrvl price know this can use 3.5 fro a move", 684)
        self.assertIsNone(c["above"])
        self.assertEqual(c["dropped"], [4.5])

    def test_notes_and_mentions(self):
        r = callouts.parse("smartertrader: election today\nsnkd 1200\nrelax lets see how snkd does in 1st 15 min", UNIVERSE)
        self.assertEqual([n["mentions"] for n in r["notes"]], [[], ["SNDK"]])

    def test_empty_and_too_long(self):
        with self.assertRaises(ValueError):
            callouts.parse("  ", UNIVERSE)
        with self.assertRaises(ValueError):
            callouts.parse("x" * (callouts.MAX_TEXT + 1), UNIVERSE)


class StatusTests(unittest.TestCase):
    COIN = {"above": 143, "up_targets": [151], "below": 129, "down_targets": []}

    def test_states(self):
        self.assertEqual(callouts.status(self.COIN, 145)["state"], "OVER")
        self.assertIn("past their 151", callouts.status(self.COIN, 152)["text"])
        self.assertEqual(callouts.status(self.COIN, 128)["state"], "UNDER")
        self.assertEqual(callouts.status(self.COIN, 138)["state"], "BETWEEN")
        self.assertEqual(callouts.status(self.COIN, None)["state"], "NO PRICE")

    def test_condition_gates_the_over(self):
        stx = {"above": 652, "up_targets": [], "below": None, "down_targets": [],
               "condition": {"symbol": "SNDK", "dir": "up", "dollars": 100.0}}
        self.assertFalse(callouts.condition_met(stx["condition"], {"SNDK": 40}))
        self.assertTrue(callouts.condition_met(stx["condition"], {"SNDK": 120}))
        self.assertIsNone(callouts.condition_met(stx["condition"], {}))
        self.assertFalse(callouts.status(stx, 660, False)["on"])
        self.assertTrue(callouts.status(stx, 660, True)["on"])


class StoreTests(unittest.TestCase):
    def test_add_then_replace_and_keep_days(self):
        a = {"symbol": "COIN", "above": 143}
        doc = callouts.with_day(None, "2026-11-03", "@example_trader", [a], [{"text": "election today", "mentions": []}], False)
        doc2 = callouts.with_day(doc, "2026-11-03", "@example_trader", [{"symbol": "MU", "above": 891}], [], False)
        self.assertEqual([c["symbol"] for c in doc2["days"]["2026-11-03"]["calls"]], ["COIN", "MU"])
        self.assertEqual(len(doc2["days"]["2026-11-03"]["notes"]), 1)
        doc3 = callouts.with_day(doc2, "2026-11-03", "@example_trader", [{"symbol": "MU", "above": 900}], [], True)
        self.assertEqual(doc3["days"]["2026-11-03"]["calls"], [{"symbol": "MU", "above": 900}])
        self.assertEqual(len(doc["days"]["2026-11-03"]["calls"]), 1)  # the old doc wasn't changed
        many = None
        for d in range(1, 70):
            many = callouts.with_day(many, "2026-%02d-%02d" % (1 + d // 28, 1 + d % 28), "@x", [], [], False, keep_days=60)
        self.assertEqual(len(many["days"]), 60)


if __name__ == "__main__":
    unittest.main()
