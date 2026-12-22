"""Drop links: a visitor sends files TO the hub, without pairing. One browser only, up to a size,
held unopened until the owner accepts, then virus-checked into <upload folder>/Drops/<name date>."""
import os
import time
import unittest
import urllib.parse

from hubtest import Hub


def wait_for(fn, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()


class DropLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/private.txt": "not for visitors"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def setUp(self):
        self.hub.login()

    def new(self, **kw):
        st, obj, _ = self.hub.post("/api/guests/new", {"drop": True, "for": "1h", "size": "100m", **kw})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["kind"], "drop")
        return obj

    def open(self, link):
        st, obj, r = self.hub.post("/g/api/open", {"t": link["url"].split("#t=", 1)[1]}, cookie="")
        self.assertEqual(st, 200, obj)
        return obj, r.getheader("Set-Cookie").split(";", 1)[0]

    def g(self, method, path, gck, body=None, headers=None):
        return self.hub.request(method, path, body, cookie="", headers={"Cookie": gck, **(headers or {})})

    def send(self, gck, name, data):
        return self.g("POST", "/g/api/drop", gck, data if isinstance(data, bytes) else data.encode(),
                      headers={"X-Name": urllib.parse.quote(name), "Content-Type": "application/octet-stream"})

    def guest_row(self, gid):
        return next(g for g in self.hub.request("GET", "/api/guests")[1]["guests"] if g["id"] == gid)

    def drops_dir(self, link):
        return os.path.join(self.hub.shares["Phone uploads"], *link["folder"].split("/"))

    def test_send_hold_accept(self):
        link = self.new(label="From Sam")
        self.assertTrue(link["folder"].startswith("Drops/From Sam "))
        info, gck = self.open(link)
        self.assertEqual(info["kind"], "drop")
        self.assertEqual(info["drop"]["sent"], [])
        # The visitor sees nothing on the hub
        self.assertEqual(self.g("POST", "/g/api/list", gck, {"path": ""})[0], 404)
        self.assertEqual(self.g("GET", "/api/shares", gck)[0], 401)
        # Only the first browser
        st, obj, _ = self.hub.post("/g/api/open", {"t": link["url"].split("#t=", 1)[1]}, cookie="")
        self.assertEqual(st, 410, obj)
        st, obj, _ = self.send(gck, "hello é.txt", "hello from Sam")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["files"], 1)
        st, obj, _ = self.send(gck, "../../evil.txt", "sneaky")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["name"], "evil.txt", "a name is only ever a name")
        # Held, unopened: nothing in the landing zone or the folder yet
        row = self.guest_row(link["id"])
        self.assertEqual((row["drop"]["held"], row["drop"]["got"]), (2, len("hello from Sam") + len("sneaky")))
        self.assertFalse(os.path.exists(self.drops_dir(link)))
        info = self.g("GET", "/g/api/info", gck)[1]
        self.assertEqual([f["name"] for f in info["drop"]["sent"]], ["hello é.txt", "evil.txt"])
        # Accept: through the virus check, into Drops
        st, obj, _ = self.hub.post("/api/guests/drop", {"id": link["id"], "op": "accept"})
        self.assertEqual((st, obj.get("files")), (200, 2), obj)
        got = wait_for(lambda: os.path.isdir(self.drops_dir(link)) and sorted(os.listdir(self.drops_dir(link))) == ["evil.txt", "hello é.txt"])
        self.assertTrue(got, os.listdir(self.hub.shares["Phone uploads"]))
        with open(os.path.join(self.drops_dir(link), "hello é.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "hello from Sam")
        row = self.guest_row(link["id"])
        self.assertEqual((row["drop"]["held"], row["drop"]["accepted"]), (0, 2))
        acts = [e["do"] for e in self.hub.post("/api/activity", {})[1]["events"]]
        for a in ("guest.created", "guest.dropped", "guest.drop_accepted"):
            self.assertIn(a, acts)

    def test_virus_is_held_in_the_airlock(self):
        link = self.new(label="Virus test", auto=True)
        _, gck = self.open(link)
        st, obj, _ = self.send(gck, "bad.txt", "FAKE-VIRUS inside")
        self.assertEqual(st, 200, obj)
        blocked = wait_for(lambda: [it for it in self.hub.request("GET", "/api/landing")[1]["items"]
                                    if it["name"] == "bad.txt" and it["status"] == "blocked"])
        self.assertTrue(blocked)
        self.assertTrue(blocked[0]["from"].startswith("Visitor"))
        self.assertFalse(os.path.exists(os.path.join(self.drops_dir(link), "bad.txt")))

    def test_auto_accept_still_scans_and_delivers(self):
        link = self.new(label="Auto", auto=True)
        _, gck = self.open(link)
        self.assertEqual(self.send(gck, "a.txt", "aaa")[0], 200)
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(self.drops_dir(link), "a.txt"))))
        self.assertEqual(self.guest_row(link["id"])["drop"]["held"], 0)

    def test_decline_deletes_unopened(self):
        link = self.new(label="Decline me")
        _, gck = self.open(link)
        self.assertEqual(self.send(gck, "x.txt", "x")[0], 200)
        hold = os.path.join(self.hub.home, "landing", "_drops", link["id"])
        self.assertEqual(len(os.listdir(hold)), 1)
        st, obj, _ = self.hub.post("/api/guests/drop", {"id": link["id"], "op": "decline"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(os.listdir(hold), [])
        self.assertFalse(os.path.exists(self.drops_dir(link)))

    def test_limits_and_done(self):
        link = self.new(label="Limits")
        _, gck = self.open(link)
        st, obj, _ = self.g("POST", "/g/api/drop", gck, b"", headers={"X-Name": "big.bin", "Content-Length": str(200 * 1024 ** 2)})
        self.assertEqual(st, 413, obj)
        self.assertEqual(self.send(gck, "empty.txt", b"")[0], 400)
        self.assertEqual(self.send(gck, "ok.txt", "ok")[0], 200)
        st, info, _ = self.g("POST", "/g/api/drop/done", gck, {})
        self.assertEqual(st, 200, info)
        self.assertTrue(info["drop"]["done"])
        st, obj, _ = self.send(gck, "late.txt", "too late")
        self.assertEqual(st, 410, obj)

    def test_stop_keeps_what_was_sent_until_accepted(self):
        link = self.new(label="Stopped")
        _, gck = self.open(link)
        self.assertEqual(self.send(gck, "keep.txt", "keep me")[0], 200)
        st, obj, _ = self.hub.post("/api/guests/revoke", {"id": link["id"]})
        self.assertEqual(st, 200, obj)
        self.assertEqual(self.g("GET", "/g/api/info", gck)[0], 401, "the visitor is out")
        row = self.guest_row(link["id"])
        self.assertTrue(row["ended"])
        self.assertEqual(row["drop"]["held"], 1)
        self.hub.post("/api/guests/drop", {"id": link["id"], "op": "accept"})
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(self.drops_dir(link), "keep.txt"))))
        self.assertFalse(any(g["id"] == link["id"] for g in self.hub.request("GET", "/api/guests")[1]["guests"]),
                         "an ended link with nothing waiting goes away")

    def test_unknown_link_cant_be_accepted(self):
        st, obj, _ = self.hub.post("/api/guests/drop", {"id": "0000000000", "op": "accept"})
        self.assertIn(st, (400, 404), obj)

if __name__ == "__main__":
    unittest.main()
