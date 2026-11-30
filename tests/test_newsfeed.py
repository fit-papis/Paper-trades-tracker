"""The News page data: safe links, newest first, earnings dates and soon flags."""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import newsfeed  # noqa: E402

NOW = dt.datetime(2026, 11, 2, 10, 0, tzinfo=newsfeed.NY)


def ts(day, hour=16):
    return int(dt.datetime(2026, 11, day, hour, tzinfo=newsfeed.NY).timestamp())


class NewsfeedTests(unittest.TestCase):
    def test_only_http_links_pass(self):
        self.assertEqual(newsfeed.safe_link("https://x.com/a"), "https://x.com/a")
        for bad in ("javascript:alert(1)", "data:text/html,x", "", None, "//x.com"):
            self.assertIsNone(newsfeed.safe_link(bad))

    def test_next_earnings_skips_the_last_report(self):
        q = {"earningsTimestamp": ts(1) - 86400 * 10, "earningsTimestampStart": ts(5)}
        self.assertEqual(newsfeed.next_earnings(q, NOW).day, 5)
        self.assertIsNone(newsfeed.next_earnings({}, NOW))

    def test_build_sorts_newest_first_drops_bad_links_and_flags_soon_earnings(self):
        raw = {"items": [
            {"id": "a", "title": "old", "link": "https://a", "time": "2026-11-01T10:00:00+00:00", "touches": ["AMD"]},
            {"id": "b", "title": "new AMD chip", "link": "https://b", "time": "2026-11-02T10:00:00+00:00", "ticker": "AMD"},
            {"id": "c", "title": "bad", "link": "javascript:x", "time": "2026-11-02T11:00:00+00:00"}],
            "moves": [], "notes": ["no SEC CIK for SPY", "real note"]}
        quotes = {"AMD": {"earningsTimestampStart": ts(3)}, "NVDA": {"earningsTimestampStart": ts(30)}}
        with mock.patch.object(newsfeed.monitor, "board_symbols", return_value=[("AMD", "watch"), ("NVDA", "watch")]), \
                mock.patch.object(newsfeed.monitor, "positions", return_value={}):
            d = newsfeed.build(NOW, lambda syms: raw, lambda s: {"quote": quotes[s]})
        self.assertEqual([i["title"] for i in d["items"]], ["new AMD chip", "old"])
        self.assertEqual([i["relevant"] for i in d["items"]], [True, False])
        self.assertEqual(d["items"][0]["tickers"], ["AMD"])
        self.assertEqual([t["symbol"] for t in d["tickers"]], ["AMD", "NVDA", "SPY", "QQQ"])
        self.assertEqual([(e["symbol"], e["soon"]) for e in d["earnings"]], [("AMD", True), ("NVDA", False)])
        self.assertEqual(d["notes"], ["real note"])

    def test_feed_failure_says_so(self):
        with mock.patch.object(newsfeed.monitor, "board_symbols", return_value=[]), \
                mock.patch.object(newsfeed.monitor, "positions", return_value={}):
            d = newsfeed.build(NOW, lambda syms: None, lambda s: {})
        self.assertTrue(d["notes"])


class RelevanceTests(unittest.TestCase):
    def test_company_names_lose_the_legal_suffix(self):
        self.assertEqual(newsfeed.company_name({"shortName": "Amazon.com, Inc."}), "Amazon")
        self.assertEqual(newsfeed.company_name({"shortName": "NVIDIA Corporation"}), "NVIDIA")
        self.assertEqual(newsfeed.company_name({"shortName": "Alphabet Inc."}), "Alphabet")

    def test_mentions_match_ticker_name_or_alias_as_whole_words(self):
        p = newsfeed.mention_patterns("GOOGL", {"shortName": "Alphabet Inc."})
        for text in ("GOOGL slips", "alphabet earnings", "Google wins case"):
            self.assertTrue(p.search(text), text)
        self.assertFalse(newsfeed.mention_patterns("AMD", {}).search("Royal Caribbean in November"))
        self.assertFalse(newsfeed.mention_patterns("AMD", {}).search("SAMDA rally"))


if __name__ == "__main__":
    unittest.main()
