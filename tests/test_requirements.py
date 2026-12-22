"""requirements.txt must cover every system, not just the one it was made on.
(Offline. tools/check_lock.py does the full check against PyPI.)"""
import os
import sys
import unittest

from hubtest import APP

sys.path.insert(0, os.path.join(APP, "tools"))
import check_lock  # noqa: E402


class LockCoversEverySystem(unittest.TestCase):
    def setUp(self):
        self.pins = check_lock.parse_lock(os.path.join(APP, "requirements.txt"))

    def test_windows_only_colorama_is_pinned_for_windows_only(self):
        """qrcode needs colorama on Windows; without it pip's --require-hashes
        install stops on Windows."""
        ver, marker, hashes = self.pins["colorama"]
        self.assertEqual(ver, "0.4.6")
        env = {"sys_platform": "win32"}
        self.assertTrue(marker.evaluate(env))
        self.assertFalse(marker.evaluate({"sys_platform": "linux"}))
        self.assertFalse(marker.evaluate({"sys_platform": "darwin"}))
        self.assertEqual(len(hashes), 2)

    def test_every_line_is_pinned_and_hashed(self):
        for name, (ver, marker, hashes) in self.pins.items():
            self.assertTrue(ver and hashes, name)

    def test_top_level_packages_are_all_pinned(self):
        for req in check_lock.top_level(os.path.join(APP, "requirements.in")):
            name = check_lock.canonicalize_name(req.name)
            self.assertIn(name, self.pins)
            self.assertTrue(req.specifier.contains(self.pins[name][0]))


if __name__ == "__main__":
    unittest.main()
