"""Text in photos and scans: the worker, a child process that holds the models.

The line finding and line ordering are checked on made-up maps (they need
numpy); the process itself runs with its fake engine (STARGATE_OCR_FAKE=1),
whose words come from a picture's colour. The real models are checked when
STARGATE_OCR_MODELS points at a folder holding them (and numpy and
onnxruntime are installed): see tools/ocr_check.py."""
import os
import shutil
import sys
import tempfile
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate_ocr  # noqa: E402
import stargate_ocr_worker as W  # noqa: E402
import stargate_smart  # noqa: E402

try:
    import numpy
except ImportError:  # pragma: no cover
    numpy = None
try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    Image = None


@unittest.skipIf(numpy is None, "needs numpy")
class FindingLines(unittest.TestCase):
    def test_two_lines_two_boxes_in_reading_order(self):
        pred = numpy.zeros((100, 200), numpy.float32)
        pred[20:30, 10:150] = 0.9
        pred[60:70, 30:120] = 0.8
        boxes = W.boxes_from(numpy, pred, 400, 200)   # the picture is twice the map's size
        self.assertEqual(len(boxes), 2)
        tops = sorted(min(y for _, y in b) for b in boxes)
        self.assertLess(tops[0], 40)
        self.assertGreater(tops[1], 100)
        for b in boxes:
            xs = [x for x, _ in b]
            self.assertGreaterEqual(min(xs), 0)
            self.assertLessEqual(max(xs), 400)

    def test_faint_specks_are_not_lines(self):
        pred = numpy.zeros((64, 64), numpy.float32)
        pred[10:12, 10:12] = 0.9          # too small
        pred[30:40, 5:60] = 0.35          # above the pixel threshold, below the box threshold
        self.assertEqual(W.boxes_from(numpy, pred, 64, 64), [])

    def test_a_slanted_line_gets_a_slanted_box(self):
        pred = numpy.zeros((200, 400), numpy.float32)
        for x in range(40, 360):          # a band rising 1 pixel in 8
            y = 120 - (x - 40) // 8
            pred[y - 6:y + 6, x] = 0.9
        (b,) = W.boxes_from(numpy, pred, 400, 200)
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = b
        self.assertLess(y3, y0 - 20, "the top right corner is higher than the top left")
        self.assertLess(abs((y1 - y0) - (y2 - y3)), 3, "the same height at both ends")
        self.assertLess(y1 - y0, 40, "tight around the band, not the whole slope")

    def test_shapes_touching_only_at_a_corner_are_two(self):
        mask = numpy.zeros((10, 10), bool)
        mask[0:3, 0:3] = True
        mask[3:6, 3:6] = True
        self.assertEqual(len(W.regions(numpy, mask, mask.astype(numpy.float32))), 2)

    def test_sizes_for_the_model(self):
        self.assertEqual(W.det_size(1280, 800), (1280, 800))
        self.assertEqual(W.det_size(1000, 500), (1472, 736))      # short side brought up to 736
        w, h = W.det_size(4000, 3000)
        self.assertLessEqual(max(w, h), W.DET_MAX)
        self.assertEqual((w % 32, h % 32), (0, 0))


class Lines(unittest.TestCase):
    def test_words_on_one_row_join_left_to_right(self):
        def box(x0, y0, x1, y1):
            return [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
        items = [(box(200, 12, 300, 30), "world"), (box(10, 100, 120, 120), "second"),
                 (box(10, 10, 150, 32), "hello")]
        self.assertEqual(W.lines_of(items), ["hello world", "second"])


@unittest.skipIf(Image is None, "needs Pillow")
class Process(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ocr-worker-")
        self.c = None

    def tearDown(self):
        if self.c:
            self.c.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def client(self, env=None, idle=600):
        self.c = stargate_ocr.OcrClient(None, self.dir, idle=idle, env={"STARGATE_OCR_FAKE": "1", **(env or {})})
        return self.c

    def test_hello_and_reading(self):
        c = self.client()
        self.assertEqual(c.hello()["engine"], "fake")
        self.assertEqual(c.read(*stargate_ocr.pixels(Image.new("RGB", (300, 200), (220, 20, 20)))),
                         "CORNER HARDWARE\nTOTAL 25.15")
        self.assertEqual(c.read(*stargate_ocr.pixels(Image.new("RGB", (50, 50), (0, 0, 255)))), "")

    def test_a_wrong_size_is_refused_and_the_worker_carries_on(self):
        c = self.client()
        with self.assertRaises(stargate_smart.EngineError):
            c.read(10, 10, b"\0" * 7)
        with self.assertRaises(stargate_smart.EngineError):
            c.read(W.MAX_SIDE + 1, 1, b"\0" * ((W.MAX_SIDE + 1) * 3))
        self.assertEqual(c.read(*stargate_ocr.pixels(Image.new("RGB", (40, 40), (20, 200, 20)))), "Flight QX7R2P\nGate B42")

    def test_a_crash_is_tried_once_more_then_reported(self):
        c = self.client(env={"STARGATE_OCR_FAKE_CRASH": "read"})
        with self.assertRaises(stargate_smart.WorkerDied) as e:
            c.read(*stargate_ocr.pixels(Image.new("RGB", (40, 40), (20, 200, 20))))
        self.assertIn("text reading", str(e.exception))

    def test_biggest_picture_fits_one_frame(self):
        c = self.client()
        w, h, data = stargate_ocr.pixels(Image.new("RGB", (5000, 5000), (128, 128, 128)))
        self.assertEqual((w, h), (W.MAX_SIDE, W.MAX_SIDE))
        self.assertEqual(c.read(w, h, data), "LEASE AGREEMENT\n456 Oak Avenue")

    def test_missing_models_are_reported_on_hello(self):
        c = stargate_ocr.OcrClient(None, self.dir, env={"STARGATE_OCR_FAKE": "0"},
                                   site=os.path.join(self.dir, "no-such-site"))
        self.c = c
        with self.assertRaises(stargate_smart.EngineError):
            c.hello()


@unittest.skipIf(Image is None, "needs Pillow")
class Pictures(unittest.TestCase):
    def test_upright_white_behind_see_through_parts_and_at_most_2048(self):
        im = Image.new("RGBA", (3000, 1000), (0, 0, 0, 0))
        w, h, data = stargate_ocr.pixels(im)
        self.assertEqual((w, h), (2048, 683))
        self.assertEqual(data[:3], b"\xff\xff\xff")

    def test_scanned_pages_only(self):
        import io
        d = tempfile.mkdtemp(prefix="ocr-pdf-")
        try:
            scan = os.path.join(d, "scan.pdf")
            Image.new("L", (850, 1100), 128).save(scan, resolution=100)
            pages = stargate_ocr.scanned_pages(scan)
            self.assertEqual(len(pages), 1)
            self.assertEqual(pages[0].size, (850, 1100))
            # a page with its own text is left to Search inside documents
            try:
                import pypdf  # noqa: F401
                from pypdf import PdfWriter
            except ImportError:  # pragma: no cover
                return
            w = PdfWriter()
            w.add_blank_page(612, 792)
            buf = io.BytesIO()
            w.write(buf)
            blank = os.path.join(d, "blank.pdf")
            with open(blank, "wb") as f:
                f.write(buf.getvalue())
            self.assertEqual(stargate_ocr.scanned_pages(blank), [])
        finally:
            shutil.rmtree(d, ignore_errors=True)


MODELS = os.environ.get("STARGATE_OCR_MODELS")


@unittest.skipUnless(MODELS and numpy is not None and Image is not None, "needs STARGATE_OCR_MODELS, numpy and Pillow")
class RealModels(unittest.TestCase):
    """The real PP-OCRv4 models on pictures drawn here (run by hand)."""
    @classmethod
    def setUpClass(cls):
        try:
            import onnxruntime  # noqa: F401
        except ImportError:  # pragma: no cover
            raise unittest.SkipTest("needs onnxruntime")
        cls.e = W.OnnxOcr(MODELS)

    def font(self, size):
        for p in ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "C:/Windows/Fonts/arial.ttf",
                  "/System/Library/Fonts/Supplemental/Arial.ttf"):
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
        self.skipTest("no font to draw with")

    def test_reads_a_screenshot_line(self):
        im = Image.new("RGB", (1000, 200), "white")
        ImageDraw.Draw(im).text((30, 70), "Confirmation code QX7R2P", font=self.font(40), fill="black")
        self.assertIn("QX7R2P", " ".join(self.e.read(im)))

    def test_reads_tilted_and_upside_down_text(self):
        im = Image.new("RGB", (900, 260), "white")
        ImageDraw.Draw(im).text((40, 90), "Farmers market Saturday", font=self.font(54), fill="black")
        self.assertIn("market", " ".join(self.e.read(im.rotate(8, expand=True, fillcolor="white"))).lower())
        self.assertIn("market", " ".join(self.e.read(im.rotate(180))).lower())


if __name__ == "__main__":
    unittest.main()
