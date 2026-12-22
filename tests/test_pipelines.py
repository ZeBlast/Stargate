"""Pipelines. A new pipeline does a dry run first and only runs for real
once approved (with the PIN); triggers: a drive plugged in, files added to a
watched folder, a device coming online, a schedule, and the phone asking."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_pipelines as sp  # noqa: E402
import stargate_volumes  # noqa: E402

import hubtest  # noqa: E402
from hubtest import Hub, Laptop, wait_for  # noqa: E402
from test_drives import plug, unplug  # noqa: E402


class PipelineUnitTests(unittest.TestCase):
    def test_clean_checks_what_is_saved(self):
        p = sp.clean({"name": "x", "trigger": {"type": "folder", "share": "Inbox", "path": "new"},
                      "dest": {"share": "Pictures", "path": "Sorted"}, "bogus": 1})
        self.assertEqual(p["sources"], [{"share": "Inbox", "path": "new"}], "a folder trigger watches its own source")
        self.assertNotIn("bogus", p)
        self.assertEqual(p["trigger"]["settle"], 30)
        with self.assertRaises(sp.Invalid):
            sp.clean({"trigger": {"type": "manual"}, "sources": [{"share": "A"}], "dest": {"share": ""}})
        with self.assertRaises(sp.Invalid):
            sp.clean({"trigger": {"type": "manual"}, "sources": [{"share": "A", "path": "x"}],
                      "dest": {"share": "A", "path": "x/inside"}})
        with self.assertRaises(sp.Invalid):
            sp.clean({"trigger": {"type": "drive", "drive": "../etc"}, "sources": [{"share": "A"}], "dest": {"share": "B"}})
        ph = sp.clean({"trigger": {"type": "phone", "dev": "abcd1234"}, "action": "move", "dest": {"share": "B"}})
        self.assertEqual((ph["action"], ph["layout"], ph["sources"]), ("copy", "date", []),
                         "a phone pipeline never moves (Android asks before each deletion)")

    def test_watch_reports_files_once_settled(self):
        w = sp.Watch(settle=10)
        self.assertEqual(w.feed({"old.txt": (1, 1)}, now=0), [], "files already there don't count")
        self.assertEqual(w.feed({"old.txt": (1, 1), "new.jpg": (5, 2)}, now=1), [])
        self.assertEqual(w.feed({"old.txt": (1, 1), "new.jpg": (9, 3)}, now=5), [], "still being written")
        self.assertEqual(w.feed({"old.txt": (1, 1), "new.jpg": (9, 3)}, now=12), [])
        self.assertEqual(w.feed({"old.txt": (1, 1), "new.jpg": (9, 3)}, now=16), ["new.jpg"])
        self.assertEqual(w.feed({"old.txt": (1, 1), "new.jpg": (9, 3)}, now=40), [], "reported once")
        self.assertEqual(w.feed({"old.txt": (1, 1), "tmp.part": (1, 1)}, now=41), [])
        self.assertEqual(w.feed({"old.txt": (1, 1)}, now=60), [], "a temp file that vanished isn't reported")

    def test_seen_and_schedule_and_layout(self):
        d = tempfile.mkdtemp()
        try:
            s = sp.Seen(os.path.join(d, "p.db"))
            files = [{"key": "A|x.jpg", "size": 3, "mtime": 10}, {"key": "A|y.jpg", "size": 4, "mtime": 11}]
            self.assertEqual(len(s.filter_new("p1", files)), 2)
            s.mark("p1", files[:1])
            self.assertEqual([f["key"] for f in s.filter_new("p1", files)], ["A|y.jpg"])
            self.assertEqual(len(s.filter_new("p1", [{"key": "A|x.jpg", "size": 5, "mtime": 12}])), 1, "changed = new again")
            self.assertEqual(len(s.filter_new("p2", files)), 2, "each pipeline keeps its own record")
            s.forget("p1")
            self.assertEqual(s.count("p1"), 0)
            s.close()  # Windows can't delete a database that is still open
        finally:
            shutil.rmtree(d)
        t0 = time.mktime((2026, 11, 29, 10, 0, 0, 0, 0, -1))
        p = {"enabled": True, "trigger": {"type": "schedule", "when": "daily", "at": "02:00"}}
        self.assertEqual(time.localtime(sp.next_run(p, after=t0))[:4], (2026, 11, 30, 2))
        self.assertEqual(sp.date_folder(time.mktime((2026, 11, 3, 12, 0, 0, 0, 0, -1))), "2026/11")
        self.assertEqual(sp.sub_for({"layout": "keep"}, "a/b/c.jpg", 0), "a/b")
        self.assertEqual(sp.sub_for({"layout": "flat"}, "a/b/c.jpg", 0), "")
        self.assertFalse(sp.cooled({"fired": 1000, "cooldown_min": 60}, now=1000 + 59 * 60))
        self.assertTrue(sp.cooled({"fired": 1000, "cooldown_min": 60}, now=1000 + 61 * 60))


class HubPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vols = tempfile.mkdtemp(prefix="stargate-pvols-")
        cls.hub = Hub(env={stargate_volumes.FAKE_ENV: cls.vols},
                      cfg={"drive_check_seconds": 1, "watch_seconds": 1})
        cls.hub.login()
        pics = cls.hub.shares["Pictures"]
        os.makedirs(os.path.join(pics, "Projects"))
        for n in ("plan.txt", "notes.txt"):
            with open(os.path.join(pics, "Projects", n), "w") as f:
                f.write(n * 50)

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()
        shutil.rmtree(cls.vols, ignore_errors=True)

    def setUp(self):
        self.hub.login()

    def save(self, p):
        st, obj, _ = self.hub.post("/api/pipelines/save", {"pipeline": p})
        self.assertEqual(st, 200, obj)
        return obj["pipeline"]

    def get(self, pid):
        return next(p for p in self.hub.request("GET", "/api/pipelines")[1]["pipelines"] if p["id"] == pid)

    def approve(self, pid):
        st, obj, _ = self.hub.post("/api/pipelines/run", {"id": pid})
        self.assertEqual(st, 200, obj)
        self.assertIsNone(obj["job"], "the first run is a dry run")
        st, obj, _ = self.hub.post("/api/pipelines/ack", {"id": pid})
        self.assertEqual(st, 200, obj)

    def test_a_backup_to_a_drive_when_it_is_plugged_in(self):
        h = self.hub
        plug(self.vols, "t7", "7777AAAA", "Samsung T7")
        wait_for(lambda: any(d["id"] == "vol-7777aaaa" for d in h.request("GET", "/api/drives")[1]["drives"]))
        self.assertEqual(h.post("/api/drives/save", {"id": "vol-7777aaaa", "approved": True, "readonly": False})[0], 200)
        tpl = next(t for t in h.request("GET", "/api/pipelines")[1]["templates"] if t["key"] == "drive-dump")
        self.assertEqual(tpl["pipeline"]["dest"]["share"], "@drive:vol-7777aaaa")
        p = self.save({**tpl["pipeline"], "sources": [{"share": "Pictures", "path": "Projects"}]})
        self.assertTrue(self.get(p["id"])["needs_review"])
        # approving needs the PIN again
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        h.post("/api/pipelines/dry", {"id": p["id"]})
        rep = self.get(p["id"])["dry_report"]
        self.assertEqual(sorted(n for n, _ in rep["list"]), ["notes.txt", "plan.txt"])
        self.assertFalse(os.path.exists(os.path.join(self.vols, "t7", "Backup")), "a dry run copies nothing")
        self.assertEqual(h.post("/api/pipelines/ack", {"id": p["id"]}, cookie=ck)[0], 403)
        self.assertEqual(h.post("/api/pipelines/ack", {"id": p["id"]})[0], 200)
        # unplug and plug it in again: the pipeline runs by itself
        unplug(self.vols, "t7")
        wait_for(lambda: not any(d["connected"] for d in h.request("GET", "/api/drives")[1]["drives"] if d["id"] == "vol-7777aaaa"))
        plug(self.vols, "t7", "7777AAAA", "Samsung T7")
        dest = os.path.join(self.vols, "t7", "Backup", "plan.txt")
        self.assertTrue(wait_for(lambda: os.path.exists(dest), timeout=40), h.read_log())
        wait_for(lambda: (self.get(p["id"]).get("last") or {}).get("status") == "done", timeout=30)
        reps = [r for r in h.request("GET", "/api/pipelines")[1]["reports"] if r["pipeline"] == p["id"] and not r.get("dry")]
        self.assertEqual((reps[0]["copied"], reps[0]["failed"], reps[0]["reason"]), (2, 0, "drive"))
        # run it again: nothing new
        st, obj, _ = h.post("/api/pipelines/run", {"id": p["id"]})
        self.assertIsNone(obj["job"])
        self.assertEqual(self.get(p["id"])["last"]["note"], "Nothing new")
        # a changed file is new again
        time.sleep(1.1)
        with open(os.path.join(h.shares["Pictures"], "Projects", "plan.txt"), "w") as f:
            f.write("changed")
        st, obj, _ = h.post("/api/pipelines/run", {"id": p["id"]})
        self.assertTrue(obj["job"])
        self.assertTrue(wait_for(lambda: open(dest).read() == "changed", timeout=30))
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        for a in ("pipeline.saved", "pipeline.dry", "pipeline.approved", "pipeline.started", "pipeline.finished"):
            self.assertIn(a, acts)
        # changing what it does means checking it again
        self.save({**p, "sources": [{"share": "Pictures", "path": ""}]})
        self.assertTrue(self.get(p["id"])["needs_review"])

    def test_b_files_added_to_a_folder(self):
        h = self.hub
        inbox = os.path.join(h.shares["Phone uploads"], "Scans")
        os.makedirs(inbox, exist_ok=True)
        with open(os.path.join(inbox, "already-here.pdf"), "w") as f:
            f.write("old")
        p = self.save({"name": "Sort scans", "trigger": {"type": "folder", "share": "Phone uploads", "path": "Scans", "settle": 5},
                       "dest": {"share": "Pictures", "path": "Scans"}, "action": "move", "layout": "flat", "cooldown_min": 0})
        self.approve(p["id"])
        time.sleep(3)  # the watch takes its first look: files already there don't count
        with open(os.path.join(inbox, "new-scan.pdf"), "w") as f:
            f.write("new scan")
        moved = os.path.join(h.shares["Pictures"], "Scans", "new-scan.pdf")
        self.assertTrue(wait_for(lambda: os.path.exists(moved), timeout=60), h.read_log())
        self.assertTrue(wait_for(lambda: not os.path.exists(os.path.join(inbox, "new-scan.pdf")), timeout=20))
        self.assertTrue(os.path.exists(os.path.join(inbox, "already-here.pdf")))
        self.assertFalse(os.path.exists(os.path.join(h.shares["Pictures"], "Scans", "already-here.pdf")))
        rep = wait_for(lambda: next((r for r in h.request("GET", "/api/pipelines")[1]["reports"]
                                     if r["pipeline"] == p["id"] and r.get("final") and not r.get("dry")), None), timeout=20)
        self.assertEqual(rep["reason"], "folder")

    def test_c_the_phone_asks_and_reports(self):
        h = self.hub
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        dev = ck.split(".")[0]
        ua = {"User-Agent": "Stargate-Android/16.0 (Android 15; Pixel)"}
        self.assertEqual(h.request("GET", "/api/hub/info", cookie=ck, headers=ua)[0], 200)
        state = h.request("GET", "/api/pipelines")[1]
        self.assertIn(dev, [x["id"] for x in state["phones"]])
        tpl = next(t for t in state["templates"] if t["key"] == "phone-photos")
        self.assertEqual(tpl["pipeline"]["trigger"]["dev"], state["phones"][0]["id"])
        p = self.save({**tpl["pipeline"], "trigger": {"type": "phone", "dev": dev}})
        mine = h.request("GET", "/api/pipelines/mine", cookie=ck)[1]["pipelines"]
        self.assertEqual([(m["id"], m["dry"], m["share"], m["path"]) for m in mine], [(p["id"], True, "Phone uploads", "Photos")])
        # the phone sends its dry run; nothing is uploaded until it's approved
        self.assertEqual(h.post("/api/pipelines/phone", {"id": p["id"], "dry": True, "files": 2, "bytes": 300,
                                                         "list": [["2026/11/IMG_1.jpg", 100], ["2026/11/IMG_2.jpg", 200]]},
                                cookie=ck)[0], 200)
        self.assertEqual(h.post("/api/pipelines/phone", {"id": p["id"], "files": 2, "copied": 2}, cookie=ck)[0], 400)
        self.assertEqual(h.post("/api/pipelines/ack", {"id": p["id"]})[0], 200)
        self.assertFalse(h.request("GET", "/api/pipelines/mine", cookie=ck)[1]["pipelines"][0]["dry"])
        self.assertEqual(h.post("/api/pipelines/phone", {"id": p["id"], "files": 2, "bytes": 300, "copied": 2}, cookie=ck)[0], 200)
        last = self.get(p["id"])["last"]
        self.assertEqual((last["copied"], last["status"]), (2, "done"))
        # another device can't report for this phone
        self.assertEqual(h.post("/api/pipelines/phone", {"id": p["id"], "files": 1, "copied": 1})[0], 404)
        # "Run now" on the hub explains it runs on the phone
        self.assertEqual(h.post("/api/pipelines/run", {"id": p["id"]})[0], 400)

    def test_d_view_only_devices_can_look_but_not_change(self):
        h = self.hub
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        self.assertEqual(h.post("/api/devices/role", {"id": ck.split(".")[0], "role": "view"})[0], 200)
        st, obj, _ = h.request("GET", "/api/pipelines", cookie=ck)
        self.assertEqual(st, 200)
        self.assertFalse(obj["can_edit"])
        self.assertEqual(h.post("/api/pipelines/save", {"pipeline": {}}, cookie=ck)[0], 403)
        self.assertEqual(h.post("/api/pipelines/run", {"id": "x"}, cookie=ck)[0], 403)


class DevicePipelineTests(unittest.TestCase):
    """A linked computer coming online starts a pipeline (the same works for
    the phone's folder sharing, which is a linked device too)."""

    def test_device_online_trigger(self):
        hub = Hub()
        lap = None
        try:
            hub.login()
            lap = Laptop(hub, {"Camera": False}, files={"Camera/DSC_1.jpg": b"photo one" * 100})
            st, obj, _ = hub.post("/api/pipelines/save", {"pipeline": {
                "name": "Laptop photos home", "trigger": {"type": "device", "dev": lap.id},
                "sources": [{"share": lap.share("Camera"), "path": ""}], "dest": {"share": "Pictures", "path": "From laptop"},
                "cooldown_min": 0}})
            self.assertEqual(st, 200, obj)
            pid = obj["pipeline"]["id"]
            self.assertIsNone(hub.post("/api/pipelines/run", {"id": pid})[1]["job"])
            self.assertEqual(hub.post("/api/pipelines/ack", {"id": pid})[0], 200)
            # the laptop goes away and comes back
            lap.proc.terminate()
            lap.proc.wait(10)
            self.assertTrue(wait_for(lambda: not any(l["online"] for l in hub.request("GET", "/api/links")[1]["links"]),
                                     timeout=90))
            lap.log = open(os.path.join(lap.home, "agent.log"), "a")
            import subprocess
            lap.proc = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                                      "stargate.py")],
                                        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))), env=lap.env,
                                        stdout=lap.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            hubtest._LIVE.add(lap.proc)
            got = os.path.join(hub.shares["Pictures"], "From laptop", "DSC_1.jpg")
            self.assertTrue(wait_for(lambda: os.path.exists(got), timeout=90), (hub.request("GET", "/api/pipelines")[1], lap.read_log()))
        finally:
            if lap:
                lap.stop()
            hub.stop()


if __name__ == "__main__":
    unittest.main()
