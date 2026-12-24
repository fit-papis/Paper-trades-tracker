"""Key levels v2 beside v1, and the scorecard that compares them."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker import gex, keylevels, levelscore, optchain, skills  # noqa: E402
from test_keylevels import FIXTURE, NOW, TODAY, chain, exp, leg  # noqa: E402

E = [exp(TODAY + dt.timedelta(days=d)) for d in (0, 1, 2, 7, 14, 30, 44, 60)]


def chain_at(e):
    return {**chain(e), "expirations": E}


class GexBandTests(unittest.TestCase):
    def test_no_band_is_the_old_behaviour_and_the_band_drops_junk_iv(self):
        ch = {"expiry": E[1], "calls": [leg(100, 500, 0.2), leg(101, 900, 0.001)], "puts": [leg(99, 400, 0.2)]}
        self.assertEqual(len(gex._rows([ch], 100, TODAY)), 3)
        self.assertEqual(gex._rows([ch], 100, TODAY)[1][2], gex.MIN_IV)
        self.assertEqual(len(gex._rows([ch], 100, TODAY, (0.03, 3.0))), 2)
        self.assertEqual(gex.levels([ch], 100, TODAY), gex.levels([ch], 100, TODAY, None))


class ExpiryTests(unittest.TestCase):
    def test_within_45_days_and_today_left_out_after_noon(self):
        self.assertEqual(keylevels.v2_expiries(E, NOW), E[:7])
        self.assertEqual(keylevels.v2_expiries(E, NOW.replace(hour=12, minute=1)), E[1:7])
        with mock.patch.object(keylevels, "V2_MAX_CHAINS", 3):
            self.assertEqual(keylevels.v2_expiries(E, NOW), E[:3])

    def test_max_pain_moves_to_the_next_expiry_after_noon(self):
        chains = [chain_at(e) for e in E[:3]]
        s = FIXTURE["spot"]
        self.assertEqual(keylevels.compose_v2(chains, s, NOW, 3)["max_pain"]["expiry"], TODAY.isoformat())
        late = keylevels.compose_v2(chains, s, NOW.replace(hour=13), 3)
        self.assertEqual(late["max_pain"]["expiry"], (TODAY + dt.timedelta(days=1)).isoformat())
        self.assertEqual(len(late["expiries"]), 3)
        self.assertIn(late["regime"], ("positive", "negative"))


class BuildTests(unittest.TestCase):
    def test_card_carries_v2_and_v1_is_unchanged(self):
        card = keylevels.build("SPY", NOW, lambda sym, e=None: chain_at(e or E[0]))
        v1 = keylevels.compose("SPY", [chain_at(E[0]), chain_at(E[1])], chain_at(E[3]), FIXTURE["spot"], TODAY, NOW, NOW)
        for k in ("flip", "call_wall", "put_wall", "regime", "max_pain"):
            self.assertEqual(card[k], v1[k])
        self.assertEqual(len(card["v2"]["expiries"]), 7)
        self.assertNotIn("error", card["v2"])

    def test_v2_failing_never_breaks_the_card(self):
        def fetch(sym, e=None):
            if e in (None, E[1], E[3]):
                return chain_at(e or E[0])
            raise RuntimeError("boom")
        card = keylevels.build("SPY", NOW, fetch)
        self.assertIsNotNone(card["call_wall"])
        self.assertIn("error", card["v2"])

    def test_missing_chains_are_listed(self):
        def fetch(sym, e=None):
            if e in (E[2], E[4]):
                raise optchain.ChainError("no")
            return chain_at(e or E[0])
        v2 = keylevels.build("SPY", NOW, fetch)["v2"]
        self.assertEqual((len(v2["expiries"]), v2["wanted"]), (5, 7))

    def test_premarket_snapshot_holds_both_versions(self):
        card = keylevels.build("SPY", NOW, lambda sym, e=None: chain_at(e or E[0]))
        pre = keylevels.premarket_read(card, TODAY.isoformat())
        self.assertEqual(pre["v1"]["call_wall"], card["call_wall"])
        self.assertEqual(pre["v2"]["call_wall"], card["v2"]["call_wall"])
        late = keylevels.build("SPY", NOW.replace(hour=14), lambda sym, e=None: chain_at(e or E[0]))
        self.assertIsNone(keylevels.premarket_read(late, TODAY.isoformat()))


DAY = "2026-12-21"


def bars5(prices, day=DAY):
    """5-minute bars from 9:30 with high/low 0.05 around each close."""
    out, prev = [], prices[0]
    for i, p in enumerate(prices):
        m = 9 * 60 + 30 + 5 * i
        out.append({"t": "%sT%02d:%02d-05:00" % (day, m // 60, m % 60), "open": prev, "high": max(prev, p) + 0.05,
                    "low": min(prev, p) - 0.05, "close": p, "volume": 1})
        prev = p
    return out


class ScoreTests(unittest.TestCase):
    def test_range_reads_pick_the_side_of_the_flip(self):
        rows = bars5([100] * 11 + [98] * 13)      # the 2nd hour opens at 98
        sides = [r["side"] for r in levelscore.range_reads(rows, 99)]
        self.assertEqual(sides, ["positive", "negative"])

    def test_wall_stall_and_break(self):
        held = bars5([100, 100.5, 100.95, 100.9, 100.7, 100.6, 100.5, 100.4, 100.3])
        broke = bars5([100, 100.5, 100.95, 101.5, 101.8, 102, 102, 102, 102])
        self.assertEqual(levelscore.wall_reads(held, 101, None), [{"kind": "wall", "stalled": True}])
        self.assertEqual(levelscore.wall_reads(broke, 101, None), [{"kind": "wall", "stalled": False}])
        dip = bars5([100, 99.5, 99.0, 98.9, 98.5, 98.0, 97.5, 97.5, 97.5])
        self.assertEqual(levelscore.wall_reads(dip, 101, None), [{"kind": "control", "stalled": False}])  # mirror at 99
        self.assertEqual(levelscore.wall_reads(held, 99.5, None), [])      # a call wall under the open isn't scored

    def test_max_pain(self):
        rows = bars5([100, 99, 98])
        self.assertEqual(levelscore.pain_read(rows, 97), "right")
        self.assertEqual(levelscore.pain_read(rows, 103), "wrong")

    def test_report_waits_then_picks_the_winner_on_two_tests(self):
        a = {"range": [{"slot": 570, "side": "positive", "range_pct": 0.3}, {"slot": 570, "side": "negative", "range_pct": 0.6}],
             "walls": [{"kind": "wall", "stalled": True}, {"kind": "control", "stalled": False}], "pain": "right"}
        b = {"range": [{"slot": 570, "side": "positive", "range_pct": 0.6}, {"slot": 570, "side": "negative", "range_pct": 0.3}],
             "walls": [{"kind": "wall", "stalled": False}, {"kind": "control", "stalled": False}], "pain": "right"}
        hist = [{"day": "2026-11-%02d" % (d + 1), "symbol": "SPY", "v1": b, "v2": a} for d in range(25)]
        out = levelscore.report(hist[:5])
        self.assertEqual(out["verdict"], "collecting")
        out = levelscore.report(hist)
        self.assertEqual((out["verdict"], out["wins"]), ("v2_better", {"range": "v2", "walls": "v2", "pain": None}))
        self.assertEqual(out["v2"]["range_ratio"], 0.5)


class HistoryTests(unittest.TestCase):
    def test_only_days_with_both_versions_are_scored_and_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "levels").mkdir()
            snap = {"regime": "positive", "flip": 99, "call_wall": 101, "put_wall": 98, "max_pain": 99.5}
            both = {"regime": "positive", "built": DAY + "T09:00:00-05:00", "premarket": {"regime": "positive", "v1": snap, "v2": snap}}
            only = {"regime": "positive", "built": DAY + "T09:00:00-05:00", "premarket": {"regime": "positive"}}
            (root / "levels" / (DAY + ".json")).write_text(json.dumps({"SPY": both, "QQQ": only}))
            rows = bars5([100] * 24 + [100.5] * 54)
            with mock.patch.object(skills, "TRADER", root):
                out = levelscore.history(dt.datetime(2026, 12, 22, 10, tzinfo=NOW.tzinfo), load=lambda s, d: rows)
                again = levelscore.history(dt.datetime(2026, 12, 22, 10, tzinfo=NOW.tzinfo), load=lambda s, d: [])
            self.assertEqual([h["symbol"] for h in out], ["SPY"])
            self.assertEqual(again, out)                       # read back from engines/levels-<day>.json
            self.assertTrue((root / "engines" / ("levels-%s.json" % DAY)).exists())


if __name__ == "__main__":
    unittest.main()
