"""Quote states on plays: waiting, no quotes, paused, live, final."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tracker import playbadges, plays  # noqa: E402
from tracker.clock import NY  # noqa: E402
from test_plays_close_cap import D, minutes, play, ts  # noqa: E402


def at(hh, mm, day=D):
    y, mo, d = map(int, day.split("-"))
    return dt.datetime(y, mo, d, hh, mm, tzinfo=NY)


class QuoteStateTests(unittest.TestCase):
    def state(self, p, now):
        return playbadges.quote_state(p, plays.outcome(p), now)

    def test_states(self):
        live = play(D, minutes(D, (9, 47), (11, 0), lambda k: 1.0))
        self.assertEqual(self.state(live, at(11, 3)), "live")
        self.assertEqual(self.state(live, at(11, 30)), "paused")         # 30 min with no price, market open
        self.assertEqual(self.state(live, at(17, 0)), "live")            # after the close nothing is "paused"
        self.assertEqual(self.state(play(D, []), at(10, 0)), "no_quotes")
        before = play(D, [[ts(D, 9, 40), 1.0]])
        self.assertEqual(self.state(before, at(9, 50)), "waiting")
        self.assertEqual(self.state({**live, "status": "closed"}, at(11, 3)), "final")
        self.assertEqual(self.state(live, at(10, 0, "2026-12-24")), "final")   # expired yesterday


if __name__ == "__main__":
    unittest.main()
