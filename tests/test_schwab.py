"""Schwab sign-in and option chains, against canned replies (no network)."""

import datetime as dt
import json
import stat
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import flow, schwab  # noqa: E402

NOW = dt.datetime(2026, 11, 13, 10, 0, tzinfo=flow.NY).timestamp()
TRADE_MS = int(dt.datetime(2026, 11, 13, 9, 59, 30, tzinfo=flow.NY).timestamp() * 1000)


def contract(strike, last, bid, ask, volume, **extra):
    return [{"strikePrice": strike, "last": last, "bid": bid, "ask": ask, "totalVolume": volume,
             "tradeTimeInLong": TRADE_MS, **extra}]


CHAIN = {"status": "SUCCESS", "underlying": {"last": 162.5},
         "callExpDateMap": {"2026-11-13:0": {"165.0": contract(165.0, 0.5, 0.45, 0.5, 900),
                                             "170.0": contract(170.0, 0.1, 0.05, 0.1, 5, nonStandard=True)},
                            "2026-11-20:7": {"165.0": contract(165.0, 2.0, 1.9, 2.1, 40)}},
         "putExpDateMap": {"2026-11-13:0": {"160.0": contract(160.0, 0.3, 0.3, 0.35, 700)}}}


class Fake:
    """Answers token and chain requests; remembers what was asked."""

    def __init__(self, chain=CHAIN, token_code=200, chain_code=200):
        self.chain, self.token_code, self.chain_code, self.calls = chain, token_code, chain_code, []

    def __call__(self, req):
        self.calls.append(req)
        if req.full_url == schwab.TOKEN_URL:
            form = urllib.parse.parse_qs(req.data.decode())
            body = {"access_token": "acc-%d" % len(self.calls), "expires_in": 1800}
            if form["grant_type"] == ["authorization_code"]:
                body["refresh_token"] = "ref-1"
            return self.token_code, json.dumps(body).encode()
        return self.chain_code, json.dumps(self.chain).encode()


class TmpSchwab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [mock.patch.object(schwab, "APP_FILE", root / "schwab.json"),
                        mock.patch.object(schwab, "TOKEN_FILE", root / "schwab_token.json"),
                        mock.patch.dict(schwab._expirations, clear=True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def sign_in(self, fake, now=NOW):
        schwab.save_app("key", "secret")
        return schwab.finish_login("https://127.0.0.1/?code=C0.abc%40&session=x", http=fake, now=now)


class SignInTests(TmpSchwab):
    def test_status_walks_off_login_ok_expired(self):
        self.assertEqual(schwab.status(NOW)["state"], "off")
        schwab.save_app("key", "secret")
        self.assertEqual(schwab.status(NOW)["state"], "login")
        self.assertEqual(self.sign_in(Fake()), {"state": "ok", "days_left": 7.0})
        self.assertEqual(schwab.status(NOW + 8 * 86400)["state"], "expired")

    def test_login_sends_the_decoded_code_and_basic_auth(self):
        fake = Fake()
        self.sign_in(fake)
        req = fake.calls[0]
        form = urllib.parse.parse_qs(req.data.decode())
        self.assertEqual((form["code"], form["redirect_uri"]), (["C0.abc@"], ["https://127.0.0.1"]))
        self.assertEqual(req.get_header("Authorization"), "Basic a2V5OnNlY3JldA==")

    def test_secret_files_are_private(self):
        self.sign_in(Fake())
        for path in (schwab.APP_FILE, schwab.TOKEN_FILE):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_bad_inputs_are_refused(self):
        with self.assertRaises(ValueError):
            schwab.save_app("", "secret")
        with self.assertRaises(ValueError):
            schwab.save_app("key", "secret", "http://127.0.0.1")
        schwab.save_app("key", "secret")
        with self.assertRaises(ValueError):
            schwab.finish_login("https://127.0.0.1/?error=denied", http=Fake(), now=NOW)

    def test_a_refused_sign_in_never_repeats_schwabs_reply(self):
        schwab.save_app("key", "secret")
        with self.assertRaises(schwab.SignInNeeded) as ctx:
            schwab.finish_login("https://127.0.0.1/?code=x", http=Fake(token_code=400), now=NOW)
        self.assertNotIn("acc-", str(ctx.exception))

    def test_access_token_is_reused_then_renewed(self):
        fake = Fake()
        self.sign_in(fake)
        first = schwab.access_token(fake, NOW + 60)
        self.assertEqual(len(fake.calls), 1)                      # still fresh: no new request
        second = schwab.access_token(fake, NOW + 1790)            # inside the last minute: renew
        self.assertNotEqual(first, second)
        self.assertEqual(json.loads(schwab.TOKEN_FILE.read_text())["refresh_token"], "ref-1")

    def test_after_seven_days_it_asks_for_a_new_sign_in(self):
        fake = Fake()
        self.sign_in(fake)
        with self.assertRaises(schwab.SignInNeeded):
            schwab.access_token(fake, NOW + 8 * 86400)

    def test_login_url_names_the_app_and_callback(self):
        schwab.save_app("key", "secret")
        self.assertEqual(schwab.login_url(), schwab.AUTH_URL + "?client_id=key&redirect_uri=https%3A%2F%2F127.0.0.1")


class FakeKeychain:
    """Stands in for tracker.secure's Keychain calls; the real Keychain is never touched."""

    def __init__(self, works=True):
        self.items, self.works = {}, works

    def get(self, name):
        return self.items.get(name)

    def set(self, name, value):
        if not self.works:
            return False
        self.items[name] = value
        return True


class KeychainTests(TmpSchwab):
    def setUp(self):
        super().setUp()
        self.kc = FakeKeychain()
        for p in (mock.patch.object(schwab.secure, "keychain_get", side_effect=self.kc.get),
                  mock.patch.object(schwab.secure, "keychain_set", side_effect=self.kc.set)):
            p.start()
            self.addCleanup(p.stop)

    def test_app_key_and_sign_in_go_to_the_keychain_not_files(self):
        self.sign_in(Fake())
        self.assertEqual(set(self.kc.items), {schwab.KEYCHAIN_APP, schwab.KEYCHAIN_TOKEN})
        self.assertFalse(schwab.APP_FILE.exists())
        self.assertFalse(schwab.TOKEN_FILE.exists())
        self.assertEqual(schwab.status(NOW)["state"], "ok")
        self.assertEqual(schwab.access_token(Fake(), NOW + 60), "acc-1")

    def test_old_plain_files_move_into_the_keychain_once_and_stay_as_private_bak(self):
        schwab._write_private(schwab.APP_FILE, {"app_key": "key", "app_secret": "secret", "callback": "https://127.0.0.1"})
        schwab._write_private(schwab.TOKEN_FILE, {"refresh_token": "ref-1", "refresh_expires": NOW + 86400,
                                                 "access_token": "acc-0", "access_expires": NOW + 1800})
        self.assertEqual(schwab.status(NOW)["state"], "ok")
        self.assertEqual(set(self.kc.items), {schwab.KEYCHAIN_APP, schwab.KEYCHAIN_TOKEN})
        for path in (schwab.APP_FILE, schwab.TOKEN_FILE):
            bak = path.with_name(path.name + ".bak")
            self.assertFalse(path.exists())
            self.assertTrue(bak.exists())
            self.assertEqual(stat.S_IMODE(bak.stat().st_mode), 0o600)
        self.assertEqual(schwab.access_token(Fake(), NOW + 60), "acc-0")   # now read back from the Keychain

    def test_without_a_keychain_the_private_files_are_used(self):
        self.kc.works = False
        self.sign_in(Fake())
        self.assertEqual(self.kc.items, {})
        self.assertTrue(schwab.APP_FILE.exists() and schwab.TOKEN_FILE.exists())


class ChainTests(TmpSchwab):
    def test_nearest_expiration_in_the_shape_flow_reads(self):
        fake = Fake()
        self.sign_in(fake)
        c = schwab.chain("NVDA", None, http=fake, now=NOW)
        self.assertEqual((c["source"], c["expiry"], c["quote"]), ("schwab", 1794528000, {"regularMarketPrice": 162.5}))
        self.assertEqual(c["expirations"], [1794528000, 1794528000 + 7 * 86400])
        self.assertEqual(c["calls"], [{"strike": 165.0, "lastPrice": 0.5, "bid": 0.45, "ask": 0.5, "volume": 900,
                                       "lastTradeDate": TRADE_MS // 1000}])
        snap = flow.snapshot(c, dt.date(2026, 11, 13))
        self.assertEqual(snap["contracts"], {"C165": [900, 0.5, 0.45, 0.5], "P160": [700, 0.3, 0.3, 0.35]})
        self.assertEqual((snap["source"], snap["as_of"]), ("schwab", "09:59:30"))

    def test_a_picked_expiration_is_used_and_asked_for_by_date(self):
        fake = Fake()
        self.sign_in(fake)
        c = schwab.chain("NVDA", 1794528000 + 7 * 86400, http=fake, now=NOW)
        self.assertEqual(c["calls"][0]["volume"], 40)
        self.assertIn("fromDate=2026-11-20&toDate=2026-11-20", fake.calls[-1].full_url)
        self.assertEqual(fake.calls[-1].get_header("Authorization"), "Bearer acc-1")

    def test_expirations_are_remembered(self):
        fake = Fake()
        self.sign_in(fake)
        schwab.chain("NVDA", None, http=fake, now=NOW)
        schwab.chain("NVDA", None, http=fake, now=NOW + 20)
        self.assertEqual(len(fake.calls), 4)   # sign-in, expirations, chain, chain

    def test_401_means_sign_in_again_and_500_is_an_outage(self):
        fake = Fake(chain_code=401)
        self.sign_in(fake)
        with self.assertRaises(schwab.SignInNeeded):
            schwab.chain("NVDA", None, http=fake, now=NOW)
        fake.chain_code = 500
        with self.assertRaises(schwab.SchwabError) as ctx:
            schwab.chain("NVDA", None, http=fake, now=NOW)
        self.assertNotIsInstance(ctx.exception, schwab.SignInNeeded)

    def test_bad_ticker_never_reaches_schwab(self):
        fake = Fake()
        self.sign_in(fake)
        with self.assertRaises(schwab.SchwabError):
            schwab.chain("NVDA&x=1", None, http=fake, now=NOW)
        self.assertEqual(len(fake.calls), 1)


class FlowSourceTests(TmpSchwab):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp.name)
        extra = [mock.patch.object(flow, "FLOW_DIR", root / "flow"), mock.patch.object(flow, "LIST_PATH", root / "flow.json")]
        for p in extra:
            p.start()
        self.patches += extra

    def test_not_signed_in_reads_yahoo(self):
        with mock.patch.object(flow.optchain, "chain", return_value={"expiry": 1}) as yahoo:
            self.assertEqual(flow.fetch_chain("NVDA", None, 30), {"expiry": 1})
            yahoo.assert_called_once_with("NVDA", None, 30)

    def test_signed_in_reads_schwab_and_falls_back_only_when_sign_in_fails(self):
        self.sign_in(Fake(), now=time.time())   # schwab.live() checks the real clock; a fixed date expires in 7 days
        with mock.patch.object(flow.optchain, "chain", return_value={"expiry": 1}) as yahoo:
            with mock.patch.object(schwab, "chain", return_value={"source": "schwab"}):
                self.assertEqual(flow.fetch_chain("NVDA", None, 30), {"source": "schwab"})
            with mock.patch.object(schwab, "chain", side_effect=schwab.SignInNeeded("x")):
                self.assertEqual(flow.fetch_chain("NVDA", None, 30), {"expiry": 1})
            with mock.patch.object(schwab, "chain", side_effect=schwab.SchwabError("down")):
                with self.assertRaises(schwab.SchwabError):
                    flow.fetch_chain("NVDA", None, 30)
            self.assertEqual(yahoo.call_count, 1)

    def test_switching_source_starts_over_instead_of_dumping_15_minutes(self):
        def at(mm):
            return dt.datetime(2026, 11, 13, 10, mm, tzinfo=flow.NY)

        def chain(volume, source=None):
            c = {"expiry": 1794528000, "quote": {"regularMarketPrice": 162.0}, "puts": [],
                 "calls": [{"strike": 165, "volume": volume, "lastPrice": 2.0, "bid": 1.9, "ask": 2.1,
                            "lastTradeDate": int(at(0).timestamp())}]}
            return {**c, "source": source} if source else c
        flow.add("NVDA")
        flow.record("NVDA", chain(100), at(1))
        flow.record("NVDA", chain(110), at(2))
        self.assertIsNone(flow.record("NVDA", chain(5000, "schwab"), at(3)))
        after = flow.record("NVDA", chain(5010, "schwab"), at(4))
        self.assertEqual(after["d"], {"C165": [1000, 1000]})
        self.assertEqual(flow.page("NVDA", 0, 7, None, None, at(5))["view"]["source"], "schwab")


if __name__ == "__main__":
    unittest.main()
