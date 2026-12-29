"""File versions and the mass-change guard.

A file replaced or saved over on the hub keeps the one before as an older
version (in a hidden folder at the top of its shared folder, same disk),
listed in Info and put back from there. A device whose network drive saves
over or deletes lots of files in a few minutes is paused until it's allowed
again (PIN)."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

from hubtest import APP, PIN, Hub, wait_for

sys.path.insert(0, APP)

import stargate_health  # noqa: E402
import stargate_scan  # noqa: E402
import stargate_versions as sv  # noqa: E402


def write_json(path, data, private=False):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.root = os.path.join(self.dir, "share")
        os.makedirs(os.path.join(self.root, "A"))
        self.v = sv.Versions(os.path.join(self.dir, "versions.json"), write_json)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def put(self, rel, data):
        full = os.path.join(self.root, rel)
        with open(full, "w") as f:
            f.write(data)
        return full

    def test_keep_moves_the_file_aside_in_a_hidden_folder(self):
        full = self.put("A/a.txt", "one")
        rec = self.v.keep(self.root, "S", "A/a.txt", full, by="d1", why="replaced")
        self.assertFalse(os.path.exists(full))
        _, src = self.v.file_of(self.root, rec)
        self.assertTrue(src.startswith(os.path.join(self.root, sv.VERSIONS_DIR)))
        with open(src) as f:
            self.assertEqual(f.read(), "one")
        self.assertEqual([r["id"] for r in self.v.of("S", "A/a.txt")], [rec["id"]])
        self.assertEqual(self.v.counts("S", "A"), {"a.txt": 1})

    def test_only_the_newest_ones_are_kept(self):
        binned = []
        for n in range(5):
            full = self.put("A/a.txt", f"v{n}")
            self.v.keep(self.root, "S", "A/a.txt", full, per_file=3, to_bin=lambda p: binned.append(open(p).read()))
            time.sleep(0.01)
        self.assertEqual(len(self.v.of("S", "A/a.txt")), 3)
        self.assertEqual(binned, ["v0", "v1"])

    def test_restore_keeps_the_current_file_as_a_version(self):
        full = self.put("A/a.txt", "old")
        rec = self.v.keep(self.root, "S", "A/a.txt", full)
        self.put("A/a.txt", "new")
        now = self.v.restore(self.root, rec, full)
        with open(full) as f:
            self.assertEqual(f.read(), "old")
        self.assertEqual(now["why"], "before restore")
        self.assertEqual([r["id"] for r in self.v.of("S", "A/a.txt")], [now["id"]])
        _, src = self.v.file_of(self.root, now)
        with open(src) as f:
            self.assertEqual(f.read(), "new")

    def test_restore_of_a_file_that_is_gone_puts_it_back(self):
        full = self.put("A/a.txt", "old")
        rec = self.v.keep(self.root, "S", "A/a.txt", full)
        self.assertIsNone(self.v.restore(self.root, rec, full))
        self.assertTrue(os.path.isfile(full))
        self.assertEqual(self.v.of("S", "A/a.txt"), [])

    def test_versions_follow_a_rename(self):
        full = self.put("A/a.txt", "old")
        self.v.keep(self.root, "S", "A/a.txt", full)
        self.assertEqual(self.v.follow("S", "A", "B"), 1)
        self.assertEqual(len(self.v.of("S", "B/a.txt")), 1)
        self.assertEqual(self.v.of("S", "A/a.txt"), [])

    def test_folders_and_links_get_no_versions(self):
        with self.assertRaises(OSError):
            self.v.keep(self.root, "S", "A", os.path.join(self.root, "A"))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "A")))

    def test_purge_hands_it_to_the_bin(self):
        full = self.put("A/a.txt", "old")
        rec = self.v.keep(self.root, "S", "A/a.txt", full)
        binned = []
        self.v.purge(self.root, rec, to_bin=binned.append)
        self.assertEqual(len(binned), 1)
        self.assertEqual(self.v.of("S", "A/a.txt"), [])
        self.assertFalse(os.path.exists(os.path.join(self.root, sv.VERSIONS_DIR, rec["vid"])))


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.t = [1000.0]
        self.path = os.path.join(self.dir, "guard.json")
        self.g = sv.Guard(self.path, write_json, limit=10, minutes=1, now=lambda: self.t[0])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_pauses_after_the_limit_within_the_window(self):
        for _ in range(9):
            self.assertFalse(self.g.note("d1"))
        self.assertTrue(self.g.note("d1"))
        self.assertTrue(self.g.is_paused("d1"))
        self.assertFalse(self.g.is_paused("d2"))
        self.assertEqual(self.g.all()["d1"]["count"], 10)

    def test_slow_changes_never_pause(self):
        for _ in range(50):
            self.t[0] += 10
            self.assertFalse(self.g.note("d1"))
        self.assertFalse(self.g.is_paused("d1"))

    def test_a_pause_outlasts_a_restart_until_allowed(self):
        for _ in range(10):
            self.g.note("d1")
        again = sv.Guard(self.path, write_json, limit=10, minutes=1)
        self.assertTrue(again.is_paused("d1"))
        self.assertTrue(again.resume("d1"))
        self.assertFalse(sv.Guard(self.path, write_json).is_paused("d1"))
        self.assertFalse(again.resume("d1"))

    def test_no_device_is_never_counted(self):
        for _ in range(20):
            self.assertFalse(self.g.note(None))

    def test_health_says_which_device_is_paused(self):
        out = []
        stargate_health.check_security({"guard": [{"name": "Laptop", "count": 240, "at": 5}]}, out)
        g = [c for c in out if c["id"].startswith("security.guard")]
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["level"], "bad")
        self.assertIn("Laptop", g[0]["title"])
        self.assertEqual(g[0]["go"], "#/devices")


class DriveSaveHook(unittest.TestCase):
    """A save over the network drive calls the hub before it replaces a file."""

    def test_before_replace_runs_only_when_there_is_a_file(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        lz = stargate_scan.Landing(os.path.join(d, "landing"), None, False, lambda *a: None)
        seen = []
        lz.before_replace = lambda final, dev: seen.append((os.path.basename(final), dev))
        final = os.path.join(d, "a.txt")
        for data, dev in ((b"first", "d1"), (b"second", "d2")):
            tmp = os.path.join(d, ".a.part")
            with open(tmp, "wb") as f:
                f.write(data)
            self.assertIsNone(lz.check_then_place(tmp, final, {"share": "S", "path": ""}, from_dev=dev))
        self.assertEqual(seen, [("a.txt", "d2")])
        with open(final, "rb") as f:
            self.assertEqual(f.read(), b"second")


class HubPaths(unittest.TestCase):
    """The hub's own helpers around versions."""

    def setUp(self):
        from unittest import mock
        import stargate
        self.sg = stargate
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = os.path.join(self.dir, "Docs")
        os.makedirs(self.root)
        self.v = sv.Versions(os.path.join(self.dir, "versions.json"), write_json)
        for p in (mock.patch.object(stargate, "VERSIONS", self.v), mock.patch.object(stargate, "HAVE_TRASH", False),
                  mock.patch.object(stargate, "CFG", {"_shares": {"Docs": self.root}})):
            p.start()
            self.addCleanup(p.stop)

    def test_versions_of_a_removed_shared_folder_still_expire(self):
        full = os.path.join(self.root, "a.txt")
        with open(full, "w") as f:
            f.write("old")
        rec = self.v.keep(self.root, "Docs", "a.txt", full)
        self.sg.CFG["_shares"] = {}  # the folder is no longer shared
        self.v.expired = lambda days: [rec]
        self.sg.versions_expire()
        self.assertEqual(self.v.of("Docs", "a.txt"), [])
        self.assertEqual(os.listdir(sv.versions_root(self.root)), [])

    @unittest.skipUnless(os.name == "nt", "Windows paths ignore case")
    def test_a_path_in_another_case_is_still_in_its_shared_folder(self):
        other = self.root.upper() if self.root != self.root.upper() else self.root.lower()
        self.assertEqual(self.sg.share_for_path(os.path.join(other, "a.txt")), ("Docs", "a.txt"))


class OnTheHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/A/a.txt": "new copy", "Pictures/B/a.txt": "the original",
                             "Pictures/notes.txt": "first draft\n"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def path(self, rel):
        return os.path.join(self.hub.shares["Pictures"], rel)

    def versions(self, rel, cookie=None):
        st, obj, _ = self.hub.post("/api/versions", {"share": "Pictures", "path": rel}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj

    def test_a_replace_keeps_the_file_it_replaced(self):
        h = self.hub
        st, obj, _ = h.post("/api/jobs", {"kind": "copy", "items": [{"share": "Pictures", "path": "A/a.txt"}],
                                          "dest": {"share": "Pictures", "path": "B", "policy": "replace"}, "policy": True})
        self.assertEqual(st, 200, obj)
        jid = obj["id"]
        wait_for(lambda: next(j for j in h.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid)["status"] in ("done", "failed"),
                 timeout=60)
        with open(self.path("B/a.txt")) as f:
            self.assertEqual(f.read(), "new copy")
        v = self.versions("B/a.txt")
        self.assertTrue(v["on"])
        self.assertEqual(len(v["versions"]), 1, v)
        ver = v["versions"][0]
        self.assertEqual((ver["why"], ver["size"]), ("replaced", len("the original")))
        # nobody sees the hidden folder
        st, obj, _ = h.post("/api/list", {"share": "Pictures", "path": ""})
        self.assertNotIn(sv.VERSIONS_DIR, {e["name"] for e in obj["entries"]})
        # saved as it was
        r, body = h.request("GET", f"/api/versions/file?v={ver['id']}", raw=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(body, b"the original")
        self.assertIn("version", r.getheader("Content-Disposition") or "")
        # and put back: the copy that replaced it becomes a version in turn
        st, obj, _ = h.post("/api/versions/restore", {"share": "Pictures", "path": "B/a.txt", "version": ver["id"]})
        self.assertEqual(st, 200, obj)
        with open(self.path("B/a.txt")) as f:
            self.assertEqual(f.read(), "the original")
        v = self.versions("B/a.txt")
        self.assertEqual([x["why"] for x in v["versions"]], ["before restore"])
        st, obj, _ = h.post("/api/versions/restore", {"share": "Pictures", "path": "B/a.txt", "version": ver["id"]})
        self.assertEqual(st, 400, obj)  # that one is back in place already

    def test_an_edit_keeps_the_version_before(self):
        h = self.hub
        st, obj, _ = h.post("/api/list", {"share": "Pictures", "path": ""})
        tid = next(e["id"] for e in obj["entries"] if e["name"] == "notes.txt")
        st, obj, _ = h.post("/api/text/open", {"id": tid})
        st, obj, _ = h.post("/api/text/save", {"id": tid, "text": "second draft\n", "stamp": obj["stamp"], "newline": "\n",
                                               "keep_original": True})
        self.assertEqual(st, 200, obj)
        v = self.versions("notes.txt")
        self.assertEqual([x["why"] for x in v["versions"]], ["edited"])
        _, body = h.request("GET", f"/api/versions/file?v={v['versions'][0]['id']}", raw=True)
        self.assertEqual(body, b"first draft\n")
        # kept as a version, not as a "(before edit)" copy in the Trash
        st, tr, _ = h.request("GET", "/api/trash")
        self.assertFalse(any(i["name"].startswith("notes (before edit") for i in tr.get("items", [])), tr)
        # later saves in the same editing session add no versions: only the
        # one from before the edit is kept, not every draft
        for n in (3, 4):
            st, obj, _ = h.post("/api/text/open", {"id": tid})
            st, obj, _ = h.post("/api/text/save", {"id": tid, "text": f"draft {n}\n", "stamp": obj["stamp"],
                                                   "newline": "\n", "keep_original": False})
            self.assertEqual(st, 200, obj)
        self.assertEqual([x["why"] for x in self.versions("notes.txt")["versions"]], ["edited"])

    def test_odd_requests_find_nothing(self):
        self.assertEqual(self.versions("no-such.txt")["versions"], [])
        st, obj, _ = self.hub.request("GET", "/api/versions/file?v=nope")
        self.assertEqual(st, 404)
        st, obj, _ = self.hub.post("/api/versions/restore", {"share": "Pictures", "path": "B/a.txt", "version": "nope"})
        self.assertEqual(st, 400)

    def test_allowing_a_device_that_isnt_paused_changes_nothing(self):
        st, obj, _ = self.hub.post("/api/guard/resume", {"dev": "nobody"})
        self.assertEqual((st, obj), (200, {"ok": False}))
        self.assertIn("/api/guard/resume", __import__("stargate").STEPUP_PATHS)


class PausedDevice(unittest.TestCase):
    def test_devices_and_health_show_the_pause_and_the_pin_lifts_it(self):
        hub = Hub()
        try:
            ck = hub.login()
            dev = ck.split(".", 1)[0]
            hub.proc.kill()
            hub.proc.wait(10)
            os.makedirs(os.path.join(hub.home, ".secrets"), exist_ok=True)
            with open(os.path.join(hub.home, ".secrets", "guard.json"), "w") as f:
                json.dump({dev: {"at": int(time.time()), "count": 250, "minutes": 5, "last": "deleted"}}, f)
            hub._spawn()
            st, obj, _ = hub.request("GET", "/api/devices")
            me = next(d for d in obj["devices"] if d["id"] == dev)
            self.assertEqual(me["paused"]["count"], 250)
            st, rep, _ = hub.request("GET", "/api/health")
            ids = [c["id"] for a in rep["areas"] for c in a["checks"]]
            self.assertTrue(any(i.startswith("security.guard") for i in ids), ids)
            hub.post("/api/stepup", {"pin": PIN})
            st, obj, _ = hub.post("/api/guard/resume", {"dev": dev})
            self.assertEqual((st, obj), (200, {"ok": True}))
            st, obj, _ = hub.request("GET", "/api/devices")
            self.assertIsNone(next(d for d in obj["devices"] if d["id"] == dev)["paused"])
        finally:
            hub.stop()


class PausedDrive(unittest.TestCase):
    """A paused device's network drive refuses every change, moves and
    copies included, and still reads."""

    def test_moves_and_copies_are_refused_too(self):
        import base64
        import http.client
        hub = Hub({"network_drive": True}, files={"Pictures/a.txt": "keep me"})
        try:
            hub.login()
            st, obj, _ = hub.post("/api/drive/password")
            self.assertEqual(st, 200, obj)
            user, pw = obj["username"], obj["password"]
            dev = user[len("device-"):]
            hub.proc.kill()
            hub.proc.wait(10)
            os.makedirs(os.path.join(hub.home, ".secrets"), exist_ok=True)
            with open(os.path.join(hub.home, ".secrets", "guard.json"), "w") as f:
                json.dump({dev: {"at": int(time.time()), "count": 250, "minutes": 5, "last": "deleted"}}, f)
            hub._spawn()

            def dav(method, path, headers=None):
                c = http.client.HTTPSConnection("127.0.0.1", hub.drive_port, context=hub.ctx(), timeout=30)
                hd = {"Host": f"127.0.0.1:{hub.drive_port}",
                      "Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}
                hd.update(headers or {})
                c.request(method, path, headers=hd)
                r = c.getresponse()
                r.read()
                c.close()
                return r.status

            dest = lambda p: {"Destination": f"https://127.0.0.1:{hub.drive_port}{p}"}  # noqa: E731
            self.assertEqual(dav("GET", "/Pictures/a.txt"), 200)
            self.assertEqual(dav("MOVE", "/Pictures/a.txt", dest("/Pictures/a.txt.locked")), 403)
            self.assertEqual(dav("COPY", "/Pictures/a.txt", dest("/Pictures/b.txt")), 403)
            self.assertEqual(dav("PROPPATCH", "/Pictures/a.txt"), 403)
            pics = hub.shares["Pictures"]
            self.assertTrue(os.path.isfile(os.path.join(pics, "a.txt")))
            self.assertFalse(os.path.exists(os.path.join(pics, "a.txt.locked")))
            self.assertFalse(os.path.exists(os.path.join(pics, "b.txt")))
        finally:
            hub.stop()

    def test_lots_of_renames_pause_the_device(self):
        import base64
        import http.client
        files = {f"Pictures/f{i}.txt": "x" for i in range(12)}
        hub = Hub({"network_drive": True, "guard_files": 10}, files=files)
        try:
            hub.login()
            st, obj, _ = hub.post("/api/drive/password")
            user, pw = obj["username"], obj["password"]
            auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
            statuses = []
            for i in range(12):
                c = http.client.HTTPSConnection("127.0.0.1", hub.drive_port, context=hub.ctx(), timeout=30)
                c.request("MOVE", f"/Pictures/f{i}.txt", headers={
                    "Host": f"127.0.0.1:{hub.drive_port}", "Authorization": auth,
                    "Destination": f"https://127.0.0.1:{hub.drive_port}/Pictures/f{i}.txt.locked"})
                r = c.getresponse()
                r.read()
                c.close()
                statuses.append(r.status)
            self.assertEqual(statuses[:10], [201] * 10)
            self.assertEqual(statuses[10:], [403, 403])
            st, obj, _ = hub.request("GET", "/api/devices")
            me = next(d for d in obj["devices"] if d["id"] == user[len("device-"):])
            self.assertEqual(me["paused"]["last"], "renamed")
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()
