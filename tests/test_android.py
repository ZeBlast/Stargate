"""What the Android app needs from the hub (the app itself can't run here;
these check the hub side of each feature)."""
import hashlib
import os
import sys
import time
import unittest
import urllib.parse

from hubtest import APP, Hub, wait_for

sys.path.insert(0, APP)


class AndroidSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Hub({"wol_mac": "1a:2b:3c:4d:5e:6f"})
        cls.h.login()

    @classmethod
    def tearDownClass(cls):
        cls.h.stop()

    def test_pairing_code_for_the_app(self):
        st, obj, _ = self.h.post("/api/pair/new")
        self.assertEqual(st, 200, obj)
        u = urllib.parse.urlsplit(obj["app_url"])
        q = dict(urllib.parse.parse_qsl(u.query))
        self.assertEqual((u.scheme, u.netloc), ("stargate", "pair"))
        self.assertTrue(q["u"].startswith("https://"))
        with open(self.h.ca, "rb") as f:
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes
            fp = x509.load_pem_x509_certificate(f.read()).fingerprint(hashes.SHA256()).hex()
        self.assertTrue(fp.startswith(q["f"]))  # what the app checks /ca.crt against
        self.assertIn("<svg", obj["app_svg"])

    def test_hub_info_for_wake_on_lan(self):
        st, obj, _ = self.h.request("GET", "/api/hub/info")
        self.assertEqual(obj["macs"], ["1a:2b:3c:4d:5e:6f"])
        self.assertEqual(obj["upload_share"], "Phone uploads")

    def test_phone_folders_link_needs_pin_and_gets_a_certificate(self):
        import stargate_mtls
        _, csr = stargate_mtls.make_csr()
        import stargate
        self.assertIn("/api/links/device", stargate.STEPUP_PATHS)  # owner action: PIN again
        cookie = self.h.login()  # signing in with the PIN counts as just typed
        st, obj, _ = self.h.post("/api/links/device", {"csr": csr, "name": "Pixel 7"}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        self.assertIn("BEGIN CERTIFICATE", obj["cert"])
        st, hello, _ = self.h.post("/link/hello", {}, cookie="", headers={"Authorization": f"Link {obj['id']}.{obj['token']}"})
        self.assertEqual(st, 200)
        links = self.h.state()["links"]
        self.assertEqual(links[obj["id"]]["name"], "Pixel 7")

    def test_receive_into_downloads(self):
        cookie = self.h.login()
        dev = cookie.split(".", 1)[0]
        body = b"hello phone " * 100
        st, obj, _ = self.h.request("PUT", "/api/upload", body, cookie=cookie,
                                    headers={"X-To-Device": dev, "X-Name": "note.txt", "Content-Type": "application/octet-stream"})
        self.assertEqual(st, 200, obj)
        wait_for(lambda: self.h.request("GET", "/api/inbox", cookie=cookie)[1]["files"])
        st, obj, _ = self.h.request("GET", "/api/inbox", cookie=cookie)
        self.assertEqual([f["name"] for f in obj["files"]], ["note.txt"])
        r, data = self.h.request("GET", "/api/inbox/file?name=note.txt", cookie=cookie, raw=True)
        self.assertEqual(data, body)
        st, obj, _ = self.h.post("/api/inbox/done", {"name": "note.txt", "sha256": "0" * 64}, cookie=cookie)
        self.assertNotEqual(st, 200)  # wrong checksum: kept
        st, obj, _ = self.h.post("/api/inbox/done", {"name": "note.txt", "sha256": hashlib.sha256(body).hexdigest()}, cookie=cookie)
        self.assertEqual(st, 200)
        self.assertEqual(self.h.request("GET", "/api/inbox", cookie=cookie)[1]["files"], [])

    def test_backup_upload_keeps_date_and_lands_in_camera(self):
        cookie = self.h.login()
        self.h.post("/api/mkdir", {"share": "Phone uploads", "path": "", "name": "Camera"}, cookie=cookie)
        jpg = b"\xff\xd8\xff\xe0" + b"x" * 500
        st, obj, _ = self.h.request("PUT", "/api/upload", jpg, cookie=cookie,
                                    headers={"X-Share": "Phone%20uploads", "X-Path": "Camera", "X-Name": "IMG_0001.jpg",
                                             "X-Mtime": "1700000000000", "Content-Type": "application/octet-stream"})
        self.assertEqual(st, 200, obj)
        p = os.path.join(self.h.shares["Phone uploads"], "Camera", "IMG_0001.jpg")
        wait_for(lambda: os.path.exists(p))
        self.assertEqual(int(os.path.getmtime(p)), 1700000000)


class AppSourceChecks(unittest.TestCase):
    """N2 and N7 in the Android app's code (it's built without a device here)."""
    SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "android", "src", "local",
                       "stargate", "app")

    def read(self, name):
        with open(os.path.join(self.SRC, name), encoding="utf-8") as f:
            return f.read()

    def test_link_never_pairs_by_itself(self):
        src = self.read("SetupActivity.java")
        create = src[src.index("void onCreate"):src.index("void confirm()")]
        self.assertNotIn("pair();", create)  # an opened link only asks
        self.assertIn("confirm();", create)
        confirm = src[src.index("void confirm()"):src.index("void pair()")]
        self.assertIn("Pair with the hub at", confirm)
        self.assertIn("privateHost", confirm)
        self.assertIn("overlayHost", confirm)  # an overlay address is named as beyond the home network
        self.assertIn("outside your home network", confirm)
        self.assertIn('setPositiveButton("Pair"', confirm)

    def test_version_checked_at_pairing_and_start(self):
        hub = self.read("Hub.java")
        self.assertIn('static final String VERSION = "17.29"', hub)
        self.assertIn('putString("hub_version"', hub)
        self.assertIn("versionWarning()", self.read("MainActivity.java"))
        self.assertIn("versionWarning()", self.read("SetupActivity.java"))
        with open(os.path.join(self.SRC, "..", "..", "..", "..", "AndroidManifest.xml"), encoding="utf-8") as f:
            self.assertIn('android:versionName="17.29"', f.read())

    def test_cookie_name_is_cut_by_its_own_length(self):
        # The rebrand made the cookie name a character longer; a fixed
        # offset would have kept the "=" and broken every phone sign-in.
        hub = self.read("Hub.java")
        self.assertIn('static final String COOKIE = "stargate_session="', hub)
        self.assertNotRegex(hub, r"substring\(1[0-9]")


class AndroidViewCacheSource(unittest.TestCase):
    """The app can't run here, so its source is checked: viewing
    stays in app-private storage, is cleared at every start and on demand,
    and no file is handed to other apps through a shared or world-readable path."""

    def src(self):
        root = os.path.join(APP, "android", "src")
        out = {}
        for d, _, names in os.walk(root):
            for n in names:
                if n.endswith(".java"):
                    with open(os.path.join(d, n), encoding="utf-8") as f:
                        out[n] = f.read()
        return out

    def test_cache_cleared_at_start_and_from_the_menu(self):
        main = self.src()["MainActivity.java"]
        create = main[main.index("protected void onCreate"):main.index("class HubClient")]
        self.assertIn("clearViewCache(this, web)", create)
        self.assertIn("w.clearCache(true)", main)
        self.assertIn('"Clear cache"', main)

    def test_no_shared_or_world_readable_copies(self):
        for name, code in self.src().items():
            for bad in ("getExternalCacheDir", "MODE_WORLD_READABLE", "Uri.fromFile", "createTempFile",
                        "setAllowFileAccess(true)", "setAllowUniversalAccessFromFileURLs(true)"):
                self.assertNotIn(bad, code, f"{name} uses {bad}")
        man = open(os.path.join(APP, "android", "AndroidManifest.xml"), encoding="utf-8").read()
        self.assertNotIn("requestLegacyExternalStorage=\"true\"", man)


if __name__ == "__main__":
    unittest.main()
