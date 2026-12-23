"""tools/make_release.py: a release zip is built from a git commit (never the
working folder, so nothing untracked or half-edited gets in), under one
stargate/ folder, then signed and checked against the release key."""
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from hubtest import APP

sys.path.insert(0, os.path.join(APP, "tools"))

import make_release  # noqa: E402


def in_git():
    try:
        return subprocess.run(["git", "-C", APP, "rev-parse", "HEAD"], capture_output=True).returncode == 0
    except OSError:
        return False


@unittest.skipUnless(in_git(), "needs the git checkout")
class Build(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="sg-release-")
        self.addCleanup(shutil.rmtree, self.out, True)

    def test_the_zip_holds_the_commit_under_one_folder(self):
        stray = os.path.join(APP, "test-results.txt")
        made = not os.path.exists(stray)
        if made:  # an untracked file in the working folder must not get in
            with open(stray, "w") as f:
                f.write("left over")
            self.addCleanup(os.remove, stray)
        path = make_release.build_zip(APP, "HEAD", self.out)
        self.assertEqual(os.path.basename(path), "stargate.zip")
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
        self.assertTrue(all(n.startswith("stargate/") for n in names), names[:5])
        self.assertIn("stargate/stargate.py", names)
        self.assertIn("stargate/deploy/vm-outbound/release-key.pub", names)
        if made:
            self.assertNotIn("stargate/test-results.txt", names)

    def test_version_comes_from_the_commit(self):
        with open(os.path.join(APP, "stargate.py"), encoding="utf-8") as f:
            want = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)
        self.assertEqual(make_release.version_at(APP, "HEAD"), want)

    def test_signed_and_checked_with_the_key_given(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        key = Ed25519PrivateKey.generate()
        key_path = os.path.join(self.out, "k.pem")
        with open(key_path, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        pub_path = os.path.join(self.out, "k.pub")
        raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        with open(pub_path, "w") as f:
            f.write("stargate-release-ed25519 " + base64.b64encode(raw).decode() + "\n")
        m = make_release.make(APP, "HEAD", key_path, self.out, pub=pub_path)
        self.assertEqual(m["file"], "stargate.zip")
        self.assertTrue(os.path.isfile(os.path.join(self.out, "stargate.zip.sig")))

    def test_a_key_that_isnt_the_pinned_one_is_refused(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        key_path = os.path.join(self.out, "other.pem")
        with open(key_path, "wb") as f:
            f.write(Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        with self.assertRaises(ValueError):  # checked against the key every installed copy carries
            make_release.make(APP, "HEAD", key_path, self.out)


if __name__ == "__main__":
    unittest.main()
