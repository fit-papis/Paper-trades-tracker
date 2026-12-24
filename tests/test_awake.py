"""Keep-awake during market hours."""
import datetime as dt
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import awake  # noqa: E402
from tracker.clock import NY  # noqa: E402


class Proc:
    def __init__(self, cmd, **kw):
        self.cmd, self.done = cmd, False

    def poll(self):
        return 0 if self.done else None

    def terminate(self):
        self.done = True


class AwakeTests(unittest.TestCase):
    def test_window(self):
        self.assertEqual(awake.seconds_left(dt.datetime(2026, 12, 23, 16, 0, tzinfo=NY)), 900)
        self.assertEqual(awake.seconds_left(dt.datetime(2026, 12, 23, 8, 59, tzinfo=NY)), 0)
        self.assertEqual(awake.seconds_left(dt.datetime(2026, 12, 25, 11, 0, tzinfo=NY)), 0)   # holiday
        self.assertEqual(awake.seconds_left(dt.datetime(2026, 12, 26, 11, 0, tzinfo=NY)), 0)   # Saturday
        self.assertEqual(awake.seconds_left(dt.datetime(2026, 12, 24, 13, 0, tzinfo=NY)), 900)  # early close
        self.assertEqual(awake.seconds_left(dt.datetime(2026, 12, 24, 13, 15, tzinfo=NY)), 0)

    def test_starts_once_and_stops_on_quit(self):
        made, stop = [], threading.Event()

        def spawn(cmd, **kw):
            made.append(Proc(cmd))
            if len(made) == 1:
                stop.set()
            return made[-1]
        with mock.patch.object(awake, "command", side_effect=lambda s: ["caffeinate", "-i", "-t", str(s)] if s else None):
            awake.run(stop, lambda: True, lambda: dt.datetime(2026, 12, 23, 10, 0, tzinfo=NY), spawn)
        self.assertEqual(made[0].cmd[:3], ["caffeinate", "-i", "-t"])
        self.assertTrue(made[0].done)

    def test_off_in_settings(self):
        made, stop, asked = [], threading.Event(), []

        def enabled():
            asked.append(1)
            stop.set()
            return False
        awake.run(stop, enabled, lambda: dt.datetime(2026, 12, 23, 10, 0, tzinfo=NY), lambda *a, **k: made.append(1))
        self.assertEqual((made, len(asked)), ([], 1))


if __name__ == "__main__":
    unittest.main()
