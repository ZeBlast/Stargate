"""The hub picks up changes other programs make to config.json (the Stargate
app edits folders and limits), but never lets its own earlier save undo a
change it has just made in memory."""
import json
import os
import tempfile
import unittest
from unittest import mock

import hubtest  # noqa: F401  (puts the app on the path)
import stargate


class ConfigWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "config.json")
        cfg = {"name": "Hub", "shares": {"Pictures": tmp.name}, "limits": []}
        for p in (mock.patch.object(stargate, "CONFIG_PATH", self.path),
                  mock.patch.object(stargate, "CFG", cfg),
                  mock.patch.object(stargate, "SEARCH", None),
                  mock.patch.dict(stargate._CFG_SAVED, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        stargate.save_cfg()

    def test_own_save_does_not_undo_a_newer_change(self):
        limit = {"share": "Pictures", "path": "Small", "bytes": 1 << 20}
        stargate.CFG["limits"] = [limit]  # changed, not saved yet
        stargate.reload_config()
        self.assertEqual(stargate.CFG["limits"], [limit])

    def test_someone_elses_edit_is_picked_up(self):
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        data["limits"] = [{"share": "Pictures", "path": "", "bytes": 5 << 20}]
        data["name"] = "Renamed"
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        stargate.reload_config()
        self.assertEqual(stargate.CFG["limits"], data["limits"])
        self.assertEqual(stargate.CFG["name"], "Renamed")
        self.assertIn("Pictures", stargate.CFG["_shares"])

    def test_after_picking_up_an_edit_a_newer_change_stays(self):
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        data["name"] = "Renamed"
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        stargate.reload_config()
        stargate.CFG["name"] = "Mine"
        stargate.reload_config()
        self.assertEqual(stargate.CFG["name"], "Mine")


if __name__ == "__main__":
    unittest.main()
