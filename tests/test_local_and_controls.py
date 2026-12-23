"""Folder sizes, text editing, This PC (local only), the connection
switch, device counting, the hub's "This computer" controls, the 5-minute
styled pairing code, this computer's own page for non-hub computers, the
windowless launcher, and the bundled 3D map."""
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import types
import unittest

import hubtest
from hubtest import APP, PIN, Hub, free_port, wait_for


def cookie_of(r):
    return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]


class V17HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={
            "Pictures/top.txt": "x" * 100,
            "Pictures/A/one.bin": "y" * 1000,
            "Pictures/A/B/two.bin": "z" * 2000,
            "Pictures/notes.md": "# Notes\r\nline two\r\n",
            "Pictures/C/D/seed.bin": "q" * 10,
        })
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def stepup(self, cookie=None):
        st, obj, _ = self.hub.post("/api/stepup", {"pin": PIN}, cookie=cookie)
        self.assertEqual(st, 200, obj)

    def pair(self, role="full"):
        h = self.hub
        st, obj, _ = h.post("/api/pair/new", {"role": role})
        self.assertEqual(st, 200, obj)
        tok = obj["url"].rsplit("/", 1)[1]
        # A plain pairing code always makes a new device with its own role,
        # even on the hub computer (only the PIN, the launcher's code and a
        # linked computer's code reuse one). Removed again after the test.
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["device"]["outcome"], "new", obj)
        ck = cookie_of(r)
        self.addCleanup(lambda: self.hub.post("/api/devices/revoke", {"id": ck.split(".", 1)[0]}))
        return ck

    def entry_id(self, share, path, name, cookie=None):
        st, obj, _ = self.hub.post("/api/list", {"share": share, "path": path}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        return next(e["id"] for e in obj["entries"] if e["name"] == name)

    # ---------------------------------------------------------------- folder sizes
    def dirsize(self, path, names):
        def ask():
            st, obj, _ = self.hub.post("/api/dirsize", {"share": "Pictures", "path": path, "names": names})
            self.assertEqual(st, 200, obj)
            return obj if not obj.get("busy") and all(obj["sizes"].get(n) for n in names) else None
        return wait_for(ask, timeout=15)["sizes"]

    def test_folder_sizes_add_up_through_every_level(self):
        s = self.dirsize("", ["A"])["A"]
        self.assertEqual(s["bytes"], 3000)
        self.assertEqual(s["files"], 2)
        self.assertEqual(s["dirs"], 1)
        self.assertFalse(s.get("partial"))
        self.assertEqual(self.dirsize("A", ["B"])["B"]["bytes"], 2000)

    def test_folder_size_counts_again_after_a_change_inside(self):
        self.assertEqual(self.dirsize("", ["C"])["C"]["bytes"], 10)
        st, obj, _ = self.hub.post("/api/text/new", {"share": "Pictures", "path": "C/D", "name": "fresh.txt"})
        self.assertEqual(st, 200, obj)
        tid = obj["entry"]["id"]
        st, obj, _ = self.hub.post("/api/text/open", {"id": tid})
        st, obj, _ = self.hub.post("/api/text/save", {"id": tid, "text": "12345", "stamp": obj["stamp"], "newline": "\n"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(self.dirsize("", ["C"])["C"]["bytes"], 15)  # the top folder too, not only D

    def test_folder_size_refuses_odd_names(self):
        st, obj, _ = self.hub.post("/api/dirsize", {"share": "Pictures", "path": "", "names": ["../..", "A/B", ".."]})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["sizes"], {})

    # ---------------------------------------------------------------- text editing
    def test_edit_keeps_line_endings_and_keeps_the_old_version(self):
        tid = self.entry_id("Pictures", "", "notes.md")
        st, obj, _ = self.hub.post("/api/text/open", {"id": tid})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["newline"], "\r\n")
        self.assertEqual(obj["text"], "# Notes\nline two\n")
        st, saved, _ = self.hub.post("/api/text/save", {"id": tid, "text": "# Notes\nline two\nthree\n", "stamp": obj["stamp"],
                                                        "newline": obj["newline"], "bom": obj["bom"], "keep_original": True})
        self.assertEqual(st, 200, saved)
        with open(os.path.join(self.hub.shares["Pictures"], "notes.md"), "rb") as f:
            self.assertEqual(f.read(), b"# Notes\r\nline two\r\nthree\r\n")
        # the version before the edit is kept with the file's versions (Info)
        st, v, _ = self.hub.post("/api/versions", {"share": "Pictures", "path": "notes.md"})
        self.assertEqual([x["why"] for x in v["versions"]], ["edited"], v)
        # an old stamp: someone else saved meanwhile
        st, obj2, _ = self.hub.post("/api/text/save", {"id": tid, "text": "mine", "stamp": obj["stamp"], "newline": "\n"})
        self.assertEqual(st, 409)
        self.assertTrue(obj2.get("changed"))

    def test_text_that_fails_the_virus_check_is_not_written(self):
        st, obj, _ = self.hub.post("/api/text/new", {"share": "Pictures", "path": "", "name": "evil.txt"})
        self.assertEqual(st, 200, obj)
        tid = obj["entry"]["id"]
        st, o, _ = self.hub.post("/api/text/open", {"id": tid})
        st, obj, _ = self.hub.post("/api/text/save", {"id": tid, "text": "FAKE-VIRUS here", "stamp": o["stamp"], "newline": "\n"})
        self.assertEqual(st, 409, obj)
        self.assertTrue(obj.get("landing"))
        self.assertEqual(os.path.getsize(os.path.join(self.hub.shares["Pictures"], "evil.txt")), 0)
        # nothing of it was ever written next to the file, and the landing zone holds it
        self.assertEqual([n for n in os.listdir(self.hub.shares["Pictures"]) if "evil" in n], ["evil.txt"])
        st, lz, _ = self.hub.request("GET", "/api/landing")
        self.assertTrue(any(i["name"] == "evil.txt" and i.get("kind") == "edit" for i in lz.get("items", [])), lz)

    def test_only_text_files_can_be_made_or_opened_for_editing(self):
        st, obj, _ = self.hub.post("/api/text/new", {"share": "Pictures", "path": "", "name": "run.exe"})
        self.assertEqual(st, 400, obj)
        tid = self.entry_id("Pictures", "A", "one.bin")
        st, obj, _ = self.hub.post("/api/text/open", {"id": tid})
        self.assertEqual(st, 400, obj)

    def test_read_only_folder_cannot_be_edited(self):
        st, obj, _ = self.hub.post("/api/text/new", {"share": "Locked", "path": "", "name": "x.txt"})
        self.assertNotEqual(st, 200, obj)

    def test_view_only_device_cannot_edit(self):
        ck = self.pair("view")
        tid = self.entry_id("Pictures", "", "top.txt", cookie=ck)
        st, obj, _ = self.hub.post("/api/text/open", {"id": tid}, cookie=ck)
        self.assertEqual(st, 403, obj)

    # ---------------------------------------------------------------- This PC
    def test_this_pc_lists_for_the_owner_here_but_not_for_a_view_only_device(self):
        st, obj, _ = self.hub.post("/api/list", {"share": "@pc", "path": ""})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["entries"])
        st, sh, _ = self.hub.request("GET", "/api/shares")
        self.assertTrue(sh.get("pc"))
        ck = self.pair("view")
        st, obj, _ = self.hub.post("/api/list", {"share": "@pc", "path": ""}, cookie=ck)
        self.assertNotEqual(st, 200, obj)
        st, sh, _ = self.hub.request("GET", "/api/shares", cookie=ck)
        self.assertFalse(sh.get("pc"))

    def test_this_pc_never_shows_stargates_own_keys(self):
        import stargate_local
        rel = stargate_local.pc_rel(os.path.join(self.hub.home, ".secrets"))
        st, obj, _ = self.hub.post("/api/list", {"share": "@pc", "path": rel})
        self.assertNotEqual(st, 200, obj)
        parent = stargate_local.pc_rel(self.hub.home)
        st, obj, _ = self.hub.post("/api/list", {"share": "@pc", "path": parent})
        self.assertEqual(st, 200, obj)
        self.assertNotIn(".secrets", [e["name"] for e in obj["entries"]])

    def test_only_a_browser_on_this_computer_counts_as_here(self):
        import stargate
        fake = types.SimpleNamespace(client_ip=lambda: "192.168.1.50", local_addr=lambda: "192.168.1.10")
        self.assertFalse(stargate.Handler.on_this_computer(fake))
        fake = types.SimpleNamespace(client_ip=lambda: "192.168.1.10", local_addr=lambda: "192.168.1.10")
        self.assertTrue(stargate.Handler.on_this_computer(fake))
        fake = types.SimpleNamespace(client_ip=lambda: "127.0.0.1", local_addr=lambda: "")
        self.assertTrue(stargate.Handler.on_this_computer(fake))
        fake = types.SimpleNamespace(client_ip=lambda: "::1", local_addr=lambda: "")
        self.assertTrue(stargate.Handler.on_this_computer(fake))

    # ---------------------------------------------------------------- This computer
    def test_this_computer_status_only_for_the_owner(self):
        st, obj, _ = self.hub.request("GET", "/api/local/status")
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["here"])
        self.assertTrue(obj["online"])
        self.assertIn("counts", obj)
        self.assertEqual([s["name"] for s in obj["shares"]][:1], ["Pictures"])
        ck = self.pair("view")
        st, obj, _ = self.hub.request("GET", "/api/local/status", cookie=ck)
        self.assertEqual(obj, {"here": False})
        st, obj, _ = self.hub.post("/api/local/settings", {"index_contents": True}, cookie=ck)
        self.assertEqual(st, 403)

    def test_adding_a_folder_asks_for_the_pin_and_never_the_keys_folder(self):
        ck = self.pair("full")
        newdir = tempfile.mkdtemp(prefix="sg-extra-")
        st, obj, _ = self.hub.post("/api/local/shares", {"op": "add", "path": newdir, "as": "Extra"}, cookie=ck)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("stepup"))
        self.stepup(ck)
        st, obj, _ = self.hub.post("/api/local/shares", {"op": "add", "path": newdir, "as": "Extra"}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertIn("Extra", [s["name"] for s in obj["shares"]])
        st, obj, _ = self.hub.post("/api/local/shares", {"op": "add", "path": os.path.join(self.hub.home, ".secrets")}, cookie=ck)
        self.assertEqual(st, 400, obj)
        st, obj, _ = self.hub.post("/api/local/shares", {"op": "remove", "name": "Extra"}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertNotIn("Extra", [s["name"] for s in obj["shares"]])

    def test_connection_switch(self):
        ck = self.pair("full")
        st, obj, _ = self.hub.post("/api/local/connection", {"on": False}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["online"])
        st, sh, _ = self.hub.request("GET", "/api/shares", cookie=ck)
        self.assertIs(sh.get("connection"), False)
        # the hub still answers this computer's own browser
        st, obj, _ = self.hub.request("GET", "/api/local/status", cookie=ck)
        self.assertEqual(st, 200)
        # turning it back on opens the hub up again, so it asks for the PIN
        st, obj, _ = self.hub.post("/api/local/connection", {"on": True}, cookie=ck)
        self.assertEqual(st, 403)
        self.stepup(ck)
        st, obj, _ = self.hub.post("/api/local/connection", {"on": True}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["online"])

    # ---------------------------------------------------------------- pairing and device counting
    def test_pairing_code_is_made_on_request_lasts_5_minutes_and_is_styled(self):
        st, obj, _ = self.hub.post("/api/pair/new", {"role": "full"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["expires_in"], 300)
        if obj.get("svg"):
            self.assertIn("qr-styled", obj["svg"])
            self.assertNotIn("style=", obj["svg"])
        tok = obj["url"].rsplit("/", 1)[1]
        exp = self.hub.state()["pairings"][tok]["exp"] if "pairings" in self.hub.state() else None
        if exp:
            self.assertLessEqual(exp - time.time(), 301)

    def test_opening_stargate_again_on_the_hub_reuses_the_same_device(self):
        with open(os.path.join(self.hub.home, ".secrets", "app-token"), encoding="ascii") as f:
            tok = f.read().strip()
        hd = {"Authorization": f"App {tok}"}
        before = len(self.hub.request("GET", "/api/devices")[1]["devices"])
        outcomes = []
        for _ in range(2):
            st, obj, _ = self.hub.post("/api/app/signin", {"page": "computer"}, cookie="", headers=hd)
            self.assertEqual(st, 200, obj)
            self.assertTrue(obj["url"].startswith(f"https://localhost:{self.hub.port}/#/pair/"), obj)
            self.assertTrue(obj["url"].endswith("/computer"))
            code = obj["url"].split("/#/pair/", 1)[1].split("/")[0]
            st, red, _ = self.hub.post("/api/pair/redeem", {"token": code}, cookie="")
            self.assertEqual(st, 200, red)
            outcomes.append(red["device"]["outcome"])
        self.assertIn(outcomes[1], ("same", "reused"))
        st, obj, _ = self.hub.request("GET", "/api/devices")
        devs = obj["devices"]
        self.assertLessEqual(len(devs), before + 1)
        self.assertEqual(len([d for d in devs if d.get("host") == "hub"]), 1)
        self.assertEqual(obj["summary"]["hub_browsers"], 1)
        self.assertIn("(the hub)", [d for d in devs if d.get("host") == "hub"][0]["on"])

    def test_pin_sign_in_never_reuses_a_view_only_device(self):
        # A View-only device paired from a browser on the hub, with the same
        # browser name as the owner's: typing the PIN must still give a Full
        # device.
        h = self.hub
        st, obj, _ = h.post("/api/pair/new", {"role": "view"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="")
        self.assertEqual(obj["role"], "view")
        vid = cookie_of(r).split(".", 1)[0]
        self.addCleanup(lambda: h.post("/api/devices/revoke", {"id": vid}))
        for _ in range(2):
            st, obj, r = h.post("/api/login", {"pin": PIN}, cookie="")
            self.assertEqual(st, 200, obj)
            ck = cookie_of(r)
            self.assertNotEqual(ck.split(".", 1)[0], vid)
            st, me, _ = h.request("GET", "/api/me", cookie=ck)
            self.assertNotEqual(me.get("role"), "view", me)

    def test_app_signin_needs_the_app_token(self):
        st, obj, _ = self.hub.post("/api/app/signin", {}, cookie="", headers={"Authorization": "App nope"})
        self.assertNotEqual(st, 200)


class StreamFramingTests(unittest.TestCase):
    """http.client.IncompleteRead was seen on streamed ZIP and guest
    downloads (Python 3.12, their sandbox). Not reproduced here on 3.12 or
    3.13; this reads the raw bytes and checks the chunked framing by hand,
    strictly, so a malformed stream can't hide behind a lenient client."""

    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/Trip/a.bin": os.urandom(700_000).hex(), "Pictures/Trip/b.txt": "b" * 5000})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def raw_get(self, path, cookie):
        import ssl as _ssl
        h = self.hub
        s = h.ctx().wrap_socket(socket.create_connection(("127.0.0.1", h.port), timeout=30), server_hostname="127.0.0.1")
        s.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{h.port}\r\nCookie: stargate_session={cookie}\r\n"
                   "Connection: close\r\n\r\n").encode())
        buf = bytearray()
        while True:
            try:
                b = s.recv(65536)
            except _ssl.SSLZeroReturnError:
                break
            if not b:
                break
            buf += b
        s.close()
        return bytes(buf)

    def dechunk(self, raw):
        head, _, body = raw.partition(b"\r\n\r\n")
        self.assertIn(b"transfer-encoding: chunked", head.lower())
        self.assertNotIn(b"content-length", head.lower())  # never both
        out, i = bytearray(), 0
        while True:
            j = body.index(b"\r\n", i)
            size = int(body[i:j], 16)  # no extensions, no padding
            self.assertEqual(body[i:j], b"%x" % size)
            i = j + 2
            if size == 0:
                self.assertEqual(body[i:], b"\r\n", "after the last chunk: exactly one CRLF, nothing else")
                return bytes(out)
            out += body[i:i + size]
            self.assertEqual(body[i + size:i + size + 2], b"\r\n", "each chunk ends with CRLF")
            i += size + 2

    def test_zip_stream_is_well_framed(self):
        import zipfile as _zf, io as _io
        st, plan, _ = self.hub.post("/api/zip", {"items": [{"share": "Pictures", "path": "Trip"}]})
        self.assertEqual(st, 200, plan)
        data = self.dechunk(self.raw_get(f"/z/{plan['token']}", self.hub.cookie))
        z = _zf.ZipFile(_io.BytesIO(data))
        self.assertIsNone(z.testzip())
        self.assertEqual(sorted(n.split("/")[-1] for n in z.namelist() if not n.endswith("/")), ["a.bin", "b.txt"])

    # Guest ZIPs go through the same serve_zip() and Chunked writer.


class MemberPageTests(unittest.TestCase):
    """This computer's own page, for a computer that isn't the hub."""

    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.mkdtemp(prefix="stargate-member-")
        with open(os.path.join(cls.home, "config.json"), "w") as f:
            json.dump({"name": "Laptop", "scanner": "none", "require_scan": False, "min_free_mb": 0}, f)
        cls.port = free_port()
        env = dict(os.environ, STARGATE_HOME=cls.home, STARGATE_CONTROL_PORT=str(cls.port), STARGATE_PORT=str(free_port()),
                   PYTHONUNBUFFERED="1")
        cls.log = open(os.path.join(cls.home, "svc.log"), "w")
        cls.proc = subprocess.Popen([sys.executable, os.path.join(APP, "stargate.py"), "--service"], cwd=APP, env=env,
                                    stdout=cls.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        hubtest._LIVE.add(cls.proc)  # ended even if the rest of setUpClass fails

        def up():
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=.3):
                    return True
            except OSError:
                return False
        if not wait_for(up, timeout=20):
            raise RuntimeError(open(os.path.join(cls.home, "svc.log")).read())
        with open(os.path.join(cls.home, ".secrets", "control-token"), encoding="ascii") as f:
            cls.token = f.read().strip()
        cls.cookie = None

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls.log.close()

    def req(self, method, path, body=None, host=None, xs=True, cookie=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if xs and method == "POST":
            h["X-Stargate"] = "1"
        if cookie and self.cookie:
            h["Cookie"] = f"sgc={self.cookie}"
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw or b"{}"), r
        except ValueError:
            return r.status, {"_raw": raw}, r

    def login(self):
        with open(os.path.join(self.home, ".secrets", "control-token"), encoding="ascii") as f:
            tok = f.read().strip()
        st, obj, r = self.req("POST", "/api/m/login", {"k": tok}, cookie=False)
        self.assertEqual(st, 200, obj)
        # the key works once: the launcher's link left in the browser's history is spent
        st, _, _ = self.req("POST", "/api/m/login", {"k": tok}, cookie=False)
        self.assertEqual(st, 403)
        self.cookie = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertIn("HttpOnly", r.getheader("Set-Cookie"))
        self.assertIn("SameSite=Strict", r.getheader("Set-Cookie"))

    def test_page_and_guards(self):
        st, obj, r = self.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"local.js", obj["_raw"])
        self.assertIn("script-src 'self'", r.getheader("Content-Security-Policy"))
        # a web page elsewhere can't use it: wrong host name, no session, no header
        self.assertEqual(self.req("GET", "/", host="evil.example:80")[0], 421)
        self.assertEqual(self.req("GET", "/api/m/status", cookie=False)[0], 401)
        self.assertEqual(self.req("POST", "/api/m/login", {"k": "wrong"}, cookie=False)[0], 403)
        self.login()
        self.assertEqual(self.req("POST", "/api/m/sharing", {"on": False}, xs=False)[0], 403)

    def test_first_run_then_member(self):
        self.login()
        st, obj, _ = self.req("GET", "/api/m/status")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["role"], "none")
        st, obj, _ = self.req("POST", "/api/m/choose", {"role": "member", "name": "Laptop"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["role"], "member")
        self.assertFalse(obj["linked"])
        self.assertEqual(obj["connection"], "unlinked")
        st, obj, _ = self.req("POST", "/api/m/link", {"code": "not a code"})
        self.assertEqual(st, 400, obj)
        st, obj, _ = self.req("GET", "/api/m/folders?rel=")
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["places"])


class LauncherAndStaticTests(unittest.TestCase):
    def test_launcher_has_no_window_and_checks_python(self):
        r = subprocess.run([sys.executable, os.path.join(APP, "stargate_app.py"), "--check"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "ok")
        with open(os.path.join(APP, "stargate_app.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("tkinter", src)

    def test_3d_map_is_bundled_and_nothing_loads_from_outside(self):
        vend = os.path.join(APP, "static", "vendor", "three")
        for n in ("three.bundle.min.js", "LICENSE", "SOURCE.txt"):
            self.assertTrue(os.path.isfile(os.path.join(vend, n)), n)
        import hashlib
        with open(os.path.join(vend, "SHA256SUMS")) as f:
            for line in f:
                want, name = line.split()
                with open(os.path.join(vend, name), "rb") as g:
                    self.assertEqual(hashlib.sha256(g.read()).hexdigest(), want, name)
        url = re.compile(r"""["'`](?:https?:)?//(?!localhost|127\.0\.0\.1)[a-z0-9.-]+\.[a-z]{2,}""", re.I)
        for n in (*hubtest.page_scripts(), "starmap.js", "wormmap.js", "local.js", "index.html", "local.html"):
            with open(os.path.join(APP, "static", n), encoding="utf-8") as f:
                src = f.read()
            self.assertIsNone(url.search(src), n)
        for n in ("index.html", "local.html", "guest.html"):
            with open(os.path.join(APP, "static", n), encoding="utf-8") as f:
                html = f.read()
            self.assertNotRegex(html, r"\sstyle=", n)
            self.assertNotRegex(html, r"<script>(?!</script>)", n)
            self.assertNotRegex(html, r"\son[a-z]+=", n)


if __name__ == "__main__":
    unittest.main()
