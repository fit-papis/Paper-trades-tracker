"""How each ticker's daily moves line up with the VIX (the market's fear gauge)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import vix  # noqa: E402


def day(i):
    return "2026-%02d-%02d" % (1 + i // 28, 1 + i % 28)


def series(closes, start=0):
    return [{"date": day(start + i), "close": c} for i, c in enumerate(closes)]


def zigzag(n, base=100.0, step=1.0):
    """Closes that alternate up and down, so daily returns are never flat."""
    return [base + (step if i % 2 else 0) + i * 0.1 for i in range(n)]


class MathTests(unittest.TestCase):
    def test_returns_are_daily_percent_changes(self):
        self.assertEqual(vix.returns([100, 110, 99]), [10.0, -10.0])

    def test_pearson_perfect_and_inverse(self):
        self.assertAlmostEqual(vix.pearson([1, 2, 3, 4], [2, 4, 6, 8]), 1.0)
        self.assertAlmostEqual(vix.pearson([1, 2, 3, 4], [8, 6, 4, 2]), -1.0)

    def test_pearson_flat_series_has_no_answer(self):
        self.assertIsNone(vix.pearson([1, 1, 1], [1, 2, 3]))
        self.assertIsNone(vix.pearson([1], [2]))

    def test_label_bands(self):
        self.assertEqual(vix.label(-0.7)["key"], "against")
        self.assertEqual(vix.label(-0.35)["key"], "some_against")
        self.assertEqual(vix.label(0.05)["key"], "unrelated")
        self.assertEqual(vix.label(0.5)["key"], "with")
        self.assertEqual(vix.label(None)["key"], "unknown")


class CompareTests(unittest.TestCase):
    def test_mirror_image_stock_is_strongly_negative(self):
        v = zigzag(70)
        stock = [200 - (c - 100) * 2 for c in v]   # moves opposite the VIX every day
        out = vix.compare(series(stock), series(v))
        self.assertLess(out["corr_20d"], -0.95)
        self.assertLess(out["corr_60d"], -0.95)
        self.assertEqual(out["label"]["key"], "against")
        self.assertLess(out["beta"], 0)

    def test_aligns_by_date_and_ignores_days_missing_on_one_side(self):
        v = series(zigzag(40))
        stock = [r for i, r in enumerate(series(zigzag(40))) if i != 10]  # a missing day for the stock
        out = vix.compare(stock, v)
        self.assertEqual(out["days"], 38)  # 39 shared closes -> 38 returns
        self.assertGreater(out["corr_20d"], 0.95)

    def test_too_little_history_gives_none_not_a_guess(self):
        out = vix.compare(series(zigzag(10)), series(zigzag(10)))
        self.assertIsNone(out["corr_20d"])
        self.assertEqual(out["label"]["key"], "unknown")

    def test_inputs_are_not_changed(self):
        s, v = series(zigzag(30)), series(zigzag(30))
        before = [dict(r) for r in s]
        vix.compare(s, v)
        self.assertEqual(s, before)


class LevelTests(unittest.TestCase):
    def test_level_and_change(self):
        lv = vix.level(series([15.0, 18.0]))
        self.assertEqual(lv["value"], 18.0)
        self.assertEqual(lv["change_pct"], 20.0)
        self.assertEqual(lv["mood"], "normal")

    def test_mood_bands(self):
        self.assertEqual(vix.level(series([11.0]))["mood"], "calm")
        self.assertEqual(vix.level(series([26.0]))["mood"], "nervous")
        self.assertEqual(vix.level(series([35.0]))["mood"], "fear")
        self.assertIsNone(vix.level([]))


class ReportTests(unittest.TestCase):
    def test_report_uses_the_loader_and_reports_errors_per_symbol(self):
        v = zigzag(70)
        data = {vix.VIX_SYMBOL: series(v), "AAA": series([200 - c for c in v])}

        def loader(sym):
            if sym not in data:
                raise vix.bars.BarsError("no bars for %s" % sym)
            return data[sym]

        out = vix.report(["AAA", "BBB"], loader)
        self.assertEqual(out["vix"]["value"], round(v[-1], 2))
        by = {r["symbol"]: r for r in out["symbols"]}
        self.assertEqual(by["AAA"]["label"]["key"], "against")
        self.assertIn("no bars", by["BBB"]["error"])

    def test_report_without_vix_data_says_so(self):
        def loader(sym):
            raise vix.bars.BarsError("offline")
        out = vix.report(["AAA"], loader)
        self.assertIn("offline", out["error"])
        self.assertEqual(out["symbols"], [])


class BoardTests(unittest.TestCase):
    def test_before_keeps_only_finished_days(self):
        rows = series([1, 2, 3])
        self.assertEqual([r["date"] for r in vix.before(rows, day(2))], [day(0), day(1)])

    def test_board_attaches_a_vix_read_and_skips_symbols_it_cannot_load(self):
        v = zigzag(70)
        data = {vix.VIX_SYMBOL: series(v), "AAA": series([200 - c for c in v])}

        def loader(sym):
            if sym not in data:
                raise vix.bars.BarsError("nope")
            return data[sym]

        today = day(70)
        out = vix.board(["AAA", "BBB"], today, loader)
        self.assertEqual(out["level"]["value"], round(v[-1], 2))
        self.assertEqual(out["by_symbol"]["AAA"]["label"]["key"], "against")
        self.assertNotIn("BBB", out["by_symbol"])

    def test_board_replay_never_sees_days_after_the_replay_date(self):
        v = zigzag(70)
        data = {vix.VIX_SYMBOL: series(v), "AAA": series(v)}
        out = vix.board(["AAA"], day(30), data.__getitem__)
        self.assertEqual(out["by_symbol"]["AAA"]["days"], 29)   # 30 closes before day(30)
        self.assertEqual(out["level"]["date"], day(30))

    def test_board_without_vix_is_empty_not_an_error(self):
        def loader(sym):
            raise vix.bars.BarsError("offline")
        self.assertEqual(vix.board(["AAA"], day(5), loader), {"level": None, "by_symbol": {}})


class LiveTests(unittest.TestCase):
    def setUp(self):
        v = zigzag(70)
        self.data = {vix.VIX_SYMBOL: series(v), "AAA": series([200 - c for c in v])}
        self.today = day(70)

    def test_live_loader_sets_the_level_but_not_the_correlation(self):
        live = lambda sym: series([20.0, 31.5], start=69)
        out = vix.board(["AAA"], self.today, self.data.__getitem__, live)
        self.assertEqual(out["level"]["value"], 31.5)
        self.assertTrue(out["level"]["live"])
        plain = vix.board(["AAA"], self.today, self.data.__getitem__)
        self.assertEqual(out["by_symbol"], plain["by_symbol"])

    def test_failed_live_fetch_falls_back_to_the_daily_level(self):
        def live(sym):
            raise vix.bars.BarsError("timeout")
        out = vix.board(["AAA"], self.today, self.data.__getitem__, live)
        self.assertEqual(out["level"]["value"], round(zigzag(70)[-1], 2))
        self.assertFalse(out["level"]["live"])

    def test_report_uses_the_live_level_too(self):
        live = lambda sym: series([20.0, 31.5], start=69)
        out = vix.report(["AAA"], self.data.__getitem__, live)
        self.assertEqual(out["vix"]["value"], 31.5)


if __name__ == "__main__":
    unittest.main()
