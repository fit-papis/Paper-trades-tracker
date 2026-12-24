"""A milestone is only shown as reached when it was reached."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import pctfmt  # noqa: E402


class HonestTests(unittest.TestCase):
    def test_just_under_a_mark_shows_one_decimal_below(self):
        self.assertEqual(pctfmt.label(24.5), "+24.5%")       # one decimal, cut down: never +25%
        self.assertEqual(pctfmt.label(24.99), "+24.9%")
        self.assertEqual(pctfmt.label(49.6), "+49.6%")
        self.assertEqual(pctfmt.label(99.95), "+99.9%")
        self.assertEqual(pctfmt.label(-14.7), "-14.7%")

    def test_reached_and_ordinary_values_round_normally(self):
        self.assertEqual(pctfmt.label(25.0), "+25%")
        self.assertEqual(pctfmt.label(25.4), "+25%")
        self.assertEqual(pctfmt.label(37.6), "+38%")
        self.assertEqual(pctfmt.label(24.4), "+24%")
        self.assertEqual(pctfmt.label(-15.2), "-15%")
        self.assertEqual(pctfmt.label(None), "–")

    def test_with_decimals(self):
        self.assertEqual(pctfmt.label(24.96, 1), "+24.9%")
        self.assertEqual(pctfmt.label(12.34, 1), "+12.3%")


if __name__ == "__main__":
    unittest.main()
