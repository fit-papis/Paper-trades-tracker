"""Unit tests for the tracker's own logic (the 11 skills have their own behaviour).

Run: python3 -m unittest discover -s tests     (or pytest, if installed)
"""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import clock, focus, follows, journal  # noqa: E402

CFG = {"budget": 2000, "max_position_pct": 75, "max_order_usd": 1500, "max_trades_per_day": 3,
       "no_entries_before": "10:00", "no_entries_after": "15:30", "flat_by": "15:55", "blocked": ["GME"]}


def trade(**kw):
    base = {"id": "x", "date": "2026-10-27", "symbol": "AAPL", "qty": 4, "entry": 100.0, "exit": 102.0,
            "stop": 99.0, "trigger": 100.0, "entry_time": "10:35"}
    return {**base, **kw}


class JournalTimingTests(unittest.TestCase):
    def test_parses_12_hour_and_iso_times(self):
        self.assertEqual(journal.parse_hhmm("10:35 AM"), 635)
        self.assertEqual(journal.parse_hhmm("3:55 PM"), 955)
        self.assertEqual(journal.parse_hhmm("12:05 PM"), 725)
        self.assertEqual(journal.parse_hhmm("2026-10-27T09:41:00-04:00"), 581)
        self.assertIsNone(journal.parse_hhmm("soon"))

    def test_first_15_minutes_land_in_open_pop_bucket(self):
        self.assertEqual(journal.bucket_of(journal.minutes_after_open("9:36")), "9:30-9:45 open pop/drop")
        self.assertEqual(journal.bucket_of(journal.minutes_after_open("10:05")), "10:00-10:30")
        self.assertEqual(journal.bucket_of(journal.minutes_after_open("9:00")), "pre-market")

    def test_r_multiple_pnl_and_chase(self):
        t = trade(entry=101.0, trigger=100.0, stop=100.0, exit=103.0)
        self.assertEqual(journal.r_multiple(t), 2.0)
        self.assertEqual(journal.pnl(t), 8.0)
        self.assertEqual(journal.chase_pct(t), 1.0)

    def test_r_is_none_without_a_valid_stop(self):
        self.assertIsNone(journal.r_multiple(trade(stop=None)))
        self.assertIsNone(journal.r_multiple(trade(stop=101.0)))

    def test_stop_slip_flags_exit_well_below_stop(self):
        self.assertTrue(journal.stop_slipped(trade(stop=99.0, exit=97.0)))
        self.assertFalse(journal.stop_slipped(trade(stop=99.0, exit=98.9)))

    def test_enrich_does_not_mutate_input(self):
        t = trade()
        before = dict(t)
        journal.enrich(t, "10:00")
        self.assertEqual(t, before)

    def test_stats_counts_early_entries_chases_and_days_over_limit(self):
        trades = [trade(id=str(i), entry_time="9:35", entry=101.0, exit=99.0) for i in range(4)]
        trades.append(trade(id="late", entry_time="10:40"))
        s = journal.stats(trades, CFG)
        self.assertEqual(s["overall"]["count"], 5)
        self.assertEqual(s["before_window"], 4)
        self.assertEqual(s["chased_trades"], 4)
        self.assertEqual(s["days_over_limit"], 1)
        early = s["by_bucket"][0]
        self.assertEqual(early["bucket"], "9:30-9:45 open pop/drop")
        self.assertEqual(early["win_rate"], 0.0)
        lines = journal.coaching(s, CFG)
        self.assertTrue(any("first 15 minutes" in line for line in lines))

    def test_coaching_with_no_trades(self):
        self.assertIn("No trades", journal.coaching(journal.stats([], CFG), CFG)[0])


class BrokerPairingTests(unittest.TestCase):
    def test_pairs_buy_and_sell_fills_and_attaches_plan(self):
        state = {"orders": [
            {"status": "filled", "symbol": "AAPL", "side": "buy", "qty": "4", "price": 345.6,
             "date": "2026-10-27", "at": "2026-10-27T10:36:00-04:00"},
            {"status": "approved", "symbol": "AAPL", "side": "buy", "date": "2026-10-27", "at": "2026-10-27T10:35:00-04:00"},
            {"status": "filled", "symbol": "AAPL", "side": "sell", "qty": "4", "price": 349.17,
             "date": "2026-10-27", "at": "2026-10-27T13:10:00-04:00"},
        ]}
        plans = [{"symbol": "AAPL", "date": "2026-10-27", "entry": 345.55, "stop": 343.74, "target": 349.17, "setup": "orb"}]
        trades = journal.trades_from_broker(state, plans)
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual((t["qty"], t["entry_time"], t["exit_time"], t["stop"]), (4.0, "10:36", "13:10", 343.74))
        self.assertAlmostEqual(journal.r_multiple(t), 1.92, places=2)

    def test_partial_sells_split_one_buy(self):
        state = {"orders": [
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "10", "price": 10, "date": "d", "at": "d1"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "4", "price": 11, "date": "d", "at": "d2"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "6", "price": 9, "date": "d", "at": "d3"},
        ]}
        trades = journal.trades_from_broker(state, [])
        self.assertEqual([t["qty"] for t in trades], [4, 6])

    def test_position_held_overnight_becomes_a_trade_on_the_sell_day(self):
        state = {"orders": [
            {"status": "filled", "symbol": "MU271217C00700000", "side": "buy", "qty": "1", "price": 40.0,
             "date": "2026-11-30", "at": "2026-11-30T10:05:00-05:00"},
            {"status": "filled", "symbol": "MU271217C00700000", "side": "sell", "qty": "1", "price": 35.0,
             "date": "2026-12-03", "at": "2026-12-03T11:00:00-05:00"},
        ]}
        plans = [{"symbol": "MU271217C00700000", "date": "2026-11-30", "stop": 30.0, "entry": 39.5}]
        trades = journal.trades_from_broker(state, plans)
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual((t["date"], t["entry_date"]), ("2026-12-03", "2026-11-30"))
        self.assertEqual(journal.pnl(t), -500.0)
        self.assertEqual((t["stop"], t["trigger"]), (30.0, 39.5))  # the plan from the day it was bought

    def test_overnight_pairing_is_fifo_across_days(self):
        state = {"orders": [
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "1", "price": 10, "date": "2026-12-01", "at": "2026-12-01T10:00"},
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "1", "price": 12, "date": "2026-12-02", "at": "2026-12-02T10:00"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "2", "price": 11, "date": "2026-12-02", "at": "2026-12-02T11:00"},
        ]}
        trades = journal.trades_from_broker(state, [])
        self.assertEqual([(t["entry"], t["entry_date"], t["date"]) for t in trades],
                         [(10.0, "2026-12-01", "2026-12-02"), (12.0, "2026-12-02", "2026-12-02")])

    def test_same_day_trade_id_is_unchanged_by_overnight_pairing(self):
        state = {"orders": [
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "1", "price": 10, "date": "d", "at": "d1"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 11, "date": "d", "at": "d2"},
        ]}
        self.assertEqual(journal.trades_from_broker(state, [])[0]["id"], "d-X-d1-d2")

    def test_option_fill_is_marked_option_and_counts_x100(self):
        state = {"orders": [
            {"status": "filled", "symbol": "MU261202C00650000", "side": "buy", "qty": "2", "price": 5.0,
             "date": "2026-11-30", "at": "2026-11-30T10:05:00-05:00"},
            {"status": "filled", "symbol": "MU261202C00650000", "side": "sell", "qty": "2", "price": 2.5,
             "date": "2026-11-30", "at": "2026-11-30T10:40:00-05:00"},
        ]}
        t = journal.trades_from_broker(state, [])[0]
        self.assertEqual(t["kind"], "option")
        self.assertEqual(journal.pnl(t), -500.0)

    def test_stock_fill_is_marked_stock(self):
        state = {"orders": [
            {"status": "filled", "symbol": "AAPL", "side": "buy", "qty": "2", "price": 10, "date": "d", "at": "d1"},
            {"status": "filled", "symbol": "AAPL", "side": "sell", "qty": "2", "price": 9, "date": "d", "at": "d2"},
        ]}
        t = journal.trades_from_broker(state, [])[0]
        self.assertEqual(t["kind"], "stock")
        self.assertEqual(journal.pnl(t), -2.0)

    def test_scale_out_pieces_get_their_own_ids(self):
        state = {"orders": [
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "2", "price": 10, "date": "d", "at": "d1"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 11, "date": "d", "at": "d2"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 9, "date": "d", "at": "d3"},
        ]}
        ids = [t["id"] for t in journal.trades_from_broker(state, [])]
        self.assertEqual(len(set(ids)), 2)

    def test_merge_keeps_every_piece_across_repeated_syncs(self):
        state = {"orders": [
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "2", "price": 10, "date": "d", "at": "d1"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 11, "date": "d", "at": "d2"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 8, "date": "d", "at": "d3"},
        ]}
        fresh = journal.trades_from_broker(state, [])
        first, added = journal.merge_trades([], fresh)
        self.assertEqual(added, 2)
        second, added_again = journal.merge_trades(first, fresh)
        self.assertEqual(added_again, 0)
        self.assertEqual(sorted(journal.pnl(t) for t in second), [-2.0, 1.0])

    def test_merge_replaces_an_old_shared_id_row_and_keeps_its_grade(self):
        state = {"orders": [
            {"status": "filled", "symbol": "X", "side": "buy", "qty": "2", "price": 10, "date": "d", "at": "d1"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 11, "date": "d", "at": "d2"},
            {"status": "filled", "symbol": "X", "side": "sell", "qty": "1", "price": 8, "date": "d", "at": "d3"},
        ]}
        fresh = journal.trades_from_broker(state, [])
        old = {**fresh[0], "id": "d-X-d1", "grade": "B", "why": "orb break"}
        del old["kind"]
        manual = {"id": "m1", "source": "manual", "date": "d", "symbol": "Y", "qty": 1, "entry": 1, "exit": 2}
        merged, _ = journal.merge_trades([old, manual], fresh)
        ids = sorted(t["id"] for t in merged)
        self.assertEqual(ids, sorted([t["id"] for t in fresh] + ["m1"]))
        pieces = [t for t in merged if t["symbol"] == "X"]
        self.assertTrue(all(t["grade"] == "B" and t["why"] == "orb break" for t in pieces))

    def test_merge_does_not_change_its_inputs(self):
        fresh = [{"id": "a-1", "source": "tracker", "date": "d", "symbol": "X"}]
        existing = [{"id": "a", "source": "tracker", "date": "d", "symbol": "X", "grade": "A"}]
        before = ([dict(t) for t in existing], [dict(t) for t in fresh])
        journal.merge_trades(existing, fresh)
        self.assertEqual((existing, fresh), before)

    def test_open_position_without_sell_is_not_a_trade(self):
        state = {"orders": [{"status": "filled", "symbol": "X", "side": "buy", "qty": "1", "price": 1, "date": "d", "at": "a"}]}
        self.assertEqual(journal.trades_from_broker(state, []), [])


class ManualTradeTests(unittest.TestCase):
    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            journal.manual_trade("AAPL", "2026-10-27", "9:35", 100, 101, 0)
        with self.assertRaises(ValueError):
            journal.manual_trade("AAPL", "2026-10-27", "9:35", 100, 101, 1, stop=100.5)
        with self.assertRaises(ValueError):
            journal.manual_trade("AAPL", "27/10/2026", "9:35", 100, 101, 1)
        with self.assertRaises(ValueError):
            journal.manual_trade("AAPL", "2026-10-27", "morning", 100, 101, 1)

    def test_builds_upper_case_record(self):
        t = journal.manual_trade("aapl", "2026-10-27", "9:35", 100, 101, 2, stop=99)
        self.assertEqual(t["symbol"], "AAPL")
        self.assertEqual(t["source"], "manual")


class FollowTests(unittest.TestCase):
    NOW = dt.datetime(2026, 10, 27, 10, 5)

    def test_validates_handle_and_ticker(self):
        self.assertEqual(follows.validate("trader_joe", "$tsla", " hi ")[:2], ("@trader_joe", "TSLA"))
        with self.assertRaises(ValueError):
            follows.validate("@bad handle", "TSLA", "")
        with self.assertRaises(ValueError):
            follows.validate("@ok", "TOOLONG", "")

    def test_chasing_beats_a_trigger(self):
        idea = follows.new_idea([], "@a", "TSLA", "", 100.0, self.NOW)
        status, _ = follows.verdict(idea, 101.5, "triggered", False, 1.0)
        self.assertEqual(status, "chasing")

    def test_trigger_waiting_expired_and_watch(self):
        idea = follows.new_idea([], "@a", "TSLA", "", 100.0, self.NOW)
        self.assertEqual(follows.verdict(idea, 100.5, "triggered", False)[0], "triggered")
        self.assertEqual(follows.verdict(idea, 100.5, "waiting", False)[0], "waiting")
        self.assertEqual(follows.verdict(idea, 99.0, "expired", False)[0], "expired")
        status, reason = follows.verdict(idea, None, None, True)
        self.assertEqual(status, "watch")
        self.assertIn("news", reason)

    def test_with_check_returns_new_dict(self):
        idea = follows.new_idea([], "@a", "TSLA", "", 100.0, self.NOW)
        checked = follows.with_check(idea, "waiting", "r", 100.4, self.NOW)
        self.assertEqual(idea["status"], "new")
        self.assertEqual(checked["checks"]["moved_pct"], 0.4)

    def test_by_handle_counts(self):
        ideas = [{"handle": "@a", "status": "chasing"}, {"handle": "@a", "status": "traded"}, {"handle": "@b", "status": "new"}]
        rows = follows.by_handle(ideas)
        self.assertEqual(rows[0], {"handle": "@a", "ideas": 2, "chasing": 1, "triggered": 1})


class FocusTests(unittest.TestCase):
    def test_keeps_affordable_long_setups_and_followed_ideas(self):
        wl = {"hits": [
            {"symbol": "LLY", "setups": ["bull_flag"], "price": 1281.0},
            {"symbol": "BA", "setups": ["oversold"], "price": 168.0},
            {"symbol": "GME", "setups": ["breakout_20d"], "price": 25.0},
            {"symbol": "TSLA", "setups": ["breakout_20d", "oversold"], "price": 407.0},
        ]}
        out = focus.pick(wl, CFG, ["NVDA", "TSLA", "GME"], size=5)
        self.assertEqual([h["symbol"] for h in out["hits"]], ["TSLA", "NVDA"])
        self.assertEqual(out["hits"][0]["setups"], ["breakout_20d"])
        self.assertEqual(out["max_price"], 500.0)

    def test_handles_missing_watchlist(self):
        self.assertEqual(focus.pick(None, CFG, [])["hits"], [])


class ClockTests(unittest.TestCase):
    def at(self, hhmm, day=27):
        h, m = map(int, hhmm.split(":"))
        return dt.datetime(2026, 10, day, h, m, tzinfo=clock.NY)

    def test_window_states(self):
        self.assertEqual(clock.window_state(self.at("09:00"), CFG)[0], "pre-open")
        self.assertEqual(clock.window_state(self.at("09:40"), CFG)[0], "no-trade")
        self.assertIn("20 more minute", clock.window_state(self.at("09:40"), CFG)[1])
        self.assertEqual(clock.window_state(self.at("10:00"), CFG)[0], "open")
        self.assertEqual(clock.window_state(self.at("15:45"), CFG)[0], "closing")
        self.assertEqual(clock.window_state(self.at("16:30"), CFG)[0], "closed")
        self.assertEqual(clock.window_state(self.at("11:00", day=25), CFG)[0], "weekend")


if __name__ == "__main__":
    unittest.main()
