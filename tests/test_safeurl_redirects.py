"""Redirects must not get past the https allow-list or carry a key to another host (OWASP A01).
No network: a fake https handler answers every request from a script."""

import email.message
import io
import sys
import unittest
import urllib.error
import urllib.request
import urllib.response
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import bars, health, lse, optchain, safeurl  # noqa: E402

EVIL = "https://attacker.example/steal"
YAHOO1 = "https://query1.finance.yahoo.com/v8/finance/chart/SPY"
YAHOO2 = "https://query2.finance.yahoo.com/v8/finance/chart/SPY"


class FakeHTTPS(urllib.request.HTTPSHandler):
    """Answers a 302 to `location` for the first request, then 200 {} for anything else. Records every request."""

    def __init__(self, location: str) -> None:
        super().__init__()
        self.location = location
        self.seen: list[urllib.request.Request] = []

    def https_open(self, req):
        self.seen.append(req)
        headers = email.message.Message()
        if len(self.seen) == 1:
            headers["Location"] = self.location
            resp = urllib.response.addinfourl(io.BytesIO(b""), headers, req.full_url, 302)
            resp.msg = "Found"
            return resp
        headers["Content-Type"] = "application/json"
        resp = urllib.response.addinfourl(io.BytesIO(b"{}"), headers, req.full_url, 200)
        resp.msg = "OK"
        return resp


def fake_opener(location: str) -> tuple[urllib.request.OpenerDirector, FakeHTTPS]:
    fake = FakeHTTPS(location)
    return safeurl.build_opener(fake), fake


class RedirectHandlerTests(unittest.TestCase):
    def test_redirect_off_the_allow_list_is_refused_and_never_sent(self):
        opener, fake = fake_opener(EVIL)
        req = urllib.request.Request(YAHOO1, headers={"Authorization": "Bearer t0k"})
        with self.assertRaises(urllib.error.HTTPError):
            opener.open(req, timeout=1)
        self.assertEqual([r.full_url for r in fake.seen], [YAHOO1])

    def test_redirect_to_plain_http_is_refused(self):
        opener, fake = fake_opener("http://query1.finance.yahoo.com/x")
        with self.assertRaises(urllib.error.HTTPError):
            opener.open(urllib.request.Request(YAHOO1), timeout=1)
        self.assertEqual(len(fake.seen), 1)

    def test_redirect_to_another_allowed_host_drops_the_credentials(self):
        opener, fake = fake_opener(YAHOO2)
        req = urllib.request.Request(YAHOO1, headers={"Authorization": "Bearer t0k", "X-API-Key": "k3y",
                                                      "User-Agent": "trader-tracker/1.0"})
        with opener.open(req, timeout=1) as resp:
            self.assertEqual(resp.status, 200)
        hop = fake.seen[1]
        self.assertEqual(hop.full_url, YAHOO2)
        names = {k.lower() for k, _ in hop.header_items()}
        self.assertNotIn("authorization", names)
        self.assertNotIn("x-api-key", names)
        self.assertIn("user-agent", names)

    def test_redirect_on_the_same_host_keeps_the_credentials(self):
        opener, fake = fake_opener("https://query1.finance.yahoo.com/other")
        req = urllib.request.Request(YAHOO1, headers={"Authorization": "Bearer t0k"})
        with opener.open(req, timeout=1):
            pass
        self.assertEqual(fake.seen[1].get_header("Authorization"), "Bearer t0k")


class AllowListTests(unittest.TestCase):
    def test_only_the_data_hosts_the_app_uses_are_allowed(self):
        self.assertEqual(safeurl.ALLOWED_HOSTS, frozenset({
            "query1.finance.yahoo.com", "query2.finance.yahoo.com", "fc.yahoo.com",
            "download.londonstrategicedge.com", "api.osv.dev"}))

    def test_removed_broker_host_is_refused(self):
        with self.assertRaises(safeurl.UnsafeURL):
            safeurl.check("https://api." + "schw" + "abapi.com/marketdata/v1/chains")


class CallSitesUseTheSafeOpenerTests(unittest.TestCase):
    """Every module that sends a request out follows redirects only through safeurl's checked opener."""

    def patched(self):
        opener, fake = fake_opener(EVIL)
        return mock.patch.object(safeurl, "_OPENER", opener), fake

    def test_lse(self):
        patch, fake = self.patched()
        req = urllib.request.Request("https://download.londonstrategicedge.com/x", headers={"X-API-Key": "k3y"})
        with patch, self.assertRaises(lse.LSEError):
            lse._open(req)
        self.assertEqual(len(fake.seen), 1)

    def test_bars(self):
        patch, fake = self.patched()
        with patch, mock.patch.object(bars.netguard, "check"), mock.patch.object(bars.netguard, "pushed_back"), \
                self.assertRaises(bars.BarsError):
            bars._fetch("SPY", "1d", "5m")
        self.assertEqual(len(fake.seen), 1)

    def test_health_osv(self):
        patch, fake = self.patched()
        with patch, self.assertRaises(urllib.error.HTTPError):
            health.osv_query("websockets", "15.0.1")
        self.assertEqual(len(fake.seen), 1)

    def test_optchain_session_opener_checks_redirects(self):
        redirectors = [h for h in optchain._Session().opener.handlers if isinstance(h, urllib.request.HTTPRedirectHandler)]
        self.assertEqual([type(h) for h in redirectors], [safeurl.SafeRedirectHandler])

if __name__ == "__main__":
    unittest.main()
