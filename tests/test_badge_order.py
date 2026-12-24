"""One badge order on every play card: quote states and loss cues before anything green."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import playbadges  # noqa: E402

TODAY = dt.date(2026, 12, 23)
ROW = {"expiry": "2026-12-23", "date": "2026-12-23", "kind": "put", "prime": True, "style": "Day · 0D", "dte_now": 0,
       "alerts": 3, "side": "ask", "conviction": 4, "source": "flow", "tide": "counter"}


class OrderTests(unittest.TestCase):
    def test_stale_quote_and_loss_cue_come_before_prime(self):
        cue = {"tag": "Air-pocket watch", "tone": "warn", "text": "…"}
        keys = [b["key"] for b in playbadges.for_play(ROW, "paused", cue, TODAY)]
        self.assertEqual(keys[:5], ["quote", "air_pocket", "counter", "exp_today", "prime"])
        self.assertLess(keys.index("prime"), keys.index("style"))

    def test_live_and_final_show_no_quote_badge_and_final_drops_expires_today(self):
        self.assertNotIn("quote", [b["key"] for b in playbadges.for_play(ROW, "live", None, TODAY)])
        keys = [b["key"] for b in playbadges.for_play(ROW, "final", None, TODAY)]
        self.assertNotIn("quote", keys)
        self.assertNotIn("exp_today", keys)

    def test_swing_day_count(self):
        row = {**ROW, "expiry": "2027-01-08", "date": "2026-12-21", "style": "Swing · 18D", "dte_now": 16}
        b = next(x for x in playbadges.for_play(row, "live", None, TODAY) if x["key"] == "swing_days")
        self.assertEqual(b["text"], "Day 3")

    def test_every_cue_has_a_place_in_the_order(self):
        for key in playbadges.CUE_KEYS.values():
            self.assertIn(key, playbadges.BADGE_ORDER)


if __name__ == "__main__":
    unittest.main()
