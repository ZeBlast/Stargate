"""The hub notices state.json changed by another program (a CLI command, a
test) even when the change lands within the same tick of the file system's
clock as the hub's own last save: its size and file number count too."""
import json
import os
import shutil
import sys
import tempfile
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate  # noqa: E402


class Reload(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="state-reload-")
        self.old = stargate.STATE_PATH, stargate.SECRETS_DIR
        stargate.SECRETS_DIR = self.dir
        stargate.STATE_PATH = os.path.join(self.dir, "state.json")
        self.st = stargate.State()
        self.st.data["pairing"] = {"abc": {"until": 1}}
        self.st.save()

    def tearDown(self):
        stargate.STATE_PATH, stargate.SECRETS_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_same_time(self, data, swap):
        st = os.stat(stargate.STATE_PATH)
        if swap:   # written whole, then swapped in, as the hub and the tests do
            tmp = stargate.STATE_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
            os.replace(tmp, stargate.STATE_PATH)
        else:      # written in place
            with open(stargate.STATE_PATH, "w") as f:
                json.dump(data, f)
            os.utime(stargate.STATE_PATH, ns=(st.st_atime_ns, st.st_mtime_ns))

    def test_a_change_in_place_within_the_same_tick_is_read(self):
        self.write_same_time({**self.st.data, "pairing": {}, "devices": {"x": {"name": "Old phone"}}}, swap=False)
        self.st.reload()
        self.assertEqual(self.st.data["pairing"], {})

    def test_a_swapped_in_file_within_the_same_tick_is_read(self):
        self.write_same_time({**self.st.data, "pairing": {"xyz": {"until": 2}}}, swap=True)
        self.st.reload()
        self.assertIn("xyz", self.st.data["pairing"])

    def test_nothing_changed_nothing_read(self):
        self.st.data["pairing"]["only-in-memory"] = {}
        self.st.reload()
        self.assertIn("only-in-memory", self.st.data["pairing"])


if __name__ == "__main__":
    unittest.main()
