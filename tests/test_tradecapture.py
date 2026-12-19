"""Recording a held option's path, and the context saved when a trade is marked taken."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import entryctx, held, tradepath  # noqa: E402
from tracker.clock import NY  # noqa: E402

CFG = {"no_entries_before": "10:00", "no_entries_after": "15:30", "flat_by": "15:55", "max_option_order_usd": 1000,
       "or_minutes": 30, "chase_limit_pct": 1.0}
REC = {"id": "abcd1234", "symbol": "NVDA", "kind": "call", "entry": 2.0, "qty_start": 3, "qty_left": 3,
       "stock_at_entry": 142.0, "opened": "2026-12-18T10:31-05:00", "sells": []}


class PathTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_one_point_a_minute_newest_wins(self):
        t = dt.datetime(2026, 12, 18, 10, 31, 5, tzinfo=NY).timestamp()
        self.assertTrue(tradepath.add_point("abcd1234", t, 2.0, self.root))
        self.assertFalse(tradepath.add_point("abcd1234", t + 20, 2.0, self.root))      # same minute, same price
        self.assertTrue(tradepath.add_point("abcd1234", t + 30, 2.1, self.root))       # same minute, newer price
        self.assertTrue(tradepath.add_point("abcd1234", t + 60, 2.2, self.root))
        self.assertEqual([p[1] for p in tradepath.load("abcd1234", self.root)], [2.1, 2.2])

    def test_bad_ids_and_prices_are_refused(self):
        self.assertFalse(tradepath.add_point("abcd1234", 0, 0, self.root))
        self.assertEqual(tradepath.load("../etc", self.root), [])
        with self.assertRaises(ValueError):
            tradepath.add_point("../x", 0, 1.0, self.root)

    def test_recording_continues_after_the_last_sell_until_four(self):
        closed = {**REC, "qty_left": 0, "sells": [{"qty": 3, "price": 2.6, "at": "2026-12-18T11:02-05:00"}]}
        self.assertTrue(tradepath.recording(REC, dt.datetime(2026, 12, 18, 15, 0, tzinfo=NY), False))
        self.assertTrue(tradepath.recording(closed, dt.datetime(2026, 12, 18, 15, 59, tzinfo=NY), True))
        self.assertFalse(tradepath.recording(closed, dt.datetime(2026, 12, 18, 16, 0, tzinfo=NY), True))
        self.assertFalse(tradepath.recording(closed, dt.datetime(2026, 12, 21, 10, 0, tzinfo=NY), True))

    def test_held_part_stops_at_the_last_sell(self):
        closed = {**REC, "qty_left": 0, "sells": [{"qty": 3, "price": 2.6, "at": "2026-12-18T11:02-05:00"}]}
        at = lambda h, m: dt.datetime(2026, 12, 18, h, m, tzinfo=NY).timestamp()  # noqa: E731
        path = [[at(10, 31), 2.0], [at(11, 2), 2.6], [at(11, 30), 3.4]]
        self.assertEqual(len(tradepath.held_part(path, closed)), 2)
        self.assertEqual(len(tradepath.held_part(path, REC)), 3)


class ContextTests(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 18, 10, 31, tzinfo=NY)

    def levels(self, sym, now):
        return {"regime": "positive", "flip": 700.0, "to_flip": {"pct": -2.1}, "freshness": {"state": "fresh"},
                "call_wall": 145.0, "put_wall": 138.0, "nearest": {"above": {"key": "call_wall", "pct": 2.1}}}

    def lean(self, or_minutes, now):
        return {"live": True, "now": {"lean": "calls", "weight": "full", "posture": None, "rule_id": "R1", "time": "10:20"}}

    def orb(self, sym, or_minutes, chase, now):
        return {"live": True, "range": {"high": 141.5, "low": 139.0}, "chase_limit": 142.92, "chase_limit_put": 137.61}

    def test_snapshot_and_rules_check(self):
        ctx = entryctx.snapshot(REC, CFG, self.NOW, self.levels, self.lean, self.orb)
        self.assertEqual((ctx["window"], ctx["cost"], ctx["missing"]), ("open", 600.0, []))
        self.assertEqual(ctx["lean"]["rule_id"], "R1")
        self.assertEqual(ctx["walls"]["above"], "call_wall")
        checks = {c["rule"]: c["ok"] for c in entryctx.rules_check(REC, ctx)}
        self.assertEqual(checks, {"In your entry window": True, "Under $1000 a trade": True,
                                  "Inside the chase limit": True, "With the index lean": True})

    def test_failures_are_named_not_hidden(self):
        def boom(*a):
            raise RuntimeError("down")
        ctx = entryctx.snapshot(REC, CFG, dt.datetime(2026, 12, 18, 9, 50, tzinfo=NY), boom, boom, boom)
        self.assertEqual(sorted(ctx["missing"]), ["gamma", "lean", "range", "walls"])
        self.assertEqual(ctx["window"], "no-trade")
        checks = {c["rule"]: c["ok"] for c in entryctx.rules_check(REC, ctx)}
        self.assertEqual(checks["In your entry window"], False)
        self.assertIsNone(checks["Inside the chase limit"])
        self.assertIsNone(checks["With the index lean"])
        self.assertIsNone(entryctx.rules_check(REC, None)[0]["ok"])

    def test_against_the_lean_and_past_the_chase(self):
        ctx = entryctx.snapshot({**REC, "stock_at_entry": 143.5}, CFG, self.NOW, self.levels,
                                lambda o, n: {"live": True, "now": {"lean": "neither", "posture": "sit_aside", "rule_id": "R5"}},
                                self.orb)
        checks = {c["rule"]: c["ok"] for c in entryctx.rules_check(REC, ctx)}
        self.assertFalse(checks["Inside the chase limit"])
        self.assertFalse(checks["With the index lean"])


class HeldContextTests(unittest.TestCase):
    def test_context_saved_and_carried_to_the_journal(self):
        f = Path(tempfile.mkdtemp()) / "held.json"
        now = dt.datetime(2026, 12, 18, 10, 31, tzinfo=NY)
        rec = held.add({"symbol": "NVDA", "contract": "NVDA261218C00140000", "kind": "call", "expiry": "2026-12-18",
                        "strike": 140, "qty": 1, "price": 2.0}, now, f)
        held.set_context(rec["id"], {"window": "open"}, f)
        self.assertEqual(held.find_any(rec["id"], f)[0]["context"], {"window": "open"})
        done = held.sell(rec["id"], 1, 2.6, now, f)
        self.assertEqual(held.find_any(rec["id"], f)[1], True)
        t = held.as_trade(done, 15, {"peak_pct": 30.0})
        self.assertEqual((t["context"], t["outcome"]["peak_pct"]), ({"window": "open"}, 30.0))
        self.assertIsNone(held.find_any("../x", f))


if __name__ == "__main__":
    unittest.main()
