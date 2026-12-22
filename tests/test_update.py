"""Updates by hand, signed releases only, one-click roll back."""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

import hubtest
from hubtest import APP, PIN, Hub, wait_for

sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "tools"))
import release_sign  # noqa: E402
import stargate_update as su  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402


def keypair(d):
    key = Ed25519PrivateKey.generate()
    pem = os.path.join(d, "key.pem")
    with open(pem, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return pem, "stargate-release-ed25519 " + base64.b64encode(pub).decode() + "\n"


def make_release(path, version, files=None, key=None, extra=None):
    """A release zip like git archive makes (everything under stargate/), signed."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("stargate/stargate.py", f'VERSION = "{version}"\nprint("hi")\n')
        z.writestr("stargate/static/app.js", f"// app {version}\n")
        z.writestr(f"stargate/new_in_{version.replace('.', '_')}.py", "x = 1\n")
        for n, data in (files or {}).items():
            z.writestr(n, data)
    if key:
        sig = {"manifest": release_sign.manifest(path)}
        with open(key, "rb") as f:
            k = serialization.load_pem_private_key(f.read(), None)
        sig["signature"] = base64.b64encode(k.sign(release_sign.canonical(sig["manifest"]))).decode()
        if extra:
            extra(sig)
        with open(path + ".sig", "w") as f:
            json.dump(sig, f)
    return path


class UpdateUnitTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="sgupd-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.app = os.path.join(self.root, "app")
        os.makedirs(os.path.join(self.app, "tools"))
        os.makedirs(os.path.join(self.app, "deploy", "vm-outbound"))
        os.makedirs(os.path.join(self.app, "static"))
        os.makedirs(os.path.join(self.app, ".secrets"))
        shutil.copy(os.path.join(APP, "tools", "verify_release.py"), os.path.join(self.app, "tools"))
        self.key, pub = keypair(self.root)
        with open(os.path.join(self.app, "deploy", "vm-outbound", "release-key.pub"), "w") as f:
            f.write(pub)
        for rel, data in (("stargate.py", 'VERSION = "17.1"\n'), ("static/app.js", "// app 17.1\n"),
                          ("config.json", '{"name": "mine"}'), (".secrets/state.json", '{"pin_hash": "keep"}')):
            with open(os.path.join(self.app, rel), "w") as f:
                f.write(data)
        self.rel = os.path.join(self.root, "rel")
        os.makedirs(self.rel)

    def read(self, rel):
        with open(os.path.join(self.app, rel)) as f:
            return f.read()

    def test_check_install_and_roll_back(self):
        make_release(os.path.join(self.rel, "stargate-17.1.zip"), "17.1", key=self.key)
        make_release(os.path.join(self.rel, "stargate-17.2.zip"), "17.2", key=self.key)
        with open(os.path.join(self.rel, "unsigned-99.zip"), "wb") as f:
            f.write(b"PK")  # no .sig: never picked
        r = su.check(self.rel, self.app, self.app, "17.1")
        self.assertEqual((r["version"], r["newer"], r["file"]), ("17.2", True, "stargate-17.2.zip"))
        self.assertEqual(su.apply(r["path"], self.app, self.app, "17.1"), "17.2")
        self.assertIn('"17.2"', self.read("stargate.py"))
        self.assertTrue(os.path.exists(os.path.join(self.app, "new_in_17_2.py")))
        # settings and keys untouched
        self.assertEqual(self.read("config.json"), '{"name": "mine"}')
        self.assertEqual(self.read(".secrets/state.json"), '{"pin_hash": "keep"}')
        self.assertEqual(su.previous_info(self.app)["version"], "17.1")
        # one click back
        self.assertEqual(su.rollback(self.app, self.app), "17.1")
        self.assertIn('"17.1"', self.read("stargate.py"))
        self.assertEqual(self.read("static/app.js"), "// app 17.1\n")
        self.assertFalse(os.path.exists(os.path.join(self.app, "new_in_17_2.py")))
        self.assertIsNone(su.previous_info(self.app))
        with self.assertRaises(su.UpdateError):
            su.rollback(self.app, self.app)

    def test_up_to_date(self):
        make_release(os.path.join(self.rel, "stargate.zip"), "17.1", key=self.key)
        r = su.check(self.rel, self.app, self.app, "17.1")
        self.assertFalse(r["newer"])
        with self.assertRaises(su.UpdateError):
            su.apply(r["path"], self.app, self.app, "17.1")

    def assertRefused(self, path, words, current="17.1"):
        before = {rel: self.read(rel) for rel in ("stargate.py", "static/app.js", "config.json", ".secrets/state.json")}
        with self.assertRaises(su.UpdateError) as cm:
            r = su.check(os.path.dirname(path), self.app, self.app, current)
            su.apply(r["path"], self.app, self.app, current)
        self.assertIn(words, str(cm.exception))
        self.assertEqual({rel: self.read(rel) for rel in before}, before)
        self.assertIsNone(su.previous_info(self.app))
        return cm.exception

    def test_signed_by_another_key_stops_hard(self):
        other, _ = keypair(tempfile.mkdtemp(dir=self.root))
        self.assertRefused(make_release(os.path.join(self.rel, "stargate.zip"), "17.2", key=other), "signature check")

    def test_changed_after_signing_stops_hard(self):
        p = make_release(os.path.join(self.rel, "stargate.zip"), "17.2", key=self.key)
        with open(p, "ab") as f:
            f.write(b"\0")
        self.assertRefused(p, "isn't the one that was signed")

    def test_no_signature_stops_hard(self):
        p = make_release(os.path.join(self.rel, "stargate.zip"), "17.2")
        e = self.assertRefused(p, "No signed Stargate release")
        with self.assertRaises(su.UpdateError):
            su.check(p, self.app, self.app, "17.1")  # pointing at the zip itself

    def test_a_signed_release_still_cant_touch_settings_or_escape(self):
        for files, words in (({"stargate/.secrets/state.json": "{}"}, "settings or keys"),
                             ({"stargate/config.json": "{}"}, "settings or keys"),
                             ({"stargate/../evil.py": "x"}, "outside its own folder"),
                             ({"other/x.py": "x"}, "outside its own folder")):
            with self.subTest(files=files):
                d = tempfile.mkdtemp(dir=self.root)
                self.assertRefused(make_release(os.path.join(d, "stargate.zip"), "17.2", files=files, key=self.key), words)

    def test_a_release_needing_other_packages_is_refused(self):
        with open(os.path.join(self.app, "requirements.txt"), "w") as f:
            f.write("cryptography==46.0.3 --hash=sha256:aa\n")
        p = make_release(os.path.join(self.rel, "stargate.zip"), "17.2", key=self.key,
                         files={"stargate/requirements.txt": "cryptography==47.0.0 --hash=sha256:bb\n"})
        self.assertRefused(p, "different helper packages")

    def test_addresses_must_be_https_zip(self):
        for bad in ("http://example.invalid/stargate.zip", "ftp://x/stargate.zip", "https://example.invalid/page.html",
                    "https://user:pw@example.invalid/s.zip", ""):
            with self.subTest(bad), self.assertRaises(su.UpdateError):
                su.check(bad, self.app, self.app, "17.1")

    def test_versions(self):
        self.assertLess(su.parse_version("17.1"), su.parse_version("17.2"))
        self.assertLess(su.parse_version("17.9"), su.parse_version("17.10"))
        self.assertEqual(su.parse_version("17.2-beta"), (-1,))


class HubUpdateTests(unittest.TestCase):
    """The real thing: a copy of this app runs as a hub, installs a signed
    release of itself from a folder, restarts as it, and rolls back."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="sgupd-hub-")
        cls.app = os.path.join(cls.root, "stargate")
        os.makedirs(cls.app)
        for name in os.listdir(APP):
            if name in ("tests", "android", "__pycache__", ".git", ".secrets", ".cache", ".updates", "config.json"):
                continue
            src = os.path.join(APP, name)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, os.path.join(cls.app, name),
                                                                      **({"ignore": shutil.ignore_patterns("__pycache__")} if os.path.isdir(src) else {}))
        cls.key, pub = keypair(cls.root)
        with open(os.path.join(cls.app, "deploy", "vm-outbound", "release-key.pub"), "w") as f:
            f.write(pub)
        with open(os.path.join(cls.app, "stargate.py")) as f:
            cls.cur = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)
        cls.new = cls.cur + ".9"
        # The next release: this app with a new version number, signed.
        cls.rel = os.path.join(cls.root, "releases")
        os.makedirs(cls.rel)
        zp = os.path.join(cls.rel, f"stargate-{cls.new}.zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for r, _d, fs in os.walk(cls.app):
                for f in fs:
                    full = os.path.join(r, f)
                    rel = os.path.relpath(full, cls.app).replace(os.sep, "/")
                    data = open(full, "rb").read()
                    if rel == "stargate.py":
                        data = data.replace(f'VERSION = "{cls.cur}"'.encode(), f'VERSION = "{cls.new}"'.encode(), 1)
                    z.writestr("stargate/" + rel, data)
        sig = {"manifest": release_sign.manifest(zp)}
        k = serialization.load_pem_private_key(open(cls.key, "rb").read(), None)
        sig["signature"] = base64.b64encode(k.sign(release_sign.canonical(sig["manifest"]))).decode()
        with open(zp + ".sig", "w") as f:
            json.dump(sig, f)
        old = hubtest.APP
        hubtest.APP = cls.app  # run the copy, not this checkout
        try:
            cls.hub = Hub()
        finally:
            hubtest.APP = old
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        try:
            os.kill(cls.pid_now(), 15)
        except Exception:  # noqa: BLE001
            pass
        cls.hub.stop()
        shutil.rmtree(cls.root, ignore_errors=True)

    @classmethod
    def pid_now(cls):
        out = subprocess.run(["pgrep", "-f", os.path.join(cls.app, "stargate.py")], capture_output=True, text=True).stdout.split()
        return int(out[0]) if out else 0

    def version(self):
        try:
            st, obj, _ = self.hub.request("GET", "/api/me", timeout=3)
            return obj.get("version") if st == 200 else None
        except OSError:
            return None

    def test_check_install_restart_roll_back(self):
        h = self.hub
        # nothing happens until asked, and a bad place is a clear refusal
        st, obj, _ = h.post("/api/local/update", {"op": "check", "source": os.path.join(self.root, "nowhere")})
        self.assertEqual(st, 400)
        st, obj, _ = h.post("/api/local/update", {"op": "apply"})  # (signing in with the PIN counts as the PIN step)
        self.assertEqual((st, obj.get("error")), (400, "Check for updates first."))
        st, obj, _ = h.post("/api/local/update", {"op": "check", "source": self.rel})
        self.assertEqual(st, 200, obj)
        self.assertEqual((obj["version"], obj["newer"], obj["current"]), (self.new, True, self.cur))
        self.assertNotIn("path", obj)
        self.assertEqual(h.post("/api/stepup", {"pin": PIN})[0], 200)
        st, obj, _ = h.post("/api/local/update", {"op": "apply"})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["restarting"])
        self.assertTrue(wait_for(lambda: self.version() == self.new, timeout=40), h.read_log()[-3000:])
        with open(os.path.join(self.app, "stargate.py")) as f:
            self.assertIn(f'VERSION = "{self.new}"', f.read())
        # the same device is still signed in, the keys didn't change
        st, obj, _ = h.request("GET", "/api/local/status")
        self.assertEqual((st, obj["version"], obj["update"]["previous"]), (200, self.new, self.cur), obj)
        self.assertEqual(h.post("/api/stepup", {"pin": PIN})[0], 200)
        st, obj, _ = h.post("/api/local/update", {"op": "rollback"})
        self.assertEqual(st, 200, obj)
        self.assertTrue(wait_for(lambda: self.version() == self.cur, timeout=40), h.read_log()[-3000:])
        st, obj, _ = h.request("GET", "/api/local/status")
        self.assertIsNone(obj["update"]["previous"])
        self.assertEqual(h.post("/api/stepup", {"pin": PIN})[0], 200)
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        for a in ("update.checked", "update.installed", "update.rolled_back"):
            self.assertIn(a, acts)


if __name__ == "__main__":
    unittest.main()
