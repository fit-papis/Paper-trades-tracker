"""The alerts list reads the log (a temp file here) and records delivery; it never changes what fires."""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import alertlog, livealert, livestream  # noqa: E402
from tracker.clock import NY  # noqa: E402


def log_file(rows):
    f = Path(tempfile.mkdtemp()) / "live_alerts.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n")
    return f


class AlertLogTests(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 18, 15, 0, tzinfo=NY)

    def test_today_newest_first_with_delivery_and_old_lines_unknown(self):
        f = log_file([{"date": "2026-12-17", "at": "10:00:00", "kind": "GO", "title": "old"},
                      {"date": "2026-12-18", "at": "10:31:00", "symbol": "NVDA", "kind": "GO", "title": "BUY", "banner": True, "spoken": True},
                      {"date": "2026-12-18", "at": "11:02:00", "symbol": "NVDA", "kind": "SELL", "title": "SELL"}])
        p = alertlog.page(None, f, now=self.NOW)
        self.assertEqual([a["title"] for a in p["alerts"]], ["SELL", "BUY"])
        self.assertEqual((p["count"], p["actions"]), (2, 2))
        self.assertEqual((p["alerts"][1]["banner"], p["alerts"][1]["spoken"]), (True, True))
        self.assertEqual((p["alerts"][0]["banner"], p["alerts"][0]["spoken"]), (None, None))   # written before delivery was logged

    def test_feed_down_and_never_back_is_flagged(self):
        stop = {"date": "2026-12-18", "at": "13:00:00", "kind": "HEALTH", "title": "Live prices stopped"}
        back = {"date": "2026-12-18", "at": "13:05:00", "kind": "HEALTH", "title": "Live prices are back"}
        self.assertIn("13:00", alertlog.page(None, log_file([stop]), now=self.NOW)["degraded"])
        self.assertIsNone(alertlog.page(None, log_file([stop, back]), now=self.NOW)["degraded"])

    def test_fire_logs_what_happened_to_each_alert(self):
        logged = []
        w = livestream.Watcher(lambda: ({}, {"speak_alerts": True}), lambda d: "", send=lambda a: True)
        with mock.patch.object(livestream, "append_jsonl", lambda path, rec: logged.append(rec)), \
                mock.patch.object(livestream, "speak", return_value=True) as said:
            w._fire([livealert.Alert("NVDA", "GO", "BUY CALL: NVDA", "body", True),
                     livestream.health_alert("Live prices stopped", "x")], "2026-12-18")
        self.assertEqual([(r["banner"], r["spoken"]) for r in logged], [(True, True), (True, None)])
        said.assert_called_once_with("N V D A, buy call")


if __name__ == "__main__":
    unittest.main()
