"""The short review after each closed trade: checks, where it is saved, and the weekly summary on Results."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import held, journalview, liveapi, tradeadd, tradepath, tradereview, tradestats  # noqa: E402
from tracker.clock import NY  # noqa: E402
from tests.test_tradestats import CFG  # noqa: E402


class CleanTests(unittest.TestCase):
    def test_folds_whitespace_and_drops_blanks_and_control_characters(self):
        out = tradereview.clean({"went_right": "  waited for\nthe close \x07 ", "would_change": "   ", "other": "x"})
        self.assertEqual(out, {"went_right": "waited for the close"})

    def test_limits_and_types(self):
        self.assertEqual(tradereview.clean(None), {})
        self.assertEqual(tradereview.clean("nope"), {})
        self.assertEqual(len(tradereview.clean({"would_change": "x" * 200})["would_change"]), 200)
        with self.assertRaisesRegex(ValueError, "under 200"):
            tradereview.clean({"would_change": "x" * 201})
        with self.assertRaisesRegex(ValueError, "must be text"):
            tradereview.clean({"went_right": ["a"]})

    def test_reviewed_and_answers(self):
        self.assertFalse(tradereview.reviewed({}))
        self.assertTrue(tradereview.reviewed({"grade": "B"}))
        self.assertTrue(tradereview.reviewed({"would_change": "size down"}))
        self.assertEqual(tradereview.answers({"went_right": "a"}), {"went_right": "a", "would_change": ""})


class WeeklyTests(unittest.TestCase):
    def test_counts_share_followed_and_pnl_split(self):
        rows = [{"date": "2026-12-21", "pnl": 120.0, "grade": "A", "status": "closed"},
                {"date": "2026-12-23", "pnl": -60.0, "grade": "C", "status": "closed"},
                {"date": "2026-12-24", "pnl": -15.0, "grade": "B", "status": "closed", "went_right": "small size"},
                {"date": "2026-12-24", "pnl": 40.0, "status": "closed"},                      # not reviewed
                {"date": "2026-12-24", "pnl": 10.0, "grade": "A", "status": "open"},          # still open: left out
                {"date": "2026-12-16", "pnl": 30.0, "grade": "A", "status": "closed"},
                {"date": "2026-12-15", "pnl": None, "grade": "A", "status": "closed"}]        # no P&L: left out
        out = tradereview.weekly(rows)
        self.assertEqual([w["week"] for w in out], ["2026-12-21", "2026-12-14"])
        w = out[0]
        self.assertEqual((w["closed"], w["reviewed"], w["graded"], w["followed"], w["followed_pct"]), (4, 3, 3, 1, 33))
        self.assertEqual((w["pnl_followed"], w["pnl_not"]), (120.0, -75.0))
        self.assertEqual((out[1]["followed_pct"], out[1]["pnl_not"]), (100, None))

    def test_no_grades_and_empty(self):
        self.assertEqual(tradereview.weekly([]), [])
        w = tradereview.weekly([{"date": "2026-12-24", "pnl": 5.0}])[0]
        self.assertEqual((w["reviewed"], w["followed_pct"], w["pnl_followed"]), (0, None, None))

    def test_keeps_the_newest_weeks(self):
        rows = [{"date": (dt.date(2026, 1, 5) + dt.timedelta(weeks=k)).isoformat(), "pnl": 1.0} for k in range(12)]
        self.assertEqual(len(tradereview.weekly(rows)), tradereview.WEEKS_SHOWN)
        self.assertEqual(tradereview.weekly(rows)[0]["week"], "2026-03-23")


class SavedWithTheTradeTests(unittest.TestCase):
    """Every read and write goes to an in-memory store: nothing here can touch your real trader/ files."""

    def setUp(self):
        self.files = {}
        read = lambda path, default=None: self.files.get(str(path), default)          # noqa: E731
        write = lambda path, data: self.files.__setitem__(str(path), data)              # noqa: E731
        self.patches = [mock.patch.object(held, "read_json", read), mock.patch.object(held, "write_json", write),
                        mock.patch.object(tradepath, "read_json", read), mock.patch.object(tradepath, "write_json", write),
                        mock.patch.object(tradestats, "read_json", read),
                        mock.patch.object(tradepath.Path, "mkdir", lambda *a, **k: None),
                        mock.patch.object(tradepath, "prune", lambda *a, **k: 0),
                        mock.patch.object(liveapi.secure, "audit", lambda *a, **k: None),
                        mock.patch.object(liveapi, "_mark", lambda rec: None),
                        mock.patch("tracker.entryctx.snapshot", lambda rec, cfg, now: {"window": "open"})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def at(self, h, m):
        return dt.datetime(2026, 12, 18, h, m, tzinfo=NY)

    def _add(self):
        with mock.patch("tracker.clock.now_ny", return_value=self.at(10, 30)):
            return liveapi.held_change({"op": "add", "symbol": "NVDA", "contract": "NVDA261218C00140000", "kind": "call",
                                        "expiry": "2026-12-18", "strike": 140, "qty": 2, "price": 2.0}, CFG)["id"]

    def test_selling_the_last_contracts_saves_the_review_in_the_journal(self):
        pid = self._add()
        with mock.patch("tracker.clock.now_ny", return_value=self.at(10, 50)):
            liveapi.held_change({"op": "sell", "id": pid, "qty": 2, "price": 2.4, "grade": "B",
                                 "went_right": "Waited for the 5-min close", "would_change": "Sell the first step sooner"}, CFG)
        t = self.files[str(held.JOURNAL)]["trades"][0]
        self.assertEqual((t["grade"], t["went_right"], t["would_change"]),
                         ("B", "Waited for the 5-min close", "Sell the first step sooner"))
        liveapi.finish_day("2026-12-18", CFG)            # re-saves the trade after 4 PM: the review stays
        self.assertEqual(self.files[str(held.JOURNAL)]["trades"][0]["went_right"], "Waited for the 5-min close")
        rows = tradestats.gather(CFG)
        self.assertEqual(rows[0]["would_change"], "Sell the first step sooner")
        self.assertEqual(tradestats.stats(rows, CFG)["reviews"][0]["reviewed"], 1)
        jrow = journalview._row(self.files[str(held.JOURNAL)]["trades"][0], {})
        self.assertEqual((jrow["grade"], jrow["went_right"]), ("B", "Waited for the 5-min close"))

    def test_no_review_keeps_old_shape_and_a_bad_one_saves_nothing(self):
        pid = self._add()
        with mock.patch("tracker.clock.now_ny", return_value=self.at(10, 50)):
            with self.assertRaises(ValueError):
                liveapi.held_change({"op": "sell", "id": pid, "qty": 2, "price": 2.4, "would_change": "x" * 300}, CFG)
            self.assertEqual(held.find_any(pid)[0]["qty_left"], 2)     # nothing sold
            liveapi.held_change({"op": "sell", "id": pid, "qty": 2, "price": 2.4}, CFG)
        t = self.files[str(held.JOURNAL)]["trades"][0]
        self.assertNotIn("went_right", t)
        self.assertNotIn("would_change", t)
        self.assertEqual(tradestats.gather(CFG)[0]["went_right"], "")


class TypedTradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "journal.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_form_and_csv_carry_the_review(self):
        trade = {"date": "2026-12-18", "entry_time": "10:42", "symbol": "NVDA", "side": "call", "strike": "140",
                 "expiry": "2026-12-19", "contracts": "2", "entry": "1.85", "exit": "2.40", "grade": "A",
                 "went_right": "Took the plan", "would_change": ""}
        tradeadd.add_one(trade, self.path, 15, today=dt.date(2026, 12, 24))
        csv = ("date,entry_time,symbol,side,strike,expiry,contracts,entry,exit,would_change\n"
               "2026-12-17,10:00,AMD,put,120,2026-12-19,1,1.00,0.80,Skip the first hour\n")
        tradeadd.import_csv(csv, self.path, 15, today=dt.date(2026, 12, 24))
        page = journalview.page(self.path, CFG, gather=lambda cfg: [], today=dt.date(2026, 12, 24))
        by = {r["symbol"]: r for r in page["trades"]}
        self.assertEqual((by["NVDA"]["went_right"], by["NVDA"]["would_change"]), ("Took the plan", ""))
        self.assertEqual(by["AMD"]["would_change"], "Skip the first hour")

    def test_too_long_review_is_refused(self):
        trade = {"date": "2026-12-18", "entry_time": "10:42", "symbol": "NVDA", "side": "call", "strike": "140",
                 "expiry": "2026-12-19", "contracts": "2", "entry": "1.85", "exit": "2.40", "went_right": "y" * 201}
        with self.assertRaisesRegex(ValueError, "under 200"):
            tradeadd.add_one(trade, self.path, 15, today=dt.date(2026, 12, 24))
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
