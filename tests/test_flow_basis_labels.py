"""Every flow total names its basis; coverage sentence; the names table."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import flownames  # noqa: E402


class BasisTests(unittest.TestCase):
    def test_window_and_whole_day_labels_share_one_through_time(self):
        b = flownames.basis(15, "09:42:00", "14:05:00", None)
        self.assertEqual(b["tiles"], "Last 15 min (1:50 PM–2:05 PM ET) · all reads")
        self.assertEqual(b["chart"], "Whole day, 9:42 AM–2:05 PM ET · all reads")
        self.assertIn("Whole day, 9:42 AM–11:00 AM", flownames.basis(0, "09:42:00", "14:05:00", "11:00:00")["tiles"])

    def test_coverage_sentences(self):
        self.assertIn("No coverage record", flownames.coverage_line(None, True))
        part = flownames.coverage_line({"state": "partial", "gaps": [["09:30", "09:44"]]}, False)
        self.assertEqual(part, "Closed session · partial. No reads 9:30 AM–9:44 AM ET. Totals leave those minutes out.")
        ok = flownames.coverage_line({"state": "complete", "from": "09:30", "to": "13:10"}, True)
        self.assertTrue(ok.startswith("Session so far · complete"))


class NamesTests(unittest.TestCase):
    def test_bullish_and_bearish_names_across_expirations(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d)
            lines = {"NVDA-1": [{"t": "10:00:00", "d": {"C180.0": [500, 100]}}],
                     "NVDA-2": [{"t": "10:01:00", "d": {"P170.0": [50, 250]}}],
                     "TSLA-1": [{"t": "10:00:00", "d": {"P400.0": [900, 100]}}],
                     "AMD-1": [{"t": "10:00:00", "d": {"C200.0": [10, 10]}}]}
            for name, ticks in lines.items():
                (f / (name + ".jsonl")).write_text("\n".join(json.dumps(t) for t in ticks) + "\n")
            out = flownames.names("2026-12-23", {"NVDA"}, folder=f)
        self.assertEqual(out["count"], 3)
        nv = out["bullish"]["rows"][0]
        self.assertEqual((nv["symbol"], nv["call_net"], nv["put_net"], nv["lean"], nv["reads"], nv["board"]),
                         ("NVDA", 400, -200, 600, 2, True))
        self.assertEqual(out["bearish"]["rows"][0]["symbol"], "TSLA")
        self.assertEqual((out["flat"], out["bullish"]["share_pct"]), (1, 43))   # 600 of 1400


if __name__ == "__main__":
    unittest.main()
