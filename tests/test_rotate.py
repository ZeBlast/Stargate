"""Rotate photos where they live; JPEG lossless."""
import hashlib
import io
import os
import unittest

from PIL import Image

from hubtest import Hub, Laptop


def jpeg(exif_orient=None, w=64, h=32):
    im = Image.new("RGB", (w, h), (200, 30, 30))
    b = io.BytesIO()
    kw = {}
    if exif_orient:
        ex = Image.Exif()
        ex[0x0112] = exif_orient
        ex[0x010F] = "TestCam"  # Make: must survive
        kw["exif"] = ex.tobytes()
    im.save(b, "JPEG", quality=90, **kw)
    return b.getvalue()


def read(path):
    with open(path, "rb") as f:
        return f.read()


def scan_data(data):
    """The compressed picture data (from the first SOS on)."""
    return data[data.index(b"\xff\xda"):]


def orientation(path):
    with Image.open(path) as im:
        return im.getexif().get(0x0112, 1), im.getexif().get(0x010F)


class RotateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/a.jpg": jpeg(1), "Pictures/plain.jpg": jpeg(), "Pictures/n.txt": "x"})
        cls.hub.login()
        p = os.path.join(cls.hub.shares["Pictures"], "p.png")
        Image.new("RGBA", (40, 10), (0, 0, 255, 255)).save(p, "PNG")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def rot(self, path, d, cookie=None):
        return self.hub.post("/api/rotate", {"share": "Pictures", "path": path, "dir": d}, cookie=cookie)

    def test_jpeg_is_lossless_and_keeps_details(self):
        full = os.path.join(self.hub.shares["Pictures"], "a.jpg")
        before = read(full)
        mt = os.stat(full).st_mtime
        st, obj, _ = self.rot("a.jpg", "right")
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["lossless"])
        after = read(full)
        self.assertEqual(scan_data(before), scan_data(after))
        self.assertEqual(len(before), len(after))
        self.assertEqual(orientation(full), (6, "TestCam"))
        self.assertEqual(int(os.stat(full).st_mtime), int(mt))
        self.rot("a.jpg", "right")
        self.assertEqual(orientation(full)[0], 3)
        self.rot("a.jpg", "left")
        self.rot("a.jpg", "left")
        self.assertEqual(orientation(full)[0], 1)
        # the hash cache has the new fingerprint (so a scrub won't call it damaged)
        import sqlite3
        db = sqlite3.connect(os.path.join(self.hub.home, ".secrets", "hashes.db"))
        row = db.execute("SELECT sha FROM h WHERE path=?", (os.path.realpath(full),)).fetchone() or \
            db.execute("SELECT sha FROM h WHERE path=?", (full,)).fetchone()
        self.assertEqual(row[0], hashlib.sha256(read(full)).hexdigest())

    def test_jpeg_without_exif(self):
        full = os.path.join(self.hub.shares["Pictures"], "plain.jpg")
        before = read(full)
        self.assertEqual(self.rot("plain.jpg", "left")[0], 200)
        self.assertEqual(orientation(full)[0], 8)
        self.assertEqual(scan_data(before), scan_data(read(full)))
        with Image.open(full) as im:
            from PIL import ImageOps
            self.assertEqual(ImageOps.exif_transpose(im).size, (32, 64))

    def test_png_reencoded(self):
        full = os.path.join(self.hub.shares["Pictures"], "p.png")
        st, obj, _ = self.rot("p.png", "right")
        self.assertEqual(st, 200, obj)
        with Image.open(full) as im:
            self.assertEqual(im.size, (10, 40))

    def test_refusals(self):
        self.assertEqual(self.rot("n.txt", "left")[0], 400)
        self.assertEqual(self.rot("a.jpg", "up")[0], 400)
        tok = self.hub.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        r = self.hub.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(self.rot("a.jpg", "left", cookie=ck)[0], 403)
        self.assertEqual(self.hub.post("/api/rotate", {"share": "Locked", "path": "x.jpg", "dir": "left"})[0], 403)


class LinkedRotateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": True, "Ro": False}, files={"Docs/l.jpg": jpeg(1), "Ro/r.jpg": jpeg(1)})

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_rotates_on_the_laptop(self):
        h = self.hub
        st, obj, _ = h.post("/api/rotate", {"share": self.lap.share("Docs"), "path": "l.jpg", "dir": "right"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(orientation(os.path.join(self.lap.shares["Docs"], "l.jpg"))[0], 6)
        st, obj, _ = h.post("/api/rotate", {"share": self.lap.share("Ro"), "path": "r.jpg", "dir": "right"})
        self.assertIn(st, (400, 403))


if __name__ == "__main__":
    unittest.main()
