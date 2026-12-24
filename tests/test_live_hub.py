"""The live channel: hub ring and resume ids, slow pages, the ticker, the /api/stream route and the page's fallback plan."""
import http.client
import json
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import hub, server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class HubTests(unittest.TestCase):
    def test_unchanged_payload_is_not_sent_and_ring_is_bounded(self):
        h = hub.Hub(boot="b")
        self.assertIsNotNone(h.publish("live", "upsert", {"n": 1}))
        self.assertIsNone(h.publish("live", "upsert", {"n": 1}))
        for i in range(hub.RING + 50):
            h.publish("held", "upsert", {"i": i})
        self.assertEqual(len(h.ring), hub.RING)
        self.assertEqual(h.snapshot(["live"])[0]["data"], {"n": 1})
        self.assertEqual(h.snapshot(["live"])[0]["op"], "snapshot")
        with self.assertRaises(ValueError):
            h.publish("nope", "upsert", {})

    def test_resume_inside_ring_sends_only_what_was_missed(self):
        h = hub.Hub(boot="b")
        h.publish("live", "upsert", {"n": 1})
        mid = h.publish("held", "upsert", {"n": 2})["id"]
        h.publish("live", "upsert", {"n": 3})
        h.publish("lean", "upsert", {"n": 4})
        got = h.resume(mid, ("live", "held"))
        self.assertEqual([(e["topic"], e["data"]) for e in got], [("live", {"n": 3})])

    def test_stale_or_foreign_or_too_high_id_gives_snapshots(self):
        h = hub.Hub(boot="b")
        h.publish("live", "upsert", {"n": 1})
        h.publish("held", "upsert", {"n": 2})
        for bad in ("old-1", "b-99", "b-x", "garbage"):
            got = h.resume(bad, ("live", "held"))
            self.assertEqual({e["op"] for e in got}, {"snapshot"}, bad)
            self.assertEqual(len(got), 2, bad)
        for i in range(hub.RING + 5):
            h.publish("today", "upsert", {"i": i})
        self.assertEqual(h.resume("b-1", ("live",))[0]["op"], "snapshot")   # fell out of the ring

    def test_slow_page_is_marked_for_snapshot_and_never_blocks(self):
        h = hub.Hub(boot="b")
        sub = h.subscribe(("live",))
        for i in range(hub.QUEUE_MAX + 10):
            h.publish("live", "upsert", {"i": i})
        events, snap = sub.take(0)
        self.assertTrue(snap)
        self.assertLess(len(events), hub.QUEUE_MAX)

    def test_subscriber_cap_and_topic_parsing(self):
        h = hub.Hub()
        subs = [h.subscribe(("live",)) for _ in range(hub.MAX_SUBSCRIBERS)]
        self.assertIsNone(h.subscribe(("live",)))
        h.unsubscribe(subs[0])
        self.assertIsNotNone(h.subscribe(("live",)))
        self.assertEqual(hub.parse_topics("live, held,live"), ("live", "held"))
        self.assertIsNone(hub.parse_topics(""))
        self.assertIsNone(hub.parse_topics("live,secrets"))

    def test_frame_format(self):
        f = hub.frame({"id": "b-3", "topic": "live", "op": "upsert", "data": {"a": 1}}).decode()
        self.assertEqual(f, 'id: b-3\nevent: live\ndata: {"op":"upsert","data":{"a":1}}\n\n')
        self.assertEqual(hub.frame(comment="ping"), b": ping\n\n")


class TickerTests(unittest.TestCase):
    def test_no_producer_runs_without_a_page_and_each_runs_on_its_own_pace(self):
        h, now, calls = hub.Hub(), [0.0], []
        prod = {"live": (5, lambda: calls.append("live") or {"n": len(calls)}),
                "lean": (60, lambda: calls.append("lean") or {"x": 1})}
        t = hub.Ticker(h, prod, lambda: now[0])
        self.assertEqual(t.step(), [])
        self.assertEqual(calls, [])
        sub = h.subscribe(("live", "lean"))
        self.assertEqual(sorted(t.step()), ["lean", "live"])
        now[0] = 6
        self.assertEqual(t.step(), ["live"])
        events, _ = sub.take(0)
        self.assertEqual([e["topic"] for e in events], ["live", "lean", "live"])

    def test_a_failing_producer_does_not_stop_the_others(self):
        h = hub.Hub()
        h.subscribe(("live", "held"))
        t = hub.Ticker(h, {"held": (5, lambda: 1 / 0), "live": (5, lambda: {"ok": True})}, lambda: 0.0)
        t.step()
        self.assertEqual(h.snapshot(["live"])[0]["data"], {"ok": True})


class ThreadPerFeedTests(unittest.TestCase):
    def test_a_stuck_feed_does_not_hold_up_live_prices(self):
        h, stop, gate = hub.Hub(), threading.Event(), threading.Event()
        h.subscribe(("live", "today"))
        prod = {"today": (60, lambda: gate.wait(10) or {"t": 1}), "live": (5, lambda: {"ok": True})}
        hub.start_tickers(h, prod, lambda: 0.0, stop, tick_s=0.01)
        try:
            for _ in range(200):
                if h.snapshot(["live"]):
                    break
                threading.Event().wait(0.01)
            self.assertEqual(h.snapshot(["live"])[0]["data"], {"ok": True})
            self.assertEqual(h.snapshot(["today"]), [])   # still stuck
        finally:
            gate.set()
            stop.set()

    def test_slow_feeds_are_sent_even_when_unchanged(self):
        h, now = hub.Hub(), [0.0]
        sub = h.subscribe(("ctx", "live"))
        t = hub.Ticker(h, {"ctx": (60, lambda: {"same": 1}), "live": (5, lambda: {"same": 1})}, lambda: now[0])
        t.step()
        now[0] = 61
        t.step()
        events, _ = sub.take(0)
        self.assertEqual([e["topic"] for e in events], ["ctx", "live", "ctx"])   # live unchanged: not re-sent


class StreamRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved_hub = server.HUB
        server.HUB = hub.Hub(boot="t")
        server.STREAM_STOP.clear()
        cls.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        server.STREAM_STOP.set()
        for s in list(server.HUB.subs):
            s.wake()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.HUB = cls.saved_hub
        server.STREAM_STOP.clear()

    def open(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.port, "Sec-Fetch-Site": "same-origin", **(headers or {})})
        return c, c.getresponse()

    @staticmethod
    def read_events(resp, n):
        out, cur = [], {}
        while len(out) < n:
            line = resp.fp.readline().decode().rstrip("\n")
            if not line:
                if "event" in cur:
                    out.append(cur)
                cur = {}
                continue
            k, _, v = line.partition(": ")
            cur[k] = v
        return out

    def test_snapshot_then_change_then_resume(self):
        server.HUB.publish("live", "upsert", {"agents": [{"symbol": "SPY"}]})
        server.HUB.publish("held", "upsert", {"held": []})
        c, r = self.open("/api/stream?topics=live,held")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "text/event-stream")
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        first = self.read_events(r, 2)
        self.assertEqual([e["event"] for e in first], ["live", "held"])
        self.assertEqual(json.loads(first[0]["data"])["op"], "snapshot")
        server.HUB.publish("live", "upsert", {"agents": []})
        nxt = self.read_events(r, 1)[0]
        self.assertEqual(json.loads(nxt["data"]), {"op": "upsert", "data": {"agents": []}})
        c.close()
        server.HUB.publish("held", "upsert", {"held": [1]})
        c2, r2 = self.open("/api/stream?topics=live,held", {"Last-Event-ID": nxt["id"]})
        got = self.read_events(r2, 1)[0]
        self.assertEqual((got["event"], json.loads(got["data"])["data"]), ("held", {"held": [1]}))
        c2.close()

    def test_bad_topics_and_other_sites_are_refused(self):
        c, r = self.open("/api/stream?topics=secrets")
        self.assertEqual(r.status, 400)
        c.close()
        c, r = self.open("/api/stream?topics=live", {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status, 403)
        c.close()


@unittest.skipUnless(shutil.which("node"), "node not installed")
class FallbackPlanTests(unittest.TestCase):
    def test_backoff_and_switch_to_timers_after_two_failures(self):
        js = ("globalThis.window={};globalThis.document={head:{appendChild(){}},createElement:()=>({}),"
              "documentElement:{dataset:{}}};globalThis.localStorage={getItem:()=>null,setItem(){}};"
              "require(%s);const p=window.WsUtil.streamPlan;"
              "console.log(JSON.stringify([1,2,3,4,5,9].map(p)))") % json.dumps(str(ROOT / "tracker" / "wsutil.js"))
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        plans = json.loads(out.stdout)
        self.assertEqual([p["delay"] for p in plans], [2000, 5000, 15000, 30000, 60000, 60000])
        self.assertEqual([p["poll"] for p in plans], [False, True, True, True, True, True])


if __name__ == "__main__":
    unittest.main()
