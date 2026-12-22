"""How much memory and processor time Stargate uses, shown on the
Storage page for the hub and every linked computer."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_resources  # noqa: E402

from hubtest import Hub, Laptop, wait_for  # noqa: E402


class SamplerTests(unittest.TestCase):
    def test_memory_reading_is_plausible(self):
        rss = stargate_resources.rss_bytes()
        self.assertIsNotNone(rss)
        self.assertGreater(rss, 5 << 20)
        self.assertLess(rss, 4 << 30)

    def test_idle_and_busy_are_split(self):
        state = {"busy": False}
        s = stargate_resources.Sampler(busy=lambda: state["busy"])
        s.started -= stargate_resources.WARM  # past the first minute
        s.read()
        time.sleep(0.2)
        s.read()
        state["busy"] = True
        end = time.time() + 0.3
        while time.time() < end:  # burn a little processor time
            sum(i * i for i in range(2000))
        s.read()
        out = s.summary()
        self.assertEqual(out["samples"], 3)
        self.assertEqual(out["idle"]["samples"], 2)
        self.assertEqual(out["busy"]["samples"], 1)
        self.assertGreater(out["busy"]["cpu_avg"], 30, "a busy loop should show a good share of one core")
        self.assertTrue(out["now"]["busy"])
        self.assertEqual(len(out["spark"]), 3)

    def test_only_the_last_hour_is_kept(self):
        s = stargate_resources.Sampler()
        for _ in range(stargate_resources.KEEP + 20):
            s.read()
        self.assertEqual(len(s.samples), stargate_resources.KEEP)

    def test_a_broken_busy_check_counts_as_idle(self):
        s = stargate_resources.Sampler(busy=lambda: 1 / 0)
        s.started -= stargate_resources.WARM
        self.assertFalse(s.read()[3])

    def test_the_first_minute_counts_as_busy(self):
        s = stargate_resources.Sampler()
        self.assertTrue(s.read()[3], "starting up isn't idle")


class StoragePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(env={"STARGATE_RESOURCE_SECONDS": "1"})
        cls.hub.login()
        cls.laptop = Laptop(cls.hub, {"Docs": True}, env={"STARGATE_RESOURCE_SECONDS": "1"})

    @classmethod
    def tearDownClass(cls):
        cls.laptop.stop()
        cls.hub.stop()

    def test_hub_and_linked_computer_report_their_use(self):
        h = self.hub
        h.login()

        def both():
            devs = h.request("GET", "/api/storage", timeout=60)[1].get("devices") or []
            got = {(d.get("resources") or {}).get("pid"): d["resources"] for d in devs if d.get("resources")}
            hub, lap = got.get(h.proc.pid), got.get(self.laptop.proc.pid)
            return (hub, lap) if hub and hub.get("now") and lap and lap.get("now") else None

        r = wait_for(both, timeout=60)
        self.assertTrue(r, self.laptop.read_log())
        for res in r:
            self.assertGreater(res["now"]["rss"], 5 << 20)
            self.assertTrue("idle" in res or "busy" in res, res)
            self.assertGreaterEqual(res["now"]["cpu"], 0)


if __name__ == "__main__":
    unittest.main()
