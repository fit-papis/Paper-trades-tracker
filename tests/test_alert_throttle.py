"""Desk alerts: switches, the 15-minute throttle, sent-once keys, held steps, key levels, settings validation."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import deskalerts as da  # noqa: E402
from tracker.clock import NY  # noqa: E402


def at(hh, mm, day=23):
    return dt.datetime(2026, 12, day, hh, mm, tzinfo=NY)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "desk_alerts.json"
        self.p = mock.patch.object(da, "state_path", return_value=self.state)
        self.p.start()
        self.sent = []
        self.cfg = {"alert_held_up": True, "alert_key_level": True, "alert_release": False, "alert_earnings": False}
        self.held = [{"id": "h1", "symbol": "TSLA", "contract": "TSLA 400C", "entry": 2.0}]
        self.mark = 2.0
        self.card = {"spot": 735.0, "ladder": [{"key": "call_wall", "price": 735.5, "pct": 0.07}]}
        self.src = {"events": lambda: [], "board": lambda: [], "earnings": lambda: [], "held": lambda: self.held,
                    "mark": lambda rec: self.mark, "market_open": lambda now: True,
                    "levels": lambda sym, now: self.card if sym == "SPY" else None, "lean": lambda now: {}}

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def checker(self):
        return da.Checker(lambda: self.cfg, self.sent.extend, self.src)


class ThrottleTests(Base):
    def test_action_alerts_are_never_throttled(self):
        last = {"NVDA|SELL": 1000.0, "NVDA|PLAY": 1000.0}
        self.assertFalse(da.throttled(last, "NVDA", "SELL", 1001.0))
        self.assertTrue(da.throttled(last, "NVDA", "PLAY", 1000.0 + 14 * 60))
        self.assertFalse(da.throttled(last, "NVDA", "PLAY", 1000.0 + 15 * 60))

    def test_held_steps_fire_once_each_and_survive_a_restart(self):
        self.mark = 2.7                                            # +35%
        a = self.checker().run_once(at(10, 0))
        self.assertEqual([x.kind for x in a], ["HELD_UP", "KEY_LEVEL"])
        self.assertIn("+30%", a[0].body)
        self.assertEqual(self.checker().run_once(at(10, 1)), [])   # a new checker (restart) reads the sent keys
        self.mark = 4.1                                            # +105%: the next step, after the throttle
        self.assertEqual(self.checker().run_once(at(10, 5)), [])
        b = self.checker().run_once(at(10, 20))
        self.assertEqual([x.title for x in b], ["TSLA 400C up 100% from entry"])

    def test_a_jump_sends_only_the_top_step_and_never_a_lower_one_later(self):
        self.cfg = {"alert_held_up": True, "alert_key_level": False}
        self.mark = 4.1                                            # +105% at once
        self.assertEqual([x.title for x in self.checker().run_once(at(10, 0))], ["TSLA 400C up 100% from entry"])
        for m in (20, 40, 59):
            self.assertEqual(self.checker().run_once(at(10, m)), [])

    def test_a_level_alerts_again_the_next_day(self):
        self.cfg = {"alert_held_up": False, "alert_key_level": True}
        for day in (21, 22, 23):
            self.assertEqual(len(self.checker().run_once(at(10, 0, day))), 1, day)

    def test_nothing_is_marked_sent_when_sending_fails(self):
        self.mark = 2.7
        c = da.Checker(lambda: self.cfg, mock.Mock(side_effect=OSError("no banner")), self.src)
        with self.assertRaises(OSError):
            c.run_once(at(10, 0))
        self.assertFalse(self.state.exists())

    def test_switch_off_sends_nothing(self):
        self.cfg = {"alert_held_up": False, "alert_key_level": False}
        self.mark = 9.0
        self.assertEqual(self.checker().run_once(at(10, 0)), [])
        self.assertFalse(self.state.exists())

    def test_closed_market_skips_held_and_levels(self):
        self.src["market_open"] = lambda now: False
        self.mark = 9.0
        self.assertEqual(self.checker().run_once(at(18, 0)), [])

    def test_a_failing_source_does_not_stop_the_others(self):
        self.src["levels"] = mock.Mock(side_effect=RuntimeError("boom"))
        self.mark = 2.7
        self.assertEqual([x.kind for x in self.checker().run_once(at(10, 0))], ["HELD_UP"])

    def test_lean_flip_needs_a_change(self):
        self.cfg = {"alert_lean_flip": True, "alert_held_up": False, "alert_key_level": False}
        lean = {"live": True, "now": {"lean": "calls", "time": "10:05"}}
        self.src["lean"] = lambda now: lean
        c = self.checker()
        self.assertEqual(c.run_once(at(10, 6)), [])
        lean = {"live": True, "now": {"lean": "neither", "time": "10:40"}}
        out = c.run_once(at(10, 41))
        lean = {"live": True, "now": {"lean": "calls", "time": "10:05"}}
        self.assertEqual(c.run_once(dt.datetime(2026, 12, 24, 10, 6, tzinfo=NY)), [])   # a new day starts fresh
        self.assertEqual(out[0].title, "Market lean now neither")
        self.assertIn("delayed", out[0].body)


class SettingsTests(unittest.TestCase):
    def test_defaults_keep_old_behaviour_and_bad_values_fall_back(self):
        s = da.settings({"alert_lead_hours": 7, "plays_notify": "yes"})
        self.assertEqual((s["alert_lead_hours"], s["plays_notify"], s["alert_key_level"]), (4, True, False))

    def test_validate_refuses_unknown_keys_and_bad_types(self):
        for bad in ({"rm": True}, {"alert_lead_hours": 2}, {"alert_lead_hours": True}, {"alert_release": 1}, []):
            with self.assertRaises(ValueError):
                da.validate(bad)

    def test_save_keeps_other_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tracker.json"
            path.write_text(json.dumps({"flat_by": "15:55", "alert_release": True}))
            out = da.save_settings({"alert_release": False, "alert_lead_hours": 12}, path)
            saved = json.loads(path.read_text())
            self.assertEqual((saved["flat_by"], saved["alert_release"], saved["alert_lead_hours"]), ("15:55", False, 12))
            self.assertFalse(out["alert_release"])

    def test_test_sound_uses_the_fixed_sound(self):
        play = mock.Mock()
        self.assertTrue(da.test_sound(play)["ok"])
        play.assert_called_once_with(da.TEST_SOUND, 1)


if __name__ == "__main__":
    unittest.main()
