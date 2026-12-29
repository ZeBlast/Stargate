"""External drives (SSDs, USB sticks, SD cards), on the hub and on a
linked computer. Drives are simulated with STARGATE_FAKE_VOLUMES: a folder
holding .stargate-volume.json counts as a plugged-in drive."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_volumes  # noqa: E402

from hubtest import Hub, Laptop, wait_for  # noqa: E402


def plug(root, folder, vid, label, fs="exfat", files=None):
    d = os.path.join(root, folder)
    os.makedirs(d, exist_ok=True)
    for rel, data in (files or {}).items():
        full = os.path.join(d, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
    with open(os.path.join(d, stargate_volumes.FAKE_FILE), "w") as f:
        json.dump({"id": vid, "label": label, "fs": fs}, f)
    return d


def unplug(root, folder):
    os.remove(os.path.join(root, folder, stargate_volumes.FAKE_FILE))


class VolumeUnitTests(unittest.TestCase):
    def test_fake_volumes_plug_and_unplug(self):
        root = tempfile.mkdtemp()
        try:
            os.environ[stargate_volumes.FAKE_ENV] = root
            seen = []
            m = stargate_volumes.Monitor(lambda p, u: seen.append(([v["label"] for v in p], [v["label"] for v in u])))
            plug(root, "t7", "1A2B3C4D", "Samsung T7")
            m.check()
            self.assertEqual(seen[-1], (["Samsung T7"], []))
            self.assertEqual(m.volumes()[0]["id"], "vol-1a2b3c4d")
            # the same drive under another mount path is still the same drive
            os.rename(os.path.join(root, "t7"), os.path.join(root, "t7-again"))
            m.check()
            self.assertEqual(seen[-1], (["Samsung T7"], []))
            self.assertEqual(len(m.volumes()), 1)
            ok, _ = stargate_volumes.eject(m.volumes()[0])
            self.assertTrue(ok)
            m.check()
            self.assertEqual(seen[-1], ([], ["Samsung T7"]))
        finally:
            os.environ.pop(stargate_volumes.FAKE_ENV, None)
            shutil.rmtree(root, ignore_errors=True)

    def test_fat32_refuses_files_over_4_gb(self):
        self.assertIsNone(stargate_volumes.too_big("exfat", 5 << 30))
        self.assertIsNone(stargate_volumes.too_big("vfat", 3 << 30))
        self.assertIn("FAT32", stargate_volumes.too_big("FAT32", 5 << 30))
        self.assertIn("4 GB", stargate_volumes.fs_note("vfat"))

    def test_ids_are_cleaned(self):
        self.assertEqual(stargate_volumes.clean_id("1A2B-3C4D"), "vol-1a2b-3c4d")
        self.assertEqual(stargate_volumes.clean_id("../../x y"), "vol-xy")
        self.assertEqual(stargate_volumes.clean_id(""), "")


class HubDriveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vols = tempfile.mkdtemp(prefix="stargate-vols-")
        plug(cls.vols, "sdcard", "CAFE0001", "SD card", fs="vfat",
             files={"DCIM/IMG_0001.jpg": b"jpeg one" * 1000, "DCIM/IMG_0002.jpg": b"FAKE-VIRUS here"})
        cls.hub = Hub(env={stargate_volumes.FAKE_ENV: cls.vols}, cfg={"drive_check_seconds": 1})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()
        shutil.rmtree(cls.vols, ignore_errors=True)

    def setUp(self):
        self.hub.login()

    def drive(self, vid):
        return next((d for d in self.hub.request("GET", "/api/drives")[1]["drives"] if d["id"] == vid), None)

    def shares(self):
        return {s["name"]: s for s in self.hub.request("GET", "/api/shares")[1]["shares"]}

    def test_a_new_drive_is_listed_but_not_shared_until_approved(self):
        h = self.hub
        d = wait_for(lambda: self.drive("vol-cafe0001"))
        self.assertTrue(d["connected"])
        self.assertFalse(d["approved"])
        self.assertIn("4 GB", d["fs_note"])
        self.assertNotIn("SD card", self.shares())
        evs = h.request("GET", "/api/shares")[1]["events"]
        self.assertTrue(any(e["type"] == "drive" and e["kind"] == "new" and e["id"] == "vol-cafe0001" for e in evs))
        # approving needs the PIN typed again (an owner action)
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        self.assertEqual(h.post("/api/drives/save", {"id": "vol-cafe0001", "approved": True}, cookie=ck)[0], 403)
        st, obj, _ = h.post("/api/drives/save", {"id": "vol-cafe0001", "approved": True, "name": "Camera card"})
        self.assertEqual(st, 200, obj)
        s = wait_for(lambda: self.shares().get("Camera card"))
        self.assertTrue(s["readonly"], "a drive is read only unless you choose read-write")
        self.assertIn("Camera card", h.request("GET", "/api/shares")[1]["drive_shares"])
        st, obj, _ = h.post("/api/list", {"share": "Camera card", "path": "DCIM"})
        self.assertEqual(sorted(e["name"] for e in obj["entries"]), ["IMG_0001.jpg", "IMG_0002.jpg"])

    def test_b_copy_from_a_drive_goes_through_the_landing_zone(self):
        h = self.hub
        wait_for(lambda: self.shares().get("Camera card"))
        st, obj, _ = h.post("/api/jobs", {"kind": "copy", "dest": {"share": "Pictures", "path": ""},
                                          "items": [{"share": "Camera card", "path": "DCIM/IMG_0001.jpg"},
                                                    {"share": "Camera card", "path": "DCIM/IMG_0002.jpg"}]})
        self.assertEqual(st, 200, obj)
        jid = obj["id"]
        j = wait_for(lambda: next(j for j in h.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid)["status"]
                     in ("done", "failed") and next(j for j in h.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid),
                     timeout=60)
        self.assertTrue(os.path.exists(os.path.join(h.shares["Pictures"], "IMG_0001.jpg")))
        # the virus check stopped the infected one: proof it went through the landing zone
        self.assertFalse(os.path.exists(os.path.join(h.shares["Pictures"], "IMG_0002.jpg")))
        self.assertEqual(j["results"].get("blocked"), 1, j)

    def test_c_read_write_drive_and_unplug(self):
        h = self.hub
        plug(self.vols, "ssd", "D00D0002", "T7")
        wait_for(lambda: self.drive("vol-d00d0002"))
        st, obj, _ = h.post("/api/drives/save", {"id": "vol-d00d0002", "approved": True, "readonly": False})
        self.assertEqual(st, 200, obj)
        self.assertFalse(wait_for(lambda: self.shares().get("T7"))["readonly"])
        with open(os.path.join(h.shares["Pictures"], "report.txt"), "w") as f:
            f.write("to the drive")
        st, obj, _ = h.post("/api/jobs", {"kind": "copy", "items": [{"share": "Pictures", "path": "report.txt"}],
                                               "dest": {"share": "T7", "path": ""}})
        self.assertEqual(st, 200, obj)
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(self.vols, "ssd", "report.txt")), timeout=30))
        # the job finishes after the file appears (its fingerprint is checked): a busy drive isn't ejected
        jid = obj["id"]
        self.assertTrue(wait_for(lambda: next(j for j in h.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid)["status"]
                                 in ("done", "failed"), timeout=60))
        # Safely remove
        st, obj, _ = h.post("/api/drives/eject", {"id": "vol-d00d0002"})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["ok"], obj)
        self.assertTrue(wait_for(lambda: "T7" not in self.shares()))
        d = self.drive("vol-d00d0002")
        self.assertFalse(d["connected"])
        self.assertTrue(d["approved"], "it stays approved for next time")
        evs = h.request("GET", "/api/shares")[1]["events"]
        self.assertTrue(any(e["type"] == "drive" and e["kind"] == "disconnected" for e in evs))

    def test_d_view_only_devices_cannot_see_or_change_drives(self):
        h = self.hub
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")
        ck = r[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        dev = ck.split(".")[0]
        self.assertEqual(h.post("/api/devices/role", {"id": dev, "role": "view"})[0], 200)
        self.assertEqual(h.request("GET", "/api/drives", cookie=ck)[0], 403)
        self.assertEqual(h.post("/api/drives/eject", {"id": "vol-cafe0001"}, cookie=ck)[0], 403)


class LaptopDriveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vols = tempfile.mkdtemp(prefix="stargate-lvols-")
        plug(cls.vols, "stick", "BEEF0003", "USB stick", files={"notes.txt": b"from the stick"})
        cls.hub = Hub()
        cls.hub.login()
        cls.laptop = Laptop(cls.hub, {"Docs": True}, env={stargate_volumes.FAKE_ENV: cls.vols})

    @classmethod
    def tearDownClass(cls):
        cls.laptop.stop()
        cls.hub.stop()
        shutil.rmtree(cls.vols, ignore_errors=True)

    def test_a_drive_on_a_linked_computer(self):
        h, lap = self.hub, self.laptop
        h.login()
        d = wait_for(lambda: next((x for x in h.request("GET", "/api/drives")[1]["drives"] if x["id"] == "vol-beef0003"), None),
                     timeout=40)
        self.assertTrue(d, lap.read_log())
        self.assertEqual(d["dev"], lap.id)
        self.assertFalse(d["approved"])
        st, obj, _ = h.post("/api/drives/save", {"id": "vol-beef0003", "approved": True})
        self.assertEqual(st, 200, obj)
        share = lap.share("USB stick")
        ok = wait_for(lambda: any(l["id"] == lap.id and "USB stick" in l["shares"]
                                  for l in h.request("GET", "/api/links")[1]["links"]), timeout=60)
        self.assertTrue(ok, lap.read_log())
        st, obj, _ = h.post("/api/list", {"share": share, "path": ""})
        self.assertEqual(st, 200, obj)
        self.assertEqual([e["name"] for e in obj["entries"]], ["notes.txt"])
        self.assertTrue(obj["readonly"])
        # this drive, by its id: the test hub also lists the PC's own extra disks (a CI runner's D:)
        self.assertEqual(wait_for(lambda: next(x for x in h.request("GET", "/api/drives")[1]["drives"]
                                               if x["id"] == "vol-beef0003")["share"]), share)
        with open(os.path.join(lap.home, "config.json")) as f:
            self.assertIn("vol-beef0003", json.load(f)["drive_approvals"])
        # Safely remove, from the hub, a drive plugged into the laptop
        st, obj, _ = h.post("/api/drives/eject", {"id": "vol-beef0003"})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["ok"], obj)
        self.assertTrue(wait_for(lambda: not any("USB stick" in l["shares"] for l in h.request("GET", "/api/links")[1]["links"]),
                                 timeout=60))


if __name__ == "__main__":
    unittest.main()
