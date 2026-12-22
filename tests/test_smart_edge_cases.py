"""A closed worker client starts no new worker;
turning off answers at once; a hub photo that's briefly missing is tried
again; offline computers are named; an idle PC check before reading the
whole timeline; restricted devices don't see the hub's photo count."""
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


def hooks(**kw):
    base = dict(timeline=lambda before, limit: [], hub_image=lambda e: None, remote_image=lambda e: None,
                link_state=lambda d: "ok", link_name=lambda d: d, busy=lambda: False,
                idle_seconds=lambda: 10 ** 6, fullscreen=lambda: False, submit=lambda fn: fn(),
                index_ready=lambda: True)
    base.update(kw)
    return types.SimpleNamespace(**base)


def row(name, dev="hub"):
    return {"id": 1, "dev": dev, "share": "Pictures", "path": name, "parent": "", "name": name,
            "size": 10, "mtime": 100, "date": 100}


@unittest.skipIf(numpy is None, "the worker needs numpy")
class ClosedClient(unittest.TestCase):
    def test_closed_client_starts_no_worker(self):
        d = tempfile.mkdtemp(prefix="smart-minor-")
        store = stargate_smart.SmartStore(os.path.join(d, "smart.db"), W.MODEL)
        w = stargate_smart.WorkerClient(os.path.join(d, "smart.db"), d, env={"STARGATE_SMART_FAKE": "1"})
        try:
            w.hello()
            w.close()  # turned off
            with self.assertRaises(Exception):
                w.search("red", [1], 0.5, 60)
            self.assertIsNone(w.proc)
        finally:
            w.close()
            store.close()
            shutil.rmtree(d, ignore_errors=True)


class SmartUnit(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="smart-minor-home-")
        self.secrets = os.path.join(self.home, ".secrets")
        os.makedirs(self.secrets)
        self.sm = stargate_smart.Smart(self.home, self.secrets, {}, hooks())
        self.sm.store = stargate_smart.SmartStore(os.path.join(self.secrets, "smart.db"), W.MODEL)
        self.sm.state = "ready"

    def tearDown(self):
        self.sm.store.close()
        shutil.rmtree(self.home, ignore_errors=True)

    def test_hub_photo_missing_for_a_moment_is_tried_again(self):
        self.sm.hooks = hooks(hub_image=lambda e: None)  # its drive was unplugged
        self.sm._batch([row("a.jpg")], set())
        self.assertNotIn(self.sm.key(row("a.jpg")), self.sm.failed)

    def test_broken_hub_photo_is_not_tried_again(self):
        self.sm.hooks = hooks(hub_image=lambda e: b"not a photo")
        self.sm._batch([row("a.jpg")], set())
        self.assertIn(self.sm.key(row("a.jpg")), self.sm.failed)

    def test_offline_computer_is_named(self):
        self.sm.hooks = hooks(timeline=lambda before, limit: [row("a.jpg", dev="lap")],
                              link_state=lambda d: "offline", link_name=lambda d: "Laptop")
        self.sm._pass()
        self.assertEqual(self.sm.status()["offline"], ["Laptop"])
        self.assertEqual(self.sm.status()["waiting"], [])

    def test_someone_at_the_pc_doesnt_cost_a_timeline_read_every_minute(self):
        reads = []

        def timeline(before, limit):
            reads.append(1)
            return [row("a.jpg")]
        self.sm.hooks = hooks(timeline=timeline, idle_seconds=lambda: 0)
        self.sm._pass()
        self.sm._pass()
        self.sm._pass()
        self.assertEqual(len(reads), 1)
        self.assertIn("away", self.sm.message)


class Hub(unittest.TestCase):
    def test_turning_off_answers_at_once_and_next_start_waits(self):
        import stargate
        old = stargate.SMART, stargate.SMART_LAST
        done = threading.Event()
        stargate.SMART = types.SimpleNamespace(remove_all=lambda: (time.sleep(2), done.set()))
        try:
            t = time.monotonic()
            stargate.stop_smart()
            self.assertLess(time.monotonic() - t, 1)
            self.assertIsNone(stargate.SMART)
            self.assertTrue(stargate.SMART_LAST.is_alive())  # what a new Smart waits for
            stargate.SMART_LAST.join(10)
            self.assertTrue(done.is_set())
        finally:
            stargate.SMART, stargate.SMART_LAST = old

    def test_restricted_device_doesnt_see_the_hubs_photo_count(self):
        import stargate
        old = stargate.SMART, stargate.SEARCH, stargate.req_dev
        stargate.SMART = types.SimpleNamespace(ready=lambda: True, search=lambda t, rows, limit: ([], 0),
                                               status=lambda: {"done": 1, "total": 5})
        stargate.SEARCH = types.SimpleNamespace(photo_candidates=lambda p: [])
        try:
            args = ({"terms": ["red"]}, {}, lambda e, d: True, lambda e, d: e)
            stargate.req_dev = lambda: None
            self.assertEqual(stargate.smart_results(*args)["progress"], {"done": 1, "total": 5})
            stargate.req_dev = lambda: "phone"
            self.assertIsNone(stargate.smart_results(*args)["progress"])
        finally:
            stargate.SMART, stargate.SEARCH, stargate.req_dev = old




class TestHubsIgnoreFullScreen(unittest.TestCase):
    """A full-screen app on the machine running the tests (a game, a video)
    closes smart search's gate by design; test hubs must not depend on it."""

    def test_test_hubs_get_the_switch(self):
        import hubtest
        src = open(hubtest.__file__, encoding="utf-8").read()
        self.assertIn("STARGATE_TEST_IGNORE_FULLSCREEN", src)

    def test_switch_makes_fullscreen_app_false(self):
        import stargate
        old = os.environ.get("STARGATE_TEST_IGNORE_FULLSCREEN")
        os.environ["STARGATE_TEST_IGNORE_FULLSCREEN"] = "1"
        try:
            self.assertFalse(stargate.fullscreen_app())
        finally:
            if old is None:
                os.environ.pop("STARGATE_TEST_IGNORE_FULLSCREEN", None)
            else:
                os.environ["STARGATE_TEST_IGNORE_FULLSCREEN"] = old


if __name__ == "__main__":
    unittest.main()
