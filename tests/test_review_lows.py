"""Small fixes from the 2026-12-05 review (LOW findings). Temp folders only: no trader/, no network, no Keychain."""

import datetime as dt
import gzip
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import dashboard, held, journal, server  # noqa: E402


def load_skill(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / "skills" / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DashboardLockCountsUnsyncedFillsTests(unittest.TestCase):
    """L1: the dashboard's lock sees fills that aren't in journal.json yet, like the Today strip does."""

    def test_two_unsynced_losses_lock_the_dashboard(self):
        today = "2026-12-04"
        fills = []
        for i, sym in enumerate(("AAPL", "MSFT")):
            fills += [{"status": "filled", "symbol": sym, "side": "buy", "qty": "1", "price": 100, "date": today,
                       "at": "%sT10:%02d:00-05:00" % (today, 10 + i)},
                      {"status": "filled", "symbol": sym, "side": "sell", "qty": "1", "price": 90, "date": today,
                       "at": "%sT10:%02d:00-05:00" % (today, 30 + i)}]
        with tempfile.TemporaryDirectory() as tmp:
            trader = Path(tmp)
            (trader / "state").mkdir()
            (trader / "state" / "broker.json").write_text(json.dumps({"orders": fills}))
            with mock.patch.object(dashboard, "TRADER", trader):
                html = dashboard.section_habits(dt.datetime(2026, 12, 4, 11, 0), {"no_entries_before": "10:00"})
        self.assertIn("LOCKED today", html)


class HeldStopUsesYourStopPctTests(unittest.TestCase):
    """L2: a closed desk option's journal stop follows options_stop_loss_pct, not a fixed 15%."""

    REC = {"id": "abc", "symbol": "NVDA", "contract": "NVDA261204C00180000", "kind": "call", "entry": 2.0,
           "opened": "2026-11-30T10:20:00", "sells": [{"qty": 1, "price": 2.6, "at": "2026-11-30T10:40:00"}]}

    def test_default_is_15_percent(self):
        self.assertEqual(held.as_trade(self.REC)["stop"], 1.7)

    def test_your_stop_pct_is_used(self):
        self.assertEqual(held.as_trade(self.REC, stop_pct=25)["stop"], 1.5)

    def test_to_journal_passes_it_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = held.to_journal(self.REC, Path(tmp) / "journal.json", stop_pct=20)
        self.assertEqual(t["stop"], 1.6)


class ManualTradesInTheSameMinuteTests(unittest.TestCase):
    """L4: two hand-entered trades with the same date, symbol and entry time are both kept."""

    def test_second_trade_gets_its_own_id(self):
        a = journal.manual_trade("AAPL", "2026-12-04", "10:35", 100, 101, 1)
        b = journal.manual_trade("AAPL", "2026-12-04", "10:35", 100, 99, 2)
        rows = journal.add_manual([], a)
        rows = journal.add_manual(rows, b)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({t["id"] for t in rows}), 2)

    def test_add_manual_does_not_change_its_input(self):
        a = journal.manual_trade("AAPL", "2026-12-04", "10:35", 100, 101, 1)
        existing = [dict(a)]
        journal.add_manual(existing, a)
        self.assertEqual(existing, [a])


class RunParamsMustBeAnObjectTests(unittest.TestCase):
    """L5: params that aren't a JSON object are a 400 (BadInput), not a 500."""

    def test_list_params_are_bad_input(self):
        for bad in ([], ["x"], "text", 3):
            with self.assertRaises(server.BadInput):
                server.start_job("status", bad, None)


class NewsGzipLimitTests(unittest.TestCase):
    """L6: a gzip answer that inflates past the cap is refused instead of filling memory."""

    news = load_skill("trader_news_for_lows", "trader-news/news.py")

    def test_small_gzip_is_read(self):
        self.assertEqual(self.news.gunzip_capped(gzip.compress(b"hello"), 100), b"hello")

    def test_gzip_bomb_is_refused(self):
        bomb = gzip.compress(b"\0" * 200_000)
        with self.assertRaises(self.news.NewsError):
            self.news.gunzip_capped(bomb, 100_000)


if __name__ == "__main__":
    unittest.main()
