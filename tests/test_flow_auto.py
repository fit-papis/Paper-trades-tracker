"""The automatic part of the flow list: your list first, then index funds and your board, capped; removed tickers
stay out; fewer tickers while Yahoo pushes back."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import flow, netguard  # noqa: E402

BOARD = [("NVDA", "held"), ("AMD", "focus"), ("TSLA", "watch"), ("PLTR", "watch")]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for p in (mock.patch.object(flow, "LIST_PATH", root / "flow.json"), mock.patch.object(flow, "TRADER", root),
                  mock.patch.object(flow, "FLOW_DIR", root / "flow"),
                  mock.patch.object(netguard, "STATE", root / "backoff.json")):
            p.start()
            self.addCleanup(p.stop)
        self.root = root

    def syms(self, items):
        return [i["symbol"] for i in items]


class ListTests(Base):
    def test_order_your_list_then_indexes_then_board_capped(self):
        flow.add("QQQ")
        items, skipped = flow.poll_list(BOARD, {"flow_max": 5})
        self.assertEqual(self.syms(items), ["QQQ", "SPY", "IWM", "NVDA", "AMD"])
        self.assertEqual([i["source"] for i in items], ["yours", "index", "index", "held", "focus"])
        self.assertEqual(self.syms(skipped), ["TSLA", "PLTR"])

    def test_removed_stays_out_until_added_by_hand(self):
        flow.remove("NVDA")
        self.assertNotIn("NVDA", self.syms(flow.poll_list(BOARD, {})[0]))
        flow.add("NVDA")
        items = flow.poll_list(BOARD, {})[0]
        self.assertEqual(items[0], {"symbol": "NVDA", "expiry": None, "source": "yours"})
        self.assertEqual(json.loads((self.root / "flow.json").read_text())["removed"], [])

    def test_removals_before_this_version_come_from_the_audit_log(self):
        (self.root / "flow.json").write_text(json.dumps({"symbols": [{"symbol": "QQQ", "expiry": None}]}))
        (self.root / "audit.jsonl").write_text("\n".join(json.dumps(r) for r in [
            {"action": "POST /api/flow", "detail": {"op": "add", "symbol": "NVDA, TSLA"}},
            {"action": "POST /api/flow", "detail": {"op": "remove", "symbol": "NVDA"}},
            {"action": "POST /api/flow", "detail": {"op": "remove", "symbol": "TSLA"}},
            {"action": "POST /api/flow", "detail": {"op": "add", "symbol": "TSLA"}},
            {"action": "POST /api/flow", "detail": {"op": "remove", "symbol": "TSLA"}}]) + "\nnot json\n")
        self.assertEqual(flow.removed(), ["NVDA", "TSLA"])
        self.assertEqual(self.syms(flow.poll_list(BOARD, {})[0]), ["QQQ", "SPY", "IWM", "AMD", "PLTR"])

    def test_auto_off_reads_only_your_list_and_never_reads_the_board(self):
        flow.add("QQQ")
        board = mock.Mock(side_effect=AssertionError("board read"))
        self.assertEqual(self.syms(flow.poll_list(board, {"flow_auto": False})[0]), ["QQQ"])

    def test_limited_reads_your_list_and_says_what_was_skipped(self):
        flow.add("QQQ")
        items, skipped = flow.poll_list(BOARD, {}, limited=True)
        self.assertEqual(self.syms(items), ["QQQ"])
        self.assertIn("SPY", self.syms(skipped))
        self.assertTrue(skipped[0]["why"].startswith("Yahoo pushed back"))


class CollectorTests(Base):
    def test_pushback_reads_fewer_tickers_for_a_while(self):
        flow.add("QQQ")
        read = []

        def fetch(s, e, age):
            read.append(s)
            raise RuntimeError("no data in test")
        col = flow.Collector(fetch=fetch)
        col.board = lambda day: BOARD
        with mock.patch.object(flow, "config", lambda: {}):
            col.poll()
            self.assertIn("NVDA", read)
            netguard.pushed_back(429)
            read.clear()
            col.poll()
            self.assertEqual(read, ["QQQ"])
            self.assertIn("NVDA", self.syms(col.skipped))
            netguard.ok()
            read.clear()
            col.poll()                      # still held back for PUSHBACK_HOLD_S after Yahoo recovers
            self.assertEqual(read, ["QQQ"])
            col.pushback_until = time.time() - 1
            read.clear()
            col.poll()
            self.assertIn("NVDA", read)


if __name__ == "__main__":
    unittest.main()
