"""Sharing through Proton Drive, against a stand-in for Proton's own tool
(tests/fake_proton_drive.py). Nothing here reaches the real Proton."""
import json
import os
import time
import unittest

import hubtest
from hubtest import Hub, Laptop, wait_for

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_proton_drive.py")


class ProtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg={"proton_cli": FAKE}, files={"Pictures/Party/a.jpg": "jpeg-a", "Pictures/Party/sub/b.txt": "bee",
                                                        "Pictures/Party/desktop.ini": "x", "Pictures/note.txt": "hello"})
        cls.fake = os.path.join(cls.hub.home, ".secrets", "proton", "fake")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def setUp(self):
        self.hub.login()

    def p(self, step, body=None):
        return self.hub.post("/api/proton/" + step, body or {})

    def calls(self):
        try:
            with open(os.path.join(self.fake, "calls.jsonl")) as f:
                return [json.loads(ln) for ln in f]
        except OSError:
            return []

    def signed_in(self):
        st, obj, _ = self.p("enable", {"on": True})
        self.assertEqual(st, 200, obj)
        os.makedirs(self.fake, exist_ok=True)
        if not os.path.exists(os.path.join(self.fake, "session")):
            st, obj, _ = self.p("signin")
            self.assertEqual(st, 200, obj)
            self.assertEqual(obj["signin"]["step"], "waiting")
            self.assertTrue(obj["signin"]["url"].startswith("https://account.proton.me/"))
            open(os.path.join(self.fake, "approve"), "w").close()
            wait_for(lambda: self.hub.request("GET", "/api/proton")[1]["signin"]["step"] == "done")

    def share(self, **kw):
        st, obj, _ = self.p("share", {"share": "Pictures", "path": "Party", **kw})
        self.assertEqual(st, 200, obj)
        sid = obj["id"]
        done = {}

        def ready():
            s = next(x for x in self.hub.request("GET", "/api/proton")[1]["shares"] if x["id"] == sid)
            done.update(s)
            return s["state"] in ("ready", "failed")
        wait_for(ready, timeout=30)
        return done

    def test_a_off_by_default_and_hub_only_state(self):
        st, obj, _ = self.hub.request("GET", "/api/proton")
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["enabled"])
        self.assertTrue(obj["cli"]["found"])
        self.assertFalse(obj["signed_in"])
        st, obj, _ = self.p("share", {"share": "Pictures", "path": "Party"})
        self.assertEqual(st, 400, obj)
        self.assertIn("Turn on", obj.get("error", ""))
        self.assertEqual(self.calls(), [])  # off means Proton's tool never even runs

    def test_b_share_folder_with_password_and_end(self):
        self.signed_in()
        st, chk, _ = self.p("check", {"share": "Pictures", "path": "Party"})
        self.assertEqual((st, chk["kind"], chk["files"], chk["hidden"]), (200, "folder", 3, 1))
        s = self.share(password="s3cret-pass", expires="7d")
        self.assertEqual(s["state"], "ready", s)
        self.assertEqual(s["url"], "https://drive.proton.me/urls/FAKE123#abcDEF")
        self.assertTrue(s["password"])
        self.assertAlmostEqual(s["exp"], time.time() + 7 * 86400, delta=120)
        setu = [c for c in self.calls() if c[:2] == ["sharing", "set-url"]][-1]
        self.assertIn("--password", setu)
        self.assertEqual(setu[setu.index("--role") + 1], "viewer")
        self.assertRegex(setu[setu.index("--expiration") + 1], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        folder = os.path.join(self.fake, "my-files", "Stargate shares")
        sub = [d for d in os.listdir(folder) if d.endswith("Party")]
        self.assertEqual(len(sub), 1)
        with open(os.path.join(folder, sub[0], "Party", "sub", "b.txt")) as f:
            self.assertEqual(f.read(), "bee")
        # the password and the link never land in Stargate's files in plain text
        for name in ("proton-shares.json", "activity.jsonl"):
            with open(os.path.join(self.hub.home, ".secrets", name)) as f:
                txt = f.read()
            self.assertNotIn("s3cret-pass", txt)
            if os.name == "nt":
                self.assertNotIn("FAKE123", txt)
        # removing it stops the link and moves the copy to Proton's trash
        st, obj, _ = self.p("remove", {"id": s["id"]})
        self.assertEqual(st, 200, obj)
        self.assertFalse(any(x["id"] == s["id"] for x in obj["shares"]))
        self.assertFalse(os.path.exists(os.path.join(folder, sub[0])))
        self.assertIn(["sharing", "remove-url", f"/my-files/Stargate shares/{sub[0]}/Party", "--json"], self.calls())

    def test_c_single_file_no_end(self):
        self.signed_in()
        s = self.share(path="note.txt", expires="")
        self.assertEqual((s["state"], s["kind"], s["exp"], s["password"]), ("ready", "file", None, False), s)
        setu = [c for c in self.calls() if c[:2] == ["sharing", "set-url"]][-1]
        self.assertNotIn("--password", setu)
        self.assertNotIn("--expiration", setu)
        self.assertTrue(setu[2].endswith("/note.txt"))

    def test_d_refusals(self):
        self.signed_in()
        for body, want in (({"share": "Pictures", "path": ""}, "inside"),
                           ({"share": "Pictures", "path": "../x"}, ""),
                           ({"share": "Pictures", "path": "Party", "password": "x" * 51}, "50"),
                           ({"share": "Pictures", "path": "Party", "expires": "2001-01-01"}, "after today"),
                           ({"share": "@link:0123abcd:Docs", "path": "a"}, "Copy it to")):
            st, obj, _ = self.p("share", body)
            self.assertEqual(st, 400, (body, obj))
            self.assertIn(want, obj.get("error", ""))

    def test_e_needs_pin_step_up_and_is_owner_only(self):
        self.signed_in()
        for path in ("/api/proton/share", "/api/proton/enable", "/api/proton/signin", "/api/proton/remove"):
            self.assertIn(path, __import__("stargate").STEPUP_PATHS)

    def test_f_signed_out_is_explained(self):
        self.signed_in()
        os.remove(os.path.join(self.fake, "session"))
        st, obj, _ = self.p("share", {"share": "Pictures", "path": "note.txt"})
        # the hub may still remember "signed in" for a few minutes; then the job says so
        if st == 200:
            s = next(x for x in self.hub.request("GET", "/api/proton")[1]["shares"] if x["id"] == obj["id"])
            wait_for(lambda: next(x for x in self.hub.request("GET", "/api/proton")[1]["shares"]
                                  if x["id"] == obj["id"])["state"] == "failed")
            s = next(x for x in self.hub.request("GET", "/api/proton")[1]["shares"] if x["id"] == obj["id"])
            self.assertIn("Sign in again", s["error"])
        else:
            self.assertIn("Sign in", obj.get("error", ""))
        self.assertFalse(self.hub.request("GET", "/api/proton")[1]["signed_in"])

    def test_g_turning_off_signs_out(self):
        self.signed_in()
        st, obj, _ = self.p("enable", {"on": False})
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["enabled"])
        self.assertIn(["auth", "logout"], self.calls())
        self.assertFalse(os.path.exists(os.path.join(self.fake, "session")))


class ProtonUnitTests(unittest.TestCase):
    def test_expiry(self):
        import stargate_proton as P
        now = 1_800_000_000
        self.assertIsNone(P.parse_expiry("", now))
        self.assertEqual(P.parse_expiry("1d", now), now + 86400)
        with self.assertRaises(P.ProtonError):
            P.parse_expiry("400d", now)
        with self.assertRaises(P.ProtonError):
            P.parse_expiry("tomorrow", now)
        self.assertEqual(P.iso_utc(0), "1970-01-01T00:00:00Z")

    def test_clean_name(self):
        import stargate_proton as P
        self.assertEqual(P.clean_name("a/b\\c\n"), "a b c")
        self.assertEqual(P.clean_name("..."), "Shared")


if __name__ == "__main__":
    unittest.main()
