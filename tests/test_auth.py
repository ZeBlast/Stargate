"""Step-up, session lifetime, pairing codes, PIN rate limiting."""
import json
import os
import time
import unittest

from hubtest import PIN, Hub


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def fresh_session(self):
        """A signed-in device whose PIN step-up has lapsed: pair it with a code."""
        h = self.hub
        h.login()
        st, obj, _ = h.post("/api/pair/new")
        self.assertEqual(st, 200)
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="")
        self.assertEqual(st, 200, obj)
        return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]

    def test_owner_actions_need_step_up(self):
        h = self.hub
        ck = self.fresh_session()  # paired by QR: hasn't typed the PIN
        for path, body in (("/api/pair/new", {}), ("/api/devices/revoke", {"id": "nope"}),
                           ("/api/links/new", {}), ("/api/links/remove", {"id": "nope"}),
                           ("/api/drive/password", {}), ("/api/landing/release", {"id": "0" * 16}),
                           ("/api/cloud/enable", {"on": True}), ("/api/offload/originals", {})):
            st, obj, _ = h.post(path, body, cookie=ck)
            self.assertEqual(st, 403, path)
            self.assertTrue(obj.get("stepup"), path)
        # everyday things don't
        st, _, _ = h.request("GET", "/api/shares", cookie=ck)
        self.assertEqual(st, 200)
        # wrong PIN: refused
        st, obj, _ = h.post("/api/stepup", {"pin": "000000"}, cookie=ck)
        self.assertEqual(st, 403)
        # right PIN: allowed for a while
        st, obj, _ = h.post("/api/stepup", {"pin": PIN}, cookie=ck)
        self.assertEqual(st, 200)
        st, obj, _ = h.post("/api/pair/new", cookie=ck)
        self.assertEqual(st, 200)

    def test_pairing_code_single_use(self):
        h = self.hub
        h.login()
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        self.assertEqual(h.post("/api/pair/redeem", {"token": tok}, cookie="")[0], 200)
        self.assertEqual(h.post("/api/pair/redeem", {"token": tok}, cookie="")[0], 403)

    def test_pair_state_reports_docking(self):
        """The docking page asks whether its code was used; only the owner may ask."""
        h = self.hub
        h.login()
        obj = h.post("/api/pair/new")[1]
        pid, tok = obj["id"], obj["url"].rsplit("/", 1)[1]
        self.assertEqual(len(pid), 16)
        st, obj, _ = h.request("GET", "/api/pair/state?id=" + pid)
        self.assertEqual(st, 200)
        self.assertFalse(obj["docked"])
        self.assertEqual(h.post("/api/pair/redeem", {"token": tok}, cookie="")[0], 200)
        st, obj, _ = h.request("GET", "/api/pair/state?id=" + pid)
        self.assertTrue(obj["docked"])
        self.assertTrue(obj["name"])
        # junk ids and signed-out callers learn nothing
        self.assertFalse(h.request("GET", "/api/pair/state?id=zz")[1]["docked"])
        self.assertNotEqual(h.request("GET", "/api/pair/state?id=" + pid, cookie="")[0], 200)

    def test_pairing_code_expires(self):
        h = self.hub
        h.login()
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        # age it in state.json (the hub re-reads the file when it changes)
        import hashlib
        p = os.path.join(h.home, ".secrets", "state.json")
        with open(p) as f:
            st = json.load(f)
        st["pairing"][hashlib.sha256(tok.encode()).hexdigest()] = time.time() - 1
        with open(p, "w") as f:
            json.dump(st, f)
        self.assertEqual(h.post("/api/pair/redeem", {"token": tok}, cookie="")[0], 403)

    def test_session_expires_and_pin_keeps_device(self):
        h = self.hub
        ck = h.login()
        dev = ck.split(".")[0]
        self.assertEqual(h.request("GET", "/api/shares", cookie=ck)[0], 200)
        p = os.path.join(h.home, ".secrets", "state.json")
        with open(p) as f:
            st = json.load(f)
        st["devices"][dev]["last_seen"] = int(time.time()) - 31 * 86400  # unused for 31 days
        with open(p, "w") as f:
            json.dump(st, f)
        self.assertEqual(h.request("GET", "/api/shares", cookie=ck)[0], 401)
        # signing in again from the same browser keeps the same device
        st_, obj, r = h.post("/api/login", {"pin": PIN}, cookie=ck)
        self.assertEqual(st_, 200)
        new = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(new.split(".")[0], dev)
        self.assertEqual(h.request("GET", "/api/shares", cookie=new)[0], 200)
        # absolute limit
        with open(p) as f:
            st = json.load(f)
        st["devices"][dev]["tok_at"] = int(time.time()) - 181 * 86400
        with open(p, "w") as f:
            json.dump(st, f)
        self.assertEqual(h.request("GET", "/api/shares", cookie=new)[0], 401)
        h.cookie = None


class RateLimitTests(unittest.TestCase):
    def test_pin_rate_limit(self):
        h = Hub()
        try:
            codes = [h.post("/api/login", {"pin": "000000"}, cookie="")[0] for _ in range(6)]
            self.assertEqual(codes[:5], [403] * 5)
            self.assertEqual(codes[5], 429)  # locked out after 5 wrong PINs
            # even the right PIN waits now
            self.assertEqual(h.post("/api/login", {"pin": PIN}, cookie="")[0], 429)
        finally:
            h.stop()


if __name__ == "__main__":
    unittest.main()
