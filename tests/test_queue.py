"""The hub's one low-priority background queue."""
import os
import sys
import threading
import time
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)
import stargate_queue as sq  # noqa: E402


class QueueTests(unittest.TestCase):
    def test_worker_count_is_min_2_cores_minus_1(self):
        self.assertEqual([sq.worker_count(c) for c in (1, 2, 3, 4, 16)], [1, 1, 2, 2, 2])

    def test_concurrency_never_goes_over_the_workers(self):
        q = sq.BackgroundQueue(workers=2)
        live, peak, lock = [0], [0], threading.Lock()

        def job():
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.05)
            with lock:
                live[0] -= 1
        tasks = [q.submit("sizes", job) for _ in range(10)]
        for t in tasks:
            t.wait(10)
        self.assertEqual(peak[0], 2)
        self.assertEqual(q.depth()["done"], 10)

    def test_interactive_work_holds_the_queue_back(self):
        q = sq.BackgroundQueue(workers=1)
        gate, ran = threading.Event(), []

        def page_request():
            gate.wait(5)
            return "thumb"
        th = threading.Thread(target=lambda: ran.append(q.interactive_call(page_request)))
        th.start()
        time.sleep(0.1)
        t = q.submit("thumbs", lambda: ran.append("background"))
        time.sleep(0.3)
        d = q.depth()
        self.assertEqual((d["waiting"], d["interactive"], ran), (1, 1, []))  # waits while someone is waiting
        gate.set()
        th.join(5)
        t.wait(5)
        self.assertEqual(ran, ["thumb", "background"])

    def test_priority_newest_first_and_no_duplicates(self):
        q = sq.BackgroundQueue(workers=1)
        order, gate = [], threading.Event()
        q.submit("x", gate.wait, 5)  # keeps the one worker busy while the rest are queued
        time.sleep(0.1)
        for n in ("a", "b", "c"):
            q.submit("sizes", order.append, n, lifo=True, key=("sizes", n))
        q.submit("sizes", order.append, "c-again", lifo=True, key=("sizes", "c"))  # already waiting
        q.submit("convert", order.append, "convert", prio=sq.NORMAL)
        self.assertEqual(q.depth()["by_kind"], {"sizes": 3, "convert": 1})
        gate.set()
        self.assertTrue(q.idle(5))
        self.assertEqual(order, ["convert", "c", "b", "a"])

    def test_errors_reach_whoever_waits(self):
        q = sq.BackgroundQueue(workers=1)
        t = q.submit("scrub", lambda: 1 / 0)
        with self.assertRaises(ZeroDivisionError):
            t.wait(5)
        self.assertEqual(q.submit("scrub", lambda: 7).wait(5), 7)


class HubQueueTests(unittest.TestCase):
    """Thumbnails made ahead of time, and the depth on the Storage page."""

    def test_listing_a_folder_makes_its_thumbnails_in_the_background(self):
        from PIL import Image
        import io
        files = {}
        for i in range(6):
            buf = io.BytesIO()
            Image.new("RGB", (300, 200), (i * 40, 90, 160)).save(buf, "JPEG")
            files[f"Pictures/p{i}.jpg"] = buf.getvalue()
        import hubtest
        hub = hubtest.Hub(files=files)
        self.addCleanup(hub.stop)
        hub.login()
        cache = os.path.join(hub.home, ".cache", "thumbs")

        def n_thumbs():
            try:
                return sum(len(fs) for _r, _d, fs in os.walk(cache))
            except OSError:
                return 0
        self.assertEqual(n_thumbs(), 0)
        st, obj, _ = hub.post("/api/list", {"share": "Pictures", "path": ""})
        self.assertEqual(st, 200, obj)
        self.assertTrue(hubtest.wait_for(lambda: n_thumbs() >= 6, timeout=20), n_thumbs())
        st, obj, _ = hub.request("GET", "/api/storage")
        self.assertEqual(st, 200, obj)
        hub_row = next(d for d in obj["devices"] if d.get("dev") == "hub")
        q = hub_row["resources"]["queue"]
        self.assertEqual(q["workers"], sq.worker_count())
        self.assertGreaterEqual(q["done"], 6)
        self.assertIn("waiting", q)


if __name__ == "__main__":
    unittest.main()
