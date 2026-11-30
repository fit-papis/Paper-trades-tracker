"""Strike chooser: three deltas side by side, sized to your limits."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import options, strikes  # noqa: E402

NOW = dt.datetime(2026, 11, 30, 11, 0, tzinfo=options.NY)
EXP = int(dt.datetime(2026, 12, 4, 21, 0, tzinfo=dt.timezone.utc).timestamp())


def chain(spot=100.0, iv=0.35):
    t = options.years_left(options.expiry_date(EXP), NOW)
    calls = []
    for k in range(85, 116):
        p = options.price(spot, k, t, iv, "call")
        calls.append({"contractSymbol": "X%d" % k, "strike": k, "bid": round(p - 0.05, 2),
                      "ask": round(p + 0.05, 2), "openInterest": 500})
    return {"quote": {"regularMarketPrice": spot}, "expiry": EXP, "calls": calls, "puts": []}


class StrikeTests(unittest.TestCase):
    def test_three_deltas_cheaper_ones_fit_more_contracts(self):
        r = strikes.compare(chain(), "call", NOW, 1000, 150, 15)
        self.assertEqual([x["target"] for x in r["rows"]], [0.35, 0.5, 0.65])
        strikes_ = [x["strike"] for x in r["rows"]]
        self.assertEqual(strikes_, sorted(strikes_, reverse=True))
        qty = [x["qty"] for x in r["rows"]]
        self.assertGreaterEqual(qty[0], qty[2])
        for x in r["rows"]:
            self.assertLessEqual(x["cost"], 1000)
            self.assertLessEqual(x["risk"], 150.01)

    def test_no_price_or_bad_kind(self):
        with self.assertRaises(ValueError):
            strikes.compare({**chain(), "quote": {}}, "call", NOW, 1000, 150, 15)
        with self.assertRaises(ValueError):
            strikes.compare(chain(), "straddle", NOW, 1000, 150, 15)
        self.assertEqual(strikes.compare(chain(), "put", NOW, 1000, 150, 15)["rows"], [])


if __name__ == "__main__":
    unittest.main()
