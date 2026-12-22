"""The owner's browser on the hub PC itself isn't nagged for the
PIN by the Starmap's flight log, and can use the shared clipboard."""
import unittest

from hubtest import Hub


class HubBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_clipboard_and_activity_on_the_hub_pc(self):
        h = self.hub
        h.login()
        dev = h.cookie.split(".", 1)[0]
        # a browser on the hub PC starts with the clipboard off like any new device...
        st, devs, _ = h.request("GET", "/api/devices")
        self.assertFalse(next(d for d in devs["devices"] if d["id"] == dev)["clip"])
        # ...but the owner there is let in, and Devices then says so
        st, obj, _ = h.request("GET", "/api/clip")
        self.assertEqual(st, 200, obj)
        st, devs, _ = h.request("GET", "/api/devices")
        self.assertTrue(next(d for d in devs["devices"] if d["id"] == dev)["clip"])
        st, obj, _ = h.post("/api/activity", {})
        self.assertEqual(st, 200, obj)


if __name__ == "__main__":
    unittest.main()
