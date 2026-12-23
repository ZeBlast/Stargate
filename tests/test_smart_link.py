"""A linked computer answers the hub's "smallcopy" request with a
512 px, JPEG quality 95 copy of a photo, made in memory: nothing is kept
there. Smart search's model looks at it. The VM's Published folder answers
it too."""
import io
import os
import shutil
import sys
import tempfile
import unittest

from hubtest import APP

sys.path.insert(0, APP)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


@unittest.skipIf(Image is None, "needs Pillow")
class SmallCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import stargate
        import stargate_link
        cls.sg, cls.link = stargate, stargate_link
        cls.dir = tempfile.mkdtemp(prefix="smallcopy-")
        im = Image.new("RGB", (3000, 2000), (200, 30, 30))
        exif = Image.Exif()
        exif[0x0112] = 6  # taken sideways: the copy comes out upright
        im.save(os.path.join(cls.dir, "big.jpg"), "JPEG", quality=90, exif=exif)
        with open(os.path.join(cls.dir, "notes.txt"), "w") as f:
            f.write("not a photo")
        cls.old = stargate.CFG
        stargate.CFG = {**(stargate.CFG or {}), "_shares": {"P": cls.dir}}
        # No drive monitor: a disk it noticed (a CI runner's D:) would rebuild
        # the shared folders from the settings and drop this test's "P".
        ns = stargate.link_namespace(drives=False)
        cls.agent = stargate_link.LinkAgent.__new__(stargate_link.LinkAgent)
        cls.agent.h, cls.agent.profile = ns, None

    @classmethod
    def tearDownClass(cls):
        cls.sg.CFG = cls.old
        shutil.rmtree(cls.dir, ignore_errors=True)

    def files(self):
        return sorted(os.listdir(self.dir))

    def test_laptop_answers_smallcopy_512_q95(self):
        self.assertIn("smallcopy", self.link.LINK_OPS)
        self.assertIn("smallcopy", self.link.BACKGROUND_OPS)
        meta, body = self.agent.op_smallcopy({"share": "P", "path": "big.jpg"})
        self.assertEqual(meta["status"], 200)
        self.assertEqual(meta["ctype"], "image/jpeg")
        self.assertEqual(meta["size"], len(body))
        im = Image.open(io.BytesIO(body))
        self.assertEqual(im.format, "JPEG")
        self.assertEqual(im.size, (341, 512))  # upright, longest side 512
        self.assertLess(len(body), 200_000)

    def test_smallcopy_keeps_nothing_on_laptop(self):
        before = self.files()
        cache = self.sg.viewcache().sizes()
        self.agent.op_smallcopy({"share": "P", "path": "big.jpg"})
        self.assertEqual(self.files(), before)
        self.assertEqual(self.sg.viewcache().sizes(), cache)

    def test_smallcopy_of_text_file_is_refused(self):
        meta, body = self.agent.op_smallcopy({"share": "P", "path": "notes.txt"})
        self.assertEqual(meta["status"], 415)
        with self.assertRaises(FileNotFoundError):
            self.agent.op_smallcopy({"share": "P", "path": "gone.jpg"})

    def test_vm_published_folder_may_answer_it(self):
        import stargate_remote
        self.assertIn("smallcopy", stargate_remote.READ_OPS)


if __name__ == "__main__":
    unittest.main()
