"""T1 per-device roles, T5 activity log, N3 shared-clipboard access per device."""
import json
import os
import unittest

from hubtest import PIN, Hub


def cookie_of(r):
    return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]


class RoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/a.txt": "hello", "Pictures/b.txt": "world"},
                  env={"STARGATE_TEST_NOWHERE_LOCAL": "1"})  # these are about other devices
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def pair(self, role):
        h = self.hub
        st, obj, _ = h.post("/api/pair/new", {"role": role})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["role"], role)
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="")
        self.assertEqual(st, 200, obj)
        return cookie_of(r)

    def devices(self):
        return {d["id"]: d for d in self.hub.request("GET", "/api/devices")[1]["devices"]}

    def test_view_only_can_read_not_change(self):
        h = self.hub
        ck = self.pair("view")
        dev = ck.split(".", 1)[0]
        self.assertEqual(self.devices()[dev]["role"], "view")
        # reads work
        for m, p, b in (("GET", "/api/shares", None), ("POST", "/api/list", {"share": "Pictures", "path": ""}),
                        ("POST", "/api/search", {"q": "a"})):
            st, obj, _ = h.request(m, p, b, cookie=ck)
            self.assertEqual(st, 200, (p, obj))
        # changes, owner things and the clipboard don't, PIN or not
        h.post("/api/stepup", {"pin": PIN}, cookie=ck)
        for m, p, b in (("POST", "/api/delete", {"items": [{"share": "Pictures", "path": "a.txt"}]}),
                        ("POST", "/api/rename", {"share": "Pictures", "path": "a.txt", "name": "c.txt"}),
                        ("POST", "/api/mkdir", {"share": "Pictures", "path": "", "name": "x"}),
                        ("POST", "/api/move", {"items": [], "to": {"share": "Pictures", "path": ""}}),
                        ("POST", "/api/up/start", {"share": "Pictures", "path": "", "name": "n.txt", "size": 1}),
                        ("POST", "/api/meta/purge", {"share": "Pictures", "path": "a.txt"}),
                        ("POST", "/api/pair/new", {}), ("GET", "/api/devices", None),
                        ("POST", "/api/devices/role", {"id": dev, "role": "full"}),
                        ("POST", "/api/landing/release", {"id": "0" * 16}), ("GET", "/api/landing", None),
                        ("GET", "/api/clip", None), ("POST", "/api/clip/put", {"text": "x"}),
                        ("POST", "/api/activity", {}), ("POST", "/api/security", {"client_certs": False}),
                        ("POST", "/api/storage/limit", {}), ("POST", "/api/offload/save", {}),
                        ("POST", "/api/send", {}), ("POST", "/api/jobs", {})):
            st, obj, _ = h.request(m, p, b, cookie=ck)
            self.assertEqual(st, 403, (p, st, obj))
            self.assertEqual(obj.get("role"), "view", p)
        self.assertTrue(os.path.exists(os.path.join(h.shares["Pictures"], "a.txt")))

    def test_change_role_needs_pin_and_is_logged(self):
        h = self.hub
        ck = self.pair("view")
        dev = ck.split(".", 1)[0]
        full = self.pair("full")  # a full device that hasn't typed the PIN
        st, obj, _ = h.post("/api/devices/role", {"id": dev, "role": "full"}, cookie=full)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("stepup"))
        h.post("/api/stepup", {"pin": PIN}, cookie=full)
        st, obj, _ = h.post("/api/devices/role", {"id": dev, "role": "full"}, cookie=full)
        self.assertEqual(st, 200, obj)
        self.assertEqual(self.devices()[dev]["role"], "full")
        st, _, _ = h.post("/api/mkdir", {"share": "Pictures", "path": "", "name": "made-by-promoted"}, cookie=ck)
        self.assertEqual(st, 200)
        # a device can't demote itself (it would lock itself out of changing it back)
        st, _, _ = h.post("/api/devices/role", {"id": full.split(".")[0], "role": "view"}, cookie=full)
        self.assertEqual(st, 400)
        # the activity log has it, and reading it takes the PIN
        st, obj, _ = h.post("/api/activity", {}, cookie=ck)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("stepup"))
        st, obj, _ = h.post("/api/activity", {})
        self.assertEqual(st, 200)
        acts = [(e["do"], e.get("id")) for e in obj["events"]]
        self.assertIn(("device.role", dev), acts)
        self.assertIn("device.paired", [e["do"] for e in obj["events"]])
        self.assertIn("pairing.code", [e["do"] for e in obj["events"]])

    def test_clear_log(self):
        h = self.hub
        h.post("/api/pair/new", {})
        st, obj, _ = h.post("/api/activity/clear", {})
        self.assertEqual(st, 200)
        evs = h.post("/api/activity", {})[1]["events"]
        self.assertEqual([e["do"] for e in evs], ["log.cleared"])
        path = os.path.join(h.home, ".secrets", "activity.jsonl")
        with open(path) as f:
            self.assertEqual(json.loads(f.readline())["do"], "log.cleared")
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o077, 0)

    def test_clipboard_off_for_new_devices(self):
        h = self.hub
        ck = self.pair("full")
        dev = ck.split(".", 1)[0]
        st, obj, _ = h.request("GET", "/api/clip", cookie=ck)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("clip_off"))
        self.assertFalse(self.devices()[dev]["clip"])
        st, _, _ = h.post("/api/devices/clip", {"id": dev, "on": True})
        self.assertEqual(st, 200)
        st, obj, _ = h.request("GET", "/api/clip", cookie=ck)
        self.assertEqual(st, 200, obj)
        # Clear all is announced, so synced computers can drop what they got
        before = obj["cleared"]
        h.post("/api/clip/put", {"text": "secret-ish"}, cookie=ck)
        h.post("/api/clip/clear", {}, cookie=ck)
        obj = h.request("GET", "/api/clip", cookie=ck)[1]
        self.assertEqual(obj["items"], [])
        self.assertEqual(obj["cleared"], before + 1)


class ActivityUnit(unittest.TestCase):
    def test_rotates_and_reads_newest_first(self):
        import tempfile
        import stargate_activity
        d = tempfile.mkdtemp()
        a = stargate_activity.Activity(os.path.join(d, "a.jsonl"), max_bytes=400)
        for i in range(30):
            a.add("dev", "x", str(i))
        evs = a.read(limit=1000)
        self.assertEqual(evs[0]["on"], "29")
        self.assertLess(len(evs), 30)          # older ones rotated away
        self.assertTrue(os.path.exists(os.path.join(d, "a.jsonl.1")))


if __name__ == "__main__":
    unittest.main()
