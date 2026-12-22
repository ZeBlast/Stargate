"""Storage page: Stargate's own folders, 90 days of free space, offload
reports and integrity results."""
import json
import os
import unittest

from hubtest import Hub


class StoragePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/a.txt": "a"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_working_folders_history_and_reports(self):
        h = self.hub
        st, obj, _ = h.request("GET", "/api/storage")
        self.assertEqual(st, 200, obj)
        keys = {w["key"]: w for w in obj["working"]}
        self.assertEqual(set(keys), {"landing", "thumbs", "view", "search", "trash", "secrets"})
        self.assertGreater(keys["secrets"]["bytes"], 0)
        hub = next(d for d in obj["devices"] if d["dev"] == "hub")
        self.assertTrue(hub["history"])
        pts = next(iter(hub["history"].values()))
        self.assertEqual(len(pts[-1]), 3)  # [day, free, total]
        self.assertIn("problems", obj["scrub"])
        self.assertIsInstance(obj["offload_reports"], list)
        with open(os.path.join(h.home, ".secrets", "storage-history.json")) as f:
            self.assertIn("hub", json.load(f))

    def test_history_keeps_90_days(self):
        import sys
        import tempfile
        from hubtest import APP
        sys.path.insert(0, APP)
        import stargate_storage

        def wj(path, data, private=False):
            with open(path, "w") as f:
                json.dump(data, f)
        hist = stargate_storage.History(os.path.join(tempfile.mkdtemp(), "h.json"), wj)
        for i in range(120):
            hist.add("hub", [{"id": "/", "free": i, "total": 200}], day=f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}")
        pts = hist.get("hub")["/"]
        self.assertEqual(len(pts), 90)
        self.assertEqual(pts[-1][1], 119)
        hist.add("hub", [{"id": "/", "free": 5, "total": 200}], day=pts[-1][0])  # same day: replaced, not added
        self.assertEqual(len(hist.get("hub")["/"]), 90)


if __name__ == "__main__":
    unittest.main()
