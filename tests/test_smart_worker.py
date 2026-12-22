"""The smart search worker, a child process that holds the models.
These run it for real with its fake engine (STARGATE_SMART_FAKE=1): photos'
vectors come from their colour, and the words "red", "green" and "blue"
find them. The real model is checked by hand with tools/smart_check.py."""
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate_smart  # noqa: E402
import stargate_smart_worker as W  # noqa: E402

try:
    import numpy
except ImportError:  # pragma: no cover
    numpy = None

PX = 224 * 224 * 3


def colour(r, g, b):
    return bytes((r, g, b)) * (224 * 224)


@unittest.skipIf(numpy is None, "the worker needs numpy")
class Worker(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="smart-worker-")
        self.db = os.path.join(self.dir, "smart.db")
        self.store = stargate_smart.SmartStore(self.db, W.MODEL)
        self.env = {"STARGATE_SMART_FAKE": "1"}
        self.w = None

    def tearDown(self):
        if self.w:
            self.w.close()
        self.store.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def client(self, idle=600, env=None):
        self.w = stargate_smart.WorkerClient(self.db, self.dir, engine="card", idle=idle,
                                             env={**self.env, **(env or {})})
        return self.w

    def add(self, *colours):
        pix = [colour(*c) for c in colours]
        vecs = self.client().embed(pix) if not self.w else self.w.embed(pix)
        keys = [("hub", "P", f"{i}-{len(self.store.keys)}.jpg", 1, 1) for i in range(len(colours))]
        return self.store.put(keys, vecs)

    def test_hello_says_fake(self):
        info = self.client().hello()
        self.assertEqual(info["engine"], "fake")
        self.assertEqual(info["model"], W.MODEL)

    def test_embed_is_normalized_768_half(self):
        out = self.client().embed([colour(255, 0, 0), colour(0, 0, 255)])
        self.assertEqual(len(out), 2 * 768 * 2)
        for n in range(2):
            v = struct.unpack("<768e", out[n * 1536:(n + 1) * 1536])
            self.assertAlmostEqual(sum(x * x for x in v), 1.0, places=2)

    def test_search_ranks_red_photos_first_and_respects_ids(self):
        red, green, red2 = self.add((250, 10, 10), (10, 250, 10), (230, 30, 20))
        hits, total = self.w.search("red", [red, green, red2], 0.5, 60)
        self.assertEqual({h[0] for h in hits}, {red, red2})
        self.assertEqual(total, 2)
        self.assertTrue(all(0.5 <= s <= 1 for _, s in hits))
        hits, _ = self.w.search("red", [green, red2], 0.5, 60)
        self.assertEqual([h[0] for h in hits], [red2])  # only the ids it was given

    def test_search_min_and_limit(self):
        ids = self.add(*[(250, 10 + i, 10) for i in range(5)])
        hits, total = self.w.search("red", ids, 0.5, 2)
        self.assertEqual(len(hits), 2)
        self.assertEqual(total, 5)
        self.assertGreaterEqual(hits[0][1], hits[1][1])
        self.assertEqual(self.w.search("a quiet harbour at night", ids, 0.5, 60), ([], 0))

    def test_bad_frame_gets_error_not_exit(self):
        w = self.client()
        w.hello()
        reply = w.raw(b"this is not json", b"")
        self.assertIn("error", reply)
        self.assertEqual(w.hello()["engine"], "fake")
        reply = w.raw(b'{"op": "images", "n": 2}', b"\0" * 10)  # wrong payload size
        self.assertIn("error", reply)
        self.assertEqual(len(w.embed([colour(1, 2, 3)])), 1536)

    def test_worker_exits_when_idle(self):
        w = self.client(idle=1)
        w.hello()
        proc = w.proc
        proc.wait(10)
        self.assertIsNotNone(proc.poll())
        self.assertEqual(w.hello()["engine"], "fake")  # starts again on the next call
        self.assertEqual(w.deaths, 0)

    def test_crash_restarts_once_then_raises(self):
        w = self.client(env={"STARGATE_SMART_FAKE_CRASH": "images"})
        w.hello()
        with self.assertRaises(stargate_smart.WorkerDied):
            w.embed([colour(1, 2, 3)])
        self.assertEqual(w.deaths, 2)

    def test_engine_failure_is_reported_not_hidden(self):
        w = self.client(env={"STARGATE_SMART_FAKE_CRASH": "card"})
        with self.assertRaises(stargate_smart.EngineError) as e:
            w.hello()
        self.assertIn("card", str(e.exception))

    def test_search_100k_rows_is_fast(self):
        rng = random.Random(1)
        import numpy as np
        m = np.asarray([[rng.random() for _ in range(8)] for _ in range(1000)], dtype=np.float32)
        base = np.zeros((100_000, 768), dtype=np.float16)
        base[:, :8] = np.tile(m, (100, 1))
        base[:, 100] = 0.2
        base /= np.linalg.norm(base.astype(np.float32), axis=1, keepdims=True).astype(np.float16)
        keys = [("hub", "P", f"{i}.jpg", 1, 1) for i in range(100_000)]
        ids = self.store.put(keys, base.tobytes())
        w = self.client()
        w.search("red", ids[:10], 0.5, 60)  # warm: model and matrix loaded
        t = time.perf_counter()
        w.search("red", ids, 0.5, 60)
        self.assertLess(time.perf_counter() - t, 0.5)


class Constants(unittest.TestCase):
    def test_constants_are_siglip_base(self):
        # google/siglip-base-patch16-224 model.safetensors: exp(logit_scale), logit_bias
        self.assertAlmostEqual(W.SCALE, 117.3308, places=4)
        self.assertAlmostEqual(W.BIAS, -12.9324, places=4)
        self.assertEqual(W.MODEL, "siglip-base-patch16-224")


class Frames(unittest.TestCase):
    def test_frames_round_trip(self):
        r, w = os.pipe()
        with os.fdopen(w, "wb") as fw:
            W.write_frame(fw, {"op": "x", "n": 1}, b"abc")
        with os.fdopen(r, "rb") as fr:
            self.assertEqual(W.read_frame(fr), ({"op": "x", "n": 1}, b"abc"))


if __name__ == "__main__":
    unittest.main()
