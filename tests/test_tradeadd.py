"""Hand-added and imported trades go to a temp journal here, never your real one."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import tradeadd, tradestats  # noqa: E402
from tracker.skills import read_json  # noqa: E402

TODAY = dt.date(2026, 12, 19)
ROW = {"date": "2026-12-18", "entry_time": "10:42", "symbol": "nvda", "side": "Call", "strike": "140", "expiry": "2026-12-19",
       "contracts": "2", "entry": "1.85", "exit": "2.40", "exit_time": "11:15", "why": "range break", "grade": "a"}


class TradeAddTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "journal.json"

    def test_one_trade_lands_once_with_contract_and_pnl(self):
        out = tradeadd.add_one(ROW, self.path, 15, TODAY)
        again = tradeadd.add_one(ROW, self.path, 15, TODAY)
        self.assertEqual((out["added"], again["added"]), (1, 0))
        t = read_json(self.path)["trades"][0]
        self.assertEqual((t["contract"], t["label"], t["side"], t["grade"], t["stop"]), ("NVDA261219C00140000", "NVDA 140C · Dec 19", "call", "A", 1.57))
        self.assertEqual(tradestats.pnl(t), 110.0)
        from tracker import server
        self.assertTrue(server.TRADE_ID_RE.fullmatch(t["id"]))   # the drawer can open it

    def test_bad_rows_are_refused_with_a_reason(self):
        for change, why in (({"side": "short"}, "side"), ({"date": "2026-12-20"}, "future"), ({"expiry": "2026-12-17"}, "expiry"),
                            ({"contracts": "1.5"}, "whole"), ({"entry": "0"}, "entry price"), ({"exit_time": "10:00"}, "before"),
                            ({"symbol": "<b>"}, "ticker"), ({"entry_time": "3:00"}, "between"), ({"strike": ""}, "missing")):
            with self.assertRaises(ValueError) as e:
                tradeadd.build({**ROW, **change}, TODAY, 15)
            self.assertIn(why, str(e.exception))

    def test_csv_twice_adds_nothing_the_second_time(self):
        text = tradeadd.TEMPLATE + "2026-12-18,13:05,SPY,put,700,2026-12-18,1,0.80,0.60,,,\n2026-12-18,13:05,SPY,straddle,700,2026-12-18,1,1,1,,,\n"
        first = tradeadd.import_csv(text, self.path, 15, TODAY)
        second = tradeadd.import_csv(text, self.path, 15, TODAY)
        self.assertEqual((first["added"], first["skipped"], [r["line"] for r in first["rejected"]]), (2, 0, [4]))
        self.assertEqual((second["added"], second["skipped"]), (0, 2))
        self.assertEqual(len(read_json(self.path)["trades"]), 2)

    def test_wrong_header_writes_nothing(self):
        with self.assertRaises(ValueError):
            tradeadd.import_csv("Symbol,Qty\nNVDA,1\n", self.path, 15, TODAY)
        self.assertFalse(self.path.exists())

    def test_imported_trades_show_in_results_as_unpriced(self):
        tradeadd.import_csv(tradeadd.TEMPLATE, self.path, 15, TODAY)
        rows = tradestats.gather({}, load_journal=lambda: read_json(self.path), load_held=lambda: {"open": []}, load_path=lambda pid: [])
        self.assertEqual((len(rows), rows[0]["outcome"], rows[0]["pnl"]), (1, None, 110.0))

    def test_recap_and_drawer_take_a_trade_with_no_entry_context(self):
        from tracker import recap
        tradeadd.add_one(ROW, self.path, 15, TODAY)
        rows = tradestats.gather({}, load_journal=lambda: read_json(self.path), load_held=lambda: {"open": []}, load_path=lambda pid: [])
        r = recap.build(rows, {}, "2026-12-18", None)
        self.assertEqual((r["tiles"]["trades"], r["tiles"]["rules_broken"], r["groups"][0]["band"]), (1, 0, "unpriced"))
        d = tradestats.detail(rows, rows[0]["id"])
        self.assertEqual([c["ok"] for c in d["rules"]], [None])


if __name__ == "__main__":
    unittest.main()
