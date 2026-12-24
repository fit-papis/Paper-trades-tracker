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
        r = self.size(1.25)   # $125 a contract, $18.75 lost at -15%: cost allows 8, loss allows 8
        self.assertEqual((r["qty"], r["cost"], r["loss"]), (8, 1000, 150))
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

    def test_bad_prices_and_missing_rules(self):
        for bad in ("", "abc", "0", "-1", None, "20000"):
            self.assertIn("error", self.size(bad))
        self.assertEqual(self.size("$1.25")["qty"], 8)
        self.assertIn("error", self.size(1.0, {"max_order": None, "max_loss": 150, "stop_pct": 15}))
        self.assertIn("error", self.size(1.0, {"max_order": 1000, "max_loss": 150}))


if __name__ == "__main__":
    unittest.main()
