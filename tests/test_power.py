"""Keep awake (stargate_power): an optional setting, off by default, that asks the PC not to
sleep by itself while the hub has transfers, wormholes or a backup to do."""
import json
import os
import sys
import tempfile
import time
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

import stargate_power  # noqa: E402
from stargate_jobs import Jobs  # noqa: E402

from hubtest import Hub  # noqa: E402


class FakeBackend:
    name = "fake"

    def __init__(self):
        self.calls = []

    def start(self):
        self.calls.append("start")

    def poke(self):
        self.calls.append("poke")

    def stop(self):
        self.calls.append("stop")


class KeepAwakeUnit(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]
        self.b = FakeBackend()
        self.ka = stargate_power.KeepAwake(backend=self.b, enabled=False, clock=lambda: self.t[0])

    def test_off_by_default_asks_nothing(self):
        self.ka.want("transfers")
        self.ka.tick()
        self.assertEqual(self.b.calls, [])
        self.assertFalse(self.ka.status()["active"])

    def test_on_holds_only_while_there_is_work(self):
        self.ka.set_enabled(True)
        self.assertEqual(self.b.calls, [], "no work, nothing asked")
        self.ka.want("transfers")
        self.assertEqual(self.b.calls, ["start"])
        self.assertTrue(self.ka.status()["active"])
        self.ka.want("backup")
        self.ka.want("transfers", False)
        self.assertEqual(self.b.calls, ["start"], "still one reason left")
        self.ka.want("backup", False)
        self.assertEqual(self.b.calls, ["start", "stop"])
        self.assertFalse(self.ka.status()["active"])

    def test_turning_the_setting_off_lets_it_sleep_at_once(self):
        self.ka.set_enabled(True)
        self.ka.want("transfers")
        self.ka.set_enabled(False)
        self.assertEqual(self.b.calls, ["start", "stop"])

    def test_repeats_every_30_seconds(self):
        self.ka.set_enabled(True)
        self.ka.want("transfers")
        self.t[0] = 10
        self.ka.tick()
        self.assertEqual(self.b.calls, ["start"])
        self.t[0] = 31
        self.ka.tick()
        self.assertEqual(self.b.calls, ["start", "poke"])

    def test_hold_context(self):
        self.ka.set_enabled(True)
        with self.ka.hold("backup"):
            self.assertTrue(self.ka.status()["active"])
        self.assertFalse(self.ka.status()["active"])
        self.assertEqual(self.ka.status()["reasons"], [])

    def test_backend_error_never_raises(self):
        class Broken(FakeBackend):
            def start(self):
                raise OSError("nope")
        ka = stargate_power.KeepAwake(backend=Broken(), enabled=True)
        ka.want("transfers")  # no exception
        self.assertFalse(ka.status()["active"])

    def test_no_backend(self):
        ka = stargate_power.KeepAwake(backend=None, enabled=True)
        ka.backend = None
        ka.want("transfers")
        st = ka.status()
        self.assertFalse(st["supported"])
        self.assertFalse(st["active"])

    def test_platform_backend_commands(self):
        b = stargate_power.platform_backend()
        if b is not None and isinstance(b, stargate_power._Process):
            self.assertIn(str(os.getpid()), " ".join(b.args), "the helper ends when the hub does")


class JobsBusy(unittest.TestCase):
    def test_busy_counts_scheduled_and_queued_not_paused(self):
        import threading
        gate = threading.Event()
        path = os.path.join(tempfile.mkdtemp(), "jobs.json")
        jobs = Jobs(path, lambda j, ctl: gate.wait(5))
        self.assertFalse(jobs.busy())
        j = jobs.add({"kind": "copy", "items": [], "dest": {}, "run_at": time.time() + 3600})
        self.assertEqual(j["status"], "scheduled")
        self.assertTrue(jobs.busy(), "a Tonight transfer counts")
        jobs.action(j["id"], "pause")
        self.assertFalse(jobs.busy(), "a paused one doesn't")
        gate.set()


class KeepAwakeHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_setting_is_off_until_turned_on(self):
        st, obj, _ = self.hub.request("GET", "/api/local/status")
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["keep_awake"])
        self.assertFalse(obj["keep_awake_now"]["on"])
        self.assertFalse(obj["keep_awake_now"]["active"])
        with open(os.path.join(self.hub.home, "config.json"), encoding="utf-8") as f:
            self.assertIs(json.load(f)["keep_awake"], False)
        st, obj, _ = self.hub.post("/api/local/settings", {"keep_awake": True})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["keep_awake"])
        self.assertTrue(obj["keep_awake_now"]["on"])
        with open(os.path.join(self.hub.home, "config.json"), encoding="utf-8") as f:
            self.assertIs(json.load(f)["keep_awake"], True)
        st, obj, _ = self.hub.post("/api/local/settings", {"keep_awake": False})
        self.assertFalse(obj["keep_awake"])
        self.assertFalse(obj["keep_awake_now"]["active"])


if __name__ == "__main__":
    unittest.main()
