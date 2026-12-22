"""Viewed files are deleted, saved files are kept.

Open-and-close per kind of file leaves the cache as it was; a crash mid-view
leaves nothing after the restart; the cap evicts least recently used first;
"Clear cache now" never touches saved files; thumbnails on disk are
encrypted (no plaintext canary anywhere under the data folder)."""
import hashlib
import io
import os
import stat
import sys
import tempfile
import time
import unittest

from hubtest import APP, Hub, Laptop, wait_for

sys.path.insert(0, APP)
import stargate_cache  # noqa: E402

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

CANARY = b"CANARY-7f3a9c-viewed-not-saved"


def files_under(root):
    out = {}
    for d, _, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            try:
                out[os.path.relpath(p, root)] = os.path.getsize(p)
            except OSError:
                pass
    return out


def contains(root, needle):
    hits = []
    for d, _, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            try:
                with open(p, "rb") as f:
                    if needle in f.read():
                        hits.append(p)
            except OSError:
                pass
    return hits


def big_photo(seed=1):
    """A JPEG over 1.2 MB."""
    import random
    rnd = random.Random(seed)
    im = Image.frombytes("RGB", (1800, 1400), bytes(rnd.getrandbits(8) for _ in range(1800 * 1400 * 3)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    assert buf.tell() > 1_300_000
    return buf.getvalue()


class ViewCacheUnitTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.root = os.path.join(self.dir, ".cache")
        self.sec = os.path.join(self.dir, ".secrets")
        self.vc = stargate_cache.ViewCache(self.root, self.sec, cap_mb=1, idle=60)

    def test_stored_encrypted_and_tamper_or_wrong_key_is_refused(self):
        self.vc.put("thumbs", "a" * 64, CANARY * 10)
        self.vc.put("preview", "b" * 64, CANARY * 10, file_id="/x/photo.jpg")
        self.assertEqual(contains(self.dir, CANARY), [], "plaintext reached the disk")
        self.assertEqual(self.vc.get("thumbs", "a" * 64), CANARY * 10)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.sec, "cache.key")).st_mode), 0o600)
        # a flipped bit: refused and removed, made again next time
        p = self.vc._blob_path("thumbs", "a" * 64)
        with open(p, "r+b") as f:
            f.seek(30)
            b = f.read(1)
            f.seek(30)
            f.write(bytes([b[0] ^ 1]))
        self.assertIsNone(self.vc.get("thumbs", "a" * 64))
        self.assertFalse(os.path.exists(p))
        # moved under another name (AAD binds the name): refused
        q = self.vc._blob_path("preview", "b" * 64)
        other = self.vc._blob_path("preview", "c" * 64)
        os.makedirs(os.path.dirname(other), exist_ok=True)
        os.replace(q, other)
        self.assertIsNone(self.vc.get("preview", "c" * 64))
        # another key (e.g. .secrets replaced): refused
        self.vc.put("thumbs", "d" * 64, b"x")
        vc2 = stargate_cache.ViewCache(self.root, os.path.join(self.dir, "other-secrets"))
        self.assertIsNone(vc2.get("thumbs", "d" * 64))

    def test_done_removes_only_that_viewers_items_and_waits_for_readers(self):
        a = self.vc.put("preview", "a" * 64, b"1" * 1000, file_id="A")
        b = self.vc.put("preview", "b" * 64, b"2" * 1000, file_id="B")
        t = self.vc.put("thumbs", "c" * 64, b"3" * 1000)
        v = self.vc.path("video", "x.mp4", file_id="A")
        with open(v, "wb") as f:
            f.write(b"v" * 5000)
        with open(v + ".part", "wb") as f:
            f.write(b"p")
        self.vc.hold(v)
        self.assertGreater(self.vc.done("A"), 1000)
        self.assertFalse(os.path.exists(a))
        self.assertFalse(os.path.exists(v + ".part"))
        self.assertTrue(os.path.exists(v), "still being sent: kept until the reader lets go")
        self.assertTrue(os.path.exists(b) and os.path.exists(t))
        self.vc.release(v)
        self.assertFalse(os.path.exists(v))

    def test_sweep_keeps_only_encrypted_thumbnails(self):
        t = self.vc.put("thumbs", "a" * 64, b"thumb")
        self.vc.put("preview", "b" * 64, b"preview", file_id="A")
        legacy = os.path.join(self.vc.thumbs, "ab", "old.jpg")  # a plaintext thumbnail from an old version
        os.makedirs(os.path.dirname(legacy), exist_ok=True)
        with open(legacy, "wb") as f:
            f.write(b"\xff\xd8 plain")
        with open(os.path.join(self.vc.view, "stray.part"), "wb") as f:
            f.write(b"half")
        removed = self.vc.sweep()
        self.assertGreater(removed, 0)
        self.assertEqual(files_under(self.vc.view), {})
        self.assertTrue(os.path.exists(t))
        self.assertFalse(os.path.exists(legacy))

    def test_cap_evicts_least_recently_used_first(self):
        self.vc.cap = 2 << 20
        names = []
        for i in range(5):
            n = f"{i:064d}"
            self.vc.put("preview", n, os.urandom(300 << 10), file_id=f"F{i}")
            p = self.vc._blob_path("preview", n)
            os.utime(p, (time.time() - 1000 + i * 100,) * 2)
            names.append(n)
        self.vc.get("preview", names[0])  # used just now: newest
        for z in "xyz":
            self.vc.put("preview", z * 64, os.urandom(300 << 10), file_id=z)
        total = self.vc.sizes()["total"]
        self.assertLessEqual(total, 2 << 20)
        self.assertIsNotNone(self.vc.get("preview", names[0]), "recently used survives")
        self.assertIsNone(self.vc.get("preview", names[1]), "least recently used goes first")
        self.assertFalse(self.vc.room_for(3 << 20))

    def test_idle_items_expire_unless_the_viewer_says_it_is_still_open(self):
        self.vc.put("preview", "a" * 64, b"1", file_id="A")
        self.vc.put("preview", "b" * 64, b"2", file_id="B")
        later = time.time() + 120
        with self.vc.lock:
            self.vc.used["B"] = later - 10  # "still open"
        self.vc.expire(now=later)
        self.assertIsNone(self.vc.get("preview", "a" * 64))
        self.assertIsNotNone(self.vc.get("preview", "b" * 64))

    def test_clear_reports_bytes_and_leaves_other_folders_alone(self):
        saved = os.path.join(self.dir, "Downloads", "kept.txt")
        os.makedirs(os.path.dirname(saved))
        with open(saved, "wb") as f:
            f.write(b"saved" * 100)
        self.vc.put("thumbs", "a" * 64, b"1" * 100)
        self.vc.put("preview", "b" * 64, b"2" * 100, file_id="B")
        self.assertGreater(self.vc.clear("view"), 100)
        self.assertEqual(self.vc.sizes()["view"], 0)
        self.assertGreater(self.vc.sizes()["thumbs"], 0)
        self.assertGreater(self.vc.clear("all"), 100)
        self.assertEqual(self.vc.sizes()["total"], 0)
        with open(saved, "rb") as f:
            self.assertEqual(f.read(), b"saved" * 100)


@unittest.skipIf(Image is None, "needs Pillow")
class MediumArea(unittest.TestCase):
    """Medium images (2048 px) are kept like thumbnails, but apart:
    outside the viewing cap, through restarts, cleared only on purpose."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.vc = stargate_cache.ViewCache(os.path.join(self.dir, ".cache"), os.path.join(self.dir, ".secrets"),
                                           cap_mb=1, idle=60)
        self.blob = os.urandom(300 << 10)

    def test_medium_survives_sweep(self):
        self.vc.put("medium", "m" * 64, self.blob)
        self.vc.sweep()
        self.assertEqual(self.vc.get("medium", "m" * 64), self.blob)

    def test_medium_not_trimmed_by_cap(self):
        for i in range(10):  # 3 MB of medium images under a 1 MB cap
            self.vc.put("medium", f"{i:064d}", self.blob)
        for i in range(7):  # 2 MB of viewing copies
            self.vc.put("preview", f"v{i:063d}", self.blob, file_id=f"/x/{i}.jpg")
        self.vc.trim()
        for i in range(10):
            self.assertEqual(self.vc.get("medium", f"{i:064d}"), self.blob)
        self.assertLessEqual(self.vc.sizes()["view"], 1 << 20)

    def test_medium_not_encrypted_in_the_clear(self):
        self.vc.put("medium", "m" * 64, CANARY * 10)
        self.assertEqual(contains(self.dir, CANARY), [])

    def test_clear_medium_only(self):
        self.vc.put("medium", "m" * 64, self.blob)
        self.vc.put("thumbs", "t" * 64, b"thumb")
        self.vc.clear("medium")
        self.assertIsNone(self.vc.get("medium", "m" * 64))
        self.assertEqual(self.vc.get("thumbs", "t" * 64), b"thumb")

    def test_clear_all_keeps_medium(self):
        self.vc.put("medium", "m" * 64, self.blob)
        self.vc.clear("all")
        self.assertEqual(self.vc.get("medium", "m" * 64), self.blob)

    def test_sizes_reports_medium(self):
        self.vc.put("medium", "m" * 64, self.blob)
        sz = self.vc.sizes()
        self.assertGreaterEqual(sz["medium"], len(self.blob))
        self.assertEqual(sz["total"], sz["view"] + sz["thumbs"])

    def test_drop_one(self):
        self.vc.put("medium", "m" * 64, self.blob)
        self.vc.put("medium", "n" * 64, self.blob)
        self.assertGreater(self.vc.drop("medium", "m" * 64), 0)
        self.assertIsNone(self.vc.get("medium", "m" * 64))
        self.assertEqual(self.vc.get("medium", "n" * 64), self.blob)
        self.assertEqual(self.vc.drop("medium", "m" * 64), 0)


class HubViewingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo = big_photo()
        # These check viewing copies without kept medium copies (made, then gone on close);
        # kept medium images are tested in test_medium.
        cls.hub = Hub(cfg={"keep_medium": False}, files={"Pictures/big.jpg": cls.photo, "Pictures/small.png": cls._png(),
                             "Pictures/notes.txt": CANARY * 20, "Pictures/clip.avi": b"RIFF" + os.urandom(4000),
                             "Pictures/report.csv": b"a,b\n1,2\n" + CANARY})
        cls.hub.login()
        cls.cache = os.path.join(cls.hub.home, ".cache")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    @staticmethod
    def _png():
        buf = io.BytesIO()
        Image.new("RGB", (64, 48), (200, 10, 10)).save(buf, "PNG")
        return buf.getvalue()

    def ids(self):
        st, obj, _ = self.hub.post("/api/list", {"share": "Pictures", "path": ""})
        self.assertEqual(st, 200, obj)
        return {e["name"]: e["id"] for e in obj["entries"]}

    def view_files(self):
        return files_under(os.path.join(self.cache, "view"))

    def test_open_and_close_each_kind_returns_the_cache_to_where_it_was(self):
        h = self.hub
        ids = self.ids()
        # thumbnails first: they stay, by design
        for n in ("big.jpg", "small.png"):
            r, data = h.request("GET", f"/t/{ids[n]}", raw=True)
            self.assertEqual(r.status, 200)
            self.assertEqual(data[:2], b"\xff\xd8")
            self.assertIn("private", r.getheader("Cache-Control"))
        before = self.view_files()
        # a photo: the screen-size preview is made, kept encrypted while open
        r, data = h.request("GET", f"/p/{ids['big.jpg']}", raw=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Cache-Control"), "no-store", "the browser must not keep previews")
        self.assertLess(len(data), len(self.photo))
        self.assertNotEqual(self.view_files(), before)
        # a document and a table: shown from memory, nothing written
        for n in ("notes.txt", "report.csv"):
            st, obj, _ = h.request("GET", f"/v/{ids[n]}")
            self.assertEqual(st, 200, obj)
        # the viewer closes
        st, obj, _ = h.post("/api/view/done", {"ids": [ids[n] for n in ("big.jpg", "notes.txt", "report.csv")]})
        self.assertEqual(st, 200, obj)
        self.assertGreater(obj["removed"], 0)
        self.assertEqual(self.view_files(), before)
        if os.name == "posix":  # protected like .secrets
            self.assertEqual(stat.S_IMODE(os.stat(self.cache).st_mode), 0o700)
        # nothing of the viewed files' contents anywhere under the data folder, in the clear
        self.assertEqual(contains(self.cache, CANARY), [])
        self.assertEqual(contains(os.path.join(self.cache, "thumbs"), b"\xff\xd8\xff"), [], "thumbnails are stored encrypted")

    def test_crash_mid_view_leaves_nothing_after_restart(self):
        h = self.hub
        ids = self.ids()
        r, _ = h.request("GET", f"/p/{ids['big.jpg']}", raw=True)
        self.assertEqual(r.status, 200)
        stray = os.path.join(self.cache, "view", "cloud", "x", "half-fetched.part")
        os.makedirs(os.path.dirname(stray), exist_ok=True)
        with open(stray, "wb") as f:
            f.write(CANARY)
        self.assertTrue(self.view_files())
        thumbs = files_under(os.path.join(self.cache, "thumbs"))
        h.crash_restart()
        self.assertEqual(self.view_files(), {})
        self.assertEqual(files_under(os.path.join(self.cache, "thumbs")), thumbs, "thumbnails survive a restart")
        h.login()

    def test_clear_cache_never_touches_saved_files(self):
        h = self.hub
        ids = self.ids()
        # a saved file: one sent to this device's Inbox
        st, me, _ = h.request("GET", "/api/devices")
        dev = next(d["id"] for d in me["devices"] if d.get("current"))
        inbox = os.path.join(h.home, "transfers", dev)
        os.makedirs(inbox, exist_ok=True)
        saved = os.path.join(inbox, "kept.jpg")
        with open(saved, "wb") as f:
            f.write(self.photo)
        digest = hashlib.sha256(self.photo).hexdigest()
        h.request("GET", f"/t/{ids['big.jpg']}", raw=True)
        h.request("GET", f"/p/{ids['big.jpg']}", raw=True)
        st, obj, r = h.post("/api/cache/clear", {"device": "hub", "what": "all"})
        self.assertEqual(st, 200, obj)
        self.assertGreater(obj["removed"], 0)
        self.assertEqual(r.getheader("Clear-Site-Data"), '"cache"')
        self.assertEqual(obj["sizes"]["total"], 0)
        with open(saved, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest)
        with open(os.path.join(h.shares["Pictures"], "big.jpg"), "rb") as f:
            self.assertEqual(f.read(), self.photo, "originals are never touched")
        st, obj, _ = h.request("GET", "/api/storage", timeout=60)
        hub = next(d for d in obj["devices"] if d["me"])
        self.assertEqual(hub["cache"]["total"], 0)
        self.assertGreater(hub["saved"], len(self.photo) - 1)

    def test_cap_is_owner_level_and_view_only_devices_cannot_clear(self):
        h = self.hub
        st, obj, _ = h.post("/api/cache/cap", {"device": "hub", "cap_mb": 200})  # signed in just now: PIN fresh
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["cap_mb"], 200)
        self.assertEqual(obj["sizes"]["cap"], 200 << 20)
        st, obj, _ = h.post("/api/pair/new", {"role": "view"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="")
        view = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        st, obj, _ = h.post("/api/cache/clear", {"device": "hub", "what": "all"}, cookie=view)
        self.assertEqual(st, 403, obj)
        st, obj, _ = h.post("/api/cache/cap", {"device": "hub", "cap_mb": 60}, cookie=view)
        self.assertEqual(st, 403, obj)
        # ...but may say its viewer closed, and clear its own browser's copies
        self.assertEqual(h.post("/api/view/done", {"ids": []}, cookie=view)[0], 200)
        st, obj, r = h.post("/api/cache/browser", {}, cookie=view)
        self.assertEqual(st, 200)
        self.assertEqual(r.getheader("Clear-Site-Data"), '"cache"')
        st, _, _ = h.post("/api/view/done", {"ids": ["nope"]}, cookie="")
        self.assertEqual(st, 401)
        for _ in range(130):
            st, _, _ = h.post("/api/view/done", {"ids": []}, cookie=view)
            if st == 429:
                break
        self.assertEqual(st, 429, "rate limited")


@unittest.skipIf(Image is None, "needs Pillow")
class LinkedViewingTests(unittest.TestCase):
    def test_closing_the_viewer_on_the_hub_clears_the_linked_computer(self):
        photo = big_photo(2)
        hub = Hub(cfg={"keep_medium": False})  # no kept copies; those: test_medium.RemoteMedium
        try:
            hub.login()
            lap = Laptop(hub, {"Docs": False}, files={"Docs/far.jpg": photo})
            try:
                st, obj, _ = hub.post("/api/list", {"share": lap.share("Docs"), "path": ""})
                self.assertEqual(st, 200, obj)
                hid = next(e["id"] for e in obj["entries"] if e["name"] == "far.jpg")
                r, data = hub.request("GET", f"/p/{hid}", raw=True, timeout=60)
                self.assertEqual(r.status, 200)
                self.assertEqual(r.getheader("Cache-Control"), "no-store")
                lview = os.path.join(lap.home, ".cache", "view")
                self.assertTrue(files_under(lview), "the laptop made the preview")
                self.assertEqual(files_under(os.path.join(hub.home, ".cache", "view")), {}, "the hub kept nothing")
                r, _ = hub.request("GET", f"/t/{hid}", raw=True, timeout=60)
                self.assertIn("private", r.getheader("Cache-Control"))
                st, obj, _ = hub.post("/api/view/done", {"ids": [hid]})
                self.assertEqual(st, 200, obj)
                self.assertTrue(wait_for(lambda: not files_under(lview), timeout=20))
                # Medium images are kept on the hub only, never on the linked computer
                self.assertEqual(files_under(os.path.join(lap.home, ".cache", "medium")), {})
                st, obj, _ = hub.request("GET", "/api/storage", timeout=60)
                ldev = next(d for d in obj["devices"] if d["dev"] == lap.id)
                self.assertGreater(ldev["cache"]["thumbs"], 0)
                self.assertEqual(ldev["cache"]["view"], 0)
                st, obj, _ = hub.post("/api/cache/clear", {"device": lap.id, "what": "thumbs"})
                self.assertEqual(st, 200, obj)
                self.assertEqual(obj["sizes"]["thumbs"], 0)
            finally:
                lap.stop()
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()
