"""Save as ZIP, streamed, for a folder tree and a file over 1 GB."""
import hashlib
import io
import os
import struct
import time
import unittest
import zipfile

from hubtest import Hub, Laptop


def rss_peak(pid):
    """Peak memory of a process (Linux), in MB, or None elsewhere."""
    try:
        with open(f"/proc/{pid}/status") as f:
            for ln in f:
                if ln.startswith("VmHWM:"):
                    return int(ln.split()[1]) / 1024
    except OSError:
        return None


class ZipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/top.txt": "top level"})
        cls.hub.login()
        p = cls.hub.shares["Pictures"]
        os.makedirs(os.path.join(p, "Trip", "Day 1"))
        os.makedirs(os.path.join(p, "Trip", "Empty"))
        with open(os.path.join(p, "Trip", "Day 1", "photo.jpg"), "wb") as f:
            f.write(os.urandom(300_000))
        with open(os.path.join(p, "Trip", "notes.txt"), "w") as f:
            f.write("hello " * 5000)
        with open(os.path.join(p, "Trip", ".hidden"), "w") as f:
            f.write("never in a zip")
        os.utime(os.path.join(p, "Trip", "notes.txt"), (1_700_000_000, 1_700_000_000))

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def download(self, items, cookie=None, name=None):
        h = self.hub
        st, plan, _ = h.post("/api/zip", {"items": items, **({"name": name} if name else {})}, cookie=cookie)
        self.assertEqual(st, 200, plan)
        r, data = h.request("GET", f"/z/{plan['token']}", raw=True, cookie=cookie, timeout=600)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "application/zip")
        self.assertIn("attachment", r.getheader("Content-Disposition"))
        return plan, data

    def test_folder_tree(self):
        plan, data = self.download([{"share": "Pictures", "path": "Trip"}, {"share": "Pictures", "path": "top.txt"}])
        self.assertEqual(plan["files"], 3)
        self.assertEqual(plan["bytes"], 300_000 + 30_000 + 9)
        z = zipfile.ZipFile(io.BytesIO(data))
        self.assertIsNone(z.testzip())
        names = set(z.namelist())
        self.assertTrue({"Trip/", "Trip/Day 1/", "Trip/Empty/", "Trip/Day 1/photo.jpg", "Trip/notes.txt",
                         "top.txt"} <= names, names)
        self.assertNotIn("Trip/.hidden", names)
        self.assertEqual(z.getinfo("Trip/Day 1/photo.jpg").compress_type, zipfile.ZIP_STORED)
        self.assertEqual(z.getinfo("Trip/notes.txt").compress_type, zipfile.ZIP_DEFLATED)
        self.assertLess(z.getinfo("Trip/notes.txt").compress_size, 2000)
        self.assertEqual(z.getinfo("Trip/notes.txt").date_time[:3], time.localtime(1_700_000_000)[:3])

    def test_token_is_single_use_and_per_device(self):
        h = self.hub
        st, plan, _ = h.post("/api/zip", {"items": [{"share": "Pictures", "path": "top.txt"}]})
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        other = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = other.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(h.request("GET", f"/z/{plan['token']}", raw=True, cookie=ck)[0].status, 404)
        self.assertEqual(h.request("GET", f"/z/{plan['token']}", raw=True)[0].status, 200)
        self.assertEqual(h.request("GET", f"/z/{plan['token']}", raw=True)[0].status, 404)

    def test_only_shared_folders(self):
        h = self.hub
        for bad in ({"share": "Pictures", "path": "../.."}, {"share": "Pictures", "path": ".hidden"},
                    {"share": "Nope", "path": ""}, {"share": "Pictures", "path": "Trip/.hidden"}):
            st, obj, _ = h.post("/api/zip", {"items": [bad]})
            self.assertIn(st, (400, 404), (bad, obj))

    def test_view_only_may_zip(self):
        h = self.hub
        tok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        plan, data = self.download([{"share": "Pictures", "path": "top.txt"}], cookie=ck)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(data)).read("top.txt"), b"top level")

    def test_big_sparse_file_streams(self):
        """A 1.1 GB file goes through without the hub holding it in memory
        or writing it to disk."""
        h = self.hub
        big = os.path.join(h.shares["Pictures"], "big.mp4")
        size = 1100 * 1024 * 1024
        with open(big, "wb") as f:
            f.truncate(size)  # sparse: takes no real disk space here
        before = rss_peak(h.proc.pid)
        st, plan, _ = h.post("/api/zip", {"items": [{"share": "Pictures", "path": "big.mp4"}]})
        self.assertEqual(plan["bytes"], size)
        import http.client
        c = http.client.HTTPSConnection("127.0.0.1", h.port, context=h.ctx(), timeout=600)
        c.request("GET", f"/z/{plan['token']}", headers={"Host": f"127.0.0.1:{h.port}",
                                                          "Cookie": f"stargate_session={h.cookie}"})
        r = c.getresponse()
        n, tail, digest = 0, b"", hashlib.sha256()
        while True:
            b = r.read(4 << 20)
            if not b:
                break
            n += len(b)
            tail = (tail + b)[-65536:]
        c.close()
        self.assertGreater(n, size)
        # the ZIP ends with its directory, naming the file with its full size
        self.assertTrue(b"big.mp4" in tail)
        self.assertEqual(tail[-22:-18], b"PK\x05\x06")
        self.assertTrue(struct.pack("<I", size) in tail or struct.pack("<Q", size) in tail)
        after = rss_peak(h.proc.pid)
        if before is not None:
            self.assertLess(after - before, 150, f"hub memory grew by {after - before:.0f} MB")
        self.assertEqual([n for n in os.listdir(h.shares["Pictures"]) if n.endswith((".zip", ".tmp"))], [])
        os.remove(big)


class LinkedZipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": False}, files={"Docs/a/b.txt": "on the laptop", "Docs/c.txt": "c"})

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_laptop_folder(self):
        h = self.hub
        st, plan, _ = h.post("/api/zip", {"items": [{"share": self.lap.share("Docs"), "path": ""}]})
        self.assertEqual(st, 200, plan)
        self.assertEqual(plan["files"], 2)
        r, data = h.request("GET", f"/z/{plan['token']}", raw=True, timeout=120)
        z = zipfile.ZipFile(io.BytesIO(data))
        self.assertEqual(z.read("Docs/a/b.txt"), b"on the laptop")
        self.assertEqual(z.read("Docs/c.txt"), b"c")



class ZipDatesTests(unittest.TestCase):
    """West of UTC, "1980-01-01 UTC" is still 1979
    locally, which zipfile refuses, so every ZIP with a folder in it broke."""

    def test_old_and_missing_dates_are_clamped_in_any_time_zone(self):
        import zipfile
        import stargate_zip
        zones = ["America/Los_Angeles", "Pacific/Honolulu", "Asia/Tokyo", "UTC"] if hasattr(time, "tzset") else [None]
        old = os.environ.get("TZ")
        try:
            for tz in zones:
                if tz:
                    os.environ["TZ"] = tz
                    time.tzset()
                for m in (0, None, 1, 315532800, -5, 4e12):
                    dt = stargate_zip._dt(m)
                    self.assertGreaterEqual(dt[0], 1980, (tz, m))
                    zipfile.ZipInfo("Trip/", dt)  # would raise ValueError before the fix
        finally:
            if hasattr(time, "tzset"):
                if old is None:
                    os.environ.pop("TZ", None)
                else:
                    os.environ["TZ"] = old
                time.tzset()

if __name__ == "__main__":
    unittest.main()
