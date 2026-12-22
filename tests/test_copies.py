"""Storage's "Only one copy": how much of each shared folder has no copy
on another computer or another disk. Same size first, then the same
SHA-256; a copy on the same disk doesn't count."""
import unittest

from hubtest import PIN, Hub, Laptop, wait_for

BIG = "x" * 5000


class Copies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={
            "Pictures/backed-up.jpg": "the same photo, kept on the laptop too" + BIG,
            "Pictures/alone.jpg": "only here" + BIG,
            "Pictures/same-size.jpg": "A" * 6000,      # the laptop has a different file of this size
            "Phone uploads/alone-copy.jpg": "only here" + BIG,  # same disk: not a copy
        })
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": True}, files={
            "Docs/backed-up.jpg": "the same photo, kept on the laptop too" + BIG,
            "Docs/other.jpg": "B" * 6000,
        })

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def report(self, cookie=None):
        st, obj, _ = self.hub.request("GET", "/api/storage/copies", cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj

    def folder(self, r, dev, name):
        return next(f for f in r["folders"] if (f["dev"] == "hub") == (dev == "hub") and f["name"] == name)

    def settled(self):
        r = self.report()
        try:
            pics = self.folder(r, "hub", "Pictures")
        except StopIteration:
            return None
        return r if not r["checking"] and pics["files"] == 3 else None

    def test_counts_what_has_no_copy_elsewhere(self):
        r = wait_for(self.settled, timeout=60)
        self.assertTrue(r, self.report())
        pics = self.folder(r, "hub", "Pictures")
        alone, same = len("only here" + BIG), 6000
        self.assertEqual(pics["single_files"], 2, pics)  # alone.jpg, and same-size.jpg (different content)
        self.assertEqual(pics["single_bytes"], alone + same)
        self.assertEqual(pics["copied_bytes"], len("the same photo, kept on the laptop too" + BIG))
        uploads = self.folder(r, "hub", "Phone uploads")
        self.assertEqual(uploads["single_bytes"], alone)  # its twin in Pictures is on the same disk
        docs = self.folder(r, "laptop", "Docs")
        self.assertEqual(docs["single_bytes"], 6000)
        self.assertEqual(docs["share"], self.lap.share("Docs"))
        self.assertEqual(r["folders"][0]["single_bytes"], max(f["single_bytes"] for f in r["folders"]))

    def test_folders_a_device_may_not_open_are_left_out(self):
        h = self.hub
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        dev = ck.split(".", 1)[0]
        self.addCleanup(lambda: (h.post("/api/stepup", {"pin": PIN}), h.post("/api/devices/revoke", {"id": dev})))
        h.post("/api/stepup", {"pin": PIN})
        h.post("/api/access", {"dev": dev, "share": "Phone uploads", "path": "", "level": "none"})
        names = {f["name"] for f in self.report(cookie=ck)["folders"]}
        self.assertNotIn("Phone uploads", names)
        self.assertIn("Pictures", names)


if __name__ == "__main__":
    unittest.main()
