"""Path containment (hub, link agent, WebDAV provider), read-only folders,
the landing zone, and duplicate / replace placement."""
import os
import sys
import tempfile
import time
import types
import unittest

from hubtest import APP, Hub, wait_for

sys.path.insert(0, APP)


class HubPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.outside = tempfile.mkdtemp()
        with open(os.path.join(cls.outside, "secret.txt"), "w") as f:
            f.write("outside")
        pics = cls.hub.shares["Pictures"]
        with open(os.path.join(pics, "ok.txt"), "w") as f:
            f.write("inside")
        try:
            os.symlink(cls.outside, os.path.join(pics, "escape"))
            os.symlink(os.path.join(cls.outside, "secret.txt"), os.path.join(pics, "escape.txt"))
            cls.links = True
        except (OSError, NotImplementedError):
            cls.links = False

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_traversal_refused(self):
        h = self.hub
        for path in ("..", "../..", "a/../../..", "/etc", ".secrets", "x/.hidden"):
            st, obj, _ = h.post("/api/list", {"share": "Pictures", "path": path})
            self.assertNotEqual(st, 200, path)

    def test_unknown_share_refused(self):
        st, _, _ = self.hub.post("/api/list", {"share": "@inbox:abcd", "path": ""})
        self.assertNotEqual(st, 200)
        st, _, _ = self.hub.post("/api/list", {"share": "Nope", "path": ""})
        self.assertNotEqual(st, 200)

    def test_symlink_escape(self):
        if not self.links:
            self.skipTest("symlinks not available")
        h = self.hub
        st, obj, _ = h.post("/api/list", {"share": "Pictures", "path": "escape"})
        self.assertNotEqual(st, 200)
        st, obj, _ = h.post("/api/list", {"share": "Pictures", "path": ""})
        self.assertEqual(st, 200)
        names = {e["name"] for e in obj["entries"]}
        self.assertIn("ok.txt", names)
        for e in obj["entries"]:
            if e["name"] == "escape.txt":
                r, data = h.request("GET", "/f/" + e["id"], raw=True)
                self.assertNotEqual(data, b"outside")

    def test_resolve_unit(self):
        import stargate
        old = stargate.CFG
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "a"))
        stargate.CFG = {"_shares": {"S": root}}
        try:
            self.assertEqual(stargate.resolve("S", "a"), os.path.join(os.path.realpath(root), "a"))
            for bad in ("..", "a/../..", ".x", "a/.y"):
                with self.assertRaises(stargate.PathError, msg=bad):
                    stargate.resolve("S", bad)
            if self.links:
                os.symlink(self.outside, os.path.join(root, "out"))
                with self.assertRaises(stargate.PathError):
                    stargate.resolve("S", "out")
        finally:
            stargate.CFG = old

    def test_readonly_share_refuses_writes(self):
        h = self.hub
        st, obj, _ = h.post("/api/mkdir", {"share": "Locked", "path": "", "name": "new"})
        self.assertEqual(st, 403, obj)
        st, obj, _ = h.request("PUT", "/api/upload", body=b"hello",
                               headers={"X-Share": "Locked", "X-Path": "", "X-Name": "a.txt"})
        self.assertEqual(st, 403, obj)

    def test_landing_zone(self):
        h = self.hub
        # clean: delivered
        st, obj, _ = h.request("PUT", "/api/upload", body=b"hello world",
                               headers={"X-Share": "Phone uploads", "X-Path": "", "X-Name": "clean.txt"})
        self.assertEqual(st, 200)
        self.assertEqual(obj["status"], "delivered")
        self.assertTrue(os.path.exists(os.path.join(h.shares["Phone uploads"], "clean.txt")))
        # flagged: blocked, can't be released, never reaches the folder
        st, obj, _ = h.request("PUT", "/api/upload", body=b"xx FAKE-VIRUS xx",
                               headers={"X-Share": "Phone uploads", "X-Path": "", "X-Name": "bad.exe"})
        self.assertEqual(obj["status"], "blocked")
        self.assertFalse(os.path.exists(os.path.join(h.shares["Phone uploads"], "bad.exe")))
        items = h.request("GET", "/api/landing")[1]["items"]
        bad = next(i for i in items if i["name"] == "bad.exe")
        st, obj, _ = h.post("/api/landing/release", {"id": bad["id"]})
        self.assertEqual(st, 409)
        self.assertFalse(os.path.exists(os.path.join(h.shares["Phone uploads"], "bad.exe")))

    def test_unchecked_held_without_scanner(self):
        h = Hub(scanner=False)
        try:
            h.login()
            st, obj, _ = h.request("PUT", "/api/upload", body=b"hi",
                                   headers={"X-Share": "Phone uploads", "X-Path": "", "X-Name": "u.txt"})
            self.assertEqual(obj["status"], "held")
            self.assertFalse(os.path.exists(os.path.join(h.shares["Phone uploads"], "u.txt")))
            item = h.request("GET", "/api/landing")[1]["items"][0]
            st, obj, _ = h.post("/api/landing/release", {"id": item["id"]})  # login granted step-up
            self.assertEqual(st, 200)
            self.assertTrue(os.path.exists(os.path.join(h.shares["Phone uploads"], "u.txt")))
        finally:
            h.stop()


class LinkAgentPathTests(unittest.TestCase):
    """A linked computer checks every path itself and refuses writes to
    read-only folders, whatever the hub asks."""

    def setUp(self):
        import stargate_link
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "sub"))
        self.rw = tempfile.mkdtemp()
        cfg = {"_shares": {"RO": self.root, "RW": self.rw}, "writable": ["RW"]}
        import stargate
        stargate.CFG = cfg
        hub = types.SimpleNamespace(cfg=cfg, resolve=self.resolve, PathError=stargate.PathError, trash=None,
                                    hashes=None, safe_filename=stargate.safe_filename, hidden=stargate.hidden_name)
        self.agent = stargate_link.LinkAgent.__new__(stargate_link.LinkAgent)
        self.agent.h = hub
        self.stargate = stargate

    def resolve(self, share, rel):
        return self.stargate.resolve(share, rel)

    def test_paths(self):
        for bad in ({"share": "RO", "path": "../x"}, {"share": "Nope", "path": ""}, {"share": "RO", "path": ".x"}):
            with self.assertRaises(Exception):
                self.agent.path(bad)

    def test_write_ops_refused_on_read_only(self):
        for op, args in (("mkdir", {"share": "RO", "path": "", "name": "n"}),
                         ("rename", {"share": "RO", "path": "sub", "name": "z"}),
                         ("delete", {"share": "RO", "path": "sub"}),
                         ("trash", {"share": "RO", "path": "sub"})):
            sent = []
            self.agent.send_reply = lambda c, rid, meta, body: sent.append(meta)
            self.agent.answer(None, {"rid": "r1", "op": op, "args": args})
            self.assertEqual(sent[0].get("status"), 403, op)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "sub")))


class PlaceFileTests(unittest.TestCase):
    """Duplicate policies: Replace never deletes for good."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        with open(os.path.join(self.d, "a.txt"), "w") as f:
            f.write("old")

    def tmp(self, text="new"):
        p = os.path.join(self.d, ".tmp-" + str(time.time_ns()))
        with open(p, "w") as f:
            f.write(text)
        return p

    def read(self, name):
        with open(os.path.join(self.d, name)) as f:
            return f.read()

    def test_policies(self):
        from stargate_jobs import place_file
        self.assertEqual(place_file(self.tmp(), self.d, "a.txt", "skip")[1], "skipped")
        self.assertEqual(self.read("a.txt"), "old")
        p, o = place_file(self.tmp(), self.d, "a.txt", "keep_both")
        self.assertEqual((o, os.path.basename(p)), ("kept_both", "a (2).txt"))
        p, o = place_file(self.tmp(), self.d, "a.txt", "rename", new_name="b.txt")
        self.assertEqual((o, self.read("b.txt")), ("renamed", "new"))

    def test_replace_sends_old_to_trash(self):
        from stargate_jobs import place_file
        binned = []

        def trash(p):
            binned.append(open(p).read())
            os.remove(p)
        p, o = place_file(self.tmp(), self.d, "a.txt", "replace", trash=trash)
        self.assertEqual(o, "replaced")
        self.assertEqual(binned, ["old"])
        self.assertEqual(self.read("a.txt"), "new")

    def test_replace_never_overwrites_when_trash_fails(self):
        from stargate_jobs import place_file

        def broken(p):
            raise OSError("Recycle Bin is full")
        p, o = place_file(self.tmp(), self.d, "a.txt", "replace", trash=broken)
        self.assertEqual(o, "kept_both")
        self.assertEqual(self.read("a.txt"), "old")
        self.assertEqual(open(p).read(), "new")
        # no Recycle Bin tool at all: same
        p, o = place_file(self.tmp("newer"), self.d, "a.txt", "replace", trash=None)
        self.assertEqual(o, "kept_both")
        self.assertEqual(self.read("a.txt"), "old")

    def test_identical_is_done(self):
        import hashlib
        from stargate_jobs import place_file
        sha = hashlib.sha256(b"old").hexdigest()
        p, o = place_file(self.tmp("old"), self.d, "a.txt", "replace", sha=sha)
        self.assertEqual(o, "identical")

    def test_write_durable(self):
        from stargate_jobs import write_durable
        p = os.path.join(self.d, "s.json")
        write_durable(p, '{"a": 1}')
        write_durable(p, '{"a": 2}', 0o600)
        self.assertEqual(open(p).read(), '{"a": 2}')
        self.assertEqual([n for n in os.listdir(self.d) if n.endswith(".tmp")], [])


class DriveTests(unittest.TestCase):
    """Network drive (WebDAV): saves are checked before they appear;
    read-only folders; paths."""

    @classmethod
    def setUpClass(cls):
        cls.hub = Hub({"network_drive": True})
        cls.hub.login()
        st, obj, _ = cls.hub.post("/api/drive/password")
        assert st == 200, obj
        cls.user, cls.pw = obj["username"], obj["password"]

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def dav(self, method, path, body=None, headers=None):
        import base64
        import http.client
        h = self.hub
        c = http.client.HTTPSConnection("127.0.0.1", h.drive_port, context=h.ctx(), timeout=30)
        hd = {"Host": f"127.0.0.1:{h.drive_port}",
              "Authorization": "Basic " + base64.b64encode(f"{self.user}:{self.pw}".encode()).decode()}
        hd.update(headers or {})
        c.request(method, path, body=body, headers=hd)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_clean_save_appears(self):
        st, _ = self.dav("PUT", "/Pictures/doc.txt", b"fine")
        self.assertIn(st, (200, 201, 204))
        self.assertEqual(open(os.path.join(self.hub.shares["Pictures"], "doc.txt"), "rb").read(), b"fine")
        self.assertEqual([n for n in os.listdir(self.hub.shares["Pictures"]) if "stargate-part" in n], [])

    def test_flagged_save_never_appears(self):
        st, _ = self.dav("PUT", "/Pictures/evil.exe", b"FAKE-VIRUS")
        self.assertEqual(st, 403)
        self.assertFalse(os.path.exists(os.path.join(self.hub.shares["Pictures"], "evil.exe")))
        items = self.hub.request("GET", "/api/landing")[1]["items"]
        self.assertTrue(any(i["name"] == "evil.exe" and i["status"] == "blocked" for i in items))

    def test_overwrite_with_flagged_keeps_old(self):
        self.dav("PUT", "/Pictures/keep.txt", b"v1")
        st, _ = self.dav("PUT", "/Pictures/keep.txt", b"v2 FAKE-VIRUS")
        self.assertEqual(st, 403)
        self.assertEqual(open(os.path.join(self.hub.shares["Pictures"], "keep.txt"), "rb").read(), b"v1")

    def test_readonly_and_paths(self):
        self.assertEqual(self.dav("PUT", "/Locked/x.txt", b"x")[0], 403)
        self.assertEqual(self.dav("MKCOL", "/Locked/dir")[0], 403)
        self.dav("PUT", "/Pictures/m.txt", b"m")
        st, _ = self.dav("MOVE", "/Pictures/m.txt", headers={"Destination": f"https://127.0.0.1:{self.hub.drive_port}/Locked/m.txt"})
        self.assertEqual(st, 403)
        for bad in ("/Pictures/../Locked/x", "/Pictures/.secret", "/Nope/x"):
            self.assertNotIn(self.dav("GET", bad)[0], (200,), bad)

    def test_drive_host_check(self):
        st, _ = self.dav("PROPFIND", "/", headers={"Host": f"192.0.2.9:{self.hub.drive_port}", "Depth": "0"})
        self.assertEqual(st, 421)


if __name__ == "__main__":
    unittest.main()
