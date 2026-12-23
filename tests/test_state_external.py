"""state.json can be changed by a command run while the hub is up
(--revoke, --pair): the hub's own bookkeeping must not write that change away."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import hubtest  # noqa: F401  (puts the app on the path)
import stargate


class CertUsedAfterRevoke(unittest.TestCase):
    def test_revoked_device_stays_revoked(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "state.json")
        dev = {"name": "Phone", "certs": [{"fp": "old", "exp": time.time() + 9999},
                                          {"fp": "new", "exp": time.time() + 9999}]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"pin_hash": None, "devices": {"d1": dev}, "pairing": {}}, f)
        with mock.patch.object(stargate, "STATE_PATH", path), \
                mock.patch.object(stargate, "SECRETS_DIR", tmp.name):
            st = stargate.State()
            # `python stargate.py --revoke all` from another window
            time.sleep(0.01)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"pin_hash": None, "devices": {}, "pairing": {}}, f)
            st.cert_used("device", "d1", "new")
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["devices"], {})


if __name__ == "__main__":
    unittest.main()
