"""Chart confirmation instead of a block, the session-open rule, and the tighter straddle check."""
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker import chartwait, flow, playfilters, playreads, plays, playscan, shadows  # noqa: E402
from test_plays import EXP, agree_reads, at, chain, fresh_opt  # noqa: E402


def bar(hh, mm, o, h, l, c, v=1000):
    return {"t": "2026-12-02T%02d:%02d-05:00" % (hh, mm), "open": o, "high": h, "low": l, "close": c, "volume": v}




def series(closes, start=(9, 35)):
    h, m = start
    out = [bar(9, 30, 391.6, 391.9, 387.5, 388.1, 5000)]
    for c in closes:
        out.append(bar(h, m, c, c + 0.2, c - 0.2, c))
        h, m = (h + 1, 0) if m == 55 else (h, m + 5)
    return out


class OpenRuleTests(unittest.TestCase):
    def test_opening_spike_no_longer_decides_the_day(self):
        rows = series([386.5] * 10 + [388.3, 389.0, 390.0, 391.0, 391.8])
        words = lambda n: {rule: playreads.chart("call", rows[:n], rule)["word"] for rule in playreads.CHART_RULES}  # noqa: E731
        self.assertEqual(words(12)["strict"], "mixed")                  # above VWAP, under the 391.6 first print
        self.assertEqual(words(12)["vwap"], "supportive")
        self.assertEqual(playreads.session_open(rows, "first_bar"), round((391.9 + 387.5 + 388.1) / 3, 4))
        first_ok = next(n for n in range(2, len(rows) + 1) if playreads.chart("call", rows[:n], "first_bar")["ok"])
        strict_ok = next(n for n in range(2, len(rows) + 1) if playreads.chart("call", rows[:n], "strict")["ok"])
        vwap_ok = next(n for n in range(2, len(rows) + 1) if playreads.chart("call", rows[:n], "vwap")["ok"])
        self.assertLess(vwap_ok, first_ok)
        self.assertLess(first_ok, strict_ok)
        self.assertEqual(set(playreads.charts("call", rows)), set(playreads.CHART_RULES))


class PairingTests(unittest.TestCase):
    def b(self, key, prem, side="ask"):
        return {"key": key, "kind": "call" if key[0] == "C" else "put", "strike": float(key[1:]), "premium": prem, "side": side}

    def test_tight_straddle(self):
        c, p = self.b("C390", 100000), self.b("P390", 90000)
        self.assertEqual(playfilters.pairing_v2(c, [p], 150000), "straddle")

    def test_near_strike_or_small_share_is_only_a_possible_pair(self):
        c = self.b("C390", 100000)
        self.assertEqual(playfilters.pairing_v2(c, [self.b("P387.5", 100000)], 200000), "possible pair")
        self.assertEqual(playfilters.pairing_v2(c, [self.b("P390", 100000)], 1000000), "possible pair")   # 20% share
        self.assertEqual(playfilters.pairing_v2(c, [self.b("P390", 60000)], 160000), "possible pair")     # ratio 0.6
        self.assertIsNone(playfilters.pairing_v2(c, [self.b("P390", 100000, "bid")], 200000))           # opposite sides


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

    def flag(self, d, when, rows, reads):
        w = [{"symbol": "INTC", "expiry": plays.expiry_ts(EXP), "tick": {"t": "10:55:00", "spot": 61.6, "d": d}}]
        return playscan.flag(w, when, self.path, lambda s, e: chain(*rows), lambda *a: reads)


AGAINST = {**agree_reads(), "chart": {"ok": False, "word": "mixed"}}


class WaitTests(Base):
    def test_chart_only_block_waits_then_posts_at_the_price_then(self):
        self.assertEqual(self.flag({"C61": [65000, 0]}, at(10, 55), ([fresh_opt(61, 0.95, 1.0)],), AGAINST), [])
        waiting, _ = chartwait.due(at(11, 0))
        self.assertEqual((len(waiting), waiting[0]["first_at"]), (1, "10:55"))
        self.assertEqual(playscan.confirm_waiting(at(11, 0), self.path, lambda s, e: chain([fresh_opt(61, 1.1, 1.2)]),
                                                  lambda *a: AGAINST), [])          # chart still against: keeps waiting
        made = playscan.confirm_waiting(at(11, 5), self.path, lambda s, e: chain([fresh_opt(61, 1.2, 1.3)]),
                                        lambda *a: agree_reads())
        self.assertEqual(len(made), 1)
        p = made[0]
        self.assertEqual((p["entry"], p["chart_wait"]["first_at"], p["chart_wait"]["confirmed_at"]), (1.25, "10:55", "11:05"))
        self.assertIn("chart confirmed late", p["tags"])
        self.assertEqual(chartwait.load(), [])

    def test_a_new_burst_restarts_the_wait_and_time_runs_out(self):
        self.flag({"C61": [65000, 0]}, at(10, 0), ([fresh_opt(61, 0.95, 1.0)],), AGAINST)
        self.flag({"C61": [65000, 0]}, at(10, 15), ([fresh_opt(61, 0.95, 1.0)],), AGAINST)
        waiting, gone = chartwait.due(at(10, 30))
        self.assertEqual((len(waiting), len(gone), waiting[0]["bursts"], waiting[0]["first_at"]), (1, 0, 2, "10:00"))
        self.assertEqual(playscan.confirm_waiting(at(10, 36), self.path, lambda s, e: chain([]), lambda *a: AGAINST), [])
        self.assertEqual(chartwait.load(), [])
        self.assertTrue(any(w.startswith("chart never confirmed") for w, _ in playscan.log_summary("2026-12-02")["why_not"]))

    def test_other_failing_reads_still_block_outright(self):
        r = {**AGAINST, "strength": {"ok": False, "gap": -0.4}}
        self.flag({"C61": [65000, 0]}, at(10, 55), ([fresh_opt(61, 0.95, 1.0)],), r)
        self.assertEqual(chartwait.load(), [])


class PrimePauseTests(Base):
    def test_chop_pauses_the_prime_tag_not_the_play(self):
        rows = ([fresh_opt(61, 0.95, 1.0)],)
        with mock.patch.object(playscan, "_checks", return_value={"aligned flow": True, "liquid pricing": True}):
            calm = self.flag({"C61": [65000, 0]}, at(10, 55), rows, agree_reads())[0]
            with mock.patch.object(playscan, "context_data", return_value={"rvol": 2.0, "tape": {"state": "chop"}}):
                self.path.unlink()
                chop = self.flag({"C61": [65000, 0]}, at(11, 25), rows, agree_reads())[0]
        self.assertTrue(calm["prime"])
        self.assertIsNone(calm["prime_paused"])
        self.assertEqual((chop["prime_paused"], chop["tape"], chop["prime"]), ("Chop", "chop", False))
        self.assertIn("Prime paused: chop", chop["tags"])


class StraddleTagTests(Base):
    def test_old_straddle_now_posts_with_tags(self):
        rows = ([fresh_opt(61, 0.95, 1.0)], [{**fresh_opt(61.5, 0.95, 1.0), "contractSymbol": "INTC261204P00061500"}])
        made = self.flag({"C61": [65000, 0], "P61.5": [60000, 0]}, at(10, 55), rows, agree_reads())
        call = next(p for p in made if p["kind"] == "call")
        self.assertIn("possible pair", call["tags"])
        self.assertIn("old rule: straddle", call["tags"])
        self.assertEqual(call["pair_check"], {"old": "straddle", "v2": "possible pair"})
        self.assertEqual(call["alert_quote"]["ask"], 1.0)          # kept even after live quotes replace "quote"
        self.assertIn("evidence", call)

    def test_old_rule_setting_brings_the_block_back(self):
        self.cfg = {"pair_rule": "old"}
        rows = ([fresh_opt(61, 0.95, 1.0)], [{**fresh_opt(61.5, 0.95, 1.0), "contractSymbol": "INTC261204P00061500"}])
        self.assertEqual(self.flag({"C61": [65000, 0], "P61.5": [60000, 0]}, at(10, 55), rows, agree_reads()), [])


if __name__ == "__main__":
    unittest.main()
