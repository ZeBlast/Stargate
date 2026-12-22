"""A browser's device name is "Windows PC · Chrome", with a real middle dot,
and names saved with a garbled one ("Â·") are put right when the hub reads them."""
import json
import os
import sys
import tempfile
import unittest

from hubtest import APP

sys.path.insert(0, APP)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


class DeviceNameTests(unittest.TestCase):
    def test_browser_name_uses_a_middle_dot(self):
        import stargate
        self.assertEqual(stargate.device_name(UA), "Windows PC · Chrome")

    def test_a_garbled_dot_in_a_saved_name_is_repaired(self):
        import stargate
        d = tempfile.mkdtemp()
        path = os.path.join(d, "state.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"pin_hash": None, "devices": {"ab": {"name": "Windows PC Â· Chrome"}}, "pairing": {}}, f)
        old = stargate.STATE_PATH
        stargate.STATE_PATH = path
        try:
            st = stargate.State()
        finally:
            stargate.STATE_PATH = old
        self.assertEqual(st.data["devices"]["ab"]["name"], "Windows PC · Chrome")


if __name__ == "__main__":
    unittest.main()
