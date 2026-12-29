"""On Windows a file can't be renamed while a program has it open. The hub
itself opens photos for a moment (fingerprints, thumbnails, smart search),
so a rename that lands then waits for it instead of failing."""
import os
import sys
import tempfile
import threading
import unittest

import hubtest  # noqa: F401  (puts the app on the path)
import stargate


@unittest.skipUnless(sys.platform == "win32", "only Windows refuses to rename an open file")
class RenameWhileOpen(unittest.TestCase):
    def test_waits_for_a_short_read(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src, dst = os.path.join(tmp.name, "a.jpg"), os.path.join(tmp.name, "best.jpg")
        with open(src, "wb") as f:
            f.write(b"photo")
        held = open(src, "rb")  # someone reading it, for half a second
        threading.Timer(0.5, held.close).start()
        stargate.rename_file(src, dst)
        self.assertTrue(os.path.exists(dst))
        self.assertFalse(os.path.exists(src))

    def test_gives_up_on_a_file_kept_open(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src, dst = os.path.join(tmp.name, "a.jpg"), os.path.join(tmp.name, "best.jpg")
        with open(src, "wb") as f:
            f.write(b"photo")
        held = open(src, "rb")
        self.addCleanup(held.close)
        with self.assertRaises(PermissionError):
            stargate.rename_file(src, dst, wait=0.3)


if __name__ == "__main__":
    unittest.main()
