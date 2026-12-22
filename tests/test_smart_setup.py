"""Turning smart search on downloads pinned packages (hashes required)
and the model files (each checked against a SHA-256 in the code), into
.cache/smart/ only. A wrong file, a stop half-way or a restart leaves nothing
half-done. These serve fake model files from a local web server."""
import functools
import hashlib
import http.server
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate_smart_setup as setup  # noqa: E402


class Setup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.www = tempfile.mkdtemp(prefix="smart-www-")
        cls.blobs = {"a.onnx": os.urandom(3 << 20), "b.json": b'{"tokenizer": true}'}
        for n, d in cls.blobs.items():
            with open(os.path.join(cls.www, n), "wb") as f:
                f.write(d)
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, *a):
                pass  # the client hanging up half-way is the point of one test
        cls.srv = Server(("127.0.0.1", 0), functools.partial(Quiet, directory=cls.www))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.www, ignore_errors=True)

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="smart-home-")
        self.files = {n: (n, len(d), hashlib.sha256(d).hexdigest()) for n, d in self.blobs.items()}
        self.said = []

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def get(self, names=None, files=None, **kw):
        setup.download(self.home, names or list(self.files), self.said.append, base_url=self.base,
                       files=files or self.files, **kw)

    def models(self):
        d = setup.models_dir(self.home)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_downloads_and_checks_each_file(self):
        self.get()
        self.assertEqual(self.models(), ["a.onnx", "b.json"])
        with open(os.path.join(setup.models_dir(self.home), "a.onnx"), "rb") as f:
            self.assertEqual(f.read(), self.blobs["a.onnx"])
        self.assertTrue(any("MB" in s for s in self.said), self.said)

    def test_wrong_hash_keeps_nothing(self):
        bad = dict(self.files, **{"a.onnx": ("a.onnx", len(self.blobs["a.onnx"]), "0" * 64)})
        with self.assertRaises(setup.SetupError) as e:
            self.get(files=bad)
        self.assertIn("didn't match", str(e.exception))
        self.assertNotIn("a.onnx", self.models())
        self.assertFalse([n for n in self.models() if n.endswith(".part")])

    def test_turned_off_mid_download_leaves_nothing(self):
        stop = threading.Event()
        with self.assertRaises(setup.SetupError):
            self.get(names=["a.onnx"], stop=stop, chunk=1 << 20, on_chunk=lambda n: stop.set())
        self.assertEqual(self.models(), [])
        # a crash half-way leaves a .part; the next start removes it
        os.makedirs(setup.models_dir(self.home), exist_ok=True)
        with open(os.path.join(setup.models_dir(self.home), "a.onnx.part"), "wb") as f:
            f.write(b"half")
        setup.clean_partials(self.home)
        self.assertEqual(self.models(), [])
        self.assertFalse(setup.ready(self.home, files=self.files, names=["a.onnx"]))

    def test_present_files_not_fetched_again(self):
        self.get()
        p = os.path.join(setup.models_dir(self.home), "a.onnx")
        t = os.stat(p).st_mtime_ns
        self.get()
        self.assertEqual(os.stat(p).st_mtime_ns, t)
        self.assertTrue(setup.ready(self.home, files=self.files, names=list(self.files)))

    def test_no_internet_is_said_plainly(self):
        with self.assertRaises(setup.SetupError) as e:
            setup.download(self.home, ["a.onnx"], self.said.append, base_url="http://127.0.0.1:9/", files=self.files)
        self.assertIn("internet", str(e.exception).lower())

    def test_remove_all_and_used_bytes(self):
        self.get()
        self.assertGreater(setup.used_bytes(self.home), 3 << 20)
        setup.remove_all(self.home)
        self.assertFalse(os.path.exists(setup.smart_dir(self.home)))
        self.assertEqual(setup.used_bytes(self.home), 0)

    def test_remove_all_waits_for_files_still_in_use(self):
        # Windows keeps a DLL locked for a moment after the worker that loaded it ends
        self.get()
        p = os.path.join(setup.models_dir(self.home), "a.onnx")
        f = open(p, "rb")  # an open file can't be deleted on Windows
        threading.Timer(1.0, f.close).start()
        setup.remove_all(self.home)
        self.assertFalse(os.path.exists(setup.smart_dir(self.home)))

    def test_pip_failure_is_explained(self):
        fake = os.path.join(self.home, "fakepip.py")
        with open(fake, "w") as f:
            f.write("import sys\nprint('ERROR: Could not find a version that satisfies the requirement numpy')\nsys.exit(1)\n")
        with self.assertRaises(setup.SetupError) as e:
            setup.install_packages(self.home, self.said.append, pip=[sys.executable, fake])
        self.assertIn("Could not find a version", str(e.exception))
        self.assertFalse(os.path.exists(setup.site_dir(self.home)))


class Pins(unittest.TestCase):
    def test_requirements_file_pins_with_hashes(self):
        with open(os.path.join(APP, "requirements-smart.txt")) as f:
            text = f.read()
        reqs = re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)", text, re.M)
        self.assertEqual({n for n, _ in reqs}, {"onnxruntime-directml", "numpy", "tokenizers"})
        self.assertIn(("onnxruntime-directml", "1.24.4"), reqs)
        body = re.sub(r"^#.*\n", "", text, flags=re.M)
        for block in re.split(r"\n(?=[A-Za-z])", body):
            if block.strip():
                self.assertRegex(block, r"--hash=sha256:[0-9a-f]{64}")

    def test_model_files_are_pinned(self):
        self.assertRegex(setup.MODEL_REV, r"^[0-9a-f]{40}$")
        self.assertEqual(set(setup.MODEL_FILES), {"vision_model_fp16.onnx", "vision_model.onnx",
                                                  "text_model.onnx", "tokenizer.json"})
        for path, size, sha in setup.MODEL_FILES.values():
            self.assertGreater(size, 1_000_000)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertNotIn("vision_model.onnx", setup.CARD_FILES)  # the processor's model only if needed


if __name__ == "__main__":
    unittest.main()
