"""Shared clipboard."""
import os
import sys
import threading
import time
import unittest

from hubtest import APP, Hub

sys.path.insert(0, APP)


class SharedClipboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Hub()
        cls.a = cls.h.login()
        cls.b = cls.h.login()  # a second browser
        for ck in (cls.a, cls.b):  # newly paired devices start with the clipboard off
            st, obj, _ = cls.h.post("/api/devices/clip", {"id": ck.split(".", 1)[0], "on": True})
            assert st == 200, obj

    @classmethod
    def tearDownClass(cls):
        cls.h.stop()

    def test_text_goes_to_the_other_device(self):
        st, first, _ = self.h.request("GET", "/api/clip", cookie=self.b)
        self.assertEqual(st, 200)
        got = {}

        def waiter():
            got["r"] = self.h.request("GET", f"/api/clip?after={first['latest']}&wait=10", cookie=self.b)

        t = threading.Thread(target=waiter)
        t.start()
        time.sleep(0.5)
        st, item, _ = self.h.post("/api/clip/put", {"text": "hello from A"}, cookie=self.a)
        self.assertEqual(st, 200, item)
        t.join(12)
        st, obj, _ = got["r"]
        self.assertEqual([i["text"] for i in obj["items"]], ["hello from A"])
        # the same text again doesn't make a new item (no echo loops)
        st, again, _ = self.h.post("/api/clip/put", {"text": "hello from A"}, cookie=self.b)
        self.assertEqual(again["id"], item["id"])

    def test_image_and_limits(self):
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
        st, item, _ = self.h.request("PUT", "/api/clip/image", png, cookie=self.a, headers={"Content-Type": "image/png"})
        self.assertEqual(st, 200, item)
        r, body = self.h.request("GET", f"/api/clip/img/{item['id']}", cookie=self.b, raw=True)
        self.assertEqual(body, png)
        st, obj, _ = self.h.post("/api/clip/put", {"text": "x" * (65 * 1024)}, cookie=self.a)
        self.assertNotEqual(st, 200)
        st, obj, _ = self.h.request("PUT", "/api/clip/image", b"<svg/>", cookie=self.a, headers={"Content-Type": "image/svg+xml"})
        self.assertNotEqual(st, 200)

    def test_needs_sign_in_and_stays_in_memory(self):
        st, _, _ = self.h.request("GET", "/api/clip", cookie="")
        self.assertEqual(st, 401)
        self.h.post("/api/clip/put", {"text": "secret-ish note 123"}, cookie=self.a)
        for root, _, files in os.walk(self.h.home):
            for f in files:
                p = os.path.join(root, f)
                if f.endswith((".log",)):
                    continue
                with open(p, "rb") as fh:
                    self.assertNotIn(b"secret-ish note 123", fh.read(), p)

    def test_hub_app_token_only_from_this_computer(self):
        with open(os.path.join(self.h.home, ".secrets", "app-token")) as f:
            tok = f.read()
        st, obj, _ = self.h.request("GET", "/api/clip", cookie="", headers={"Authorization": f"App {tok}"})
        self.assertEqual(st, 200)
        st, _, _ = self.h.request("GET", "/api/clip", cookie="", headers={"Authorization": "App wrong"})
        self.assertEqual(st, 401)

    def test_linked_computer(self):
        import stargate_link
        self.h.cookie = self.a
        st, obj, _ = self.h.post("/api/links/new", cookie=self.a)
        self.assertEqual(st, 200, obj)
        _, code, _ = stargate_link.parse_link_code(obj["code"])
        st, j, _ = self.h.post("/link/join", {"code": code, "name": "Laptop"}, cookie="")
        auth = {"Authorization": f"Link {j['id']}.{j['token']}"}
        st, item, _ = self.h.post("/link/clip/put", {"text": "from the laptop"}, cookie="", headers=auth)
        self.assertEqual(st, 200, item)
        self.assertEqual(item["from"], "Laptop")
        st, obj, _ = self.h.post("/link/clip", {"after": 0}, cookie="", headers=auth)
        self.assertIn("from the laptop", [i.get("text") for i in obj["items"]])
        self.assertEqual(obj["me"], "link:" + j["id"])

    def test_clear(self):
        self.h.post("/api/clip/put", {"text": "to be cleared"}, cookie=self.a)
        self.h.post("/api/clip/clear", {}, cookie=self.a)
        st, obj, _ = self.h.request("GET", "/api/clip", cookie=self.a)
        self.assertEqual(obj["items"], [])

    def test_secret_guess(self):
        import stargate_clip
        self.assertTrue(stargate_clip.looks_secret("Tr0ub4dor&3xyz"))
        self.assertFalse(stargate_clip.looks_secret("hello world, see you at 5"))
        self.assertFalse(stargate_clip.looks_secret("https://example.com/Path?A=1"))


if __name__ == "__main__":
    unittest.main()
