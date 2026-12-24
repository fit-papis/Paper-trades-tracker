"""Play paths stop at the session close: no after-hours peaks, early closes at 1:00 PM, nights and weekends skipped,
and long gaps before the peak are marked and left out of hit rates."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import events, playedge, plays, playscan, tradepath  # noqa: E402
from tracker.clock import NY  # noqa: E402


def ts(day, hh, mm):
    y, mo, d = map(int, day.split("-"))
    return dt.datetime(y, mo, d, hh, mm, tzinfo=NY).timestamp()


def minutes(day, start, end, price):
    """One point a minute from start to end (inclusive), price(minute index) -> price."""
    (h1, m1), (h2, m2) = start, end
    n = (h2 * 60 + m2) - (h1 * 60 + m1)
    return [[ts(day, h1, m1) + 60 * k, round(price(k), 4)] for k in range(n + 1)]


def play(day, path, alert=(9, 47), expiry=None, entry=1.0):
    return {"id": "abcd0001", "symbol": "QQQ", "kind": "call", "strike": 668.0, "expiry": expiry or day,
            "alert_ts": ts(day, *alert), "date": day,
            "alert_at": dt.datetime.fromtimestamp(ts(day, *alert), NY).isoformat(timespec="seconds"), "entry": entry, "path": path, "status": "open"}


D = "2026-12-23"


class CloseCapTests(unittest.TestCase):
    def test_after_hours_peak_is_ignored(self):
        path = minutes(D, (9, 47), (15, 51), lambda k: 1.0 + k * 0.006)        # climbs to about 3.18
        path += [[ts(D, 15, 52), 3.467]] + minutes(D, (15, 53), (15, 59), lambda k: 3.0)
        path += minutes(D, (16, 0), (16, 19), lambda k: 4.309)                  # after-hours quotes
        o = plays.outcome(play(D, path))
        self.assertEqual((o["peak_pct"], o["peak_at"]), (246.7, "15:52"))
        self.assertTrue(o["last_tradable_at"].startswith("2026-12-23T15:59"))
        self.assertEqual(o["now_at"], "15:59")

    def test_early_close_cuts_at_one(self):
        day = "2026-12-24"
        self.assertEqual(events.close_time(day), "13:00")
        path = minutes(day, (10, 0), (12, 59), lambda k: 1.0 + k * 0.001) + minutes(day, (13, 0), (13, 30), lambda k: 9.0)
        o = plays.outcome(play(day, path, alert=(10, 0)))
        self.assertEqual(o["peak_at"], "12:59")
        self.assertLess(o["peak_pct"], 20)

    def test_nights_and_weekends_are_skipped_and_not_gaps(self):
        fri, mon = "2026-12-18", "2026-12-21"
        path = minutes(fri, (15, 0), (15, 59), lambda k: 1.0) + [[ts(fri, 20, 0), 5.0], [ts("2026-12-19", 11, 0), 6.0]]
        path += minutes(mon, (9, 30), (10, 30), lambda k: 1.2)
        o = plays.outcome(play(fri, path, alert=(15, 0), expiry="2026-12-24"))
        self.assertEqual(o["peak_pct"], 20.0)
        self.assertFalse(o["data_gap"])

    def test_gap_before_the_peak_is_marked(self):
        path = minutes(D, (10, 0), (10, 10), lambda k: 1.0) + minutes(D, (10, 30), (10, 40), lambda k: 1.5)
        o = plays.outcome(play(D, path, alert=(10, 0)))
        self.assertEqual(o["gap_min"], 20)
        self.assertTrue(o["data_gap"])

    def test_a_loser_with_a_hole_is_marked_too(self):
        path = minutes(D, (10, 0), (10, 10), lambda k: 0.9) + minutes(D, (10, 50), (11, 0), lambda k: 0.8)
        o = plays.outcome(play(D, path, alert=(10, 0)))
        self.assertEqual((o["peak_pct"], o["gap_min"], o["data_gap"]), (0.0, 40, True))

    def test_playedge_leaves_gap_plays_out(self):
        good = play(D, minutes(D, (10, 0), (11, 0), lambda k: 1.0 + k * 0.01), alert=(10, 0))
        gappy = {**play(D, minutes(D, (10, 0), (10, 5), lambda k: 1.0) + minutes(D, (10, 40), (11, 0), lambda k: 2.0),
                        alert=(10, 0)), "id": "abcd0002"}
        r = playedge.report([{**good, "status": "expired"}, {**gappy, "status": "expired"}], today=dt.date(2026, 12, 24))
        self.assertEqual((r["all"]["n"], r["data_gaps"]), (1, 1))


class SamplingTests(unittest.TestCase):
    def test_play_sampler_stops_after_the_close(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "plays.json"
            plays.save([play(D, [[ts(D, 15, 59), 1.0]])], path)

            def chain_for(*a):
                raise AssertionError("no chain read after the close")
            n = playscan.track(dt.datetime(2026, 12, 23, 16, 5, tzinfo=NY), path, chain_for, lambda s: [])
            self.assertEqual(n, 0)
            self.assertEqual(len(plays.load(path)[0]["path"]), 1)

    def test_held_option_points_only_in_session(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertFalse(tradepath.add_point("abcd1234", ts(D, 16, 5), 2.0, root))
            self.assertFalse(tradepath.add_point("abcd1234", ts("2026-12-26", 11, 0), 2.0, root))   # Saturday
            self.assertTrue(tradepath.add_point("abcd1234", ts(D, 15, 0), 2.0, root))

    def test_recording_stops_at_an_early_close(self):
        rec = {"qty_left": 0, "sells": [{"qty": 1, "price": 2.0, "at": "2026-12-24T11:00-05:00"}]}
        self.assertTrue(tradepath.recording(rec, dt.datetime(2026, 12, 24, 12, 59, tzinfo=NY), True))
        self.assertFalse(tradepath.recording(rec, dt.datetime(2026, 12, 24, 13, 0, tzinfo=NY), True))


class RecordGapTests(unittest.TestCase):
    def test_minutes_with_no_price_on_any_play_are_listed(self):
        a = play(D, minutes(D, (10, 0), (11, 21), lambda k: 1.0) + minutes(D, (11, 57), (12, 30), lambda k: 1.0), alert=(10, 0))
        b = {**play(D, minutes(D, (10, 30), (11, 0), lambda k: 1.0), alert=(10, 30)), "id": "abcd0002"}
        r = plays.record_gaps([a, b], dt.datetime(2026, 12, 23, 12, 30, tzinfo=NY))
        self.assertEqual((r["state"], r["gaps"]), ("partial", [["11:21", "11:57"]]))

    def test_one_lone_price_does_not_split_an_outage(self):
        path = minutes(D, (10, 0), (11, 8), lambda k: 1.0) + [[ts(D, 11, 21), 1.0]] + minutes(D, (11, 57), (12, 10), lambda k: 1.0)
        r = plays.record_gaps([play(D, path, alert=(10, 0))], dt.datetime(2026, 12, 23, 12, 10, tzinfo=NY))
        self.assertEqual(r["gaps"], [["11:08", "11:57"]])

    def test_complete_and_none(self):
        a = play(D, minutes(D, (10, 0), (10, 30), lambda k: 1.0), alert=(10, 0))
        self.assertEqual(plays.record_gaps([a], dt.datetime(2026, 12, 23, 10, 30, tzinfo=NY))["state"], "complete")
        self.assertEqual(plays.record_gaps([], dt.datetime(2026, 12, 23, 10, 30, tzinfo=NY))["state"], "none")
        # after the close the record ends at the close, so the evening adds no gap
        late = plays.record_gaps([play(D, minutes(D, (15, 0), (15, 59), lambda k: 1.0), alert=(15, 0))],
                                 dt.datetime(2026, 12, 23, 18, 0, tzinfo=NY))
        self.assertEqual((late["state"], late["to"]), ("complete", "16:00"))


if __name__ == "__main__":
    unittest.main()
