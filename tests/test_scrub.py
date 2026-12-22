"""Integrity scrub: same size and date but different contents is reported."""
import os
import unittest

from hubtest import Hub, Laptop, wait_for

FAST = {"scrub_tick": 0.2, "scrub_files_per_minute": 50, "scrub_days": 0.00002}  # a "week" of ~2 s


def flip(path):
    """Change one byte but keep the size and the date, as disk damage would."""
    st = os.stat(path)
    with open(path, "r+b") as f:
        b = f.read(1)
        f.seek(0)
        f.write(bytes([b[0] ^ 0xFF]))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


class ScrubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(FAST, files={"Pictures/a.jpg": "aaaa" * 100, "Pictures/b.txt": "bbbb", "Pictures/.h": "x"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def scrub(self):
        st, obj, _ = self.hub.request("GET", "/api/scrub")
        self.assertEqual(st, 200, obj)
        return obj

    def test_mismatch_reported_not_fixed(self):
        h = self.hub
        wait_for(lambda: (self.scrub()["computers"].get("hub") or {}).get("finished"), timeout=20)
        full = os.path.join(h.shares["Pictures"], "a.jpg")
        flip(full)
        wait_for(lambda: self.scrub()["problems"], timeout=20)
        p = self.scrub()["problems"][0]
        self.assertEqual((p["share"], p["path"], p["device"]), ("Pictures", "a.jpg", "Test hub"))
        self.assertNotEqual(p["expected"], p["actual"])
        self.assertTrue(p["last_good"])
        self.assertTrue(os.path.exists(full))  # report only
        self.assertEqual(h.request("GET", "/api/shares")[1]["scrub_problems"], 1)
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("scrub.mismatch", acts)
        # an edit (new date) isn't damage: saving the file clears the report
        with open(full, "ab") as f:
            f.write(b"edited")
        wait_for(lambda: not self.scrub()["problems"], timeout=20)

    def test_dismiss_and_roles(self):
        h = self.hub
        tok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(h.request("GET", "/api/scrub", cookie=ck)[0], 200)  # a read: View-only may look
        self.assertEqual(h.post("/api/scrub/dismiss", {}, cookie=ck)[0], 403)
        self.assertEqual(h.post("/api/scrub/dismiss", {})[0], 200)


class WalkerUnit(unittest.TestCase):
    def test_pauses_when_busy_and_skips_hidden(self):
        import sys
        import tempfile
        from hubtest import APP
        sys.path.insert(0, APP)
        import stargate_jobs
        import stargate_scrub
        d = tempfile.mkdtemp()
        for n in ("a", "b", ".hidden"):
            with open(os.path.join(d, n), "w") as f:
                f.write(n * 10)
        hc = stargate_jobs.HashCache(os.path.join(tempfile.mkdtemp(), "h.db"))
        w = stargate_scrub.Walker(lambda: {"S": d}, hc, lambda n: n.startswith("."))
        self.assertEqual(w.step(10, should_stop=lambda: True)["checked"], 0)  # a transfer is running
        r = w.step(10)
        self.assertEqual((r["checked"], sorted(p for _, p in r["fine"])), (2, ["a", "b"]))
        self.assertTrue(r["done"])


class LinkedScrubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(FAST)
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": False}, files={"Docs/x.bin": b"\x01" * 5000})

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_laptop_scrubs_through_an_op(self):
        h = self.hub
        lid = self.lap.share("Docs").split(":")[1]

        def comp():
            return h.request("GET", "/api/scrub")[1]["computers"].get(lid) or {}
        wait_for(lambda: comp().get("finished"), timeout=30)
        flip(os.path.join(self.lap.shares["Docs"], "x.bin"))
        wait_for(lambda: h.request("GET", "/api/scrub")[1]["problems"], timeout=30)
        p = h.request("GET", "/api/scrub")[1]["problems"][0]
        self.assertEqual((p["device"], p["share"], p["path"]), ("Laptop", "Docs", "x.bin"))


if __name__ == "__main__":
    unittest.main()
