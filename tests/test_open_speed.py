"""Opening folders full of photos and videos. Smaller listings
(compact, gzipped), video posters made by the owner's browser and kept on
the hub, and who may send one."""
import gzip
import io
import json
import sys
import unittest

import hubtest
from hubtest import Hub
from test_live import cookie_of
from test_thumbs_batch import parse, photo

sys.path.insert(0, hubtest.APP)
from PIL import Image  # noqa: E402


def jpeg(size=(640, 360), color=(10, 120, 200), fmt="JPEG"):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, fmt)
    return b.getvalue()


class OpenSpeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        files = {f"Pictures/Mix/IMG_{i:04d}.jpg": b"x" * 10 for i in range(400)}
        files.update({f"Pictures/Mix/VID_{i:02d}.mp4": b"not really a video" for i in range(3)})
        files["Pictures/Mix/real.jpg"] = photo()
        cls.hub = Hub(files=files, cfg={"warm_thumbs": False})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def ids(self):
        st, obj, _ = self.hub.post("/api/list", {"share": "Pictures", "path": "Mix"})
        return {e["name"]: e["id"] for e in obj["entries"]}

    def test_big_listings_are_gzipped_when_the_browser_takes_it(self):
        r, raw = self.hub.request("POST", "/api/list", {"share": "Pictures", "path": "Mix"}, raw=True,
                                  headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.getheader("Content-Encoding"), "gzip")
        obj = json.loads(gzip.decompress(raw))
        self.assertEqual(len(obj["entries"]), 404)
        r2, plain = self.hub.request("POST", "/api/list", {"share": "Pictures", "path": "Mix"}, raw=True)
        self.assertIsNone(r2.getheader("Content-Encoding"))
        self.assertNotIn(b'", "', plain, "compact JSON")
        self.assertLess(len(raw), len(plain) / 3)
        # small answers stay as they are
        r3, _ = self.hub.request("POST", "/api/list", {"share": "Pictures", "path": ""}, raw=True,
                                 headers={"Accept-Encoding": "gzip"})
        self.assertIsNone(r3.getheader("Content-Encoding"))

    def poster(self, vid, data, cookie=None):
        return self.hub.request("PUT", "/api/thumbs/poster", data, cookie=cookie,
                                headers={"X-Id": vid, "Content-Type": "image/jpeg"})

    def test_a_video_poster_made_by_the_browser_is_kept_for_every_device(self):
        ids = self.ids()
        vid = ids["VID_00.mp4"]
        r, body = self.hub.request("POST", "/api/thumbs", {"ids": [vid, ids["VID_01.mp4"]], "fast": True}, raw=True)
        got, other = parse(body)
        self.assertEqual(got, {})
        self.assertEqual(other, [])
        self.assertEqual(json.loads(body[4:4 + int.from_bytes(body[:4], "big")])["nopic"], [vid, ids["VID_01.mp4"]])
        st, obj, _ = self.poster(vid, jpeg(size=(1280, 720)))
        self.assertEqual(st, 200, obj)
        r, body = self.hub.request("POST", "/api/thumbs", {"ids": [vid]}, raw=True)
        got, _ = parse(body)
        kind, data = got[vid]
        self.assertEqual(kind, "t")
        im = Image.open(io.BytesIO(data))
        self.assertEqual((im.format, im.size), ("JPEG", (400, 225)), "saved again, at most 400 px")

    def test_posters_must_be_small_jpegs_of_videos(self):
        ids = self.ids()
        st, obj, _ = self.poster(ids["VID_02.mp4"], jpeg(fmt="PNG"))
        self.assertEqual(st, 400, obj)
        st, obj, _ = self.poster(ids["VID_02.mp4"], b"\xff\xd8 not a jpeg")
        self.assertEqual(st, 400, obj)
        st, obj, _ = self.poster(ids["real.jpg"], jpeg())
        self.assertEqual(st, 400, ("only for videos", obj))
        st, obj, _ = self.poster(ids["VID_02.mp4"], b"x" * 500_000)
        self.assertEqual(st, 413, obj)

    def test_view_only_devices_cannot_send_posters(self):
        h = self.hub
        st, obj, _ = h.post("/api/stepup", {"pin": hubtest.PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "view"})
        st, obj, r = h.post("/api/pair/redeem", {"token": obj["url"].rsplit("/", 1)[1]}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        viewer = cookie_of(r)
        st, obj, _ = self.poster(self.ids()["VID_02.mp4"], jpeg(), cookie=viewer)
        self.assertEqual(st, 403, obj)


if __name__ == "__main__":
    unittest.main()
