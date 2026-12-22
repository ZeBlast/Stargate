"""Offload rules start with a dry run that must be approved; every run
leaves a report; a rule pauses itself when more than 10% of files fail."""
import os
import unittest

from hubtest import Hub, wait_for


class OffloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        p = cls.hub.shares["Pictures"]
        for d, names in (("Camera", ("a.jpg", "b.jpg")), ("Big", ("c.jpg", "d.jpg"))):
            os.makedirs(os.path.join(p, d))
            for n in names:
                with open(os.path.join(p, d, n), "wb") as f:
                    f.write(os.urandom(800_000))

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def setUp(self):
        self.hub.login()

    def save(self, src_path, dest_path, name):
        st, obj, _ = self.hub.post("/api/offload/save", {"rule": {
            "name": name, "src": "Pictures", "src_path": src_path, "dest": "Phone uploads", "dest_path": dest_path,
            "kinds": [], "older_days": 0, "when": "daily", "at": "01:00", "originals": "delete"}})
        self.assertEqual(st, 200, obj)
        return obj["rule"]

    def rule(self, rid):
        return next(r for r in self.hub.request("GET", "/api/offload")[1]["rules"] if r["id"] == rid)

    def run_and_wait(self, rid):
        st, obj, _ = self.hub.post("/api/offload/run", {"id": rid})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["job"], obj)
        jid = obj["job"]["id"]
        wait_for(lambda: next(j for j in self.hub.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid)["status"]
                 in ("done", "failed"), timeout=60)
        return jid

    def test_dry_run_then_approve_then_report(self):
        h = self.hub
        r = self.save("Camera", "Archive", "Camera roll")
        self.assertTrue(self.rule(r["id"])["needs_review"])
        # first run: a dry run, nothing moves
        st, obj, _ = h.post("/api/offload/run", {"id": r["id"]})
        self.assertEqual(st, 200, obj)
        self.assertIsNone(obj["job"])
        rep = self.rule(r["id"])["dry_report"]
        self.assertEqual((rep["dry"], rep["files"]), (True, 2))
        self.assertEqual(sorted(p for p, _ in rep["list"]), ["Camera/a.jpg", "Camera/b.jpg"])
        self.assertTrue(os.path.exists(os.path.join(h.shares["Pictures"], "Camera", "a.jpg")))
        # approving it needs the PIN typed again
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        self.assertEqual(h.post("/api/offload/ack", {"id": r["id"]}, cookie=ck)[0], 403)
        self.assertEqual(h.post("/api/offload/ack", {"id": r["id"]})[0], 200)
        self.assertFalse(self.rule(r["id"])["needs_review"])
        self.run_and_wait(r["id"])
        reps = h.request("GET", "/api/storage")[1]["offload_reports"]
        done = next(x for x in reps if x["rule"] == r["id"] and not x.get("dry"))
        self.assertEqual((done["moved"], done["skipped"], done["failed"]), (2, 0, 0))
        self.assertTrue(os.path.exists(os.path.join(h.shares["Phone uploads"], "Archive", "a.jpg")))
        # changing what it moves means checking it again
        r2 = self.save("Camera/sub", "Archive", "Camera roll") | {"id": r["id"]}
        st, obj, _ = h.post("/api/offload/save", {"rule": {**r2, "id": r["id"]}})
        self.assertTrue(self.rule(r["id"])["needs_review"])
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        for a in ("offload.saved", "offload.dry", "offload.approved", "offload.started", "offload.finished"):
            self.assertIn(a, acts)

    def test_pauses_itself_when_files_fail(self):
        h = self.hub
        os.makedirs(os.path.join(h.shares["Phone uploads"], "Small"), exist_ok=True)
        st, obj, _ = h.post("/api/storage/limit", {"share": "Phone uploads", "path": "Small", "bytes": 1 << 20})
        self.assertEqual(st, 200, obj)
        r = self.save("Big", "Small", "Too big")
        h.post("/api/offload/dry", {"id": r["id"]})
        h.post("/api/offload/ack", {"id": r["id"]})
        self.run_and_wait(r["id"])
        rep = next(x for x in h.request("GET", "/api/storage")[1]["offload_reports"]
                   if x["rule"] == r["id"] and not x.get("dry"))
        self.assertGreaterEqual(rep["failed"], 1)
        rule = self.rule(r["id"])
        self.assertFalse(rule["enabled"])
        self.assertIn("failed", rule["paused"]["why"])
        self.assertIsNone(rule["next"])


if __name__ == "__main__":
    unittest.main()
