"""Live folder updates. The watcher (stargate_live) on its own, then a
real hub: the event stream, what it may say, and to whom."""
import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest

import hubtest
from hubtest import PIN, Hub, wait_for

sys.path.insert(0, hubtest.APP)
import stargate_live  # noqa: E402


def hide(n):
    return n.startswith(".") or n.endswith(".part")


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="stargate-live-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = [1000.0]
        self.live = stargate_live.Live(clock=lambda: self.now[0])
        self.live.stopped = True  # the tests call check() themselves

    def put(self, name, data=b"x"):
        with open(os.path.join(self.dir, name), "wb") as f:
            f.write(data)

    def target(self):
        return stargate_live.Target(("Pictures", ""), full=self.dir, hide=hide)

    def watched(self, owner=("dev", "aaaa0000"), allowed=None, landing=False):
        s = self.live.open(owner)
        self.live.watch(s, self.target(), allowed=allowed, landing=landing)
        self.assertEqual(self.live.check(), [])  # the first look only remembers
        return s

    def events(self, s):
        out = []
        while True:
            ev = s.next(timeout=0)
            if ev is None:
                return out
            out.append(ev)

    def later(self, secs=60):
        self.now[0] += secs

    def test_signature_follows_what_a_listing_shows(self):
        sig = lambda: stargate_live.folder_sig(self.dir, hide)[0]  # noqa: E731
        a = sig()
        self.put(".hidden-temp")
        self.put("upload.part")
        self.assertEqual(sig(), a, "hidden and half-written files don't count")
        self.put("photo.jpg")
        b = sig()
        self.assertNotEqual(a, b)
        os.rename(os.path.join(self.dir, "photo.jpg"), os.path.join(self.dir, "renamed.jpg"))
        c = sig()
        self.assertNotEqual(b, c)
        self.put("renamed.jpg", b"bigger now")
        self.assertNotEqual(sig(), c)
        self.assertEqual(stargate_live.folder_sig(os.path.join(self.dir, "nope"), hide), ("gone", 0))

    def test_added_removed_and_renamed_files_send_one_event_without_names(self):
        s = self.watched()
        self.put("IMG_0001.jpg")
        self.assertEqual(self.live.check(), [("Pictures", "")])
        evs = self.events(s)
        self.assertEqual(evs, [("folder", {"share": "Pictures", "path": "", "gone": False})])
        self.assertNotIn("IMG_0001", json.dumps(evs))
        self.assertEqual(self.live.check(), [], "nothing new: nothing sent")
        os.remove(os.path.join(self.dir, "IMG_0001.jpg"))
        self.later()
        self.assertEqual(self.live.check(), [("Pictures", "")])

    def test_events_wait_in_line_only_once(self):
        s = self.watched()
        for i in range(5):
            self.put(f"f{i}.jpg")
            self.later()
            self.live.check()
        self.assertEqual(len(self.events(s)), 1, "a page that's busy gets one 'changed', not five")

    def test_hidden_temp_files_send_nothing(self):
        s = self.watched()
        self.put(".~upload-in-progress")
        self.later()
        self.assertEqual(self.live.check(), [])
        self.assertEqual(self.events(s), [])

    def test_a_file_growing_in_place_is_seen_by_the_regular_listing(self):
        self.put("video.mp4", b"1")
        s = self.watched()
        t = self.live.targets[("Pictures", "")]
        with open(os.path.join(self.dir, "video.mp4"), "ab") as f:
            f.write(b"more")
        old = time.time() - 3600  # the folder's own time didn't move (and isn't fresh)
        os.utime(self.dir, (old, old))
        t.dir_mtime = os.stat(self.dir).st_mtime_ns
        self.assertEqual(self.live.check(), [], "not due for a listing yet")
        self.later(stargate_live.FULL_MIN + 0.1)
        self.assertEqual(self.live.check(), [("Pictures", "")])
        self.assertEqual(len(self.events(s)), 1)

    def test_a_deleted_folder_says_gone(self):
        sub = os.path.join(self.dir, "Trip")
        os.makedirs(sub)
        s = self.live.open(("dev", "aaaa0000"))
        self.live.watch(s, stargate_live.Target(("Pictures", "Trip"), full=sub, hide=hide))
        self.live.check()
        os.rmdir(sub)
        self.live.check()
        self.assertEqual(self.events(s), [("folder", {"share": "Pictures", "path": "Trip", "gone": True})])

    def test_losing_access_stops_events_and_says_gone(self):
        ok = [True]
        s = self.watched(allowed=lambda: ok[0])
        ok[0] = False
        self.put("secret.txt")
        self.live.check()
        self.assertEqual(self.events(s), [("folder", {"share": "Pictures", "path": "", "gone": True})])
        self.assertIsNone(s.target)
        self.assertEqual(self.live.watching(), [], "nobody may watch it: it isn't looked at any more")
        self.put("secret-2.txt")
        self.later()
        self.live.check()
        self.assertEqual(self.events(s), [])

    def test_only_watched_folders_are_looked_at_and_shared_by_pages(self):
        a = self.watched(owner=("dev", "aaaa0000"))
        b = self.live.open(("dev", "bbbb0000"))
        self.live.watch(b, self.target())
        self.assertEqual(self.live.watching(), [("Pictures", "")])
        self.assertIs(a.target, b.target, "two pages on one folder share one check")
        self.live.watch(a, None)
        self.live.watch(b, None)
        self.assertEqual(self.live.watching(), [])

    def test_linked_computer_folder_is_asked_for_and_waits_after_a_failure(self):
        entries = [{"name": "a.txt", "dir": False, "size": 1, "mtime": 5}]
        calls = []

        def remote():
            calls.append(1)
            if entries is None:
                raise OSError("offline")
            return list(entries)
        s = self.live.open(("dev", "aaaa0000"))
        self.live.watch(s, stargate_live.Target(("@link:12345678:Docs", ""), remote=remote))
        self.live.check()
        entries.append({"name": "b.txt", "dir": False, "size": 2, "mtime": 6})
        self.assertEqual(self.live.check(), [], "not asked again before its time")
        self.later(stargate_live.LINK_MIN + 0.1)
        self.assertEqual(self.live.check(), [("@link:12345678:Docs", "")])
        self.assertEqual(len(self.events(s)), 1)
        n = len(calls)
        self.live.nudge(links=True)
        self.later(1.1)
        self.live.check()
        self.assertEqual(len(calls), n + 1, "a change made through the hub asks again within a second")

    def test_landing_events_go_only_to_pages_that_asked(self):
        a = self.watched(landing=True)
        b = self.live.open(("dev", "bbbb0000"))
        self.live.publish_landing()
        self.assertEqual(self.events(a), [("landing", {})])
        self.assertEqual(self.events(b), [])

    def test_streams_per_device_are_capped(self):
        owner = ("dev", "cccc0000")
        first = self.live.open(owner)
        for _ in range(stargate_live.MAX_PER_OWNER):
            self.live.open(owner)
        self.assertTrue(first.closed, "the oldest stream of a device makes room")
        self.assertEqual(sum(1 for s in self.live.streams.values() if s.owner == owner), stargate_live.MAX_PER_OWNER)
        self.assertIsNone(self.live.get(first.id, owner))
        other = self.live.open(("dev", "dddd0000"))
        self.assertIsNone(self.live.get(other.id, owner), "a stream answers only to its own device")


class SSE:
    """Reads a /api/live stream the way a browser's EventSource does."""

    def __init__(self, hub, path="/api/live", cookie=None, headers=None):
        self.c = http.client.HTTPSConnection("127.0.0.1", hub.port, context=hub.ctx(), timeout=10)
        h = {"Host": f"127.0.0.1:{hub.port}", "Accept": "text/event-stream"}
        ck = hub.cookie if cookie is None else cookie
        if ck:
            h["Cookie"] = f"stargate_session={ck}"
        h.update(headers or {})
        self.c.request("GET", path, headers=h)
        self.sock = self.c.sock  # http.client lets go of it on "Connection: close"; the response still reads it
        self.r = self.c.getresponse()
        self.status = self.r.status
        self.id = None
        if self.status == 200:
            ev = self.next(10)
            assert ev and ev[0] == "hello", ev
            self.id = ev[1]["id"]

    def next(self, timeout=8):
        """The next event as (name, data), or None if none came in time."""
        self.sock.settimeout(timeout)
        name, data = "message", []
        try:
            while True:
                line = self.r.fp.readline()
                if not line:
                    return ("closed", None)
                line = line.decode().rstrip("\n")
                if not line:
                    if data:
                        return name, json.loads("\n".join(data))
                    name = "message"
                    continue
                if line.startswith(":") or line.startswith("retry:"):
                    continue
                k, _, v = line.partition(": ")
                if k == "event":
                    name = v
                elif k == "data":
                    data.append(v)
        except (socket.timeout, TimeoutError):
            return None

    def until(self, kind, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            ev = self.next(max(0.1, end - time.time()))
            if ev is None or ev[0] == "closed":
                return ev
            if ev[0] == kind:
                return ev
        return None

    def close(self):
        for x in (self.r, self.c, self.sock):
            try:
                x.close()
            except OSError:
                pass


def cookie_of(r):
    return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]


class LiveHubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/old.jpg": "x", "Pictures/Private/secret.txt": "s", "Pictures/Party/a.jpg": "a"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def stream(self, **kw):
        s = SSE(self.hub, **kw)
        self.addCleanup(s.close)
        return s

    def watch(self, s, share=None, path="", landing=False, cookie=None, expect=200):
        body = {"id": s.id, "landing": landing}
        if share is not None:
            body.update(share=share, path=path)
        st, obj, _ = self.hub.post("/api/live/watch", body, cookie=cookie)
        self.assertEqual(st, expect, obj)
        return obj

    def stepup(self, cookie=None):
        st, obj, _ = self.hub.post("/api/stepup", {"pin": PIN}, cookie=cookie)
        assert st == 200, obj

    def pair(self, role="full"):
        h = self.hub
        self.stepup()
        st, obj, _ = h.post("/api/pair/new", {"role": role})
        self.assertEqual(st, 200, obj)
        st, obj, r = h.post("/api/pair/redeem", {"token": obj["url"].rsplit("/", 1)[1]}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        ck = cookie_of(r)
        return ck, ck.split(".", 1)[0]

    def test_only_signed_in_devices_get_a_stream(self):
        no = SSE(self.hub, cookie="")
        no.close()
        self.assertEqual(no.status, 401)
        s = self.stream()
        self.assertEqual(s.r.getheader("Content-Type").split(";")[0], "text/event-stream")
        self.assertEqual(s.r.getheader("Cache-Control"), "no-store")
        # the watch request is a change of state: same-origin header needed
        st, _, _ = self.hub.request("POST", "/api/live/watch", {"id": s.id, "share": "Pictures"},
                                    headers={"X-Stargate": "0"})
        self.assertEqual(st, 403)

    def test_a_file_written_by_anything_shows_up_without_names_in_the_event(self):
        s = self.stream()
        self.assertTrue(self.watch(s, "Pictures")["watching"])
        time.sleep(1.2)  # the watcher has looked once
        with open(os.path.join(self.hub.shares["Pictures"], "from-the-network-drive.jpg"), "wb") as f:
            f.write(b"jpeg")
        t0 = time.time()
        ev = s.until("folder", 6)
        self.assertIsNotNone(ev, "no event within 6 s")
        self.assertLess(time.time() - t0, 4)
        self.assertEqual(ev[1], {"share": "Pictures", "path": "", "gone": False})
        self.assertNotIn("network-drive", json.dumps(ev))
        os.remove(os.path.join(self.hub.shares["Pictures"], "from-the-network-drive.jpg"))
        self.assertIsNotNone(s.until("folder", 6), "removing it is seen too")

    def test_phone_backup_updates_the_airlock_and_the_folder(self):
        s = self.stream()
        self.watch(s, "Phone uploads", "", landing=True)
        time.sleep(1.2)
        st, obj, _ = self.hub.request("PUT", "/api/upload", b"photo bytes",
                                      headers={"X-Share": "Phone%20uploads", "X-Path": "", "X-Name": "IMG_0042.jpg"})
        self.assertEqual(st, 200, obj)
        got = set()
        end = time.time() + 8
        while time.time() < end and got != {"landing", "folder"}:
            ev = s.next(max(0.1, end - time.time()))
            if ev and ev[0] in ("landing", "folder"):
                got.add(ev[0])
        self.assertEqual(got, {"landing", "folder"})
        st, land, _ = self.hub.request("GET", "/api/landing")
        self.assertEqual(st, 200, land)
        names = [x["name"] for x in land["recent"]]
        self.assertIn("IMG_0042.jpg", names, "the Airlock shows what just went through")
        self.assertTrue(all(x["delivered"] for x in land["recent"]))

    def test_a_hidden_folder_cant_be_watched_and_losing_access_ends_events(self):
        ck, dev = self.pair()
        self.stepup()
        st, obj, _ = self.hub.post("/api/access", {"dev": dev, "share": "Pictures", "path": "Private", "level": "none"})
        self.assertEqual(st, 200, obj)
        s = self.stream(cookie=ck)
        self.watch(s, "Pictures", "Private", cookie=ck, expect=404)
        self.watch(s, "Pictures", "Party", cookie=ck)
        time.sleep(1.2)
        self.stepup()
        st, obj, _ = self.hub.post("/api/access", {"dev": dev, "share": "Pictures", "path": "Party", "level": "none"})
        self.assertEqual(st, 200, obj)
        with open(os.path.join(self.hub.shares["Pictures"], "Party", "new.jpg"), "wb") as f:
            f.write(b"x")
        ev = s.until("folder", 6)
        self.assertEqual(ev[1], {"share": "Pictures", "path": "Party", "gone": True}, "answered like a missing folder")
        with open(os.path.join(self.hub.shares["Pictures"], "Party", "new2.jpg"), "wb") as f:
            f.write(b"x")
        self.assertIsNone(s.until("folder", 3), "and nothing after that")

    def test_a_stream_belongs_to_its_device(self):
        ck, _ = self.pair()
        mine = self.stream()
        self.watch(mine, "Pictures", cookie=ck, expect=404)

    def test_view_only_device_gets_folders_but_not_the_landing_zone(self):
        ck, _ = self.pair("view")
        s = self.stream(cookie=ck)
        obj = self.watch(s, "Pictures", landing=True, cookie=ck)
        self.assertEqual((obj["watching"], obj["landing"]), (True, False))

    def test_signing_out_ends_the_stream(self):
        ck, _ = self.pair()
        s = self.stream(cookie=ck)
        # earlier tests wrote into Pictures: let that settle before watching
        # (a folder changed in the last 2 s is looked at again), so news
        # after the logout can only be about the new file
        time.sleep(2.5)
        self.watch(s, "Pictures", cookie=ck)
        st, _, _ = self.hub.post("/api/logout", {}, cookie=ck)
        self.assertEqual(st, 200)
        with open(os.path.join(self.hub.shares["Pictures"], "after-logout.jpg"), "wb") as f:
            f.write(b"x")
        ev = s.until("folder", 6)
        self.assertTrue(ev is None or ev[0] == "closed", ev)

    def test_guest_link_gets_live_updates_for_its_folder_only(self):
        h = self.hub
        st, link, _ = h.post("/api/guests/new", {"share": "Pictures", "path": "Party", "for": "1h"})
        self.assertEqual(st, 200, link)
        st, obj, r = h.post("/g/api/open", {"t": link["url"].split("#t=", 1)[1]}, cookie="")
        self.assertEqual(st, 200, obj)
        gck = r.getheader("Set-Cookie").split(";", 1)[0]
        s = self.stream(path="/g/api/live", cookie="", headers={"Cookie": gck})
        self.assertEqual(s.status, 200)
        g = lambda body: h.request("POST", "/g/api/live/watch", body, cookie="", headers={"Cookie": gck})  # noqa: E731
        self.assertEqual(g({"id": s.id, "path": "../Private"})[0], 404)
        self.assertEqual(g({"id": "someone-elses", "path": ""})[0], 404)
        st, obj, _ = g({"id": s.id, "path": ""})
        self.assertEqual(st, 200, obj)
        time.sleep(1.2)
        with open(os.path.join(h.shares["Pictures"], "Party", "guest-sees.jpg"), "wb") as f:
            f.write(b"x")
        self.assertIsNotNone(s.until("folder", 6))
        st, obj, _ = h.post("/api/guests/revoke", {"id": link["id"]})
        self.assertEqual(st, 200, obj)
        ev = s.next(6)
        self.assertTrue(ev is not None and ev[0] == "closed", "stopping the link ends its stream")


if __name__ == "__main__":
    unittest.main()
