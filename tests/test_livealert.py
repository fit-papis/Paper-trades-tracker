"""Live breakout alerts: crossing, fade, GO on the bar close, chase, lockout; and the stream decoder."""

import base64
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import livealert as la  # noqa: E402
from tracker import livestream  # noqa: E402

LV = la.Levels("NVDA", 150.0, 149.0, 1.0)
T0 = 1_796_000_400  # a 5-min boundary (divisible by 300)


def run(ticks, lv=LV, window=True, locked=""):
    st, out = la.fresh_state(), []
    for sec, px in ticks:
        st, alerts = la.on_tick(st, lv, px, T0 + sec, window, locked)
        out += alerts
    return st, [a.kind for a in out]


class AlertTests(unittest.TestCase):
    def test_cross_then_close_above_gives_crossing_then_go(self):
        _, kinds = run([(10, 149.9), (60, 150.2), (299, 150.4), (301, 150.5)])
        self.assertEqual(kinds, ["CROSSING", "GO"])

    def test_go_is_loud_and_has_the_chase_limit(self):
        st, out = la.fresh_state(), []
        for sec, px in [(60, 150.2), (299, 150.4), (301, 150.5)]:
            st, a = la.on_tick(st, LV, px, T0 + sec, True)
            out += a
        go = out[-1]
        self.assertTrue(go.loud)
        self.assertIn("151.90", go.body)  # 150.40 x 1.01

    def test_fade_before_the_close(self):
        _, kinds = run([(60, 150.2), (120, 149.8), (301, 149.7)])
        self.assertEqual(kinds, ["CROSSING", "FADED"])

    def test_one_cent_wiggle_is_not_a_fade(self):
        _, kinds = run([(60, 150.2), (120, 149.99)])
        self.assertEqual(kinds, ["CROSSING"])

    def test_close_under_vwap_is_not_a_go(self):
        lv = la.Levels("NVDA", 150.0, 151.0, 1.0)
        _, kinds = run([(60, 150.2), (299, 150.3), (301, 150.3)], lv=lv)
        self.assertEqual(kinds, ["CROSSING"])

    def test_chase_after_go(self):
        _, kinds = run([(60, 150.2), (299, 150.4), (301, 150.5), (400, 152.0), (500, 153.0)])
        self.assertEqual(kinds, ["CROSSING", "GO", "CHASE"])

    def test_nothing_outside_the_entry_window(self):
        _, kinds = run([(60, 150.2), (299, 150.4), (301, 150.5)], window=False)
        self.assertEqual(kinds, [])

    def test_locked_day_says_locked_instead_of_go(self):
        _, kinds = run([(60, 150.2), (299, 150.4), (301, 150.5)], locked="2 losing trades today")
        self.assertEqual(kinds, ["CROSSING", "LOCKED"])

    def test_quiet_stock_closes_on_the_clock(self):
        st, _ = la.on_tick(la.fresh_state(), LV, 150.3, T0 + 100, True)
        st, alerts = la.on_clock(st, LV, T0 + 302, True)
        self.assertEqual([a.kind for a in alerts], ["GO"])

    def test_board_breakout_already_alerted_does_not_go_again(self):
        st = la.already_broke_out({"signal": "BUY", "levels": {"chase_limit": 151.5}})
        st, alerts = la.on_tick(st, LV, 150.4, T0 + 60, True)
        st, alerts2 = la.on_tick(st, LV, 150.5, T0 + 301, True)
        self.assertEqual(alerts + alerts2, [])

    def test_levels_from_signal_skips_held_and_missing(self):
        self.assertIsNone(la.levels_from_signal({"symbol": "A", "watch_level": 10, "held": True}, 1.0))
        self.assertIsNone(la.levels_from_signal({"symbol": "A", "signal": "WAIT"}, 1.0))
        self.assertIsNone(la.levels_from_signal({"symbol": "A", "signal": "NO DATA", "watch_level": 10}, 1.0))
        lv = la.levels_from_signal({"symbol": "A", "signal": "WAIT", "watch_level": 10, "vwap": 9.5}, 1.0)
        self.assertEqual((lv.level, lv.vwap), (10.0, 9.5))



PLV = la.Levels("NVDA", 152.0, 149.0, 1.0, put_level=148.0)


def run_put(ticks, lv=PLV, window=True):
    st, out = la.put_state(), []
    for sec, px in ticks:
        st, alerts = la.on_put_tick(st, lv, px, T0 + sec, window)
        out += alerts
    return st, [a.kind for a in out]


class PutAlertTests(unittest.TestCase):
    def test_break_under_the_low_then_close_under_gives_putcross_then_putgo(self):
        _, kinds = run_put([(10, 148.2), (60, 147.8), (299, 147.6), (301, 147.5)])
        self.assertEqual(kinds, ["PUTCROSS", "PUTGO"])

    def test_close_back_over_the_low_is_no_put(self):
        _, kinds = run_put([(60, 147.8), (299, 148.3), (301, 148.4)])
        self.assertEqual(kinds, ["PUTCROSS"])

    def test_close_over_vwap_is_no_put(self):
        lv = la.Levels("NVDA", 152.0, 147.0, 1.0, put_level=148.0)
        _, kinds = run_put([(60, 147.8), (299, 147.6), (301, 147.5)], lv=lv)
        self.assertEqual(kinds, ["PUTCROSS"])

    def test_putgo_is_loud_and_only_once(self):
        _, kinds = run_put([(60, 147.8), (299, 147.6), (301, 147.5), (599, 147.0), (601, 146.9)])
        self.assertEqual(kinds, ["PUTCROSS", "PUTGO"])

    def test_nothing_outside_the_window(self):
        _, kinds = run_put([(60, 147.8), (299, 147.6), (301, 147.5)], window=False)
        self.assertEqual(kinds, [])

    def test_board_already_avoid_does_not_alert_again(self):
        st = la.put_state({"signal": "AVOID"})
        st, a = la.on_put_tick(st, PLV, 147.0, T0 + 60, True)
        st, b = la.on_put_tick(st, PLV, 146.9, T0 + 301, True)
        self.assertEqual(a + b, [])

    def test_avoid_tiles_are_still_watched_for_puts(self):
        lv = la.levels_from_signal({"symbol": "A", "signal": "AVOID", "watch_level": 10, "range": {"low": 9, "mid": 9.5}}, 1.0)
        self.assertEqual(lv.put_level, 9.0)

class SellAlertTests(unittest.TestCase):
    EX = la.Exit("TSLA", 380.0, 400.0)

    def test_stop_hit_sells_once_and_loud(self):
        st, a1 = la.on_exit_tick({}, self.EX, 385.0)
        st, a2 = la.on_exit_tick(st, self.EX, 379.9)
        st, a3 = la.on_exit_tick(st, self.EX, 378.0)
        self.assertEqual([a.kind for a in a1 + a2 + a3], ["SELL"])
        self.assertTrue(a2[0].loud)
        self.assertIn("stop", a2[0].title)

    def test_target_reached(self):
        _, a = la.on_exit_tick({}, self.EX, 400.5)
        self.assertIn("target", a[0].title)

    def test_flat_by_time(self):
        st, a = la.on_flat_time({}, self.EX, 15 * 60 + 54, 15 * 60 + 55)
        self.assertEqual(a, [])
        st, a = la.on_flat_time(st, self.EX, 15 * 60 + 55, 15 * 60 + 55)
        self.assertEqual([x.kind for x in a], ["SELL"])

    def test_board_already_showing_sell_does_not_repeat(self):
        st = la.exit_state({"signal": "SELL"})
        self.assertEqual(la.on_exit_tick(st, self.EX, 370.0)[1], [])

    def test_only_held_stocks_get_exits(self):
        self.assertIsNone(la.exit_from_signal({"symbol": "A", "held": False}))
        ex = la.exit_from_signal({"symbol": "A", "held": True, "levels": {"stop": 9, "target": 12}})
        self.assertEqual((ex.stop, ex.target), (9, 12))


def pb_varint(n):
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


class DecodeTests(unittest.TestCase):
    def test_decodes_symbol_price_and_time(self):
        ms = 1_796_010_516_000
        msg = (b"\x0a" + pb_varint(4) + b"NVDA" + b"\x15" + struct.pack("<f", 150.25)
               + b"\x18" + pb_varint(ms << 1))
        d = livestream.decode(base64.b64encode(msg).decode())
        self.assertEqual((d["symbol"], d["price"], d["epoch_s"]), ("NVDA", 150.25, 1_796_010_516.0))

    def test_garbage_is_none(self):
        self.assertIsNone(livestream.decode("not base64!!"))
        self.assertIsNone(livestream.decode(base64.b64encode(b"\x15\x00").decode()))


if __name__ == "__main__":
    unittest.main()
