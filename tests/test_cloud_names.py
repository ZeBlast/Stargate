"""A Google account is named after its email (alex@gmail.com ->
alex@gmail) when no name was typed, and older accounts still called
"Google Drive" get the same name at the next start. Google itself is
stood in for: nothing here reaches the internet."""
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_cloud  # noqa: E402

TOKEN = json.dumps({"access_token": "ya29.old", "refresh_token": "1//refresh", "token_type": "Bearer"})


class EmailLabel(unittest.TestCase):
    def test_drops_only_the_last_part_of_the_domain(self):
        self.assertEqual(stargate_cloud.email_label("alex@gmail.com"), "alex@gmail")
        self.assertEqual(stargate_cloud.email_label("  alex@school.edu "), "alex@school")
        self.assertEqual(stargate_cloud.email_label("a.b@mail.example.co.uk"), "a.b@mail.example.co")

    def test_not_an_email_gives_nothing(self):
        for bad in (None, "", "no-at-sign.com", "alex@localhost", "a@b@c.com", "alex@gmail."):
            self.assertIsNone(stargate_cloud.email_label(bad), bad)

    def test_fits_the_name_limit(self):
        self.assertLessEqual(len(stargate_cloud.email_label("x" * 60 + "@gmail.com")), 40)


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class GoogleEmail(unittest.TestCase):
    """google_email(), with urlopen standing in for Google."""

    def setUp(self):
        self.calls = []
        p = mock.patch.object(stargate_cloud, "TEST_ROOT", None)
        p.start()
        self.addCleanup(p.stop)

    def run_with(self, answer):
        def fake(req, timeout=None):
            self.calls.append((req.full_url, dict(req.header_items()), req.data))
            return answer(req)
        with mock.patch.object(urllib.request, "urlopen", fake):
            return stargate_cloud.google_email(TOKEN, ("cid.apps.googleusercontent.com", "sec"))

    def test_asks_drive_about_with_the_access_key(self):
        email = self.run_with(lambda req: Reply(b'{"user": {"emailAddress": "alex@gmail.com"}}'))
        self.assertEqual(email, "alex@gmail.com")
        self.assertEqual(len(self.calls), 1)
        url, headers, _ = self.calls[0]
        self.assertEqual(url, stargate_cloud.ABOUT_USER_URL)
        self.assertTrue(url.startswith("https://www.googleapis.com/"))
        self.assertEqual(headers["Authorization"], "Bearer ya29.old")

    def test_expired_access_key_is_refreshed_once(self):
        def answer(req):
            if req.full_url == stargate_cloud.TOKEN_URL:
                return Reply(b'{"access_token": "ya29.new"}')
            if dict(req.header_items())["Authorization"] == "Bearer ya29.old":
                raise urllib.error.HTTPError(req.full_url, 401, "expired", {}, None)
            return Reply(b'{"user": {"emailAddress": "alex@school.edu"}}')
        self.assertEqual(self.run_with(answer), "alex@school.edu")
        self.assertEqual([c[0] for c in self.calls],
                         [stargate_cloud.ABOUT_USER_URL, stargate_cloud.TOKEN_URL, stargate_cloud.ABOUT_USER_URL])
        self.assertTrue(stargate_cloud.TOKEN_URL.startswith("https://oauth2.googleapis.com/"))
        self.assertIn(b"grant_type=refresh_token", self.calls[1][2])

    def test_any_failure_is_none_not_an_error(self):
        def offline(req):
            raise urllib.error.URLError("no internet")
        self.assertIsNone(self.run_with(offline))
        self.assertIsNone(self.run_with(lambda req: Reply(b"not json")))
        self.assertIsNone(self.run_with(lambda req: Reply(b'{"user": {}}')))

    def test_refused_other_than_expiry_is_not_retried(self):
        def answer(req):
            raise urllib.error.HTTPError(req.full_url, 403, "forbidden", {}, None)
        self.assertIsNone(self.run_with(answer))
        self.assertEqual(len(self.calls), 1)

    def test_the_test_stand_in_for_drive_never_reaches_google(self):
        with mock.patch.object(stargate_cloud, "TEST_ROOT", "/tmp/x"), \
                mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("reached the network")):
            self.assertIsNone(stargate_cloud.google_email(TOKEN, ("cid", "sec")))


class FakeProc:
    def __init__(self, token):
        self.stdout = iter(["Paste the following into your remote machine --->\n", token + "\n", "<---End paste\n"])

    def wait(self):
        return 0


class Naming(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sg-1723-")
        os.makedirs(os.path.join(self.dir, "secrets"))
        broker = types.SimpleNamespace(links=lambda: [], attach=lambda *a: None, detach=lambda *a: None)
        self.cfg = {"cloud_enabled": True}
        self.c = stargate_cloud.Cloud(self.dir, os.path.join(self.dir, "secrets"), os.path.join(self.dir, "cache"),
                                      self.cfg, types.SimpleNamespace(), broker, None, None, (), (), None)
        self.c.data["client"] = {"id": "1-a.apps.googleusercontent.com", "secret": stargate_cloud.protect("sec")}
        for p in (mock.patch.object(stargate_cloud.CloudAccount, "check", lambda self: None),
                  mock.patch.object(stargate_cloud.Cloud, "_checker", lambda self: None)):
            p.start()
            self.addCleanup(p.stop)
        self.asked = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def google(self, email):
        def fake(token, client):
            self.asked.append((json.loads(token)["refresh_token"], client[0]))
            return email
        return mock.patch.object(stargate_cloud, "google_email", fake)

    def sign_in(self, typed, email):
        sig = {"step": "waiting", "url": None, "error": None,
               "label": (typed or self.c._next_label())[:40], "auto": not typed,
               "access": "read", "proc": FakeProc(TOKEN), "out": [], "lid": None}
        with self.google(email):
            self.c._signin_read(sig)
        self.assertEqual(sig["step"], "done", sig["error"])
        return self.c.accounts[sig["lid"]]

    def saved(self):
        with open(self.c.path, encoding="utf-8") as f:
            return json.load(f)["accounts"]

    def test_no_name_typed_takes_the_email(self):
        a = self.sign_in("", "alex@gmail.com")
        self.assertEqual(a.name, "alex@gmail")
        self.assertEqual(self.saved()[a.lid]["email"], "alex@gmail.com")
        self.assertEqual(self.asked, [("1//refresh", "1-a.apps.googleusercontent.com")])
        b = self.sign_in("", "alex@school.edu")
        self.assertEqual(b.name, "alex@school")

    def test_a_typed_name_wins_and_google_isnt_asked(self):
        a = self.sign_in("School", "alex@school.edu")
        self.assertEqual(a.name, "School")
        self.assertEqual(self.asked, [])
        self.assertNotIn("email", self.saved()[a.lid])

    def test_without_an_answer_the_old_default_name_stays(self):
        a = self.sign_in("", None)
        self.assertEqual(a.name, "Google Drive")

    def old_account(self, lid, label, **extra):
        self.c.data.setdefault("accounts", {})[lid] = {"label": label, "access": "read", "added": 1, "folders": [],
                                                       "token": stargate_cloud.protect(TOKEN), **extra}

    def start(self, email):
        names = []
        real = stargate_cloud.Cloud._name_from_email
        with self.google(email), mock.patch.object(stargate_cloud.Cloud, "_name_from_email",
                                                   lambda s, accts: (names.append(len(accts)), real(s, accts))):
            self.c.start()
            if getattr(self.c, "naming", None):
                self.c.naming.join(10)  # it runs in the background; wait while Google is still stood in for
        return names

    def test_older_default_named_accounts_are_named_at_start(self):
        self.old_account("aaaa0001", "Google Drive")
        self.old_account("aaaa0002", "School")
        self.old_account("aaaa0003", "Google Drive 3", email="kept@gmail.com")
        self.assertEqual(self.start("alex@gmail.com"), [1])  # only the one still called "Google Drive"
        names = {lid: a.name for lid, a in self.c.accounts.items()}
        self.assertEqual(names, {"aaaa0001": "alex@gmail", "aaaa0002": "School", "aaaa0003": "Google Drive 3"})
        self.assertEqual(self.saved()["aaaa0001"]["email"], "alex@gmail.com")

    def test_offline_at_start_leaves_it_for_next_time(self):
        self.old_account("aaaa0001", "Google Drive 2")
        self.start(None)
        self.assertEqual(self.c.accounts["aaaa0001"].name, "Google Drive 2")
        self.assertNotIn("email", self.c.data["accounts"]["aaaa0001"])

    def test_drive_turned_off_asks_google_nothing(self):
        self.cfg["cloud_enabled"] = False
        self.old_account("aaaa0001", "Google Drive")
        self.assertEqual(self.start("alex@gmail.com"), [])
        self.assertEqual(self.asked, [])

    def test_renamed_meanwhile_keeps_the_owners_name(self):
        self.old_account("aaaa0001", "Google Drive")
        self.start(None)  # loads the account; Google doesn't answer this time
        a = self.c.accounts["aaaa0001"]
        a.rec["label"] = "Mine"
        with self.google("alex@gmail.com"):
            self.c._name_from_email([a])
        self.assertEqual(a.name, "Mine")

    def test_signing_out_forgets_the_email(self):
        a = self.sign_in("", "alex@gmail.com")
        self.c.forget_index = lambda *a, **k: None
        try:
            self.c.signout(a.lid)
        except Exception:
            pass  # the rest of sign-out (cache, search) isn't set up here
        self.assertNotIn(a.lid, self.c.data.get("accounts", {}))


if __name__ == "__main__":
    unittest.main()
