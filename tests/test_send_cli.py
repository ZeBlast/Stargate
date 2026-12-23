"""stargate.py --send, and the "Send to > Stargate" entry in File Explorer: files (and folders)
go to the hub through the landing zone's virus check, into <upload folder>/From <computer>."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from hubtest import APP, Hub, Laptop

import stargate_local  # noqa: E402


def wait_for(fn, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()


def make_files():
    d = tempfile.mkdtemp(prefix="sg-send-")
    os.makedirs(os.path.join(d, "Trip", "Day 1"))
    for rel, data in (("note.txt", "hello"), ("Trip/a.txt", "aa"), ("Trip/Day 1/b.txt", "bbb"),
                      ("Trip/.hidden", "no"), ("bad.txt", "FAKE-VIRUS")):
        with open(os.path.join(d, rel), "w") as f:
            f.write(data)
    return d


class SendFromHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def run_send(self, *paths):
        env = dict(self.hub.env)
        return subprocess.run([sys.executable, os.path.join(APP, "stargate.py"), "--send", *paths], cwd=APP, env=env,
                              capture_output=True, text=True, timeout=120)

    def test_files_and_folders_arrive_after_the_virus_check(self):
        d = make_files()
        r = self.run_send(os.path.join(d, "note.txt"), os.path.join(d, "Trip"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        dest = os.path.join(self.hub.shares["Phone uploads"], "From Test hub")
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(dest, "Trip", "Day 1", "b.txt"))), r.stdout)
        with open(os.path.join(dest, "note.txt")) as f:
            self.assertEqual(f.read(), "hello")
        self.assertTrue(os.path.exists(os.path.join(dest, "Trip", "a.txt")))
        self.assertFalse(os.path.exists(os.path.join(dest, "Trip", ".hidden")), "hidden files are left out")

    def test_a_file_not_sent_ends_with_an_error_code(self):
        # The Send to window stays open on errorlevel 1, so the person sees why.
        d = make_files()
        open(os.path.join(d, "empty.txt"), "w").close()
        r = self.run_send(os.path.join(d, "empty.txt"), os.path.join(d, "note.txt"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("1 of 2 weren't sent", r.stdout)

    def test_a_virus_is_held(self):
        d = make_files()
        r = self.run_send(os.path.join(d, "bad.txt"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        held = wait_for(lambda: [it for it in self.hub.request("GET", "/api/landing")[1]["items"]
                                 if it["name"] == "bad.txt" and it["status"] == "blocked"])
        self.assertTrue(held)
        self.assertEqual(held[0]["from"], "Test hub")

    def test_needs_the_app_token(self):
        st, obj, _ = self.hub.post("/api/app/send", b"abc", cookie="", headers={"X-Name": "x.txt"})
        self.assertEqual(st, 401, obj)

    def test_missing_file_fails(self):
        r = self.run_send("/no/such/file.txt")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Not found", r.stdout + r.stderr)


class SendFromLaptop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.laptop = Laptop(cls.hub, name="Work laptop")

    @classmethod
    def tearDownClass(cls):
        cls.laptop.stop()
        cls.hub.stop()

    def test_laptop_sends_to_the_hub(self):
        d = make_files()
        out = self.laptop.run("--send", os.path.join(d, "note.txt"), os.path.join(d, "Trip"))
        self.assertIn("sent", out)
        dest = os.path.join(self.hub.shares["Phone uploads"], "From Work laptop")
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(dest, "Trip", "Day 1", "b.txt"))), out)
        # the file is in place a moment before its landing record goes
        left = lambda: self.hub.request("GET", "/api/landing")[1]["items"]  # noqa: E731
        wait_for(lambda: not left())
        self.assertEqual(left(), [], "nothing held")


class SendToMenu(unittest.TestCase):
    def test_script_runs_send_with_the_chosen_files(self):
        txt = stargate_local.sendto_script(r"C:\Python\python.exe", r"C:\Stargate")
        self.assertIn(r'"C:\Python\python.exe" "C:\Stargate', txt)
        self.assertIn("stargate.py\" --send %*", txt)
        self.assertTrue(txt.startswith("@echo off\r\nchcp 65001 >nul\r\n"), "UTF-8 paths, like C:\\Users\\Zoë")

    def test_a_percent_sign_in_a_folder_name_is_kept(self):
        txt = stargate_local.sendto_script(r"C:\Py%TEMP%\python.exe", r"C:\Users\Zoë\100% Stargate")
        self.assertIn(r'"C:\Py%%TEMP%%\python.exe"', txt)
        self.assertIn(r'cd /d "C:\Users\Zoë\100%% Stargate"', txt)
        self.assertIn("--send %*", txt, "the chosen files still pass through")

    def test_only_on_windows(self):
        if os.name == "nt":
            self.skipTest("Windows has the menu")
        self.assertFalse(stargate_local.sendto_available())
        with self.assertRaises(ValueError):
            stargate_local.set_sendto(True)

    def test_turning_it_on_and_off(self):
        appdata = tempfile.mkdtemp()
        with mock.patch.object(stargate_local.os, "name", "nt"), mock.patch.dict(os.environ, {"APPDATA": appdata}):
            p = stargate_local.sendto_path()
            self.assertTrue(p.endswith(os.path.join("SendTo", "Stargate.cmd")))
            stargate_local.set_sendto(True)
            self.assertTrue(stargate_local.sendto_on())
            stargate_local.set_sendto(False)
            self.assertFalse(stargate_local.sendto_on())


if __name__ == "__main__":
    unittest.main()
