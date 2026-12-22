"""A busy or hung worker never holds up Search; big
libraries keep their band; turning it on again waits for a setup that
couldn't stop yet; a full-screen game counts as someone at the PC; a smart
part that fails leaves the normal results alone."""
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate_smart  # noqa: E402
import stargate_smart_worker as W  # noqa: E402

try:
    import numpy
except ImportError:  # pragma: no cover
    numpy = None


def colour(r, g, b):
    return bytes((r, g, b)) * (224 * 224)


def hooks(**kw):
    base = dict(timeline=lambda before, limit: [], hub_image=lambda e: None, remote_image=lambda e: None,
                link_state=lambda d: "ok", link_name=lambda d: d, busy=lambda: False,
                idle_seconds=lambda: 10 ** 6, fullscreen=lambda: False, submit=lambda fn: fn(),
                index_ready=lambda: True)
    base.update(kw)
    return types.SimpleNamespace(**base)


@unittest.skipIf(numpy is None, "the worker needs numpy")
class WorkerSearch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="smart-review-")
        self.db = os.path.join(self.dir, "smart.db")
        self.store = stargate_smart.SmartStore(self.db, W.MODEL)
        self.w = stargate_smart.WorkerClient(self.db, self.dir, idle=600, env={"STARGATE_SMART_FAKE": "1"})

    def tearDown(self):
        self.w.close()
        self.store.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_search_with_200k_ids_keeps_working(self):
        vecs = self.w.embed([colour(250, 10, 10), colour(10, 250, 10)])
        red, green = self.store.put([("hub", "P", "r.jpg", 1, 1), ("hub", "P", "g.jpg", 1, 1)], vecs)
        ids = list(range(10 ** 6, 10 ** 6 + 200_000)) + [red, green]  # ids that no longer have vectors, too
        hits, total = self.w.search("red", ids, 0.5, 60)
        self.assertEqual([h[0] for h in hits], [red])
        self.assertEqual(total, 1)
        self.assertEqual(self.w.deaths, 0)

    def test_search_doesnt_wait_long_for_a_busy_worker(self):
        self.w.hello()
        held, release = threading.Event(), threading.Event()

        def hung_batch():  # a batch whose card driver stopped answering
            with self.w.lock:
                held.set()
                release.wait(30)
        t = threading.Thread(target=hung_batch, daemon=True)
        t.start()
        held.wait(5)
        try:
            start = time.monotonic()
            with self.assertRaises(TimeoutError):
                self.w.search("red", [1], 0.5, 60, timeout=15)
            self.assertLess(time.monotonic() - start, stargate_smart.SEARCH_WAIT + 1)
        finally:
            release.set()
            t.join(5)


@unittest.skipIf(numpy is None, "the worker needs numpy")
class SmartLifecycle(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="smart-review-home-")
        self.secrets = os.path.join(self.home, ".secrets")
        os.makedirs(self.secrets)
        self.old_env = os.environ.get("STARGATE_SMART_FAKE")
        os.environ["STARGATE_SMART_FAKE"] = "1"
        self.smarts = []

    def tearDown(self):
        for sm in self.smarts:
            sm.stop()
        if self.old_env is None:
            os.environ.pop("STARGATE_SMART_FAKE", None)
        else:
            os.environ["STARGATE_SMART_FAKE"] = self.old_env
        shutil.rmtree(self.home, ignore_errors=True)

    def make(self, **kw):
        sm = stargate_smart.Smart(self.home, self.secrets, {"smart_poll_seconds": 1}, hooks(), **kw)
        self.smarts.append(sm)
        return sm

    def test_turning_on_again_waits_for_the_last_setup_to_end(self):
        release = threading.Event()
        old = threading.Thread(target=release.wait, args=(30,), daemon=True)  # pip that couldn't be stopped
        old.start()
        sm = self.make(after=old)
        sm.start()
        time.sleep(1.5)
        self.assertEqual(sm.state, "setting up")
        self.assertIn("last setup", sm.message)
        self.assertFalse(os.path.exists(os.path.join(self.secrets, "smart.db")))
        release.set()
        deadline = time.monotonic() + 20
        while sm.state != "ready" and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(sm.state, "ready", sm.message)

    def test_full_screen_app_closes_the_gates(self):
        sm = self.make()
        sm.hooks = hooks(fullscreen=lambda: True)
        self.assertFalse(sm.gates_open())
        sm.hooks = hooks()
        self.assertTrue(sm.gates_open())


class HubSmartResults(unittest.TestCase):
    """The band can't take the normal results down with it."""

    def test_smart_part_failing_gives_no_band_not_an_error(self):
        import stargate
        old = stargate.SMART, stargate.SEARCH

        class Broken:
            def photo_candidates(self, p):
                raise RuntimeError("database is locked")

        stargate.SMART = types.SimpleNamespace(ready=lambda: True)
        stargate.SEARCH = Broken()
        try:
            r = stargate.smart_results({"terms": ["red"]}, {}, lambda e, d: True, lambda e, d: e)
        finally:
            stargate.SMART, stargate.SEARCH = old
        self.assertIsNone(r)

    def test_fullscreen_app_answers_a_bool(self):
        import stargate
        self.assertIsInstance(stargate.fullscreen_app(), bool)


if __name__ == "__main__":
    unittest.main()
