"""Similar photos: sets of photos that look nearly the same and were taken
close together, from smart search's vectors. The worker groups them (only
neighbours in time are compared); the hub suggests the one to keep (the
sharpest, then the biggest) and applies each device's folder rules."""
import io
import os
import sqlite3
import sys
import tempfile
import unittest

from hubtest import APP, PIN, Hub, wait_for

sys.path.insert(0, APP)

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    Image = None
try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

from test_smart_hub import FAKE, ON, paths  # noqa: E402


def jpeg(rgb, check=None):
    im = Image.new("RGB", (640, 480), rgb)
    if check:  # a sharp pattern in a near colour: the same photo to the model, sharper to the eye
        d = ImageDraw.Draw(im)
        for x in range(0, 640, 16):
            for y in range(0, 480, 16):
                if (x // 16 + y // 16) % 2:
                    d.rectangle([x, y, x + 15, y + 15], fill=check)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


@unittest.skipIf(np is None, "needs numpy")
class Grouping(unittest.TestCase):
    """The worker's Matrix.similar on its own."""

    def setUp(self):
        import stargate_smart_worker as w
        self.w = w
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "smart.db")
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE vecs (id INTEGER PRIMARY KEY, vec BLOB)")
        base = np.zeros(w.DIM, dtype=np.float32)
        base[0] = 1.0
        other = np.zeros(w.DIM, dtype=np.float32)
        other[1] = 1.0
        near = base.copy()
        near[2] = 0.2
        near /= np.linalg.norm(near)
        for i, v in [(1, base), (2, near), (3, other), (4, base), (5, base)]:
            con.execute("INSERT INTO vecs VALUES (?, ?)", (i, v.astype("<f2").tobytes()))
        con.commit()
        con.close()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_groups_alike_photos_taken_close_together(self):
        m = self.w.Matrix(np, self.db)
        # 1, 2 and 4 look alike; 4 was taken a day later; 3 looks different; 5 has no time neighbour
        groups = m.similar([1, 2, 3, 4], [1000, 1060, 1030, 1000 + 86400], 0.93, 900, 40)
        self.assertEqual([sorted(g) for g, _ in groups], [[1, 2]])
        self.assertGreater(groups[0][1], 0.93)

    def test_a_wide_window_joins_them_all(self):
        m = self.w.Matrix(np, self.db)
        groups = m.similar([1, 2, 3, 4, 5], [1000, 1060, 1030, 1000 + 86400, 5000], 0.93, 10 ** 9, 40)
        self.assertEqual([sorted(g) for g, _ in groups], [[1, 2, 4, 5]])

    def test_ids_without_a_vector_and_too_few_photos(self):
        m = self.w.Matrix(np, self.db)
        self.assertEqual(m.similar([1, 99], [0, 0], 0.93, 900, 40), [])
        self.assertEqual(m.similar([], [], 0.93, 900, 40), [])

    def test_a_stricter_match_splits_them(self):
        m = self.w.Matrix(np, self.db)
        groups = m.similar([1, 2, 4, 5], [0, 1, 2, 3], 0.999, 900, 40)
        self.assertEqual([sorted(g) for g, _ in groups], [[1, 4, 5]])

    def test_a_slow_pan_does_not_chain_into_one_set(self):
        # 10, 11 and 12 turn a little each time: neighbours match, the ends don't
        import math
        con = sqlite3.connect(self.db)
        for i, deg in ((10, 0), (11, 18), (12, 36)):
            v = np.zeros(self.w.DIM, dtype=np.float32)
            v[5], v[6] = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            con.execute("INSERT INTO vecs VALUES (?, ?)", (i, v.astype("<f2").tobytes()))
        con.commit()
        con.close()
        m = self.w.Matrix(np, self.db)
        groups = m.similar([10, 11, 12], [0, 60, 120], 0.93, 900, 40)
        self.assertEqual([sorted(g) for g, _ in groups], [[10, 11]])
        self.assertGreaterEqual(groups[0][1], 0.93)


class Sharpness(unittest.TestCase):
    """Measuring sharpness decodes whole photos: each photo is measured once
    (until it changes), and a big set measures only some of its photos."""

    def setUp(self):
        import stargate
        self.sg = stargate
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.calls = []
        real = stargate.photo_sharpness
        self.addCleanup(setattr, stargate, "photo_sharpness", real)
        stargate.photo_sharpness = lambda full: self.calls.append(full) or 1.0
        stargate._SHARP.clear()

    def test_a_photo_is_measured_once_until_it_changes(self):
        p = os.path.join(self.dir, "a.jpg")
        with open(p, "wb") as f:
            f.write(b"one")
        self.assertEqual(self.sg.photo_sharpness_cached(p), 1.0)
        self.assertEqual(self.sg.photo_sharpness_cached(p), 1.0)
        self.assertEqual(len(self.calls), 1)
        with open(p, "wb") as f:
            f.write(b"longer now")
        self.sg.photo_sharpness_cached(p)
        self.assertEqual(len(self.calls), 2)

    def test_a_big_set_measures_only_its_biggest_photos(self):
        files = [{"dev": "hub", "size": n, "name": f"{n}.jpg"} for n in range(50)]
        seen = []
        ranked = self.sg.rank_similar(files, lambda e: seen.append(e["size"]) or float(e["size"]))
        self.assertEqual(sorted(seen, reverse=True), list(range(49, 49 - self.sg.SHARP_PER_SET, -1)))
        self.assertEqual(ranked[0][0]["size"], 49)
        self.assertEqual(len(ranked), 50)

    def test_linked_photos_are_never_measured(self):
        files = [{"dev": "laptop", "size": 5}, {"dev": "hub", "size": 1}]
        seen = []
        self.sg.rank_similar(files, lambda e: seen.append(e["dev"]) or 2.0)
        self.assertEqual(seen, ["hub"])


SIMILAR_FILES = {
    "red.jpg": ((225, 15, 15), None),
    "Beach/red2.jpg": ((215, 25, 20), None),
    "Beach/red-sharp.jpg": ((230, 10, 10), (255, 90, 90)),
    "Blue/blue.jpg": ((15, 15, 225), None),
    "Private/secretred.jpg": ((222, 12, 20), None),
}


@unittest.skipIf(Image is None or np is None, "needs Pillow and numpy")
class OnTheHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg=ON, env=FAKE, files={"Pictures/" + k: jpeg(*v) for k, v in SIMILAR_FILES.items()})
        cls.hub.login()
        if not wait_for(lambda: set(SIMILAR_FILES) <= paths(cls.hub), timeout=90):
            cls.hub.stop()
            raise RuntimeError("photos never got vectors")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def similar(self, cookie=None):
        st, obj, _ = self.hub.post("/api/search", {"q": "", "view": "similar"}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj

    def test_red_photos_make_one_set_with_the_sharpest_to_keep(self):
        obj = self.similar()
        self.assertEqual(obj["smart"], "ready")
        self.assertEqual(len(obj["groups"]), 1, obj)
        g = obj["groups"][0]
        self.assertEqual({f["name"] for f in g["files"]}, {"red.jpg", "red2.jpg", "red-sharp.jpg", "secretred.jpg"})
        keep = [f for f in g["files"] if f["keep"]]
        self.assertEqual([f["name"] for f in keep], ["red-sharp.jpg"])
        self.assertEqual(g["files"][0]["name"], "red-sharp.jpg")
        self.assertTrue(all(f["id"] and f["dev"] == "hub" for f in g["files"]))
        self.assertEqual(g["freeable"], sum(f["size"] for f in g["files"][1:]))

    def test_folders_a_device_may_not_open_are_left_out(self):
        h = self.hub
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        dev = ck.split(".", 1)[0]
        self.addCleanup(lambda: (h.post("/api/stepup", {"pin": PIN}), h.post("/api/devices/revoke", {"id": dev})))
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/access", {"dev": dev, "share": "Pictures", "path": "Private", "level": "none"})
        self.assertEqual(st, 200, obj)
        names = {f["name"] for g in self.similar(cookie=ck)["groups"] for f in g["files"]}
        self.assertNotIn("secretred.jpg", names)
        self.assertIn("red.jpg", names)


class WithoutSmartSearch(unittest.TestCase):
    def test_says_smart_search_is_needed(self):
        hub = Hub(files={"Pictures/a.jpg": b"\xff\xd8x"})
        try:
            hub.login()
            st, obj, _ = hub.post("/api/search", {"q": "", "view": "similar"})
            self.assertEqual(st, 200, obj)
            self.assertEqual((obj["smart"], obj["groups"]), ("off", []))
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()
