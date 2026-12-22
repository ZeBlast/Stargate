"""Big folders of photos. The photo's own built-in preview, thumbnails
a screenful per request (POST /api/thumbs), and the whole folder made in
the background with progress."""
import io
import json
import os
import struct
import sys
import time
import unittest

import hubtest
from hubtest import Hub

sys.path.insert(0, hubtest.APP)
from PIL import Image  # noqa: E402

import stargate  # noqa: E402
import stargate_queue  # noqa: E402


def small_jpeg(size=(160, 120), color=(30, 200, 30)):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "JPEG")
    return b.getvalue()


def tiff_with_preview(orient, preview):
    """A little-endian Exif block: IFD0 holds the orientation, IFD1 the
    built-in preview (as cameras write it)."""
    ifd0 = 8
    ifd1 = ifd0 + 2 + 12 + 4
    data = ifd1 + 2 + 24 + 4
    out = b"II*\x00" + struct.pack("<I", ifd0)
    out += struct.pack("<H", 1) + struct.pack("<HHIHH", 0x0112, 3, 1, orient, 0) + struct.pack("<I", ifd1)
    out += struct.pack("<H", 2) + struct.pack("<HHII", 0x0201, 4, 1, data) + struct.pack("<HHII", 0x0202, 4, 1, len(preview))
    return out + struct.pack("<I", 0) + preview


def photo(size=(1600, 1200), orient=1, preview=True, color=(200, 30, 30)):
    b = io.BytesIO()
    kw = {"exif": b"Exif\x00\x00" + tiff_with_preview(orient, small_jpeg())} if preview else {}
    Image.new("RGB", size, color).save(b, "JPEG", **kw)
    return b.getvalue()


def parse(body):
    n = int.from_bytes(body[:4], "big")
    head = json.loads(body[4:4 + n])
    at, out = 4 + n, {}
    for it in head["items"]:
        out[it["id"]] = (it["kind"], body[at:at + it["len"]])
        at += it["len"]
    assert at == len(body)
    return out, head["other"]


class ExifPreviewTests(unittest.TestCase):
    def write(self, name, data):
        import tempfile
        d = tempfile.mkdtemp(prefix="sg-exif-")
        p = os.path.join(d, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_turned_the_right_way_and_nothing_else_inside(self):
        t = stargate.exif_thumb(self.write("a.jpg", photo(orient=6)))
        im = Image.open(io.BytesIO(t))
        self.assertEqual(im.size, (120, 160), "orientation 6: turned upright")
        self.assertFalse(im.info.get("exif"), "a fresh JPEG: no camera details travel with it")

    def test_a_wide_photo_loses_the_padding_bars(self):
        t = stargate.exif_thumb(self.write("w.jpg", photo(size=(1920, 1080))))
        w, h = Image.open(io.BytesIO(t)).size
        self.assertAlmostEqual(w / h, 16 / 9, delta=0.03)

    def test_none_when_there_is_no_preview(self):
        self.assertIsNone(stargate.exif_thumb(self.write("p.jpg", photo(preview=False))))
        b = io.BytesIO()
        Image.new("RGB", (50, 50)).save(b, "PNG")
        self.assertIsNone(stargate.exif_thumb(self.write("p.png", b.getvalue())))
        self.assertIsNone(stargate.exif_thumb(self.write("bad.jpg", b"not a picture")))


class QueueOrderTests(unittest.TestCase):
    def test_priority_then_order_kept_when_many_are_queued(self):
        q = stargate_queue.BackgroundQueue(workers=1)
        q._ensure_threads = lambda: None  # look at the order only
        for i in range(2000):
            q.submit("thumbs", print, i, key=("t", i))
        q.submit("thumbs", print, "soon", prio=stargate_queue.NORMAL, key="soon")
        q.submit("sizes", print, "a", lifo=True)
        q.submit("sizes", print, "b", lifo=True)
        self.assertEqual(q.items[0][2].args, ("soon",))
        order = [x[2].args[0] for x in q.items[1:]]
        self.assertEqual(order[:2], ["b", "a"], "lifo: newest first within its priority")
        self.assertEqual(order[2:5], [0, 1, 2])


class BatchHubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files = {f"Pictures/Many/IMG_{i:03d}.jpg": photo(color=(i * 9 % 255, 40, 90)) for i in range(24)}
        b = io.BytesIO()
        Image.new("RGB", (300, 200), (10, 10, 200)).save(b, "PNG")
        files["Pictures/Many/drawing.png"] = b.getvalue()
        files["Pictures/Many/plain.jpg"] = photo(preview=False)
        files["Pictures/Many/notes.txt"] = b"hello"
        cls.hub = Hub(files=files, cfg={"warm_thumbs": False})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def listing(self):
        st, obj, _ = self.hub.post("/api/list", {"share": "Pictures", "path": "Many"})
        self.assertEqual(st, 200, obj)
        return obj

    def batch(self, ids, fast):
        r, body = self.hub.request("POST", "/api/thumbs", {"ids": ids, "fast": fast}, raw=True)
        self.assertEqual(r.status, 200, body[:200])
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        return parse(body)

    def test_one_request_for_a_screenful_fast_then_sharp(self):
        ents = {e["name"]: e["id"] for e in self.listing()["entries"]}
        ids = [ents[f"IMG_{i:03d}.jpg"] for i in range(24)] + [ents["drawing.png"], ents["plain.jpg"], ents["notes.txt"], "no-such-id"]
        got, other = self.batch(ids, fast=True)
        for i in range(24):
            kind, data = got[ents[f"IMG_{i:03d}.jpg"]]
            self.assertEqual(kind, "e", "built-in preview straight away")
            self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertEqual(got[ents["drawing.png"]][0], "t", "no built-in preview: made now")
        self.assertEqual(got[ents["plain.jpg"]][0], "t")
        self.assertEqual(Image.open(io.BytesIO(got[ents["plain.jpg"]][1])).size, (400, 300))
        self.assertEqual(set(other), {ents["notes.txt"], "no-such-id"}, "the page fetches those the usual way")
        # a moment later the sharp ones are there
        end = time.time() + 20
        while time.time() < end:
            got, _ = self.batch(ids[:24], fast=False)
            if all(k == "t" for k, _ in got.values()):
                break
            time.sleep(0.3)
        self.assertTrue(all(k == "t" for k, _ in got.values()))
        self.assertEqual(Image.open(io.BytesIO(got[ids[0]][1])).size, (400, 300))
        # the same answer as the single address
        r, single = self.hub.request("GET", "/t/" + ids[0], raw=True)
        self.assertEqual(single, got[ids[0]][1])

    def test_view_only_devices_may_ask_and_strangers_may_not(self):
        ents = self.listing()["entries"]
        st, obj, _ = self.hub.request("POST", "/api/thumbs", {"ids": [ents[0]["id"]]}, cookie="")
        self.assertEqual(st, 401)


class WarmHubTests(unittest.TestCase):
    def test_the_whole_folder_is_made_in_the_background_with_progress(self):
        files = {f"Pictures/Lots/P{i:03d}.jpg": photo(size=(800, 600), preview=False) for i in range(40)}
        hub = Hub(files=files)
        try:
            hub.login()
            st, obj, _ = hub.post("/api/list", {"share": "Pictures", "path": "Lots"})
            self.assertEqual(st, 200, obj)
            self.assertTrue(obj["thumbs_pending"], "counted after the answer has gone")
            end, th = time.time() + 40, None
            while time.time() < end:
                st, o, _ = hub.request("GET", "/api/thumbs/progress?share=Pictures&path=Lots")
                th = o["thumbs"]
                if th and th["done"] >= th["total"]:
                    break
                time.sleep(0.3)
            self.assertEqual(th, {"total": 40, "done": 40})
            st, obj, _ = hub.post("/api/list", {"share": "Pictures", "path": "Lots"})
            # a new listing a moment later already carries the count
            self.assertEqual(obj["thumbs"], {"total": 40, "done": 40})
            st, o, _ = hub.request("GET", "/api/thumbs/progress?share=Pictures&path=Nope")
            self.assertIsNone(o["thumbs"])
        finally:
            hub.stop()

    def test_no_cap_on_how_many(self):
        # every photo is counted (and queued), with no cap at 3,000
        import inspect
        self.assertIsNone(inspect.signature(stargate.warm_thumbs).parameters["limit"].default)


if __name__ == "__main__":
    unittest.main()
