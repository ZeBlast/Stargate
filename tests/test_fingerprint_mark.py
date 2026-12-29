"""The green check on the Transfers page: a finished job shows it only when every file it placed
was checked against its original's SHA-256 (all or nothing)."""
import os
import time
import unittest

from hubtest import APP, Hub

import stargate  # noqa: E402


def wait_for(fn, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()


class Verified(unittest.TestCase):
    def test_all_or_nothing(self):
        ok = {"status": "done", "errors": [], "files_done": 3, "results": {"placed": 2, "skipped": 1}, "fp": 2}
        self.assertTrue(stargate.job_verified(ok))
        self.assertFalse(stargate.job_verified({**ok, "fp": 1}), "one file wasn't checked")
        self.assertFalse(stargate.job_verified({**ok, "errors": ["x: failed"]}))
        self.assertFalse(stargate.job_verified({**ok, "results": {"placed": 2, "held": 1}, "fp": 2}))
        self.assertFalse(stargate.job_verified({**ok, "status": "running"}))
        self.assertFalse(stargate.job_verified({**ok, "files_done": 1, "results": {"skipped": 1}, "fp": 0}),
                         "nothing was placed")
        self.assertFalse(stargate.job_verified({k: v for k, v in ok.items() if k != "fp"}), "older jobs show no check")

    def test_a_file_copied_again_counts_once(self):
        job = {}
        a, b = {"src": "Pictures", "rel": "a.jpg"}, {"src": "Pictures", "rel": "b.jpg"}
        stargate.fingerprinted(job, a)
        stargate.fingerprinted(job, a)  # copied again on a retry or after a resume
        self.assertEqual(job["fp"], 1)
        done = {"status": "done", "errors": [], "files_done": 2, "results": {"placed": 2}, **job}
        self.assertFalse(stargate.job_verified(done), "b.jpg was never checked")
        stargate.fingerprinted(job, b)
        self.assertTrue(stargate.job_verified({**done, **job}))


class OnTheHub(unittest.TestCase):
    def job(self, hub, name):
        st, obj, _ = hub.post("/api/jobs", {"kind": "copy", "items": [{"share": "Pictures", "path": name}],
                                            "dest": {"share": "Phone uploads", "path": ""}})
        self.assertEqual(st, 200, obj)
        jid = obj["id"]
        return wait_for(lambda: next((j for j in hub.request("GET", "/api/jobs")[1]["jobs"]
                                      if j["id"] == jid and j["status"] in ("done", "failed")), None))

    def test_copy_is_checked(self):
        hub = Hub(files={"Pictures/a.txt": "alpha"})
        try:
            hub.login()
            j = self.job(hub, "a.txt")
            self.assertEqual(j["status"], "done", j)
            self.assertTrue(j["verified"], j)
            self.assertTrue(os.path.exists(os.path.join(hub.shares["Phone uploads"], "a.txt")))
        finally:
            hub.stop()

    def test_no_check_when_copies_arent_read_back(self):
        hub = Hub(cfg={"verify_copies": False}, files={"Pictures/b.txt": "bravo"})
        try:
            hub.login()
            j = self.job(hub, "b.txt")
            self.assertEqual(j["status"], "done", j)
            self.assertFalse(j["verified"], j)
        finally:
            hub.stop()

    def test_page_shows_it(self):
        import hubtest
        js = hubtest.page_script()
        i = js.index("function jobItemHtml(")
        self.assertIn("j.verified", js[i:i + 3000])
        self.assertIn("fp-ok", js[i:i + 3000])


if __name__ == "__main__":
    unittest.main()
