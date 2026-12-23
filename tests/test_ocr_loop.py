"""Text in photos' reading pass, with made-up hooks in place of the hub and
the worker's fake engine: it reads only while nobody is at the PC, a pass
always ends (a missing drive or an offline computer is set aside until the
next one), a computer whose Stargate can't send a big enough copy is named
and skipped, and a file it can't open is read once, as having no words."""
import io
import os
import sys
import tempfile
import threading
import types
import unittest

from hubtest import APP, wait_for

sys.path.insert(0, APP)

import stargate_ocr  # noqa: E402

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


def png(rgb):
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), rgb).save(buf, "PNG")
    return buf.getvalue()


RED, GREEN, BLUE = (220, 20, 20), (20, 200, 20), (20, 20, 220)
CHOKE = (250, 0, 250)  # the fake engine fails on this one, as a real model can on an odd picture


@unittest.skipIf(Image is None, "needs Pillow")
class Pass(unittest.TestCase):
    def setUp(self):
        self.env = os.environ.get("STARGATE_OCR_FAKE")
        os.environ["STARGATE_OCR_FAKE"] = "1"
        self.home = tempfile.mkdtemp(prefix="ocr-loop-")
        self.rows, self.saved, self.idle = [], {}, float("inf")
        self.states = {}
        self.o = None

    def tearDown(self):
        if self.o:
            self.o.stop()
        if self.env is None:
            os.environ.pop("STARGATE_OCR_FAKE", None)
        else:
            os.environ["STARGATE_OCR_FAKE"] = self.env

    def row(self, dev, share, path, data):
        self.rows.append({"id": len(self.rows) + 1, "dev": dev, "share": share, "path": path, "size": 1, "mtime": 1,
                          "ext": path.rsplit(".", 1)[-1], "data": data})

    def hooks(self):
        lock = threading.Lock()

        def todo(limit, skip):
            with lock:
                return [r for r in self.rows if r["id"] not in self.saved and r["dev"] not in skip
                        and (r["dev"], r["share"]) not in skip][:limit]

        def save(r, text):
            with lock:
                self.saved[r["id"]] = text

        def remote(r):
            if r["data"] == "old":
                raise ValueError("old")
            if r["data"] == "gone":
                raise OSError("went away")
            if r["data"] == "slow":
                raise TimeoutError("the link didn't answer in time")
            return r["data"]

        def hub_image(r):
            if r["data"] == "locked":
                raise PermissionError("another program has it open")
            return r["data"]
        return types.SimpleNamespace(
            todo=todo, save=save, counts=lambda: (len(self.saved), len(self.rows)),
            hub_image=hub_image, hub_pdf=lambda r: None, remote_image=remote,
            link_state=lambda d: self.states.get(d, "ok"), link_name=lambda d: d.title(),
            busy=lambda: False, idle_seconds=lambda: self.idle, submit=lambda fn: fn())

    def start(self):
        self.o = stargate_ocr.Ocr(self.home, {"ocr_poll_seconds": 0.2, "ocr_idle_seconds": 60}, self.hooks())
        self.o.start()
        self.assertTrue(wait_for(lambda: self.o.state in ("ready", "error"), timeout=30), self.o.status())
        self.assertEqual(self.o.state, "ready", self.o.status())

    def text(self, path):
        return next((self.saved[r["id"]] for r in self.rows if r["path"] == path and r["id"] in self.saved), None)

    def test_reads_photos_and_says_how_far_it_got(self):
        self.row("hub", "P", "receipt.png", png(RED))
        self.row("hub", "P", "sky.png", png(BLUE))
        self.start()
        self.assertTrue(wait_for(lambda: len(self.saved) == 2, timeout=30))
        self.assertEqual(self.text("receipt.png"), "CORNER HARDWARE\nTOTAL 25.15")
        self.assertEqual(self.text("sky.png"), "")
        self.assertTrue(wait_for(lambda: self.o.status()["message"].startswith("2 of 2"), timeout=10), self.o.status())

    def test_not_while_someone_is_at_the_pc(self):
        self.idle = 5
        self.row("hub", "P", "receipt.png", png(RED))
        self.start()
        self.assertTrue(wait_for(lambda: "away from the PC" in self.o.status()["message"], timeout=10), self.o.status())
        self.assertEqual(self.saved, {})
        self.idle = float("inf")
        self.assertTrue(wait_for(lambda: len(self.saved) == 1, timeout=10))

    def test_a_missing_drive_or_computer_doesnt_hold_up_the_rest(self):
        for i in range(40):
            self.row("hub", "Unplugged", f"u{i}.png", None)       # its drive isn't there just now
        for i in range(10):
            self.row("away", "L", f"a{i}.png", "gone")            # its computer went away mid-pass
        self.row("old", "L", "o.png", "old")                      # can only make 512 px copies
        self.row("off", "L", "f.png", png(RED))
        self.states["off"] = "offline"
        self.row("hub", "P", "late.png", png(GREEN))
        self.row("lap", "L", "lap.png", png(RED))
        self.start()
        self.assertTrue(wait_for(lambda: self.text("late.png") and self.text("lap.png"), timeout=30), self.saved)
        self.assertEqual(set(self.saved), {r["id"] for r in self.rows if r["path"] in ("late.png", "lap.png")})
        st = self.o.status()
        self.assertTrue(wait_for(lambda: self.o.status()["waiting"] == ["Old"], timeout=10), st)
        self.assertIn("Off", self.o.status()["offline"])

    def test_a_file_it_cant_open_is_read_once_with_no_words(self):
        self.row("hub", "P", "broken.png", b"not a picture")
        self.row("lap", "L", "broken.jpg", b"not a picture either")
        self.start()
        self.assertTrue(wait_for(lambda: len(self.saved) == 2, timeout=30))
        self.assertEqual(set(self.saved.values()), {""})

    def test_a_picture_the_engine_chokes_on_doesnt_stop_reading(self):
        self.row("hub", "P", "odd.png", png(CHOKE))
        self.row("hub", "P", "receipt.png", png(RED))
        self.start()
        self.assertTrue(wait_for(lambda: len(self.saved) == 2, timeout=30), (self.saved, self.o.status()))
        self.assertEqual(self.text("odd.png"), "")
        self.assertEqual(self.o.state, "ready", self.o.status())

    def test_a_slow_computer_is_set_aside_not_the_whole_pass(self):
        self.row("lap", "L", "slow.png", "slow")
        self.row("lap", "L", "next.png", png(RED))
        self.row("hub", "P", "receipt.png", png(RED))
        self.start()
        self.assertTrue(wait_for(lambda: self.text("receipt.png"), timeout=30), (self.saved, self.o.status()))
        self.assertIsNone(self.text("slow.png"), "not marked read: tried again next pass")
        self.assertEqual(self.o.state, "ready", self.o.status())

    def test_a_locked_file_on_the_hub_is_tried_again_later(self):
        self.row("hub", "Busy", "locked.png", "locked")
        self.row("hub", "P", "receipt.png", png(RED))
        self.start()
        self.assertTrue(wait_for(lambda: self.text("receipt.png"), timeout=30), (self.saved, self.o.status()))
        self.assertIsNone(self.text("locked.png"), "a file that couldn't be opened just now isn't marked read")

    def test_an_unlinked_computer_isnt_shown_as_offline(self):
        self.row("old-laptop", "L", "x.png", png(RED))
        self.states["old-laptop"] = "gone"
        self.row("hub", "P", "receipt.png", png(RED))
        self.start()
        self.assertTrue(wait_for(lambda: self.text("receipt.png"), timeout=30))
        self.assertTrue(wait_for(lambda: self.o.status().get("offline") is not None, timeout=10))
        self.assertNotIn("Old-Laptop", self.o.status()["offline"])

    def test_turning_off_removes_the_folder(self):
        self.start()
        os.makedirs(os.path.join(stargate_ocr.models_dir(self.home)), exist_ok=True)
        self.o.remove_all()
        self.assertFalse(os.path.exists(stargate_ocr.ocr_dir(self.home)))
        self.assertEqual(self.o.state, "off")
        self.o = None


if __name__ == "__main__":
    unittest.main()


class TurningOff(unittest.TestCase):
    """The words go only once the reader has stopped, so none come back."""

    def test_words_are_cleared_after_the_reader_has_stopped(self):
        from unittest import mock
        import stargate
        calls = []

        class Index:
            def set_ocr(self, *a):
                calls.append("save")

            def clear_ocr(self):
                calls.append("clear")
        hooks = stargate.ocr_hooks()

        class Reader:
            def remove_all(self):
                hooks.save({"id": 1, "size": 1, "mtime": 1}, "words")  # a batch still finishing
                calls.append("stopped")
        home = tempfile.mkdtemp(prefix="ocr-off-")
        with mock.patch.object(stargate, "SEARCH", Index()), mock.patch.object(stargate, "OCR", Reader()), \
                mock.patch.object(stargate, "DATA_DIR", home):
            stargate.stop_ocr()
            stargate.OCR_LAST.join(10)
        self.assertEqual(calls, ["stopped", "clear"])
