"""Text in photos and scans on a running hub, with the worker's fake engine
(STARGATE_OCR_FAKE=1), whose words come from a picture's colour: the hub's
photos, a linked computer's photos (sent as a 2048 px copy) and the hub's
scanned PDFs (only while Search inside documents is on) become findable by
the words in them, Info shows the words, and turning it off forgets them all
and removes its downloads."""
import io
import os
import sys
import time
import unittest

from hubtest import APP, Hub, Laptop, wait_for

sys.path.insert(0, APP)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

FAKE = {"STARGATE_OCR_FAKE": "1"}
ON = {"ocr": True, "ocr_idle_seconds": 0, "ocr_poll_seconds": 1}
RED, GREEN, GREY = (220, 20, 20), (20, 200, 20), (128, 128, 128)


def picture(rgb, fmt="PNG", size=(640, 480)):
    buf = io.BytesIO()
    Image.new("RGB", size, rgb).save(buf, fmt)
    return buf.getvalue()


def scan(rgb=GREY):
    buf = io.BytesIO()
    Image.new("L", (850, 1100), rgb[0]).save(buf, "PDF", resolution=100)
    return buf.getvalue()


def names(hub, q):
    st, obj, _ = hub.post("/api/search", {"q": q})
    assert st == 200, obj
    return {e["name"] for e in obj["results"]}


def ocr_status(hub):
    return hub.request("GET", "/api/local/status")[1].get("ocr") or {}


@unittest.skipIf(Image is None, "needs Pillow")
class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg={**ON, "index_contents": True}, env=FAKE, files={
            "Pictures/receipt.png": picture(RED), "Pictures/Trips/sky.jpg": picture((20, 20, 220), "JPEG"),
            "Pictures/lease-scan.pdf": scan(), "Pictures/notes.txt": "nothing to read here"})
        cls.hub.login()
        cls.lap = None
        try:
            cls.lap = Laptop(cls.hub, shares={"Docs": True}, files={"Docs/boarding.jpg": picture(GREEN, "JPEG")})
        except Exception:
            cls.hub.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.lap:
            cls.lap.stop()
        cls.hub.stop()

    def test_a_hubs_photo_is_found_by_its_words(self):
        self.assertTrue(wait_for(lambda: "receipt.png" in names(self.hub, "hardware"), timeout=90), ocr_status(self.hub))
        st, obj, _ = self.hub.post("/api/search", {"q": "hardware"})
        hit = next(e for e in obj["results"] if e["name"] == "receipt.png")
        self.assertIn("HARDWARE", hit.get("snippet", ""), hit)
        st = ocr_status(self.hub)
        self.assertEqual(st.get("state"), "ready", st)
        self.assertIn("photos and scans read", st.get("message", ""))

    def test_a_linked_computers_photo_too(self):
        self.assertTrue(wait_for(lambda: "boarding.jpg" in names(self.hub, "QX7R2P"), timeout=90), ocr_status(self.hub))

    def test_a_scanned_pdf_too(self):
        self.assertTrue(wait_for(lambda: "lease-scan.pdf" in names(self.hub, "Oak Avenue"), timeout=90),
                        ocr_status(self.hub))

    def test_info_shows_the_words(self):
        self.assertTrue(wait_for(lambda: "receipt.png" in names(self.hub, "hardware"), timeout=90))
        st, obj, _ = self.hub.post("/api/search", {"q": "hardware"})
        hit = next(e for e in obj["results"] if e["name"] == "receipt.png")
        st, meta, _ = self.hub.post("/api/meta", {"id": hit["id"]})
        self.assertEqual(st, 200, meta)
        self.assertEqual(meta.get("text_in_photo"), "CORNER HARDWARE\nTOTAL 25.15")

    def test_storage_counts_it(self):
        st, obj, _ = self.hub.request("GET", "/api/storage")
        hub = next(d for d in obj["devices"] if d["me"])
        self.assertIn("ocr", hub)

    def test_zz_off_forgets_every_word_and_the_downloads(self):
        self.assertTrue(wait_for(lambda: "receipt.png" in names(self.hub, "hardware")
                                 and "lease-scan.pdf" in names(self.hub, "Oak Avenue"), timeout=90))
        os.makedirs(os.path.join(self.hub.home, ".cache", "ocr", "models"), exist_ok=True)
        st, obj, _ = self.hub.post("/api/local/settings", {"ocr": False})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["ocr"]["state"], "off")
        # the words go once the reader has stopped (a batch finishing can't put any back)
        self.assertTrue(wait_for(lambda: names(self.hub, "hardware") | names(self.hub, "QX7R2P")
                                 | names(self.hub, "Oak Avenue") == set(), timeout=30))
        self.assertTrue(wait_for(lambda: not os.path.exists(os.path.join(self.hub.home, ".cache", "ocr")), timeout=30))
        self.assertIn("receipt.png", names(self.hub, "receipt"), "names are still found")


@unittest.skipIf(Image is None, "needs Pillow")
class Limits(unittest.TestCase):
    def test_scans_wait_for_search_inside_documents(self):
        hub = Hub(cfg=ON, env=FAKE, files={"Pictures/receipt.png": picture(RED), "Pictures/lease-scan.pdf": scan()})
        try:
            hub.login()
            self.assertTrue(wait_for(lambda: "receipt.png" in names(hub, "hardware"), timeout=90), ocr_status(hub))
            time.sleep(3)
            self.assertEqual(names(hub, "Oak Avenue"), set())
            self.assertIn("1 of 1", ocr_status(hub).get("message", ""))
        finally:
            hub.stop()

    def test_off_by_default_then_turned_on(self):
        hub = Hub(env=FAKE, files={"Pictures/receipt.png": picture(RED)})
        try:
            hub.login()
            st = hub.request("GET", "/api/local/status")[1]
            self.assertEqual(st["ocr"], {"state": "off"})
            st, obj, _ = hub.post("/api/local/settings", {"ocr": True})
            self.assertEqual(st, 200, obj)
            self.assertTrue(wait_for(lambda: "receipt.png" in names(hub, "hardware"), timeout=90), ocr_status(hub))
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()
