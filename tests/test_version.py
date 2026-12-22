"""The hub says its version when pairing and connecting; mismatches warn."""
import sys
import unittest

from hubtest import APP, Hub, Laptop, wait_for

sys.path.insert(0, APP)


class VersionTests(unittest.TestCase):
    def test_versions(self):
        import stargate
        self.assertIsNone(stargate.version_mismatch(stargate.VERSION))
        self.assertIsNone(stargate.version_mismatch(stargate.VERSION.split(".")[0] + ".9"))
        self.assertIn("Update", stargate.version_mismatch("13.0"))
        self.assertIn("older", stargate.version_mismatch(""))

    def test_hub_reports_and_laptop_checks(self):
        import stargate
        h = Hub()
        try:
            h.login()
            tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
            st, obj, _ = h.post("/api/pair/redeem", {"token": tok}, cookie="")
            self.assertEqual(obj["version"], stargate.VERSION)
            self.assertEqual(h.request("GET", "/api/hub/info")[1]["version"], stargate.VERSION)
            lap = Laptop(h, {"Docs": False})
            try:
                links = h.request("GET", "/api/links")[1]["links"]
                wait_for(lambda: h.request("GET", "/api/links")[1]["links"][0].get("version"), timeout=10)
                l = h.request("GET", "/api/links")[1]["links"][0]
                self.assertEqual((l["version"], l["version_warning"]), (stargate.VERSION, None))
            finally:
                lap.stop()
        finally:
            h.stop()


if __name__ == "__main__":
    unittest.main()
