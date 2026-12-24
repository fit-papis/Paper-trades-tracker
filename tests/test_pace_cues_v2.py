"""The five loss-side pace cues on plays and held options, and their settings."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker import held, pacecues, plays  # noqa: E402
from tracker.clock import NY  # noqa: E402
from test_plays_close_cap import D, minutes, play  # noqa: E402

TH = pacecues.DEFAULTS


class RuleTests(unittest.TestCase):
    def tag(self, *a, **k):
        c = pacecues.loss_cue(*a, **k)
        return c and c["tag"]

    def test_each_rule(self):
        self.assertEqual(self.tag(-80, 0.2, True, 30, False, TH), "Post-peak collapse")
        self.assertEqual(self.tag(-60, 0.08, False, 30, True, TH), "Near zero")
        self.assertEqual(self.tag(-80, 0.2, False, 30, True, TH), "Deep drawdown")
        self.assertEqual(self.tag(-35, 0.65, False, 61, False, TH), "Play invalidated")
        self.assertIsNone(self.tag(-35, 0.65, False, 59, False, TH))          # not an hour yet
        self.assertIsNone(self.tag(-80, 0.2, False, 30, False, TH))           # same day, too early: no cue yet
        self.assertEqual(pacecues.stall_cue(-25, False, True, TH)["tag"], "Stall watch")
        self.assertIsNone(pacecues.stall_cue(-25, True, True, TH))

    def test_settings_fall_back_on_bad_values(self):
        th = pacecues.settings({"cue_invalidated_min": "45", "cue_deep_pct": 500, "cue_stall_pct": "x"})
        self.assertEqual((th["cue_invalidated_min"], th["cue_deep_pct"], th["cue_stall_pct"]), (45.0, 75.0, 20.0))


class PlayTests(unittest.TestCase):
    def test_play_that_sank_for_an_hour_is_invalidated(self):
        p = play(D, minutes(D, (9, 47), (11, 0), lambda k: 1.0 - 0.6 * k / 73))
        self.assertEqual(plays.momentum(plays.outcome(p))["tag"], "Play invalidated")

    def test_collapse_after_reaching_25(self):
        up = minutes(D, (9, 47), (10, 0), lambda k: 1.0 + 0.4 * k / 13)
        down = minutes(D, (10, 1), (11, 0), lambda k: 1.4 - 1.2 * k / 59)
        self.assertEqual(plays.momentum(plays.outcome(play(D, up + down)))["tag"], "Post-peak collapse")

    def test_swing_across_sessions(self):
        path = minutes(D, (9, 47), (15, 59), lambda k: 1.0 - 0.25 * k / 372)
        path += minutes("2026-12-24", (9, 30), (10, 0), lambda k: 0.75)
        o = plays.outcome(play(D, path, expiry="2027-01-08"), stop_pct=30)
        self.assertEqual(plays.momentum(o)["tag"], "Stall watch")
        # with the usual -15% stop the play is under its stop, and "Stopped" outranks the stall
        self.assertEqual(plays.momentum(plays.outcome(play(D, path, expiry="2027-01-08")))["tag"], "Stopped")


class HeldTests(unittest.TestCase):
    def test_held_uses_your_take_profit(self):
        opened = dt.datetime(2026, 12, 23, 9, 50, tzinfo=NY).isoformat()
        now = dt.datetime(2026, 12, 23, 11, 0, tzinfo=NY)
        self.assertEqual(held.pace(1.0, 0.6, 1.0, opened, now)["tag"], "Play invalidated")
        # up 28% earlier is not your +30%: a later fall to -80% is invalidated, not a post-peak collapse
        self.assertEqual(held.pace(1.0, 0.2, 1.28, opened, now)["tag"], "Play invalidated")
        self.assertEqual(held.pace(1.0, 0.2, 1.35, opened, now)["tag"], "Post-peak collapse")
        later = dt.datetime(2026, 12, 26, 11, 0, tzinfo=NY)
        self.assertEqual(held.pace(1.0, 0.08, 1.0, opened, later)["tag"], "Near zero")


if __name__ == "__main__":
    unittest.main()
