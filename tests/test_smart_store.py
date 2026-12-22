"""Smart search keeps one vector per photo (768 half-precision numbers)
in .secrets/smart.db, keyed by (dev, share, path, size, mtime): a changed
photo is a different photo. The hub only stores bytes; it never needs numpy."""
import os
import shutil
import struct
import sys
import tempfile
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate_smart  # noqa: E402


def vec(seed):
    return struct.pack("<768e", *[((seed * 31 + i) % 17 - 8) / 8 for i in range(768)])


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="smart-store-")
        self.path = os.path.join(self.dir, "smart.db")
        self.s = stargate_smart.SmartStore(self.path, "m1")

    def tearDown(self):
        self.s.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_put_then_find_by_key(self):
        k = ("hub", "Pictures", "a/b.jpg", 100, 5)
        ids = self.s.put([k], vec(1))
        self.assertEqual(self.s.id_of(*k), ids[0])
        self.assertEqual(self.s.count(), 1)

    def test_changed_size_or_mtime_is_a_different_photo(self):
        self.s.put([("hub", "P", "x.jpg", 100, 5)], vec(1))
        self.assertIsNone(self.s.id_of("hub", "P", "x.jpg", 100, 6))
        self.assertIsNone(self.s.id_of("hub", "P", "x.jpg", 101, 5))
        self.assertEqual(self.s.missing([("hub", "P", "x.jpg", 100, 5), ("hub", "P", "x.jpg", 100, 6)]),
                         [("hub", "P", "x.jpg", 100, 6)])

    def test_vectors_round_trip_half_precision(self):
        k1, k2 = ("hub", "P", "1.jpg", 1, 1), ("lap", "P", "2.jpg", 2, 2)
        i1, i2 = self.s.put([k1, k2], vec(1) + vec(2))
        import sqlite3
        db = sqlite3.connect(self.path)
        got = dict(db.execute("SELECT id, vec FROM vecs"))
        db.close()
        self.assertEqual(got[i1], vec(1))
        self.assertEqual(got[i2], vec(2))

    def test_other_model_rows_dropped_on_open(self):
        self.s.put([("hub", "P", "1.jpg", 1, 1)], vec(1))
        self.s.close()
        self.s = stargate_smart.SmartStore(self.path, "m2")
        self.assertEqual(self.s.count(), 0)
        self.assertIsNone(self.s.id_of("hub", "P", "1.jpg", 1, 1))

    def test_sweep_keeps_only_alive_keys(self):
        keep, gone = ("hub", "P", "1.jpg", 1, 1), ("hub", "P", "2.jpg", 2, 2)
        self.s.put([keep, gone], vec(1) + vec(2))
        self.assertEqual(self.s.sweep({keep}), 1)
        self.assertIsNotNone(self.s.id_of(*keep))
        self.assertIsNone(self.s.id_of(*gone))
        self.s.close()
        self.s = stargate_smart.SmartStore(self.path, "m1")
        self.assertEqual(self.s.count(), 1)

    def test_put_same_key_twice_replaces(self):
        k = ("hub", "P", "1.jpg", 1, 1)
        self.s.put([k], vec(1))
        (i,) = self.s.put([k], vec(2))
        self.assertEqual(self.s.count(), 1)
        self.assertEqual(self.s.id_of(*k), i)

    def test_wrong_vector_length_refused(self):
        with self.assertRaises(ValueError):
            self.s.put([("hub", "P", "1.jpg", 1, 1)], b"\0" * 100)


if __name__ == "__main__":
    unittest.main()
