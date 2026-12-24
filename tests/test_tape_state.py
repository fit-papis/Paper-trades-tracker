"""Tape state, Prime pauses, VIX tiers, the index list and the lean cooldown."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import enginescore, playspage, playstats, tape  # noqa: E402


def ch(m, lean):
    return {"m": m, "lean": lean}


class TapeTests(unittest.TestCase):
    def test_chop_on_two_flips_in_30_minutes_or_three_in_the_session(self):
        steady = [ch(600, "calls")]
        self.assertEqual(tape.state(steady, 700)["state"], "normal")
        two = [ch(600, "calls"), ch(640, "neither"), ch(660, "puts")]
        self.assertEqual(tape.state(two, 665)["state"], "chop")
        self.assertEqual(tape.state(two, 720)["state"], "normal")            # both flips are older than 30 min
        three = [ch(600, "calls"), ch(650, "neither"), ch(720, "calls"), ch(800, "puts")]
        self.assertEqual(tape.state(three, 900)["state"], "chop")
        self.assertEqual(tape.state(steady, 700, "news window: CPI")["state"], "macro_window")
        self.assertEqual(tape.flips(three, 700), [650])                    # only flips up to now

    def test_prime_pause_reasons(self):
        self.assertEqual(tape.prime_pause({"state": "chop"}, 15), "Chop")
        self.assertEqual(tape.prime_pause({"state": "macro_window"}, 15), "Macro window")
        self.assertEqual(tape.prime_pause({"state": "normal"}, 26), "Extreme vol")
        self.assertIsNone(tape.prime_pause(None, 18))

    def test_vix_tiers_and_index_list(self):
        self.assertEqual([tape.vix_tier(v) for v in (12, 13, 19.9, 22, 25)], ["quiet", "normal", "normal", "elevated", "volatile"])
        self.assertTrue(tape.is_index("spxw"))
        self.assertFalse(tape.is_index("NVDA"))


class CooldownTests(unittest.TestCase):
    def test_straight_reversal_stands_aside_for_one_bar(self):
        seq = [{"lean": x, "weight": "full", "posture": "lean", "rule_id": "R1", "rule": ""} for x in
               ("calls", "puts", "puts", "neither", "calls")]
        out = [x["lean"] for x in tape.cooled(seq)]
        self.assertEqual(out, ["calls", "neither", "puts", "neither", "calls"])
        self.assertEqual(tape.cooled(seq)[1]["rule"], tape.COOLDOWN_RULE)
        self.assertEqual(seq[1]["lean"], "puts")                             # the input is not changed

    def test_engine_is_on_the_scorecard(self):
        out = enginescore.report({}, [], [])
        self.assertIn("lean_cooldown", [e["engine"] for e in out["engines"]])


class PausedCutTests(unittest.TestCase):
    def test_only_plays_that_passed_every_check_count_as_paused_prime(self):
        cut = playstats.CUTS
        passed = {"kind": "call", "symbol": "TSLA", "prime": False, "prime_paused": "Chop", "prime_checks": {"a": True, "b": True}}
        failed = {**passed, "prime_checks": {"a": True, "b": False}}
        self.assertTrue(cut["Prime paused"](passed))
        self.assertFalse(cut["Not Prime"](passed))
        self.assertFalse(cut["Prime paused"](failed))
        self.assertTrue(cut["Not Prime"](failed))


class LeanNowTests(unittest.TestCase):
    def test_note_only_when_it_changed(self):
        self.assertIsNone(playspage.lean_since("call", "calls", "calls", "10:30"))
        n = playspage.lean_since("call", "calls", "puts", "11:05")
        self.assertEqual((n["now"], n["tone"]), ("against", "bad"))
        self.assertIn("puts since 11:05", n["text"])
        self.assertEqual(playspage.lean_since("put", "mixed", "puts", "11:05")["now"], "with")


if __name__ == "__main__":
    unittest.main()
