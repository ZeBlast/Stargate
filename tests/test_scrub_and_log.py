"""Two fixes found on a live hub.

  1  The weekly integrity check doesn't ask a computer that dials out (the
     VM). Its locked-down profile doesn't take the "scrub" request, and the
     hub asked again every minute, refused every minute ("! integrity check:
     Not allowed on this computer" in hub.log). A computer that says no (the
     Android app) is asked again a day later, and doesn't stop the others.
  2  hub.log is written a line at a time. Output to a file was kept in 8 KB
     pieces, so the log was hours behind and lost its last lines whenever
     the hub was stopped.
"""
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest

from hubtest import APP, wait_for

import stargate
import stargate_remote


class Stop(Exception):
    pass


class ScrubSkipsTheVM(unittest.TestCase):
    def run_once(self, links, rounds=1, refuse=()):
        asked = []
        ticks = []

        def sleep(_):
            ticks.append(1)
            if len(ticks) > rounds:
                raise Stop

        def call_json(lid, op, args, wait=0):
            asked.append((lid, op))
            if lid in refuse:  # as the Android app answers
                raise stargate.LinkError(403, "A phone's folders are read only, and that isn't available on a phone")
            return {}

        fake = {
            "CFG": {"_shares": {}, "name": "Hub", "scrub_tick": 0},
            "SCRUB": types.SimpleNamespace(due=lambda cid, every: cid != "hub", record=lambda *a: []),
            "LINKS": types.SimpleNamespace(summary=lambda include_cloud=True: links, call_json=call_json),
            "SCRUB_REFUSED": {},
            "get_hashes": lambda: None,
            "scrub_should_wait": lambda: False,
        }
        saved = {k: getattr(stargate, k) for k in fake}
        saved_sleep = stargate.time.sleep
        try:
            for k, v in fake.items():
                setattr(stargate, k, v)
            stargate.time.sleep = sleep
            with self.assertRaises(Stop):
                stargate.scrub_loop()
        finally:
            for k, v in saved.items():
                setattr(stargate, k, v)
            stargate.time.sleep = saved_sleep
        return asked

    def test_the_vm_is_not_asked_a_laptop_still_is(self):
        asked = self.run_once([
            {"id": "vm000001", "name": "Cloud VM", "online": True, "remote": True},
            {"id": "lap00001", "name": "Laptop", "online": True},
            {"id": "lap00002", "name": "Old laptop", "online": False},
        ])
        self.assertEqual(asked, [("lap00001", "scrub")])

    def test_a_computer_that_says_no_is_asked_once_a_day_and_the_rest_still_are(self):
        """The Android app's read-only folders said no every minute too, and
        each refusal ended the round before the computers after it."""
        links = [{"id": "aphone01", "name": "Pixel", "online": True},
                 {"id": "lap00001", "name": "Laptop", "online": True}]
        asked = self.run_once(links, rounds=3, refuse={"aphone01"})
        self.assertEqual(asked, [("aphone01", "scrub"), ("lap00001", "scrub"),
                                 ("lap00001", "scrub"), ("lap00001", "scrub")])

    def test_the_vm_would_refuse_it(self):
        """Why: the VM's profile allows only what it lists, and leaves the scrub out on purpose."""
        self.assertNotIn("scrub", stargate_remote.READ_OPS)
        self.assertNotIn("scrub", stargate_remote.INBOX_OPS)


class LogALineAtATime(unittest.TestCase):
    def test_a_line_reaches_the_file_while_the_hub_still_runs(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "hub.log")
            # print(), as the hub's messages are (stderr is a line at a time already)
            code = ("import stargate, time; stargate.utf8_output(); print('started'); "
                    "print('  ! something worth knowing'); time.sleep(60)")
            env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
            env.update(STARGATE_HOME=d, PYTHONIOENCODING="utf-8")  # as the launcher starts it
            with open(log, "ab") as f:
                p = subprocess.Popen([sys.executable, "-c", code], cwd=APP, env=env,
                                     stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            try:
                def text():
                    with open(log, encoding="utf-8", errors="replace") as f:
                        return f.read()
                got = wait_for(lambda: "something worth knowing" in text(), timeout=30)
                self.assertTrue(got, "nothing in the log while it runs:\n" + text())
                self.assertIn("started", text())
            finally:
                p.kill()
                p.wait(10)


if __name__ == "__main__":
    unittest.main()
