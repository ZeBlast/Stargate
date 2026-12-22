"""Uploads from other devices show while they arrive (In transit, the
dock, the Starmap). The counter (stargate_incoming) on its own, then a real
hub: /api/jobs "incoming", the live "transfers" event, and who sees what."""
import http.client
import json
import sys
import time
import unittest

import hubtest
from hubtest import Hub
from test_live import SSE, cookie_of

sys.path.insert(0, hubtest.APP)
import stargate_incoming  # noqa: E402


class CounterTests(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.told = []
        self.inc = stargate_incoming.Incoming(clock=lambda: self.now[0], on_change=lambda: self.told.append(self.now[0]))

    def later(self, s):
        self.now[0] += s

    def one(self):
        snap = self.inc.snapshot()
        self.assertEqual(len(snap), 1, snap)
        return snap[0]

    def test_a_phone_backup_is_one_arrival_with_progress(self):
        self.inc.begin("a", "phone1", "app", "Phone uploads", "Camera", "IMG_1.jpg", 1000)
        self.inc.add("a", 400)
        a = self.one()
        self.assertEqual((a["status"], a["files_done"], a["bytes_done"], a["bytes_total"]), ("receiving", 0, 400, 1000))
        self.assertEqual(a["current"], [{"name": "IMG_1.jpg", "size": 1000, "got": 400, "phase": "receiving"}])
        self.inc.add("a", 600)
        self.inc.checking("a")
        self.assertEqual(self.one()["status"], "checking")
        self.inc.end("a")
        self.later(1)
        self.inc.begin("b", "phone1", "app", "Phone uploads", "Camera", "IMG_2.jpg", 500)
        a = self.one()
        self.assertEqual((a["files_done"], a["bytes_done"], a["bytes_total"], a["files_total"]), (1, 1000, 1500, None))
        self.inc.end("b")
        self.assertEqual(self.one()["status"], "waiting", "between files the arrival stays open")
        self.later(stargate_incoming.IDLE + 1)
        a = self.one()
        self.assertEqual((a["status"], a["files_done"], a["bytes_done"]), ("done", 2, 1500))
        self.assertEqual(self.inc.active(), 0)
        self.later(stargate_incoming.KEEP + 1)
        self.assertEqual(self.inc.snapshot(), [], "finished arrivals go after a couple of minutes")

    def test_the_phone_can_say_how_many_and_the_last_one_ends_it(self):
        for i in range(3):
            self.inc.begin(f"f{i}", "phone1", "app", "Phone uploads", "Camera", f"IMG_{i}.jpg", 10, batch_total="3", batch_index=str(i))
            if i == 1:
                self.assertEqual(self.one()["files_total"], 3)
            self.inc.end(f"f{i}")
        a = self.one()
        self.assertEqual((a["status"], a["files_done"], a["files_total"]), ("done", 3, 3))

    def test_devices_and_ways_in_are_kept_apart_and_failures_counted(self):
        self.inc.begin("a", "phone1", "app", "Phone uploads", "", "a.jpg", 10)
        self.inc.begin("b", "laptop", "browser", "Documents", "", "b.pdf", 10)
        self.assertEqual(len(self.inc.snapshot()), 2)
        self.inc.end("a", ok=False)
        a = [x for x in self.inc.snapshot() if x["dev"] == "phone1"][0]
        self.assertEqual((a["files_done"], a["files_failed"]), (0, 1))
        self.inc.end("nope")  # unknown keys are ignored

    def test_an_upload_that_stopped_mid_way_is_dropped(self):
        self.inc.begin("a", "phone1", "app", "Phone uploads", "", "a.mp4", 10_000_000)
        self.inc.add("a", 1000)
        self.later(stargate_incoming.STALE + 1)
        a = self.one()
        self.assertEqual((a["status"], a["files_failed"], a["current"]), ("done", 1, []))

    def test_speed_and_how_often_pages_are_told(self):
        self.inc.begin("a", "phone1", "app", "Phone uploads", "", "a.mp4", 10_000_000)
        n = len(self.told)
        for _ in range(8):
            self.later(0.5)
            self.inc.add("a", 1_000_000)
        self.assertAlmostEqual(self.one()["rate"], 2_000_000, delta=1)
        self.assertLessEqual(len(self.told) - n, 5, "at most about once a second while bytes flow")


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/old.jpg": "x"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def pair(self, role="full"):
        h = self.hub
        st, obj, _ = h.post("/api/stepup", {"pin": hubtest.PIN})
        self.assertEqual(st, 200, obj)
        st, obj, _ = h.post("/api/pair/new", {"role": role})
        self.assertEqual(st, 200, obj)
        st, obj, r = h.post("/api/pair/redeem", {"token": obj["url"].rsplit("/", 1)[1]}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        return cookie_of(r)

    def incoming(self, cookie=None):
        st, obj, _ = self.hub.request("GET", "/api/jobs", cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj["incoming"]

    def test_a_phone_upload_shows_while_it_arrives_and_pages_are_told_without_names(self):
        h = self.hub
        phone = self.pair()
        s = SSE(h)
        self.addCleanup(s.close)
        st, _, _ = h.post("/api/live/watch", {"id": s.id, "landing": True})
        self.assertEqual(st, 200)
        # send half a file and hold the rest back, like a slow phone on Wi-Fi
        c = http.client.HTTPSConnection("127.0.0.1", h.port, context=h.ctx(), timeout=20)
        body = b"j" * 200_000
        c.putrequest("PUT", "/api/upload")
        for k, v in {"Host": f"127.0.0.1:{h.port}", "X-Stargate": "1", "Cookie": f"stargate_session={phone}",
                     "X-Share": "Phone%20uploads", "X-Path": "", "X-Name": "IMG_0099.jpg", "Content-Length": str(len(body)),
                     "X-Batch-Count": "2", "X-Batch-Index": "0"}.items():
            c.putheader(k, v)
        c.endheaders()
        c.send(body[:100_000])
        ev = s.until("transfers", 6)
        self.assertIsNotNone(ev, "pages hear that something is arriving")
        self.assertEqual(ev[1], {})
        end = time.time() + 6
        mid = []
        while time.time() < end and not (mid and mid[0]["bytes_done"] >= 100_000):
            mid = [x for x in self.incoming() if x["via"] == "app" and x["status"] != "done"]
            time.sleep(0.1)
        self.assertEqual(len(mid), 1, mid)
        a = mid[0]
        self.assertEqual((a["status"], a["files_total"], a["to_label"].split(" ")[0]), ("receiving", 2, "Phone"))
        self.assertGreaterEqual(a["bytes_done"], 100_000)
        self.assertEqual(a["current"][0]["name"], "IMG_0099.jpg")
        self.assertTrue(a["from_name"])
        self.assertFalse(a["mine"])
        c.send(body[100_000:])
        r = c.getresponse()
        self.assertEqual(r.status, 200, r.read())
        c.close()
        a = [x for x in self.incoming() if x["id"] == a["id"]][0]
        self.assertEqual((a["files_done"], a["bytes_done"]), (1, 200_000))
        self.assertIn(a["status"], ("waiting",))
        # the uploading phone sees its own app's backup too (a different way in from its browser)
        self.assertTrue([x for x in self.incoming(cookie=phone) if x["id"] == a["id"]][0]["mine"])

    def test_a_browser_upload_is_not_shown_twice_to_the_browser_sending_it(self):
        h = self.hub
        laptop = self.pair()
        st, obj, _ = h.post("/api/up/start", {"name": "notes.pdf", "size": 5, "share": "Pictures", "path": ""}, cookie=laptop)
        self.assertEqual(st, 200, obj)
        uid = obj["uid"]
        mine = [x for x in self.incoming(cookie=laptop) if x["via"] == "browser"]
        self.assertEqual(mine, [], "it already shows its own uploads")
        theirs = [x for x in self.incoming() if x["via"] == "browser"]
        self.assertEqual(len(theirs), 1)
        st, obj, _ = h.post("/api/up/cancel", {"uid": uid}, cookie=laptop)
        self.assertEqual(st, 200)
        theirs = [x for x in self.incoming() if x["via"] == "browser"]
        self.assertEqual(theirs[0]["files_failed"], 1)

    def test_view_only_devices_see_no_arrivals(self):
        viewer = self.pair(role="view")
        st, obj, _ = self.hub.request("PUT", "/api/upload", b"abc",
                                      headers={"X-Share": "Phone%20uploads", "X-Path": "", "X-Name": "a.jpg"})
        self.assertEqual(st, 200, obj)
        st, obj, _ = self.hub.request("GET", "/api/jobs", cookie=viewer)
        if st == 200:
            self.assertEqual(obj.get("incoming", []), [])


if __name__ == "__main__":
    unittest.main()
