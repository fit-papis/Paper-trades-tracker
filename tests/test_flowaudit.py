"""Flow audit: quote counts, poll notes, gaps and coverage state; the collector writes it without changing ticks."""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import flow, flowaudit as fa  # noqa: E402


_AUTO_OFF = mock.patch.object(flow, "config", lambda: {"flow_auto": False})   # these tests cover your own list only


def setUpModule():
    _AUTO_OFF.start()


def tearDownModule():
    _AUTO_OFF.stop()


NY = flow.NY
EXPIRY = 1794528000


def at(hh, mm, ss=0, day=13):
    return dt.datetime(2026, 11, day, hh, mm, ss, tzinfo=NY)


def row(strike, volume, last, bid, ask, traded=None):
    return {"strike": strike, "volume": volume, "lastPrice": last, "bid": bid, "ask": ask,
            "lastTradeDate": int((traded or at(10, 0)).timestamp())}


def chain(calls, puts=()):
    return {"expiry": EXPIRY, "expirations": [EXPIRY], "quote": {"regularMarketPrice": 162.0},
            "calls": list(calls), "puts": list(puts)}


class QuoteCountTests(unittest.TestCase):
    def test_counts_how_each_traded_row_was_sided(self):
        prev = {"C1": [10, 1, 1, 1.1], "C2": [10, 1, 1, 1.1], "C3": [10, 1, 1, 1.1], "C4": [50, 1, 1, 1.1],
                "C5": [10, 1, 1, 1.1], "C6": [10, 1, 1, 1.1]}
        cur = {"C1": [20, 1.05, 1.0, 1.1],      # usable quote
               "C2": [20, 1.0, 0, 0],           # no quote: side from the price change
               "C3": [20, 1.0, 1.2, 1.1],       # crossed
               "C4": [40, 1.0, 1.0, 1.1],       # volume went backwards (an older copy)
               "C5": [20, 1.0, 0.5, 1.5],       # wide spread, still sided by quote
               "C6": [10, 1.0, 1.0, 1.1],       # nothing new
               "C7": [5, 1.0, 1.0, 1.1]}        # new today
        c = fa.quote_counts(prev, cur)
        self.assertEqual(c, {"traded": 5, "by_quote": 3, "no_quote": 1, "crossed": 1, "wide": 1, "backwards": 1})


E = EXPIRY


class NoteTests(unittest.TestCase):
    def test_notes_build_up_without_changing_the_old_doc(self):
        d1 = fa.note(None, at(9, 31), ok=True, expiry=E, source="yahoo", counts={"traded": 2, "by_quote": 2})
        d2 = fa.note(d1, at(9, 32), ok=False, error="HTTP 429")
        d3 = fa.note(d2, at(9, 33), ok=True, expiry=E, source="yahoo", reset=True)
        e = d3["expiries"][str(E)]
        self.assertEqual(d1["expiries"][str(E)]["polls_ok"], 1)
        self.assertEqual((e["polls_ok"], d3["polls_failed"], e["resets"]), (2, 1, 1))
        self.assertEqual(e["looks"], ["09:31", "09:33"])
        self.assertEqual(d3["failed"], [{"t": "09:32:00", "error": "HTTP 429"}])
        self.assertEqual(e["counts"]["by_quote"], 2)
        self.assertEqual((d3["policy"], d3["method"], e["delayed"]), (fa.POLICY, "chain_diff", True))

    def test_one_look_per_minute(self):
        d = fa.note(None, at(9, 31, 5), ok=True, expiry=E)
        d = fa.note(d, at(9, 31, 40), ok=True, expiry=E)       # a second collector in the same minute
        self.assertEqual(d["expiries"][str(E)]["looks"], ["09:31"])

    def test_lists_are_capped(self):
        d = None
        for k in range(fa.MAX_FAILED + 5):
            d = fa.note(d, at(10, 0) + dt.timedelta(seconds=k), ok=False, error="x" * 500)
        self.assertEqual(len(d["failed"]), fa.MAX_FAILED)
        self.assertLessEqual(len(d["failed"][0]["error"]), 200)

    def test_damaged_doc_starts_over(self):
        for junk in ([1, 2], {"expiries": []}, {"looks": "x"}, "text"):
            d = fa.note(junk, at(9, 31), ok=True, expiry=E)
            self.assertEqual(d["expiries"][str(E)]["polls_ok"], 1)


class SummaryTests(unittest.TestCase):
    def looks(self, minutes, day=13, restarted=False):
        d = None
        for hh, mm in minutes:
            d = fa.note(d, at(hh, mm, day=day), ok=True, expiry=E, source="yahoo", restarted=restarted)
        return d

    def test_full_day_is_complete(self):
        mins = [(9 + (30 + k) // 60, (30 + k) % 60) for k in range(0, 391)]   # 9:30 to 16:00
        s = fa.summary(self.looks(mins), at(17, 0), "2026-11-13", E)
        self.assertEqual(s["state"], "complete")
        self.assertEqual(s["gaps"], [])
        self.assertEqual((s["from"], s["to"]), ("9:30", "16:00"))

    def test_late_start_gap_and_early_stop(self):
        mins = [(10, 0), (10, 1), (10, 2), (10, 10), (10, 11)]
        s = fa.summary(self.looks(mins), at(17, 0), "2026-11-13", E)
        self.assertEqual(s["state"], "partial")
        self.assertEqual(s["gaps"], [["9:30", "10:00"], ["10:02", "10:10"], ["10:11", "16:00"]])

    def test_looks_outside_the_session_make_no_gaps(self):
        mins = [(8, 0), (8, 1)] + [(9 + (30 + k) // 60, (30 + k) % 60) for k in range(0, 391)] + [(16, 19), (18, 0)]
        s = fa.summary(self.looks(mins), at(18, 5), "2026-11-13", E)
        self.assertEqual((s["state"], s["gaps"]), ("complete", []))

    def test_early_close_day(self):
        mins = [(9 + (30 + k) // 60, (30 + k) % 60) for k in range(0, 211)]   # 9:30 to 13:00
        s = fa.summary(self.looks(mins), at(15, 0), "2026-11-13", E, close_min=13 * 60)
        self.assertEqual(s["state"], "complete")

    def test_live_day_only_counts_to_now(self):
        d = self.looks([(9, 30), (9, 31), (9, 32)])
        self.assertEqual(fa.summary(d, at(9, 33), "2026-11-13", E)["state"], "complete")
        self.assertEqual(fa.summary(d, at(9, 50), "2026-11-13", E)["gaps"], [["9:32", "9:50"]])

    def test_restart_before_auditing_is_partial(self):
        s = fa.summary(self.looks([(9, 30)], restarted=True), at(9, 31), "2026-11-13", E)
        self.assertEqual(s["state"], "partial")
        self.assertTrue(s["reason"])

    def test_other_expiration_has_its_own_coverage(self):
        d = self.looks([(9, 30), (9, 31)])
        self.assertEqual(fa.summary(d, at(9, 32), "2026-11-13", E + 604800)["state"], "none")

    def test_nothing_recorded_or_unreadable(self):
        self.assertEqual(fa.summary(None, at(12, 0), "2026-11-13", E)["state"], "none")
        self.assertIn("couldn't", fa.summary([1], at(12, 0), "2026-11-13", E)["reason"])


class TmpFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [mock.patch.object(flow, "FLOW_DIR", root / "flow"),
                        mock.patch.object(flow, "LIST_PATH", root / "flow.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class CollectorAuditTests(TmpFlow):
    def run_day(self):
        flow.add("NVDA")
        chains = iter([chain([row(165, 100, 2.0, 1.9, 2.1)]), chain([row(165, 130, 2.1, 1.9, 2.1, at(10, 1, 40))]),
                       chain([row(165, 160, 2.2, 0, 0, at(10, 2, 40))])])
        clock_at = iter([at(10, 1), at(10, 2), at(10, 3)])
        col = flow.Collector(fetch=lambda s, e, age: next(chains), now=lambda: next(clock_at))
        for _ in range(3):
            col.poll()
        folder = flow.FLOW_DIR / "2026-11-13"
        return folder

    def test_audit_written_and_ticks_unchanged(self):
        folder = self.run_day()
        doc = json.loads((folder / "NVDA.audit.json").read_text())
        e = doc["expiries"][str(EXPIRY)]
        self.assertEqual(e["polls_ok"], 3)
        self.assertEqual(e["counts"]["by_quote"], 1)
        self.assertEqual(e["counts"]["no_quote"], 1)
        self.assertFalse(e["started_partial"])          # a normal first look of the day is not a restart
        ticks = flow.read_ticks(folder / ("NVDA-%d.jsonl" % EXPIRY))
        self.assertEqual([t["d"] for t in ticks], [{"C165": [6300, 0]}, {"C165": [6600, 0]}])

    def test_mid_day_restart_without_an_audit_is_partial(self):
        folder = self.run_day()
        (folder / "NVDA.audit.json").unlink()         # as if recorded by the code before this update
        flow.Collector(fetch=lambda s, e, age: chain([row(165, 170, 2.2, 1.9, 2.1, at(10, 3, 40))]),
                       now=lambda: at(10, 5)).poll()
        doc = json.loads((folder / "NVDA.audit.json").read_text())
        self.assertTrue(doc["expiries"][str(EXPIRY)]["started_partial"])

    def test_junk_audit_file_never_stops_the_flow(self):
        flow.add("NVDA")
        flow.add("TSLA")
        folder = flow.FLOW_DIR / "2026-11-13"
        folder.mkdir(parents=True)
        (folder / "NVDA.audit.json").write_text('{"expiries": {"%d": {"looks": 5}}, "failed": []}' % EXPIRY)
        seen = []

        def fetch(s, e, age):
            seen.append(s)
            return chain([row(165, 100, 2.0, 1.9, 2.1)])
        col = flow.Collector(fetch=fetch, now=lambda: at(10, 1))
        col.poll()
        self.assertEqual(seen, ["NVDA", "TSLA"])
        self.assertEqual(col.errors, {})
        flow.page("NVDA", 3, 7, None, None, at(10, 2))   # the page still loads

    def test_failed_fetch_is_noted(self):
        flow.add("NVDA")

        def boom(s, e, age):
            raise RuntimeError("HTTP 429")
        flow.Collector(fetch=boom, now=lambda: at(10, 1)).poll()
        doc = json.loads((flow.FLOW_DIR / "2026-11-13" / "NVDA.audit.json").read_text())
        self.assertEqual(doc["failed"][0]["error"], "HTTP 429")

    def test_audit_file_is_not_read_as_flow(self):
        folder = self.run_day()
        self.assertEqual(flow.dates_for("NVDA"), ["2026-11-13"])
        self.assertEqual(flow._expiry_on(folder, "NVDA", None), EXPIRY)

    def test_page_shows_coverage_and_freshness(self):
        self.run_day()
        v = flow.page("NVDA", 3, 7, None, None, at(10, 4))["view"]
        self.assertEqual(v["audit"]["polls_ok"], 3)
        self.assertIn(v["audit"]["state"], ("complete", "partial"))
        self.assertTrue(v["freshness"]["delayed"])
        self.assertEqual(v["freshness"]["state"], "fresh")


if __name__ == "__main__":
    unittest.main()
