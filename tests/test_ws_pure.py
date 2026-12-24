"""Pure helpers in tracker/wsutil.js, run under node (skipped when node isn't installed)."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

STUB = ("globalThis.window={};globalThis.document={head:{appendChild(){}},createElement:()=>({}),"
        "documentElement:{dataset:{}}};globalThis.localStorage={getItem:()=>null,setItem(){}};"
        "require(%s);const U=window.WsUtil;") % json.dumps(str(ROOT / "tracker" / "wsutil.js"))


def run(expr: str):
    out = subprocess.run(["node", "-e", STUB + "console.log(JSON.stringify(" + expr + "))"],
                         capture_output=True, text=True, timeout=20)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


RULES = {"max_order": 1000, "max_loss": 150, "stop_pct": 15}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SizeForTests(unittest.TestCase):
    def size(self, price, limits=None):
        return run("U.sizeFor(%s,%s)" % (json.dumps(price), json.dumps(limits or RULES)))

    def test_loss_cap_binds(self):
        r = self.size(1.25)   # stop rounds to $1.06: $19 lost each, so the loss cap allows 7 (as the card says)
        self.assertEqual((r["qty"], r["cost"], r["loss"], r["stopPx"]), (7, 875, 133, 1.06))
        r = self.size(2.0)    # $200 a contract: cost allows 5, $30 at the stop allows 5
        self.assertEqual(r["qty"], 5)
        r = self.size(0.8, {**RULES, "max_loss": 50})   # $12 lost each: 4 by loss, 12 by cost
        self.assertEqual((r["qty"], r["limit"], r["loss"]), (4, "loss", 48))

    def test_cost_cap_binds_and_whole_cents(self):
        r = self.size(3.3, {**RULES, "max_loss": 300})
        self.assertEqual((r["qty"], r["limit"], r["cost"]), (3, "cost", 990))
        r = self.size(0.07, {"max_order": 700, "max_loss": 0, "stop_pct": 15})
        self.assertEqual(r["qty"], 100)

    def test_no_dollar_loss_cap(self):
        for cap in (0, None):
            r = self.size(1.0, {**RULES, "max_loss": cap})
            self.assertEqual((r["qty"], r["limit"]), (10, "cost"))

    def test_even_one_contract_breaks_a_rule(self):
        r = self.size(12.0)    # $1,200 a contract
        self.assertEqual(r["qty"], 0)
        self.assertEqual(r["broken"], ["cost", "loss"])
        r = self.size(9.0, {**RULES, "max_order": 5000})   # $135 lost at the stop: fine; at 11 it isn't
        self.assertEqual(r["broken"], [])
        r = self.size(11.0, {**RULES, "max_order": 5000})
        self.assertEqual((r["qty"], r["broken"]), (0, ["loss"]))

    def test_agrees_with_the_cards_own_count_at_every_price(self):
        from tracker import options
        exits = {"stop_pct": 15.0, "take_profit_pct": 30.0}
        prices = [round(c / 100, 2) for c in range(1, 1501)]
        js = run("%s.map((p) => U.sizeFor(p, %s).qty)" % (json.dumps(prices), json.dumps(RULES)))
        for price, got in zip(prices, js):
            limit = options._tick(price)
            loss = options.premium_exits(limit, exits)["loss_each"]
            cost = round(limit * options.MULTIPLIER, 2)
            by_loss = int((RULES["max_loss"] + 0.005) // loss) if loss > 0 else 10 ** 6
            by_cash = int((RULES["max_order"] + 0.005) // cost)
            self.assertEqual(got, max(0, min(by_loss, by_cash)), price)

    def test_bad_prices_and_missing_rules(self):
        for bad in ("", "abc", "0", "-1", None, "20000"):
            self.assertIn("error", self.size(bad))
        self.assertEqual(self.size("$1.25")["qty"], 7)
        self.assertIn("error", self.size(1.0, {"max_order": None, "max_loss": 150, "stop_pct": 15}))
        self.assertIn("error", self.size(1.0, {"max_order": 1000, "max_loss": 150}))



@unittest.skipUnless(shutil.which("node"), "node is not installed")
class JournalCsvTests(unittest.TestCase):
    def cells(self, values):
        return run("%s.map(U.csvCell)" % json.dumps(values))

    def test_formula_cells_get_a_quote_but_numbers_stay_numbers(self):
        self.assertEqual(self.cells(["=1+1", "+SUM(A1)", "-SPY", "@x", "\tx", "\rx", "  =cmd"]),
                         ["'=1+1", "'+SUM(A1)", "'-SPY", "'@x", "'\tx", "\"'\rx\"", "'  =cmd"])
        self.assertEqual(self.cells([-12.5, "-12.5", "+3", "0.07", 0, "1e5"]), ["-12.5", "-12.5", "+3", "0.07", "0", "1e5"])

    def test_quoting_and_empty_cells(self):
        self.assertEqual(self.cells(['say "hi"', "a,b", "two\nlines", None, "", "plain"]),
                         ['"say ""hi"""', '"a,b"', '"two\nlines"', "", "", "plain"])
        self.assertEqual(run("[U.csvCell(NaN), U.csvCell(Infinity)]"), ["", ""])
        self.assertEqual(self.cells(["=a,b"]), ['"\'=a,b"'])

    def test_journal_rows_in_order_with_review_and_raw_numbers(self):
        rows = [{"date": "2026-12-24", "time": "10:42", "symbol": "NVDA", "label": "NVDA 140C 12/31", "kind": "option",
                 "side": "call", "qty": 2, "entry": 1.85, "exit": 1.2, "pnl": -130.0, "since_taken_pct": -35.1,
                 "source": "desk", "grade": "B", "went_right": "Small size", "would_change": "=HYPERLINK(1)",
                 "why": "Range break, on volume"},
                {"date": "2026-12-23", "time": "11:00", "symbol": "AAPL", "label": "AAPL", "kind": "stock", "side": None,
                 "qty": 10, "entry": 190, "exit": None, "pnl": None, "source": "fill", "grade": None, "why": ""}]
        text = run("U.journalCsv(%s)" % json.dumps(rows))
        lines = text.split("\r\n")
        self.assertEqual(lines[0], "date,time,symbol,contract,side,qty,entry,exit,pnl,pct_move,source,grade,"
                                   "followed_plan,went_right,would_change,note")
        self.assertEqual(lines[1], "2026-12-24,10:42,NVDA,NVDA 140C · Dec 31,call,2,1.85,1.2,-130,-35.1,desk,B,partly,"
                                   "Small size,'=HYPERLINK(1),\"Range break, on volume\"")
        self.assertEqual(lines[2], "2026-12-23,11:00,AAPL,,stock,10,190,,,,fill,,,,,")
        self.assertEqual(lines[3], "")
        self.assertEqual(run("U.journalCsv([])").count("\r\n"), 1)


if __name__ == "__main__":
    unittest.main()
