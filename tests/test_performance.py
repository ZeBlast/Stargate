"""Three speed-ups, each with its safety property checked.

  1  A deposit on the VM no longer walks the whole Inbox to check the quota:
     the count is reused for MEASURE_EVERY seconds and deliveries are added
     as they land. A refusal is always made on a fresh count, and checking
     and reserving space is one step (two deposits can't share the last of it).
  2  The hub's listen queue has room for a phone's burst of connections.
  3  The app's own files carry an ETag: an unchanged file is a 304, not the
     whole file again; a changed one is served at once.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

from hubtest import APP

sys.path.insert(0, APP)
import stargate_remote  # noqa: E402


class FakeResponse:
    def __init__(self, data):
        self.status, self.buf = 200, io.BytesIO(data)

    def read(self, n=-1):
        return self.buf.read(n)


class FakeConn:
    def __init__(self, data):
        self.data = data

    def request(self, *a, **k):
        pass

    def getresponse(self):
        return FakeResponse(self.data)

    def close(self):
        pass


class FakeAgent:
    def __init__(self, data):
        self.data, self.conns = data, set()

    def conn(self, timeout=None):
        return FakeConn(self.data)

    def headers(self):
        return {}


class Clean:
    def scan(self, path):
        return "clean", ""


class InboxQuota(unittest.TestCase):
    def setUp(self):
        import stargate
        self.base = tempfile.mkdtemp(prefix="stargate-1722-")
        self.pub, self.inbox, self.landing = (os.path.join(self.base, n) for n in ("pub", "inbox", "landing"))
        for d in (self.pub, self.inbox, self.landing):
            os.makedirs(d)
        cfg = {"_shares": {"Published": self.pub, "Inbox": self.inbox}, "landing_dir": self.landing,
               "remote": {"published": "Published", "inbox": "Inbox", "inbox_quota_gb": 0.01, "deposit_max_gb": 0.001}}
        self.h = types.SimpleNamespace(cfg=cfg, scanner=Clean(), safe_filename=stargate.safe_filename,
                                       hidden=stargate.hidden_name, kind_of=stargate.kind_of,
                                       log_event=lambda *a, **k: None,
                                       PathError=stargate.PathError, Damaged=stargate.Damaged, resolve=stargate.resolve)
        self.p = stargate_remote.Profile(self.h, {"hub": "https://100.100.9.1:8767"})
        self.walks = 0
        real = self.p._tree_bytes

        def counting(path):
            self.walks += 1
            return real(path)
        self.p._tree_bytes = counting

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def deposit(self, name, data):
        args = {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "data": "x"}
        with contextlib.redirect_stdout(io.StringIO()):
            return json.loads(self.p.deposit(FakeAgent(data), args)[1])["deposit"]

    def on_disk(self):
        return sum(os.path.getsize(os.path.join(r, f)) for d in (self.inbox, self.landing)
                   for r, _, fs in os.walk(d) for f in fs)

    def test_deposits_reuse_one_count(self):
        for i in range(10):
            self.assertEqual(self.deposit(f"f{i}.bin", os.urandom(1000 + i)), "delivered")
        self.assertEqual(self.walks, 2)  # Inbox + landing zone, counted once
        self.assertEqual(self.p.used(), self.on_disk())  # kept exact by adding each delivery

    def test_same_content_twice_is_not_counted_twice(self):
        data = os.urandom(5000)
        self.deposit("a.bin", data)
        self.deposit("a.bin", data)  # kept once
        self.assertEqual(self.p.used(), self.on_disk())

    def test_count_is_refreshed_after_a_while(self):
        self.p.used()
        self.p._measured[1] -= stargate_remote.MEASURE_EVERY + 1
        with open(os.path.join(self.inbox, "dropped-in.bin"), "wb") as f:
            f.write(b"x" * 4321)
        self.assertEqual(self.p.used(), self.on_disk())

    def test_refusal_is_made_on_a_fresh_count(self):
        big = os.path.join(self.inbox, "big.bin")
        with open(big, "wb") as f:
            f.write(b"\0" * (self.p.quota - 100))
        with self.assertRaises(OSError):
            self.p.space(1000)
        os.remove(big)  # someone moves it out of the Inbox
        self.p.space(1000)  # accepted now, without waiting for the count to expire

    def test_check_and_reserve_are_one_step(self):
        half = self.p.quota // 2 + 1
        self.p.max_file = self.p.quota
        self.p.space(half, reserve="a")
        with self.assertRaises(OSError):
            self.p.space(half, reserve="b")
        self.assertEqual(self.p.open, {"a": half})

    def test_reservation_released_after_a_failed_deposit(self):
        bad = b"declared one thing"
        with self.assertRaises(Exception), contextlib.redirect_stdout(io.StringIO()):
            self.p.deposit(FakeAgent(b"sent another!!!!!!"), {"name": "x.txt", "size": len(bad),
                                                               "sha256": hashlib.sha256(bad).hexdigest(), "data": "x"})
        self.assertEqual(self.p.open, {})
        self.assertEqual(self.p.used(), self.on_disk())


class ListenQueue(unittest.TestCase):
    def test_room_for_a_burst(self):
        import stargate
        for cls in (stargate.Server, stargate.TLSServer, stargate.ChannelServer):
            self.assertGreaterEqual(cls.request_queue_size, 64, cls.__name__)


class Recorder:
    """Enough of a request handler for Handler.serve_static."""

    def __init__(self, headers=None):
        self.headers, self.status, self.sent, self.wfile = headers or {}, None, {}, io.BytesIO()

    def send_response(self, code):
        self.status = code

    def send_header(self, k, v):
        self.sent[k] = v

    def end_headers(self):
        pass


class StaticFiles(unittest.TestCase):
    def setUp(self):
        import stargate
        self.sg = stargate
        self.dir = tempfile.mkdtemp(prefix="stargate-1722-static-")
        self.old = stargate.STATIC_DIR
        stargate.STATIC_DIR = self.dir
        for n, body in (("index.html", b"<html>app</html>"), ("app.js", b"console.log(1)")):
            with open(os.path.join(self.dir, n), "wb") as f:
                f.write(body)

    def tearDown(self):
        self.sg.STATIC_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)

    def get(self, path, etag=None):
        r = Recorder({"If-None-Match": etag} if etag else {})
        self.sg.Handler.serve_static(r, path)
        return r

    def test_unchanged_file_is_a_304_without_a_body(self):
        first = self.get("/app.js")
        self.assertEqual((first.status, first.wfile.getvalue()), (200, b"console.log(1)"))
        etag = first.sent["ETag"]
        self.assertEqual(first.sent["Cache-Control"], "no-cache")  # still asked every time
        again = self.get("/app.js", etag)
        self.assertEqual((again.status, again.wfile.getvalue()), (304, b""))
        self.assertEqual(again.sent["ETag"], etag)

    def test_changed_file_is_served_at_once(self):
        etag = self.get("/app.js").sent["ETag"]
        p = os.path.join(self.dir, "app.js")
        with open(p, "wb") as f:
            f.write(b"console.log(22)")
        st = os.stat(p)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))  # a coarse clock can't hide the change
        r = self.get("/app.js", etag)
        self.assertEqual((r.status, r.wfile.getvalue()), (200, b"console.log(22)"))
        self.assertNotEqual(r.sent["ETag"], etag)

    def test_headers_unchanged_otherwise(self):
        r = self.get("/")
        self.assertEqual(r.sent["Content-Security-Policy"], self.sg.APP_CSP)
        self.assertTrue(r.sent["Content-Type"].startswith("text/html"))
        self.assertEqual(r.sent["Content-Length"], str(len(b"<html>app</html>")))
        head = Recorder()
        self.sg.Handler.serve_static(head, "/", head=True)
        self.assertEqual((head.status, head.wfile.getvalue()), (200, b""))

    def test_outside_paths_still_fall_back_to_the_app(self):
        r = self.get("/../../secret.txt")
        self.assertEqual(r.wfile.getvalue(), b"<html>app</html>")


if __name__ == "__main__":
    unittest.main()
