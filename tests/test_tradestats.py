"""Results maths for your own option trades: Wilson ranges, ladder steps, peaks at the bid, folding, stats."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import plays, tradestats as ts  # noqa: E402
from unittest import mock  # noqa: E402
from tracker.clock import NY  # noqa: E402

CFG = {"options_take_profit_pct": 30, "options_scale_step_pct": 25, "options_scale_step_share": 0.25,
       "options_stop_loss_pct": 15}


def at(h, m, day=18):
    return dt.datetime(2026, 12, day, h, m, tzinfo=NY).timestamp()


def trade(pid="aaaa0001", opened="2026-12-18T10:30-05:00", entry=2.0, sells=None, **kw):
    return {"id": pid, "symbol": "NVDA", "contract": "NVDA261218C00140000", "kind": "call", "side": "call",
            "entry": entry, "opened": opened, "qty_start": 4, "qty_left": 0 if sells else 4, "sells": sells or [], **kw}


# in at 2.00: dips to 1.60 (-20%) at 10:40, sold all at 2.10 at 11:00, then runs to 3.20 (+60%) at 13:00
PATH = [[at(10, 30), 2.0], [at(10, 40), 1.6], [at(11, 0), 2.1], [at(12, 0), 2.7], [at(13, 0), 3.2], [at(15, 59), 2.9]]
SOLD = [{"qty": 4, "price": 2.1, "at": "2026-12-18T11:00-05:00"}]


class WilsonTests(unittest.TestCase):
    def test_spec_values(self):
        lo, hi = ts.wilson(6, 9)
        self.assertEqual((round(lo * 100, 1), round(hi * 100, 1)), (35.4, 87.9))
        lo, hi = ts.wilson(5, 9)
        self.assertEqual((round(lo * 100, 1), round(hi * 100, 1)), (26.7, 81.1))

    def test_edges(self):
        self.assertIsNone(ts.wilson(0, 0))
        lo, hi = ts.wilson(0, 5)
        self.assertEqual(lo, 0.0)
        self.assertLess(hi, 1)
        lo, hi = ts.wilson(5, 5)
        self.assertGreater(lo, 0)
        self.assertEqual(hi, 1.0)

    def test_rate_flags_small_samples(self):
        self.assertTrue(ts.rate(6, 9)["small"])
        self.assertFalse(ts.rate(6, 10)["small"])
        self.assertEqual(ts.rate(6, 9)["ci"], [35.4, 87.9])
        self.assertIsNone(ts.rate(0, 0)["pct"])


class OutcomeTests(unittest.TestCase):
    def test_ladder_steps_from_your_rules(self):
        self.assertEqual(ts.ladder_steps(CFG), (30.0, 55.0, 80.0))
        self.assertEqual(ts.ladder_steps({"options_take_profit_pct": 30}), (30.0,))

    def test_held_part_vs_whole_day_and_stop_cut_a_winner(self):
        o = ts.outcome(trade(sells=SOLD), PATH, CFG)
        self.assertEqual((o["peak_pct"], o["low_pct"], o["low_at"]), (5.0, -20.0, "10:40"))
        self.assertIsNone(o["best_step"])                       # as you held it, never +30%
        self.assertTrue(o["stop_first"])                        # the -15% stop came before any peak
        self.assertEqual((o["day_peak_pct"], o["day_peak_at"]), (60.0, "13:00"))
        self.assertTrue(o["stop_cut_winner"])                   # dipped to the stop, then ran past +30%
        self.assertEqual(ts.band(o, (30, 55, 80)), "stopped")

    def test_open_trade_uses_the_whole_path(self):
        clean = [[at(10, 30), 2.0], [at(10, 50), 2.7], [at(11, 10), 3.7], [at(11, 30), 3.3]]
        o = ts.outcome(trade(), clean, CFG)
        self.assertEqual((o["peak_pct"], o["best_step"], o["to_peak_min"]), (85.0, 80.0, 40))
        self.assertFalse(o["stop_cut_winner"])
        self.assertEqual([m["reached"] for m in o["milestones"]], [True, True, True])
        self.assertEqual(ts.band(o, (30.0, 55.0, 80.0)), "+80%+")
        self.assertIsNone(ts.outcome(trade(), [], CFG))

    def test_stopped_means_the_stop_came_before_the_first_step(self):
        down = [[at(10, 30), 2.0], [at(10, 40), 1.8], [at(10, 50), 1.65]]
        up_then_down = [[at(10, 30), 2.0], [at(10, 40), 2.1], [at(10, 50), 1.68]]
        ran_then_down = [[at(10, 30), 2.0], [at(10, 40), 2.7], [at(10, 50), 1.68]]
        o = [ts.outcome(trade(), p, CFG) for p in (down, up_then_down, ran_then_down)]
        self.assertEqual([x["stopped"] for x in o], [True, True, False])
        self.assertEqual([ts.band(x, (30.0, 55.0, 80.0)) for x in o], ["stopped", "stopped", "+30%"])

    def test_pnl_from_sells(self):
        self.assertEqual(ts.pnl(trade(sells=SOLD)), 40.0)
        self.assertIsNone(ts.pnl(trade()))


class GatherTests(unittest.TestCase):
    def journal(self):
        return {"trades": [
            {**trade(sells=SOLD), "id": "held-aaaa0001", "kind": "option", "date": "2026-12-18", "grade": "A"},
            {"id": "b1", "kind": "option", "date": "2026-12-17", "entry_time": "10:05", "symbol": "SPY", "side": "put",
             "entry": 1.0, "exit": 1.2, "qty": 2},                                     # broker trade: no path
            {"id": "s1", "kind": "stock", "date": "2026-12-18", "symbol": "AAPL"}]}

    def rows(self):
        paths = {"aaaa0001": PATH}
        return ts.gather(CFG, lambda: self.journal(), lambda: {"open": [trade("cccc0003", "2026-12-18T10:40-05:00")]},
                         lambda pid: paths.get(pid, []))

    @mock.patch.object(plays, "MAX_GAP_MIN", 10 ** 6)   # sparse made-up paths
    def test_unpriced_trades_are_counted_not_zeroed(self):
        rows = self.rows()
        self.assertEqual([r["status"] for r in rows], ["closed", "closed", "open"])   # the open repeat stays listed
        self.assertEqual(rows[2]["repeat_of"], "aaaa0001")
        st = ts.stats(rows, CFG)
        self.assertEqual((st["trades"], st["measured"], st["unpriced"], st["repeats"], st["small"]), (3, 1, 1, 1, True))
        self.assertEqual(st["stop_cut_winner"], 1)
        self.assertEqual({m["band"]: m["count"] for m in st["mix"]}, {"stopped": 1, "unpriced": 1})
        self.assertEqual(st["ladder"][0]["k"], 0)

    def test_fold_counts_a_repeat_within_15_minutes_once(self):
        rows = ts.fold([trade("a", "2026-12-18T10:30-05:00"), trade("b", "2026-12-18T10:44-05:00"),
                        trade("c", "2026-12-18T11:00-05:00")])
        self.assertEqual([r.get("repeat_of") for r in rows], [None, "a", None])

    @mock.patch.object(plays, "MAX_GAP_MIN", 10 ** 6)   # sparse made-up paths
    def test_a_repeat_keeps_its_pnl_but_counts_once_in_hit_rates(self):
        clean = [[at(10, 30), 2.0], [at(10, 50), 2.7]]
        rows = ts.fold([{**ts._row(trade("a"), "a", "closed"), "outcome": ts.outcome(trade("a"), clean, CFG), "pnl": 40.0},
                        {**ts._row(trade("b", "2026-12-18T10:40-05:00"), "b", "closed"),
                         "outcome": ts.outcome(trade("b", "2026-12-18T10:40-05:00"), clean, CFG), "pnl": 60.0}])
        st = ts.stats(rows, CFG)
        self.assertEqual((st["trades"], st["overall"]["pnl"], st["ladder"][0]["n"], st["ladder"][0]["k"]), (2, 100.0, 1, 1))

    def test_filters(self):
        rows = self.rows()
        fri = dt.date(2026, 12, 18)
        self.assertEqual(len(ts.pick(rows, fri, sessions=1)), 2)
        self.assertEqual(len(ts.pick(rows, fri, sessions=5)), 3)
        self.assertEqual([r["symbol"] for r in ts.pick(rows, fri, scope="index")], ["SPY"])
        self.assertEqual([r["side"] for r in ts.pick(rows, fri, side="call")], ["call", "call"])
        self.assertEqual(len(ts.pick(rows, fri, grade="A")), 1)
        self.assertEqual(ts.sessions_back(dt.date(2026, 12, 21), 2), {"2026-12-21", "2026-12-18"})

    def test_one_day_filter_and_day_strip(self):
        rows = self.rows()
        fri = dt.date(2026, 12, 18)
        self.assertEqual({r["date"] for r in ts.pick(rows, fri, sessions=1, day="2026-12-17")}, {"2026-12-17"})
        strip = ts.day_strip(rows, dt.date(2026, 12, 28), n=7)
        self.assertEqual([d["day"] for d in strip][0], "2026-12-18")          # weekends skipped, oldest first
        self.assertEqual(strip[-1]["day"], "2026-12-28")
        self.assertEqual([d["day"] for d in strip if d["closed"]], ["2026-12-25"])
        self.assertEqual(strip[0]["trades"], sum(1 for r in rows if r["date"] == "2026-12-18"))

    def test_time_buckets(self):
        self.assertEqual(ts.time_bucket("10:05"), "10:00–10:30")
        self.assertEqual(ts.time_bucket("15:29"), "15:00–15:30")
        self.assertEqual(ts.time_bucket("09:45"), "before 10:00")
        self.assertEqual(ts.time_bucket("15:30"), "15:30 or later")

    def test_detail_playback_in_time_order(self):
        rows = self.rows()
        d = ts.detail(rows, "aaaa0001")
        self.assertEqual([e["what"] for e in d["playback"]], ["Entry", "Low before peak", "Peak", "Sold 4"])
        self.assertEqual((d["index"], d["of"], d["prev"]), (2, 3, "b1"))
        self.assertIsNone(d["rules"][0]["ok"])               # no entry context saved for this one
        self.assertIsNone(ts.detail(rows, "nope"))


if __name__ == "__main__":
    unittest.main()


class MoneyTests(unittest.TestCase):
    def row(self, day, pnl, status="closed", t="10:00"):
        return {"date": day, "opened": "%sT%s" % (day, t), "pnl": pnl, "status": status}

    def test_drop_streaks_and_open_left_out(self):
        rows = [self.row("2026-12-14", 100), self.row("2026-12-15", -40), self.row("2026-12-15", -80, t="11:00"),
                self.row("2026-12-16", 50), self.row("2026-12-17", -10), self.row("2026-12-18", 300, status="open"),
                self.row("2026-12-18", None)]
        m = ts.money(rows)
        self.assertEqual(m["running"], 20)
        self.assertEqual((m["max_drop"], m["drop_low_on"]), (-120, "2026-12-15"))
        self.assertEqual(m["below_high"], -80)
        self.assertEqual((m["losses_now"], m["losses_most"]), (1, 2))

    def test_empty(self):
        self.assertEqual(ts.money([]), {"running": 0, "max_drop": 0, "drop_low_on": None, "below_high": 0,
                                        "losses_now": 0, "losses_most": 0})

    def test_trade_number_counted_per_day_before_filters(self):
        rows = ts.number([{"date": "2026-12-17"}, {"date": "2026-12-18"}, {"date": "2026-12-18"},
                          {"date": "2026-12-18"}, {"date": "2026-12-18"}])
        self.assertEqual([r["nth"] for r in rows], [1, 1, 2, 3, 4])
        self.assertEqual([ts.nth_label(r["nth"]) for r in rows[1:]],
                         ["trade 1 of the day", "trade 2 of the day", "trade 3+ of the day", "trade 3+ of the day"])
