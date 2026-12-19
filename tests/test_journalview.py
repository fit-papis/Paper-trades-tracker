"""The journal list on the new Desk and removing a hand-added trade, all in memory."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import journalview as jv  # noqa: E402

P = Path("/nowhere/journal.json")


def journal():
    return {"trades": [
        {"id": "manual-abc", "source": "manual", "kind": "option", "date": "2026-12-17", "entry_time": "10:05",
         "symbol": "NVDA", "label": "NVDA 140C", "entry": 2.0, "qty_start": 2,
         "sells": [{"qty": 2, "price": 2.5}]},
        {"id": "held-aaaa0001", "source": "tracker", "kind": "option", "date": "2026-12-18", "symbol": "SPY",
         "opened": "2026-12-18T09:50-05:00", "entry": 1.0, "sells": [{"qty": 1, "price": 0.8}]},
        {"id": "2026-12-16-AAPL-10:30-manual", "source": "fill", "kind": "stock", "date": "2026-12-16",
         "entry_time": "10:30", "symbol": "AAPL", "entry": 100, "exit": 101, "qty": 10},
    ]}


def gather(_cfg):
    return [{"id": "manual-abc", "status": "closed"}, {"id": "aaaa0001", "status": "closed"},
            {"id": "bbbb0002", "status": "open", "date": "2026-12-18", "entry_time": "11:00", "symbol": "QQQ",
             "label": "QQQ 520P", "side": "put", "qty": 1, "entry": 3.0, "pnl": None, "grade": None, "why": ""}]


class PageTests(unittest.TestCase):
    def test_newest_first_with_pnl_and_drawer_ids(self):
        with mock.patch.object(jv, "read_json", return_value=journal()):
            d = jv.page(P, {}, gather)
        self.assertEqual([r["symbol"] for r in d["trades"]], ["QQQ", "SPY", "NVDA", "AAPL"])
        nvda, spy, aapl = d["trades"][2], d["trades"][1], d["trades"][3]
        self.assertEqual((nvda["pnl"], nvda["exit"], nvda["drawer"], nvda["removable"]), (100.0, 2.5, "manual-abc", True))
        self.assertEqual((spy["drawer"], spy["removable"], spy["time"]), ("aaaa0001", False, "09:50"))
        self.assertEqual((aapl["pnl"], aapl["drawer"], aapl["kind"]), (10.0, None, "stock"))
        self.assertEqual(d["trades"][0]["status"], "open")


class RemoveTests(unittest.TestCase):
    def test_removes_only_hand_added(self):
        store = {"j": journal()}
        with mock.patch.object(jv, "read_json", side_effect=lambda p: store["j"]), \
                mock.patch.object(jv, "write_json", side_effect=lambda p, d: store.update(j=d)):
            out = jv.remove("manual-abc", P)
            self.assertEqual(out["label"], "NVDA 140C")
            self.assertEqual([t["id"] for t in store["j"]["trades"]], ["held-aaaa0001", "2026-12-16-AAPL-10:30-manual"])
            with self.assertRaisesRegex(ValueError, "by hand"):
                jv.remove("held-aaaa0001", P)
            with self.assertRaisesRegex(ValueError, "isn't in"):
                jv.remove("manual-zzz", P)
        self.assertEqual(len(store["j"]["trades"]), 2)


if __name__ == "__main__":
    unittest.main()
