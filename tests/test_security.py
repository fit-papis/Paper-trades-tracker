"""Security checks on the local web server: other websites can't drive it, odd requests are refused cleanly."""
import http.client
import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import server  # noqa: E402


class ServerSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def ask(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": "127.0.0.1:%d" % self.port, **(headers or {})}
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        c.close()
        return out

    def test_same_site_read_works_and_sends_safety_headers(self):
        code, h, _ = self.ask("GET", "/api/live", {"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(code, 200)
        self.assertEqual(h.get("Cross-Origin-Resource-Policy"), "same-origin")
        self.assertEqual(h.get("Cross-Origin-Opener-Policy"), "same-origin")
        self.assertIn("camera=()", h.get("Permissions-Policy", ""))

    def test_other_websites_cannot_call_the_api(self):
        code, _, _ = self.ask("GET", "/api/live", {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(code, 403)

    def test_foreign_host_is_refused(self):
        code, _, _ = self.ask("GET", "/api/live", {"Host": "evil.example"})
        self.assertEqual(code, 403)

    def test_post_from_another_origin_is_refused_even_with_the_token(self):
        code, _, _ = self.ask("POST", "/api/run", {"X-Token": server.TOKEN, "Origin": "https://evil.example",
                                                   "Content-Length": "2"}, b"{}")
        self.assertEqual(code, 403)

    def test_post_without_the_token_is_refused(self):
        code, _, _ = self.ask("POST", "/api/run", {"X-Token": "wrong", "Content-Length": "2"}, b"{}")
        self.assertEqual(code, 403)

    def test_negative_or_garbled_length_is_a_clean_400(self):
        for bad in ("-1", "abc"):
            code, _, _ = self.ask("POST", "/api/run", {"X-Token": server.TOKEN, "Content-Length": bad})
            self.assertEqual(code, 400, bad)

    def test_bad_job_offset_is_a_400(self):
        code, _, _ = self.ask("GET", "/api/job/0123456789ab?from=abc")
        self.assertIn(code, (400, 404))
        server.JOBS["0123456789ab"] = type("J", (), {"lines": [], "done": True, "code": 0})()
        try:
            code, _, _ = self.ask("GET", "/api/job/0123456789ab?from=abc")
            self.assertEqual(code, 400)
        finally:
            server.JOBS.pop("0123456789ab", None)

    def test_slow_clients_time_out(self):
        self.assertTrue(0 < (server.Handler.timeout or 0) <= 60)


if __name__ == "__main__":
    unittest.main()
