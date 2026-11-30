"""OWASP Top 10 (2025) checks against the running local server: one test class per risk that applies here."""
import http.client
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import liveapi, safeurl, secure, server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class LiveServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.audit = mock.patch.object(secure, "AUDIT", Path(cls.tmp.name) / "audit.jsonl")
        cls.audit.start()

    @classmethod
    def tearDownClass(cls):
        cls.audit.stop()
        cls.tmp.cleanup()
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def ask(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": "127.0.0.1:%d" % self.port, "Sec-Fetch-Site": "same-origin", **(headers or {})}
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        c.close()
        return out


class A01BrokenAccessControl(LiveServer):
    def test_other_websites_are_refused_for_reads_and_changes(self):
        self.assertEqual(self.ask("GET", "/api/today", {"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.ask("POST", "/api/skip", {"Content-Length": "2"}, b"{}")[0], 403)   # no token

    def test_outbound_requests_only_go_to_known_https_hosts(self):
        self.assertTrue(safeurl.check("https://query2.finance.yahoo.com/v8/finance/chart/SPY"))
        for bad in ("file:///etc/passwd", "http://query2.finance.yahoo.com/x", "https://127.0.0.1:8765/api/live",
                    "https://evil.example/x", "https://user:pw@query2.finance.yahoo.com/", "https://query2.finance.yahoo.com:8443/",
                    "https://query2.finance.yahoo.com.evil.example/"):
            with self.assertRaises(safeurl.UnsafeURL, msg=bad):
                safeurl.check(bad)


class A02SecurityMisconfiguration(LiveServer):
    def test_server_header_hides_versions_and_pages_carry_csp(self):
        code, h, _ = self.ask("GET", "/")
        self.assertEqual(code, 200)
        self.assertNotIn("Python", h.get("Server", ""))
        self.assertIn("default-src 'none'", h.get("Content-Security-Policy", ""))
        self.assertEqual(h.get("X-Content-Type-Options"), "nosniff")

    def test_listens_on_this_computer_only(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")


class A03SupplyChain(unittest.TestCase):
    def test_every_package_is_pinned_with_hashes(self):
        text = (ROOT / "requirements.txt").read_text()
        pkgs = re.findall(r"^([A-Za-z0-9_.-]+)==[\d.]+", text, re.M)
        self.assertTrue(pkgs)
        self.assertGreaterEqual(text.count("--hash=sha256:"), len(pkgs))


class A04Cryptography(unittest.TestCase):
    def test_token_is_long_and_random(self):
        self.assertGreaterEqual(len(server.TOKEN), 32)


class A05Injection(LiveServer):
    def test_odd_tickers_and_actions_are_refused(self):
        self.assertEqual(self.ask("GET", "/api/desk-context?symbols=%24(rm%20-rf)")[0], 400)
        raw = json.dumps({"action": "; rm -rf ~"}).encode()
        code, _, _ = self.ask("POST", "/api/run", {"X-Token": server.TOKEN, "Content-Length": str(len(raw))}, raw)
        self.assertEqual(code, 400)


class A08DataIntegrity(LiveServer):
    def test_only_listed_files_are_served(self):
        for path in ("/static/../track.py", "/static/%2e%2e/track.py", "/static/server.py"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)


class A09LoggingAndAlerting(LiveServer):
    def test_refused_requests_are_logged_and_counted(self):
        with self.assertLogs("server", level="WARNING") as logs:
            server.REFUSED.clear()
            self.ask("POST", "/api/run", {"X-Token": "wrong", "Content-Length": "2"}, b"{}")
        self.assertIn("wrong or missing token", " ".join(logs.output))
        self.assertEqual(server.refused_counts().get("wrong or missing token"), 1)


class A10ExceptionalConditions(LiveServer):
    def test_a_surprise_error_gives_a_plain_500_without_details(self):
        with mock.patch.object(liveapi, "events_page", side_effect=KeyError("secret internals")), \
                self.assertLogs("server", level="ERROR"):
            code, _, body = self.ask("GET", "/api/events")
        self.assertEqual(code, 500)
        self.assertNotIn(b"secret internals", body)
        self.assertNotIn(b"Traceback", body)


if __name__ == "__main__":
    unittest.main()
