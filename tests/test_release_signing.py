"""The remote VM updates only from signed releases."""
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from hubtest import APP

sys.path.insert(0, os.path.join(APP, "tools"))
import verify_release  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402


def read(p):
    with open(p) as f:
        return f.read()


def make_release(folder, version, pub_line, name="stargate.zip"):
    path = os.path.join(folder, name)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("stargate/stargate.py", f'VERSION = "{version}"\nprint("hi")\n')
        with open(os.path.join(APP, "tools", "verify_release.py")) as f:
            z.writestr("stargate/tools/verify_release.py", f.read())
        z.writestr("stargate/deploy/vm-outbound/release-key.pub", pub_line + "\n")
    return path


class ReleaseSigning(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stargate-sign-")
        self.key = os.path.join(self.tmp, "k.pem")
        r = subprocess.run([sys.executable, os.path.join(APP, "tools", "release_sign.py"), "--keygen", self.key],
                           capture_output=True, text=True, check=True)
        self.pub_line = [x for x in r.stdout.splitlines() if x.startswith("stargate-release-ed25519 ")][0]
        self.pub = os.path.join(self.tmp, "release-key.pub")
        with open(self.pub, "w") as f:
            f.write(self.pub_line + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sign(self, path, key=None):
        subprocess.run([sys.executable, os.path.join(APP, "tools", "release_sign.py"), key or self.key, path],
                       capture_output=True, check=True)

    def test_good_release_verifies(self):
        z = make_release(self.tmp, "9.9.9", self.pub_line)
        self.sign(z)
        m = verify_release.verify(z, self.pub)
        self.assertEqual(m["version"], "9.9.9")
        if os.name == "posix":  # Windows has no owner-only mode bits (the key's folder ACL protects it there)
            self.assertEqual(os.stat(self.key).st_mode & 0o777, 0o600)

    def test_tampered_wrong_key_or_moved_signature_refused(self):
        z = make_release(self.tmp, "9.9.9", self.pub_line)
        self.sign(z)
        with open(z, "ab") as f:
            f.write(b"x")
        with self.assertRaisesRegex(ValueError, "isn't the one that was signed"):
            verify_release.verify(z, self.pub)
        # Signed by another key.
        other = os.path.join(self.tmp, "other.pem")
        subprocess.run([sys.executable, os.path.join(APP, "tools", "release_sign.py"), "--keygen", other],
                       capture_output=True, check=True)
        z = make_release(self.tmp, "9.9.9", self.pub_line)
        self.sign(z, other)
        with self.assertRaisesRegex(ValueError, "doesn't match the release key"):
            verify_release.verify(z, self.pub)
        # A good signature copied onto another file.
        z = make_release(self.tmp, "9.9.9", self.pub_line)
        self.sign(z)
        z2 = make_release(self.tmp, "6.6.6", self.pub_line, name="evil.zip")
        shutil.copy(z + ".sig", z2 + ".sig")
        with self.assertRaises(ValueError):
            verify_release.verify(z2, self.pub)
        os.remove(z + ".sig")
        with self.assertRaisesRegex(ValueError, "missing"):
            verify_release.verify(z, self.pub)

    @unittest.skipUnless(sys.platform != "win32" and shutil.which("sh"), "update.sh is for the Linux VM")
    def test_update_script_installs_only_signed(self):
        dest = os.path.join(self.tmp, "opt", "stargate")
        cur = make_release(self.tmp, "1.0.0", self.pub_line, name="current.zip")
        with zipfile.ZipFile(cur) as zf:
            zf.extractall(os.path.join(self.tmp, "opt"))
        env = dict(os.environ, STARGATE_INSTALL_DIR=dest, SKIP_RESTART="1", PYTHON=sys.executable)
        script = os.path.join(APP, "deploy", "vm-outbound", "update.sh")
        new = make_release(self.tmp, "2.0.0", self.pub_line)
        r = subprocess.run(["sh", script, new], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)  # not signed yet
        self.assertIn("REFUSED", r.stdout + r.stderr)
        self.assertIn('VERSION = "1.0.0"', read(os.path.join(dest, "stargate.py")))
        self.sign(new)
        with open(new, "r+b") as f:  # tampered after signing
            f.seek(40)
            b = f.read(1)
            f.seek(40)
            f.write(bytes([b[0] ^ 1]))
        r = subprocess.run(["sh", script, new], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('VERSION = "1.0.0"', read(os.path.join(dest, "stargate.py")))
        new = make_release(self.tmp, "2.0.0", self.pub_line)
        self.sign(new)
        r = subprocess.run(["sh", script, new], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('VERSION = "2.0.0"', read(os.path.join(dest, "stargate.py")))
        self.assertTrue(os.path.isdir(dest + ".previous"))

    def test_shipped_key_is_public_only(self):
        key = verify_release.load_key(os.path.join(APP, "deploy", "vm-outbound", "release-key.pub"))
        raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.assertEqual(len(raw), 32)
        try:
            out = subprocess.run(["git", "ls-files", "-z"], cwd=APP, capture_output=True, text=True).stdout.split("\0")
        except OSError:
            out = []
        out = [n for n in out if n]
        if not out:
            # Not a git checkout (an unzipped release): walk the folder
            # instead, so the scan can never pass by checking nothing.
            skip = {".git", ".venv", ".secrets", ".cache", "__pycache__", "build", "node_modules"}
            for root, dirs, files in os.walk(APP):
                dirs[:] = [d for d in dirs if d not in skip]
                out += [os.path.relpath(os.path.join(root, f), APP).replace(os.sep, "/") for f in files]
        self.assertGreater(len(out), 50, "the scan found almost no files to check")
        marker = b"PRIVATE" + b" KEY-----"  # split so this file doesn't match itself
        self.assertIn("deploy/vm-outbound/release-key.pub", out)
        for name in out:
            p = os.path.join(APP, name)
            if os.path.isfile(p) and os.path.getsize(p) < 2_000_000:
                with open(p, "rb") as f:
                    self.assertNotIn(marker, f.read(), name)
        self.assertTrue(base64.b64decode)  # (module used above)
        self.assertTrue(Ed25519PrivateKey)


if __name__ == "__main__":
    unittest.main()
