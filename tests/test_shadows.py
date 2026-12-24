"""Shadow plays: blocked bursts and at-the-money baselines tracked in the background, never as real plays."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker import chartwait, flow, playedge, plays, playscan, shadows  # noqa: E402
from test_plays import EXP, agree_reads, at, chain, fresh_opt, opt, ts  # noqa: E402

DAY = "2026-12-02"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.path = root / "plays.json"
        self.cfg = {}
        self.patches = [mock.patch.object(playscan, "cfg", side_effect=lambda: self.cfg),
                        mock.patch.object(playscan, "context_data", return_value={"rvol": 2.0}),
                        mock.patch.object(plays, "FILE", self.path),
                        mock.patch.object(playscan, "BURSTS", root / "bursts.json"),
                        mock.patch.object(playscan, "LOG_DIR", root / "log"),
                        mock.patch.object(flow, "FLOW_DIR", root / "flow"),
                        mock.patch.object(flow, "LIST_PATH", root / "flow.json"),
                        mock.patch.object(shadows, "folder", lambda: root / "shadows"),
                        mock.patch.object(chartwait, "path", lambda: root / "chart_wait.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def flag(self, d, when, rows, reads=None):
        w = [{"symbol": "INTC", "expiry": plays.expiry_ts(EXP), "tick": {"t": "10:55:00", "spot": 61.6, "d": d}}]
        return playscan.flag(w, when, self.path, lambda s, e: chain(rows), lambda *a: reads or agree_reads())


class ReasonTests(unittest.TestCase):
    def test_reason_keys(self):
        self.assertEqual(shadows.reason_key("paired call + put (straddle or strangle): no direction"), "straddle")
        self.assertEqual(shadows.reason_key("strength vs SPY disagrees"), "strength")
        self.assertEqual(shadows.reason_key("call wall $675 in the way"), "wall")
        self.assertEqual(shadows.reason_key("quiet stock (RVOL 0.62)"), "rvol")
        for not_a_filter in ("outside 9:45-15:45", "spread 40% of the price", "added to play ab12cd34", None):
            self.assertIsNone(shadows.reason_key(not_a_filter))

    def test_otm(self):
        self.assertEqual(shadows.otm_pct("call", 105, 100), 5.0)
        self.assertEqual(shadows.otm_pct("put", 105, 100), -5.0)
        self.assertIsNone(shadows.otm_pct("call", 105, None))


class FinderTests(Base):
    def test_a_blocked_burst_becomes_a_shadow_with_every_reason(self):
        r = {**agree_reads(), "strength": {"ok": False, "gap": -0.4}, "chart": {"ok": False, "word": "against"}}
        self.assertEqual(self.flag({"C61": [65000, 0]}, at(10, 55), [fresh_opt(61, 0.95, 1.0)], reads=r), [])
        self.assertEqual(plays.load(self.path), [])                   # never a real play
        s = shadows.load(DAY)
        self.assertEqual(len(s), 1)
        self.assertEqual((s[0]["blocked_by"], s[0]["reasons"], s[0]["shadow"]), ("chart", ["chart", "strength"], True))
        self.assertEqual(s[0]["entry"], 0.975)

    def test_non_filter_blocks_are_not_shadowed(self):
        self.flag({"C61": [65000, 0]}, at(9, 40), [fresh_opt(61, 0.95, 1.0)])     # outside the window
        self.assertEqual(shadows.load(DAY), [])

    def test_one_per_contract_and_per_reason_cap(self):
        r = {**agree_reads(), "strength": {"ok": False, "gap": -0.4}}
        for m in range(46, 59):      # neighbouring minutes in one 15-minute slot fold into one shadow
            self.flag({"C61": [65000, 0]}, at(10, m), [fresh_opt(61, 0.95, 1.0)], reads=r)
        self.assertEqual(len(shadows.load(DAY)), 1)
        self.flag({"C61": [65000, 0]}, at(11, 0), [fresh_opt(61, 0.95, 1.0)], reads=r)   # next slot
        self.assertEqual(len(shadows.load(DAY)), 2)
        with mock.patch.object(shadows, "PER_REASON", 2):
            self.assertFalse(shadows.wants(DAY, "strength", "INTC", "put", ts(12, 0)))
        self.assertFalse(shadows.wants(DAY, "chart", "INTC", "put", ts(12, 0), {"shadow_max_per_day": 2}))
        self.assertTrue(shadows.wants(DAY, "chart", "INTC", "put", ts(12, 0)))

    def test_posting_adds_an_at_the_money_baseline_and_the_play_is_unchanged(self):
        rows = [fresh_opt(61, 0.95, 1.0), {**opt(62, 0.40, 0.42, "INTC261204C00062000"), "strike": 62.0}]
        puts = [{**opt(61.5, 0.70, 0.72, "INTC261204P00061500"), "strike": 61.5}]
        w = [{"symbol": "INTC", "expiry": plays.expiry_ts(EXP), "tick": {"t": "10:55:00", "spot": 61.6, "d": {"C61": [65000, 0]}}}]
        made = playscan.flag(w, at(10, 55), self.path, lambda s, e: chain(rows, puts), lambda *a: agree_reads())
        self.assertEqual(len(made), 1)
        self.assertAlmostEqual(made[0]["otm_pct"], round((61 / 61.9 - 1) * 100, 2))
        base = shadows.load(DAY)
        self.assertEqual(sorted((b["kind"], b["strike"], b["baseline"], b["of_play"]) for b in base),
                         [("call", 62.0, True, made[0]["id"]), ("put", 61.5, True, made[0]["id"])])

    def test_a_broken_shadow_store_never_stops_a_play(self):
        with mock.patch.object(shadows, "add_baseline", side_effect=OSError("disk full")):
            made = self.flag({"C61": [65000, 0]}, at(10, 55), [fresh_opt(61, 0.95, 1.0)])
        self.assertEqual(len(made), 1)
        r = {**agree_reads(), "strength": {"ok": False, "gap": -0.4}}
        put = {**fresh_opt(61, 0.95, 1.0), "contractSymbol": "INTC261204P00061000"}
        w = [{"symbol": "INTC", "expiry": plays.expiry_ts(EXP), "tick": {"t": "10:56:00", "spot": 61.6, "d": {"P61": [65000, 0]}}}]
        with mock.patch.object(shadows, "add_blocked", side_effect=OSError("disk full")):
            self.assertEqual(playscan.flag(w, at(10, 56), self.path, lambda s, e: chain([], [put]), lambda *a: r), [])
        self.assertEqual(len(plays.load(self.path)), 1)


    def test_a_burst_that_would_fold_into_a_posted_play_is_not_shadowed(self):
        self.assertEqual(len(self.flag({"C61": [65000, 0]}, at(10, 55), [fresh_opt(61, 0.95, 1.0)])), 1)
        n = len(shadows.load(DAY))                                     # the baseline pair
        r = {**agree_reads(), "strength": {"ok": False, "gap": -0.4}}
        playscan._shadow("INTC", EXP, {"kind": "call", "strike": 62.0, "premium": 65000, "side": "ask"},
                         chain([fresh_opt(62, 0.95, 1.0)]), fresh_opt(62, 0.95, 1.0), {}, 61.6, at(10, 57), "all",
                         "strength vs SPY disagrees", lambda *a: r, None, {}, r=r, ctx={}, path=self.path)
        self.assertEqual(len(shadows.load(DAY)), n)

    def test_every_play_gets_its_own_baseline_outside_the_cap(self):
        ch = chain([{**opt(62, 0.40, 0.42, "INTC261204C00062000"), "strike": 62.0}])
        for i in range(3):
            shadows.add_baseline({"id": "pl%06d" % i, "symbol": "INTC", "expiry": EXP}, ch, 61.9, at(10, 55 + i),
                                 {"shadow_max_per_day": 0})
        self.assertEqual(len(shadows.load(DAY)), 3)
        shadows.add_baseline({"id": "pl000000", "symbol": "INTC", "expiry": EXP}, ch, 61.9, at(11, 0))
        self.assertEqual(len(shadows.load(DAY)), 3)                   # one pair per play


class TrackTests(Base):
    def test_priced_from_shared_chains_with_a_cap_and_only_in_session(self):
        b = {"kind": "call", "strike": 61.0, "premium": 65000, "side": "ask"}
        shadows.add_blocked("INTC", EXP, b, fresh_opt(61, 0.95, 1.0), 61.6, at(10, 55), ["strength vs SPY disagrees"])
        calls = []

        def chain_for(s, e):
            calls.append(s)
            return chain([fresh_opt(61, 1.4, 1.5)])
        have = {("INTC", plays.expiry_ts(EXP)): chain([fresh_opt(61, 1.2, 1.3)])}
        self.assertEqual(shadows.track(at(11, 0), chain_for, have), 1)
        self.assertEqual(calls, [])                                   # reused the play pass's chain
        self.assertEqual(shadows.load(DAY)[0]["path"][-1][1], 1.25)
        self.assertEqual(shadows.track(at(11, 1), chain_for), 1)
        self.assertEqual(calls, ["INTC"])
        with mock.patch.object(shadows, "MAX_NEW_CHAINS", 0):
            self.assertEqual(shadows.track(at(11, 2), chain_for), 0)
        self.assertEqual(shadows.track(dt.datetime(2026, 12, 2, 16, 5, tzinfo=plays.NY), chain_for), 0)


class CostTests(unittest.TestCase):
    def rec(self, i, gain, **kw):
        start = ts(10, 0)
        path = [[start + 60 * k, 1.0 + gain * k / 70] for k in range(71)]
        return {"id": "%08x" % i, "symbol": "INTC", "kind": "call", "strike": 61.0, "expiry": EXP, "date": DAY,
                "alert_ts": start, "alert_at": at(10, 0).isoformat(), "entry": 1.0, "path": path, "status": "expired", **kw}

    def test_alone_vs_with_others_and_baseline(self):
        recs = [self.rec(1, 0.5, shadow=True, reasons=["chart"], otm_pct=2.0),
                self.rec(2, 0.0, shadow=True, reasons=["chart", "strength"]),
                self.rec(3, 0.1, baseline=True, otm_pct=0.1), self.rec(4, 0.4, baseline=True, otm_pct=-0.1)]
        mine = [self.rec(9, 0.5, source="flow"), self.rec(10, 0.5, source="typed"),
                {**self.rec(11, 0.5, source="flow"), "date": "2026-12-01"}]
        c = playedge.costs(recs, mine, today=dt.date(2026, 12, 3))
        self.assertEqual(c["posted"]["n"], 1)          # flow plays on shadow days only
        chart = next(f for f in c["filters"] if f["key"] == "chart")
        self.assertEqual((chart["any"]["n"], chart["alone"]["n"], chart["alone"]["clean_25"]), (2, 1, 100))
        self.assertEqual(chart["verdict"], "too early to say")
        self.assertEqual((c["baseline"]["n"], c["baseline"]["clean_25"], c["baseline"]["otm_pct"]), (2, 50, 0.0))
        self.assertEqual(c["collecting_since"], DAY)


if __name__ == "__main__":
    unittest.main()
