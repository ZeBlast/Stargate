"""Friend hubs (stargate_friends.py): friend codes, offers, and two real hubs sending a folder
to each other over iroh through a relay one of them runs.

The end-to-end tests need Stargate's build of the iroh library (tools/iroh_build/) and the
iroh-relay program (STARGATE_TEST_IROH_RELAY, or iroh-relay on PATH); without them they're
skipped. Everything stays on this machine: the relay listens on 127.0.0.1.
"""
import hashlib
import os
import shutil
import time
import unittest

from hubtest import PIN, Hub

import stargate  # noqa: E402
import stargate_friends as fr  # noqa: E402

fr.bind(stargate)
RELAY_BIN = os.environ.get("STARGATE_TEST_IROH_RELAY") or shutil.which("iroh-relay")
CAN_RUN = fr.iroh_ok() and bool(RELAY_BIN)


def wait_for(fn, timeout=60, every=0.3):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    return fn()


class FriendCodes(unittest.TestCase):
    RELAY = {"u": "https://203.0.113.5:3443/", "q": 7842, "c": "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n",
             "t": "a" * 32}

    def code(self, **kw):
        args = dict(name="Pat's hub", eid="ab" * 32, relay=self.RELAY, secret="s" * 32, exp=time.time() + 60)
        args.update(kw)
        return fr.make_code(args["name"], args["eid"], args["relay"], args["secret"], args["exp"])

    def test_a_code_reads_back(self):
        c = fr.read_code(self.code())
        self.assertEqual(c["id"], "ab" * 32)
        self.assertEqual(c["name"], "Pat's hub")
        self.assertEqual(c["relay"]["u"], "https://203.0.113.5:3443/")

    def test_spaces_and_line_breaks_from_pasting_are_ignored(self):
        code = self.code()
        self.assertEqual(fr.read_code(" " + code[:20] + "\n " + code[20:] + "\n")["id"], "ab" * 32)

    def test_an_expired_code_is_refused(self):
        with self.assertRaisesRegex(stargate.PathError, "expired"):
            fr.read_code(self.code(exp=time.time() - 1))

    def test_damaged_or_foreign_codes_are_refused(self):
        code = self.code()
        for bad in ("hello", code[:-6], "SGF1-!!!!", self.code(eid="not-a-key"),
                    self.code(relay=dict(self.RELAY, u="http://plain.example/")),
                    self.code(relay=dict(self.RELAY, c="not a certificate")),
                    self.code(relay=dict(self.RELAY, t="short"))):
            with self.assertRaises(stargate.PathError, msg=bad[:40]):
                fr.read_code(bad)

    def test_names_lose_control_and_direction_characters(self):
        c = fr.read_code(self.code(name="Pat\u202e\x07 bh  ub" + "x" * 100))
        self.assertNotIn("\u202e", c["name"])
        self.assertNotIn("\x07", c["name"])
        self.assertLessEqual(len(c["name"]), 60)


class OfferPaths(unittest.TestCase):
    def test_paths_stay_inside_their_folder(self):
        self.assertEqual(fr.clean_rel("Trip/Day 1/a.jpg"), "Trip/Day 1/a.jpg")
        for bad in ("../x", "a/../../x", "/etc/passwd", "a//b", ".hidden", "a/.ssh/id", "", "a/" * 40 + "b", None, 5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                fr.clean_rel(bad)

    def test_backslashes_are_folder_separators(self):
        self.assertEqual(fr.clean_rel("Trip\\a.jpg"), "Trip/a.jpg")


@unittest.skipUnless(CAN_RUN, "needs Stargate's iroh library build and iroh-relay")
class TwoHubs(unittest.TestCase):
    """Hub A runs the relay and makes a friend code; hub B adds it. Then they send to each other."""

    @classmethod
    def setUpClass(cls):
        big = os.urandom(3 * 1024 * 1024)
        cls.big_sha = hashlib.sha256(big).hexdigest()
        cls.a = Hub(cfg={"name": "Alex's hub", "friends": {"enabled": True, "relay": {
            "run": True, "public_host": "127.0.0.1", "bind": "127.0.0.1", "port": free_port(), "quic_port": free_udp_port(), "hub_port": free_udp_port(),
            "binary": RELAY_BIN}}},
            files={"Pictures/Trip/a.txt": "aa", "Pictures/Trip/Day 1/b.txt": "bbb", "Pictures/Trip/.hidden": "no",
                   "Pictures/Trip/bad.txt": "FAKE-VIRUS", "Pictures/big.bin": big, "Pictures/note.txt": "hello"})
        cls.b = Hub(cfg={"name": "Bea's hub", "friends": {"enabled": True}})
        for h in (cls.a, cls.b):
            h.login()
            st, obj, _ = h.post("/api/stepup", {"pin": PIN})
            assert st == 200, obj
        assert wait_for(lambda: cls.a.request("GET", "/api/friends")[1].get("running"), 30), cls.a.read_log()[-3000:]
        assert wait_for(lambda: cls.a.request("GET", "/api/friends")[1].get("relay", {}).get("running"), 30)

    @classmethod
    def tearDownClass(cls):
        cls.a.stop()
        cls.b.stop()

    def friends(self, h):
        return h.request("GET", "/api/friends")[1]

    def befriend(self):
        if self.friends(self.a)["friends"]:
            return
        st, obj, _ = self.a.post("/api/friends/code")
        self.assertEqual(st, 200, obj)
        st, ans, _ = self.b.post("/api/friends/add", {"code": obj["code"]})
        self.assertEqual(st, 200, str(ans) + self.b.read_log()[-3000:])
        self.assertEqual(ans["name"], "Alex's hub")

    def test_1_friend_code_makes_both_hubs_friends_once(self):
        st, obj, _ = self.a.post("/api/friends/code")
        self.assertEqual(st, 200, obj)
        st, ans, _ = self.b.post("/api/friends/add", {"code": obj["code"]})
        self.assertEqual(st, 200, str(ans) + self.b.read_log()[-3000:])
        self.assertEqual([f["name"] for f in self.friends(self.b)["friends"]], ["Alex's hub"])
        self.assertEqual([f["name"] for f in self.friends(self.a)["friends"]], ["Bea's hub"])
        # The same code again is refused: it works once.
        st, ans, _ = self.b.post("/api/friends/add", {"code": obj["code"]})
        self.assertEqual(st, 400, ans)
        # B had no relay of its own, so it now uses A's to be found.
        self.assertEqual(self.friends(self.b)["home_relay"], self.friends(self.a)["home_relay"])

    def test_2_a_folder_arrives_only_after_accept_and_virus_check(self):
        self.befriend()
        bid = self.friends(self.a)["friends"][0]["id"]
        st, obj, _ = self.a.post("/api/friends/send", {"to": bid, "items": [{"share": "Pictures", "path": "Trip"},
                                                                         {"share": "Pictures", "path": "big.bin"}]})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["files"], 4, "hidden files are left out")
        inc = wait_for(lambda: self.friends(self.b)["in"], 60)
        self.assertTrue(inc, self.b.read_log()[-3000:])
        self.assertEqual(inc[0]["state"], "waiting")
        dest = os.path.join(self.b.shares["Phone uploads"], "From friends")
        self.assertFalse(os.path.exists(dest), "nothing arrives before Accept")
        st, ans, _ = self.b.post("/api/friends/answer", {"id": inc[0]["id"], "op": "accept"})
        self.assertEqual(st, 200, ans)
        got = wait_for(lambda: self.friends(self.b)["in"][0]["state"] in ("delivered", "partly") and self.friends(self.b)["in"][0], 120)
        self.assertEqual(got["state"], "delivered", str(got) + self.b.read_log()[-3000:])
        [folder] = os.listdir(dest)
        base = os.path.join(dest, folder)
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(base, "Trip", "Day 1", "b.txt")), 30))
        with open(os.path.join(base, "Trip", "a.txt")) as f:
            self.assertEqual(f.read(), "aa")
        self.assertTrue(wait_for(lambda: os.path.exists(os.path.join(base, "big.bin")), 30))
        with open(os.path.join(base, "big.bin"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), self.big_sha)
        self.assertFalse(os.path.exists(os.path.join(base, "Trip", ".hidden")))
        time.sleep(2)
        self.assertFalse(os.path.exists(os.path.join(base, "Trip", "bad.txt")), "the virus check holds it back")
        # The sender hears how it went.
        self.assertTrue(wait_for(lambda: self.friends(self.a)["out"][0]["state"] == "delivered", 30), self.friends(self.a)["out"])

    def test_3_decline_copies_nothing_and_the_sender_hears(self):
        self.befriend()
        aid = self.friends(self.b)["friends"][0]["id"]
        before = set(os.listdir(self.a.shares["Phone uploads"]))
        st, obj, _ = self.b.post("/api/friends/send", {"to": aid, "items": [{"share": "Pictures", "path": ""}]})
        self.assertEqual(st, 400, obj)  # B's Pictures is empty: nothing to send
        os.makedirs(os.path.join(self.b.shares["Pictures"], "Notes"), exist_ok=True)
        with open(os.path.join(self.b.shares["Pictures"], "Notes", "n.txt"), "w") as f:
            f.write("note")
        st, obj, _ = self.b.post("/api/friends/send", {"to": aid, "items": [{"share": "Pictures", "path": "Notes"}]})
        self.assertEqual(st, 200, obj)
        inc = wait_for(lambda: [o for o in self.friends(self.a)["in"] if o["id"] == obj["id"]], 60)
        self.assertTrue(inc)
        st, ans, _ = self.a.post("/api/friends/answer", {"id": obj["id"], "op": "decline"})
        self.assertEqual(st, 200, ans)
        self.assertTrue(wait_for(lambda: [o for o in self.friends(self.b)["out"] if o["id"] == obj["id"]][0]["state"] == "declined", 60))
        self.assertEqual(set(os.listdir(self.a.shares["Phone uploads"])), before)

    def test_4_a_stopped_transfer_picks_up_where_it_stopped(self):
        self.befriend()
        bid = self.friends(self.a)["friends"][0]["id"]
        st, obj, _ = self.a.post("/api/friends/send", {"to": bid, "items": [{"share": "Pictures", "path": "big.bin"}]})
        self.assertEqual(st, 200, obj)
        oid = obj["id"]
        wait_for(lambda: [o for o in self.friends(self.b)["in"] if o["id"] == oid], 60)
        # Half the file is already in B's holding folder, as if a transfer had stopped there.
        with open(os.path.join(self.a.shares["Pictures"], "big.bin"), "rb") as f:
            half = f.read(1536 * 1024)
        hold = os.path.join(self.b.home, "landing", "_friends", oid)
        os.makedirs(hold, exist_ok=True)
        with open(os.path.join(hold, "0.part"), "wb") as f:
            f.write(half)
        st, ans, _ = self.b.post("/api/friends/answer", {"id": oid, "op": "accept"})
        self.assertEqual(st, 200, ans)
        self.assertTrue(wait_for(lambda: [o for o in self.friends(self.b)["in"] if o["id"] == oid][0]["state"] == "delivered", 120),
                        self.b.read_log()[-3000:])
        self.assertIn(f"resumed file 1 of transfer {oid} at {len(half)} bytes", self.b.read_log())

    def test_5_owner_steps_need_the_pin_and_view_devices_cant_send(self):
        h = self.a
        # A device paired by QR code hasn't typed the PIN.
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        for p in ("/api/friends/code", "/api/friends/add", "/api/friends/answer", "/api/friends/settings", "/api/friends/remove"):
            st, obj, _ = h.post(p, {}, cookie=ck)
            self.assertEqual((st, obj.get("stepup")), (403, True), p)
        vtok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        vck = h.post("/api/pair/redeem", {"token": vtok}, cookie="")[2].getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        st, obj, _ = h.post("/api/friends/send", {"to": "x", "items": [{"share": "Pictures", "path": "note.txt"}]}, cookie=vck)
        self.assertEqual(st, 403)
        self.assertEqual(h.request("GET", "/api/friends", cookie=vck)[0], 403)

    def test_6_a_hub_that_isnt_a_friend_is_refused(self):
        stranger = Hub(cfg={"name": "Stranger", "friends": {"enabled": True}})
        try:
            stranger.login()
            stranger.post("/api/stepup", {"pin": PIN})
            # Without a code it can't make A's relay or A trust it: there's nothing to add.
            st, obj, _ = stranger.post("/api/friends/add", {"code": "SGF1-nope"})
            self.assertEqual(st, 400, obj)
            self.assertEqual(self.friends(stranger)["friends"], [])
        finally:
            stranger.stop()


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def free_udp_port():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


if __name__ == "__main__":
    unittest.main()
