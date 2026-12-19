"""End to end: mark taken -> bid points -> sell all -> journal outcome -> points after the exit -> finish the day."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import held, liveapi, tradepath, tradestats  # noqa: E402
from tracker.clock import NY  # noqa: E402
from tests.test_tradestats import CFG  # noqa: E402


class FlowTests(unittest.TestCase):
    """Every read and write goes to an in-memory store: nothing here can touch your real trader/ files."""

    def setUp(self):
        self.files = {}
        read = lambda path, default=None: self.files.get(str(path), default)          # noqa: E731
        write = lambda path, data: self.files.__setitem__(str(path), data)              # noqa: E731
        self.prices = {}
        self.patches = [mock.patch.object(held, "read_json", read), mock.patch.object(held, "write_json", write),
                        mock.patch.object(tradepath, "read_json", read), mock.patch.object(tradepath, "write_json", write),
                        mock.patch.object(tradestats, "read_json", read),
                        mock.patch.object(tradepath.Path, "mkdir", lambda *a, **k: None),
                        mock.patch.object(tradepath, "prune", lambda *a, **k: 0),
                        mock.patch.object(liveapi.secure, "audit", lambda *a, **k: None),
                        mock.patch.object(liveapi, "_mark", lambda rec: self.prices.get("now")),
                        mock.patch("tracker.entryctx.snapshot", lambda rec, cfg, now: {"window": "open", "cost": 400, "max_order": 1000})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def at(self, h, m):
        return dt.datetime(2026, 12, 18, h, m, tzinfo=NY)

    def test_whole_day(self):
        with mock.patch("tracker.clock.now_ny", return_value=self.at(10, 30)):
            self.prices["now"] = 2.0
            out = liveapi.held_change({"op": "add", "symbol": "NVDA", "contract": "NVDA261218C00140000", "kind": "call",
                                       "expiry": "2026-12-18", "strike": 140, "qty": 2, "price": 2.0}, CFG)
        pid = out["id"]
        self.assertEqual(held.find_any(pid)[0]["context"]["window"], "open")
        for (h, m), px in (((10, 40), 1.65), ((10, 50), 2.1)):        # dips past the -15% stop
            self.prices["now"] = px
            liveapi.record_paths(self.at(h, m))
        with mock.patch("tracker.clock.now_ny", return_value=self.at(10, 51)):
            liveapi.held_change({"op": "sell", "id": pid, "qty": 2, "price": 2.1}, CFG)
        t = self.files[str(held.JOURNAL)]["trades"][0]
        self.assertTrue(t["outcome"]["stopped"])
        self.assertLess(t["outcome"]["day_peak_pct"], 30)
        for (h, m), px in (((11, 30), 2.6), ((13, 0), 2.9), ((16, 1), 9.9)):   # after the exit; 16:01 isn't recorded
            self.prices["now"] = px
            liveapi.record_paths(self.at(h, m))
        self.assertEqual(len(tradepath.load(pid)), 5)
        self.assertEqual(liveapi.finish_day("2026-12-18", CFG), 1)
        o = self.files[str(held.JOURNAL)]["trades"][0]["outcome"]
        self.assertEqual((o["day_peak_pct"], o["stop_cut_winner"], o["peak_pct"]), (45.0, True, 5.0))
        rows = tradestats.gather(CFG)
        st = tradestats.stats(rows, CFG)
        self.assertEqual((st["trades"], st["measured"], st["stop_cut_winner"], st["stopped"]["k"]), (1, 1, 1, 1))


if __name__ == "__main__":
    unittest.main()
