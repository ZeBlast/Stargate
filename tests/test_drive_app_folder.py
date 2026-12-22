"""Experimental: Google Drive "Stargate folder only" (drive.file). Tested
against the stand-in (rclone's alias backend on a local folder), not Google."""
import base64
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_cloud  # noqa: E402

from hubtest import Hub, wait_for  # noqa: E402

RCLONE = shutil.which("rclone")
LID = "a1b2c3d4"


class Scopes(unittest.TestCase):
    def test_app_access_asks_google_for_drive_file_only(self):
        self.assertEqual(stargate_cloud.SCOPES["app"], "drive.file")
        self.assertIn("app", stargate_cloud.SCOPE_WORDS)
        mgr = types.SimpleNamespace(h=None, rc=None, client=lambda: ("cid", "secret"))
        a = stargate_cloud.CloudAccount(mgr, LID, {"access": "app", "token": stargate_cloud.protect("{}"), "folders": [
            {"name": "Stargate", "root": "mydrive", "path": "Stargate", "writable": True}]})
        old, stargate_cloud.TEST_ROOT = stargate_cloud.TEST_ROOT, None
        try:
            env = a.env()
        finally:
            stargate_cloud.TEST_ROOT = old
        self.assertEqual(env["RCLONE_CONFIG_" + a.remote + "_SCOPE"], "drive.file")
        self.assertEqual(a.writable(), {"Stargate"}, "its folder can be written to")


@unittest.skipUnless(RCLONE, "needs rclone")
class StargateFolderOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drive = tempfile.mkdtemp(prefix="sg-gdrive-")
        os.makedirs(os.path.join(cls.drive, LID, "Private"))
        with open(os.path.join(cls.drive, LID, "Private", "secret.txt"), "w") as f:
            f.write("not for Stargate")
        os.makedirs(os.path.join(cls.drive, LID, "Stargate"))
        cls.hub = Hub(cfg={"cloud_enabled": True}, files={"Pictures/hello.txt": "hello"},
                      env={"STARGATE_CLOUD_TEST_ROOT": cls.drive})
        sec = os.path.join(cls.hub.home, ".secrets", "cloud.json")
        d = json.load(open(sec)) if os.path.exists(sec) else {}
        d.setdefault("accounts", {})[LID] = {
            "label": "Test Drive", "access": "app", "token": "plain:" + base64.b64encode(b"{}").decode(),
            "added": int(time.time()), "folders": [{"name": "Stargate", "root": "mydrive", "path": "Stargate",
                                                     "writable": True, "acked": True}]}
        with open(sec, "w") as f:
            json.dump(d, f)
        cls.hub.crash_restart()
        cls.hub.login()
        assert wait_for(lambda: any(a["id"] == LID and a["state"] == "ok"
                                    for a in cls.hub.request("GET", "/api/cloud")[1].get("accounts", [])), timeout=30), \
            cls.hub.read_log()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()
        shutil.rmtree(cls.drive, ignore_errors=True)

    def test_only_the_stargate_folder(self):
        h = self.hub
        acct = next(a for a in h.request("GET", "/api/cloud")[1]["accounts"] if a["id"] == LID)
        self.assertEqual(acct["access"], "app")
        st, obj, _ = h.post("/api/cloud/browse", {"acct": LID, "root": "mydrive", "path": ""})
        self.assertEqual((st, obj.get("dirs")), (200, ["Stargate"]), "the rest of My Drive isn't offered")
        for where in ({"root": "mydrive", "path": "Private"}, {"root": "shared", "path": ""}):
            st, obj, _ = h.post("/api/cloud/browse", {"acct": LID, **where})
            self.assertEqual(st, 400, obj)
        st, obj, _ = h.post("/api/cloud/folders", {"acct": LID, "folders": [{"root": "mydrive", "path": "Private"}]})
        self.assertEqual(st, 400, obj)
        st, obj, _ = h.post("/api/cloud/folders", {"acct": LID, "folders": [
            {"root": "mydrive", "path": "Stargate", "name": "Stargate", "writable": True}]})
        self.assertEqual(st, 200, obj)
        # copying into it works (it's read-write)
        st, obj, _ = h.post("/api/jobs", {"kind": "copy", "items": [{"share": "Pictures", "path": "hello.txt"}],
                                          "dest": {"share": f"@link:{LID}:Stargate", "path": ""}})
        self.assertEqual(st, 200, obj)
        dest = os.path.join(self.drive, LID, "Stargate", "hello.txt")
        self.assertTrue(wait_for(lambda: os.path.exists(dest), timeout=60), h.read_log()[-3000:])


if __name__ == "__main__":
    unittest.main()
