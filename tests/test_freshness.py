"""Freshness v2: age, stale-after, via, delayed and a plain reason; age worked out when served; old stamps load."""

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import freshness  # noqa: E402
from tracker.clock import NY  # noqa: E402

NOW = dt.datetime(2026, 12, 21, 10, 0, tzinfo=NY)


class StampTests(unittest.TestCase):
    def test_fresh_stamp_carries_the_new_fields(self):
        s = freshness.stamp("Yahoo", NOW - dt.timedelta(seconds=30), NOW, 75, delayed=True)
        self.assertEqual(s["state"], "fresh")
        self.assertEqual(s["age_s"], 30)
        self.assertEqual(s["stale_after_s"], 75)
        self.assertEqual(s["via"], "rest")
        self.assertTrue(s["delayed"])
        self.assertIsNone(s["reason"])

    def test_stale_and_unavailable_say_why(self):
        s = freshness.stamp("Yahoo", NOW - dt.timedelta(minutes=12), NOW, 75)
        self.assertEqual(s["state"], "stale")
        self.assertIn("12 min", s["reason"])
        u = freshness.stamp("Yahoo", None, NOW, 75)
        self.assertEqual(u["state"], "unavailable")
        self.assertIsNone(u["age_s"])
        self.assertTrue(u["reason"])

    def test_caller_reason_wins(self):
        s = freshness.stamp("Yahoo", NOW - dt.timedelta(hours=20), NOW, 75, reason=freshness.CLOSED_REASON)
        self.assertEqual(s["reason"], freshness.CLOSED_REASON)

    def test_same_day_never_writes_infinity(self):
        s = freshness.same_day("chains", NOW - dt.timedelta(hours=1), NOW)
        self.assertIsNone(s["stale_after_s"])
        json.dumps(s, allow_nan=False)          # raises on Infinity / NaN
        self.assertEqual(s["state"], "fresh")
        self.assertEqual(freshness.same_day("chains", NOW - dt.timedelta(days=1), NOW)["state"], "stale")


class ServedTests(unittest.TestCase):
    def test_age_and_state_are_worked_out_when_served(self):
        cached = freshness.stamp("Yahoo", NOW - dt.timedelta(seconds=10), NOW, 75)
        later = freshness.refresh(cached, NOW + dt.timedelta(minutes=5))
        self.assertEqual(later["age_s"], 310)
        self.assertEqual(later["state"], "stale")
        self.assertIn("min", later["reason"])
        self.assertEqual(cached["state"], "fresh")             # the cached copy is not changed

    def test_old_saved_stamp_still_loads(self):
        old = {"source": "Yahoo option chains", "as_of": (NOW - dt.timedelta(hours=1)).isoformat(), "state": "fresh"}
        s = freshness.refresh(old, NOW)
        self.assertEqual(s["state"], "fresh")       # no stale_after_s saved: the state it had is kept
        self.assertEqual(s["age_s"], 3600)
        self.assertEqual(s["via"], "rest")
        self.assertIsNone(freshness.refresh(None, NOW))

    def test_served_walks_top_level_stamps_and_adds_pushback(self):
        payload = {"x": 1, "freshness": freshness.stamp("Yahoo", None, NOW, 60),
                   "price_freshness": freshness.stamp("Yahoo", NOW, NOW, 60)}
        out = freshness.served(payload, NOW, pushback="Yahoo asked us to slow down; trying again in 40 s.")
        self.assertEqual(out["freshness"]["reason"], "Yahoo asked us to slow down; trying again in 40 s.")
        self.assertIsNone(out["price_freshness"]["reason"])    # a fresh number keeps no reason
        self.assertEqual(out["x"], 1)
        self.assertNotIn("slow down", payload["freshness"]["reason"])   # the cached payload is not changed


class CoverageTests(unittest.TestCase):
    def test_section_states(self):
        self.assertEqual(freshness.section(3, 3)["state"], "observed")
        self.assertEqual(freshness.section(1, 3)["state"], "partial")
        self.assertEqual(freshness.section(0, 3)["state"], "unavailable")
        self.assertEqual(freshness.section(0, 3, pending=True)["state"], "pending")
        self.assertEqual(freshness.section(0, 0)["state"], "observed")
        self.assertEqual(freshness.section(1, 3, reason="x")["reason"], "x")


if __name__ == "__main__":
    unittest.main()


class ServerServedTests(unittest.TestCase):
    def test_backoff_becomes_the_reason(self):
        import tempfile
        from unittest import mock
        from tracker import netguard, server
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "backoff.json"
            netguard.pushed_back(429, path=state)
            with mock.patch.object(netguard, "STATE", state), mock.patch.object(server.clock, "now_ny", return_value=NOW):
                out = server.served({"freshness": freshness.stamp("Yahoo", None, NOW, 60)})
        self.assertIn("slow down", out["freshness"]["reason"])


class SessionOpenTests(unittest.TestCase):
    def test_open_closed_and_weekend(self):
        from tracker import keylevels
        self.assertTrue(keylevels.session_open(dt.datetime(2026, 12, 23, 10, 0, tzinfo=NY)))
        self.assertFalse(keylevels.session_open(dt.datetime(2026, 12, 23, 16, 30, tzinfo=NY)))
        self.assertFalse(keylevels.session_open(dt.datetime(2026, 12, 26, 11, 0, tzinfo=NY)))   # Saturday


class BriefCoverageTests(unittest.TestCase):
    def brief(self, now, symbols, pre):
        from unittest import mock
        from tracker import liveapi, monitor, premarket
        with mock.patch.object(liveapi, "_cached", return_value=None), mock.patch.object(liveapi, "_put"), \
                mock.patch.object(liveapi.clock, "now_ny", return_value=now), \
                mock.patch.object(monitor, "positions", return_value={}), \
                mock.patch.object(monitor, "board_symbols", return_value=[(s, "") for s in symbols]), \
                mock.patch.object(premarket, "for_symbol", side_effect=lambda s, t, n: pre.get(s)), \
                mock.patch.object(liveapi, "_yesterday", return_value={"high": 1, "low": 1, "close": 1}):
            return liveapi.brief_page({})["coverage"]

    def test_pending_before_four(self):
        c = self.brief(dt.datetime(2026, 12, 21, 3, 30, tzinfo=NY), ["NVDA"], {})
        self.assertEqual(c["premarket"]["state"], "pending")

    def test_partial_and_empty_board(self):
        c = self.brief(dt.datetime(2026, 12, 21, 8, 0, tzinfo=NY), ["NVDA", "TSLA"], {"NVDA": {"gap_pct": 1.0}})
        self.assertEqual((c["premarket"]["state"], c["premarket"]["have"]), ("partial", 1))
        empty = self.brief(dt.datetime(2026, 12, 21, 8, 0, tzinfo=NY), [], {})
        self.assertEqual(empty["premarket"]["reason"], "Your board is empty.")
