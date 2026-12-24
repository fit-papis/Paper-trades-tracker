"""Sources & freshness: each feed's own time and state, and the worst state per section."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import sources  # noqa: E402


class SourcesTests(unittest.TestCase):
    def test_states(self):
        now = 10_000.0
        self.assertEqual(sources.entry("Alerts", "x", 9_990, now, 60, True)["state"], "fresh")
        self.assertEqual(sources.entry("Alerts", "x", 9_000, now, 60, True)["state"], "stale")
        self.assertEqual(sources.entry("Alerts", "x", 9_000, now, 60, False)["state"], "closed")
        self.assertEqual(sources.entry("Alerts", "x", 1, now, None, True)["state"], "fresh")
        none = sources.entry("Alerts", "x", None, now, 60, True)
        self.assertEqual((none["state"], none["note"]), ("unavailable", sources.UNAVAILABLE))
        self.assertEqual(sources.entry("Market strip", "stream", None, now, 60, False, "", True)["state"], "closed")
        self.assertEqual(sources.entry("Market strip", "stream", None, now, 60, True, "", True)["state"], "unavailable")

    def test_section_takes_the_worst_state_and_newest_time(self):
        out = sources.collect([("Key levels", "SPY", 9_950, 600, ""), ("Key levels", "QQQ", 8_000, 600, ""),
                               ("Calendar", "dates", 5_000, None, "")], 10_000.0, True)
        lv = out["sections"][0]
        self.assertEqual((lv["section"], lv["state"], lv["count"]), ("Key levels", "stale", 2))
        self.assertEqual(lv["newest"], lv["sources"][0]["as_of"])
        self.assertEqual(out["problems"], 1)
        self.assertEqual([s["section"] for s in out["sections"]], ["Key levels", "Calendar"])   # fixed order


if __name__ == "__main__":
    unittest.main()
