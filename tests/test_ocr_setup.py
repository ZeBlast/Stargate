"""Turning Text in photos on downloads pinned packages (hashes required) and
one pinned wheel holding the models; only the three model files inside are
kept, each checked against a SHA-256 in the code, in .cache/ocr/ only. A
wrong file leaves nothing behind, and turning it off removes the folder.
These serve a made-up wheel from a local web server."""
import functools
import hashlib
import http.server
import io
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile

from hubtest import APP

sys.path.insert(0, APP)

import stargate_ocr as ocr  # noqa: E402


class Download(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.www = tempfile.mkdtemp(prefix="ocr-www-")
        cls.blobs = {n: os.urandom(50_000 + i) for i, n in enumerate(ocr.MODEL_FILES)}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, (inner, _, _) in ocr.MODEL_FILES.items():
                z.writestr(inner, cls.blobs[n])
            z.writestr("rapidocr_onnxruntime/main.py", "print('never run')")
        cls.wheel = buf.getvalue()
        with open(os.path.join(cls.www, "w.whl"), "wb") as f:
            f.write(cls.wheel)
        with open(os.path.join(cls.www, "junk.whl"), "wb") as f:
            f.write(b"not a zip at all")

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=cls.www))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()  # a listening socket left open would show up in later tests
        shutil.rmtree(cls.www, ignore_errors=True)

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ocr-home-")
        self.files = {n: (inner, len(self.blobs[n]), hashlib.sha256(self.blobs[n]).hexdigest())
                      for n, (inner, _, _) in ocr.MODEL_FILES.items()}
        self.said = []

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def get(self, name="w.whl", data=None, files=None):
        data = self.wheel if data is None else data
        ocr.download_models(self.home, self.said.append, url=self.base + name, size=len(data),
                            sha=hashlib.sha256(data).hexdigest(), files=files or self.files)

    def kept(self):
        out = []
        for d, _, names in os.walk(ocr.ocr_dir(self.home)):
            out += [os.path.relpath(os.path.join(d, n), self.home).replace(os.sep, "/") for n in names]
        return sorted(out)

    def test_only_the_checked_model_files_are_kept(self):
        self.get()
        self.assertEqual(self.kept(), sorted(f".cache/ocr/models/{n}" for n in ocr.MODEL_FILES))
        for n, data in self.blobs.items():
            with open(os.path.join(ocr.models_dir(self.home), n), "rb") as f:
                self.assertEqual(f.read(), data)
        self.assertTrue(any("MB" in s for s in self.said), self.said)

    def test_a_wheel_that_isnt_the_pinned_one_keeps_nothing(self):
        with self.assertRaises(ocr.SetupError) as e:
            ocr.download_models(self.home, self.said.append, url=self.base + "w.whl", size=len(self.wheel),
                                sha="0" * 64, files=self.files)
        self.assertIn("didn't match", str(e.exception))
        self.assertEqual(self.kept(), [])

    def test_a_model_file_that_isnt_the_pinned_one_keeps_nothing_of_it(self):
        bad = dict(self.files)
        n = sorted(bad)[0]
        bad[n] = (bad[n][0], bad[n][1], "0" * 64)
        with self.assertRaises(ocr.SetupError):
            self.get(files=bad)
        self.assertNotIn(f".cache/ocr/models/{n}", self.kept())
        self.assertFalse([k for k in self.kept() if k.endswith(".part") or k.endswith(".whl")])

    def test_not_a_wheel(self):
        with open(os.path.join(self.www, "junk.whl"), "rb") as f:
            junk = f.read()
        with self.assertRaises(ocr.SetupError):
            self.get("junk.whl", junk)
        self.assertEqual(self.kept(), [])

    def test_no_server(self):
        with self.assertRaises(ocr.SetupError) as e:
            ocr.download_models(self.home, self.said.append, url="http://127.0.0.1:9/w.whl", files=self.files)
        self.assertIn("files.pythonhosted.org", str(e.exception))

    def test_already_there_is_not_fetched_again(self):
        self.get()
        self.said.clear()
        ocr.download_models(self.home, self.said.append, url="http://127.0.0.1:9/never", files=self.files)
        self.assertEqual(self.said, [])

    def test_removing_takes_the_whole_folder(self):
        self.get()
        os.makedirs(os.path.join(ocr.site_dir(self.home), "onnxruntime"))
        self.assertTrue(ocr.packages_ready(self.home))
        self.assertGreater(ocr.used_bytes(self.home), 0)
        self.assertTrue(ocr.remove_files(self.home))
        self.assertFalse(os.path.exists(ocr.ocr_dir(self.home)))


class Pins(unittest.TestCase):
    def test_requirements_are_pinned_with_hashes(self):
        with open(ocr.REQUIREMENTS, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("onnxruntime==", text)
        self.assertIn("numpy==", text)
        self.assertNotIn("onnxruntime-directml", text, "the plain processor build: it runs everywhere")
        self.assertGreaterEqual(text.count("--hash=sha256:"), 8)

    def test_the_wheel_is_pinned_by_address_and_hash(self):
        self.assertTrue(ocr.WHEEL_URL.startswith("https://files.pythonhosted.org/"))
        self.assertEqual(len(ocr.WHEEL_SHA), 64)
        for name, (inner, size, sha) in ocr.MODEL_FILES.items():
            self.assertTrue(inner.endswith(name))
            self.assertGreater(size, 100_000)
            self.assertEqual(len(sha), 64)


if __name__ == "__main__":
    unittest.main()
