"""Trade-plan parts: spread-and-chase check, invalidation state, Support / Counterpoint, best bid vs best trade."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import playplan, plays  # noqa: E402
from tracker.clock import NY  # noqa: E402

NOW = dt.datetime(2026, 12, 23, 10, 0, tzinfo=NY)


def bar(hm, close):
    return {"t": "2026-12-23T%s:00-05:00" % hm, "open": close, "high": close, "low": close, "close": close}


class SpreadTests(unittest.TestCase):
    def test_normal_wide_none(self):
        s = playplan.spread_check({"bid": 1.00, "ask": 1.04}, 0.95, True)
        self.assertEqual((s["text"], s["cue"]), ("Bid $1.00 / Ask $1.04 (3.9% spread)", None))
        self.assertIn("+7% vs the $0.95 entry", s["mid_text"])
        self.assertEqual(playplan.spread_check({"bid": 1.0, "ask": 1.3}, 1.0, True)["cue"]["tag"], "Wide spread")
        self.assertEqual(playplan.spread_check({"bid": 0, "ask": 0.2}, 1.0, True)["cue"]["tag"], "No bid")
        self.assertIn("not available", playplan.spread_check(None, 1.0, True)["text"])
        self.assertIsNone(playplan.spread_check({"bid": 1, "ask": 1.1}, 1.0, False))


class InvalidationTests(unittest.TestCase):
    def test_first_close_on_the_wrong_side_after_the_alert(self):
        rows = [bar("09:50", 99), bar("09:55", 101), bar("10:00", 100.5), bar("10:05", 99.8), bar("10:10", 99.5)]
        st = playplan.invalidation_state({"level": 100.0, "why": "x"}, "call", rows, "09:55", 99.5)
        self.assertEqual((st["state"], st["crossed_at"], st["away"]["usd"]), ("crossed", "10:05", -0.5))
        st = playplan.invalidation_state({"level": 100.0, "why": "x"}, "call", rows[:3], "09:55", 100.5)
        self.assertEqual((st["state"], st["away"]), ("holding", {"usd": 0.5, "pct": 0.5}))
        put = playplan.invalidation_state({"level": 100.0, "why": "x"}, "put", rows, "09:55", 99.5)
        self.assertEqual(put["crossed_at"], "09:55")
        self.assertIsNone(playplan.invalidation_state(None, "call", rows, "09:55", 99))

    def test_stored_from_the_reads(self):
        r = {"chart": {"vwap": 388.284, "open": 389.18, "close": 388.6, "word": "mixed", "rule": "first_bar", "bar_at": "09:50"}}
        self.assertEqual(playplan.invalidation("call", r)["level"], 388.28)
        ev = playplan.evidence(r, NOW)
        self.assertEqual((ev["observed"], ev["written"]), ("09:50", "10:00:00"))
        lines = playplan.support_lines(ev, "call")
        self.assertEqual(len(lines["support"]), 1)
        self.assertIn("above estimated session VWAP", lines["support"][0])
        self.assertIn("below the session open", lines["counterpoint"][0])


class BestTests(unittest.TestCase):
    def test_best_bid_and_trade_kept_apart_and_old_prints_ignored(self):
        alert = NOW.timestamp()
        b = playplan.note_best(None, {"bid": 1.0, "lastPrice": 5.0, "lastTradeDate": alert - 3600}, "10:01", alert)
        self.assertEqual(b, {"bid": 1.0, "bid_at": "10:01"})                     # yesterday's print doesn't count
        b = playplan.note_best(b, {"bid": 1.5, "lastPrice": 1.6, "lastTradeDate": alert + 60}, "10:30", alert)
        b = playplan.note_best(b, {"bid": 1.2, "lastPrice": 1.3, "lastTradeDate": alert + 120}, "10:40", alert)
        self.assertEqual(b, {"bid": 1.5, "bid_at": "10:30", "trade": 1.6, "trade_at": "10:30"})
        self.assertEqual(playplan.best_line(b), "Peak bid $1.50 at 10:30 · highest trade $1.60 at 10:30")

    def test_with_price_records_best(self):
        p = plays.new_play("QQQ", "call", 670, "2026-12-23", 1.0, NOW, "typed")
        p = plays.with_price(p, NOW.timestamp() + 60, 1.1, {"bid": 1.05, "ask": 1.15, "lastPrice": 1.12,
                                                            "lastTradeDate": NOW.timestamp() + 30})
        self.assertEqual(p["best"]["trade"], 1.12)


if __name__ == "__main__":
    unittest.main()
