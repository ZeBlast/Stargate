"""Medium images. The 2048 px copy the photo viewer shows is kept
(encrypted, apart from the viewing cache), made ahead of time for the hub's
photos, deleted with its photo, counted on the Storage page and cleared on
purpose. "Keep medium images" off goes back to made while viewing,
gone when the viewer closes.

Measured on the live hub when this was designed: about 270 KB per photo,
~15% on top of the originals."""
import io
import os
import sys
import time
import unittest

from hubtest import APP, Hub, wait_for

sys.path.insert(0, APP)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


def noisy_jpeg(w=1800, h=1400):
    """Over 1.2 MB, so the viewer gets a resized copy rather than the original."""
    buf = io.BytesIO()
    Image.frombytes("RGB", (w, h), os.urandom(w * h * 3)).save(buf, "JPEG", quality=95)
    assert buf.tell() > 1_300_000
    return buf.getvalue()


def blobs(root):
    out = []
    for d, _, names in os.walk(root):
        out += [os.path.join(d, n) for n in names if n.endswith(".sgc")]
    return out


@unittest.skipIf(Image is None, "needs Pillow")
class HubMedium(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg={"medium_backfill_delay": 3600}, files={
            "Pictures/View/a.jpg": noisy_jpeg(), "Pictures/Change/c.jpg": noisy_jpeg(),
            "Pictures/Bulk/" + "1.jpg": noisy_jpeg(), "Pictures/Bulk/2.jpg": noisy_jpeg(),
            "Pictures/Bulk/3.jpg": noisy_jpeg(), "Pictures/Del/d.jpg": noisy_jpeg(),
            "Pictures/Del/keep.jpg": noisy_jpeg(),
        })
        cls.hub.login()
        cls.medium = os.path.join(cls.hub.home, ".cache", "medium")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def ids(self, path):
        st, obj, _ = self.hub.post("/api/list", {"share": "Pictures", "path": path})
        self.assertEqual(st, 200, obj)
        return {e["name"]: e["id"] for e in obj["entries"]}

    def preview(self, fid):
        r, data = self.hub.request("GET", f"/p/{fid}", raw=True)
        self.assertEqual(r.status, 200)
        return data

    def medium_bytes(self):
        st, obj, _ = self.hub.request("GET", "/api/storage")
        self.assertEqual(st, 200, obj)
        hub = next(d for d in obj["devices"] if d["dev"] == "hub")
        return hub["cache"]["medium"]

    def test_viewing_keeps_the_medium_copy(self):
        ids = self.ids("View")
        first = self.preview(ids["a.jpg"])
        self.hub.post("/api/view/done", {"ids": [ids["a.jpg"]]})
        n = len(blobs(self.medium))
        self.assertGreater(n, 0)
        self.assertGreater(self.medium_bytes(), 0)
        self.assertEqual(self.preview(ids["a.jpg"]), first, "served from the kept copy")
        self.assertEqual(len(blobs(self.medium)), n)

    def test_changed_file_gets_new_copy(self):
        ids = self.ids("Change")
        old = self.preview(ids["c.jpg"])
        full = os.path.join(self.hub.shares["Pictures"], "Change", "c.jpg")
        with open(full, "wb") as f:
            f.write(noisy_jpeg())
        os.utime(full, (time.time() + 5, time.time() + 5))
        ids = self.ids("Change")
        self.assertNotEqual(self.preview(ids["c.jpg"]), old)

    def test_made_ahead_after_listing(self):
        before = len(blobs(self.medium))
        self.ids("Bulk")
        self.assertTrue(wait_for(lambda: len(blobs(self.medium)) >= before + 3, timeout=60),
                        f"{len(blobs(self.medium)) - before} of 3 made")

    def test_deleted_with_original(self):
        ids = self.ids("Del")
        self.preview(ids["d.jpg"])
        self.preview(ids["keep.jpg"])
        self.assertTrue(wait_for(lambda: len(blobs(self.medium)) >= 2))
        n = len(blobs(self.medium))
        st, obj, _ = self.hub.post("/api/delete", {"items": [{"share": "Pictures", "path": "Del/d.jpg"}]})
        self.assertEqual(st, 200, obj)
        self.assertEqual(len(blobs(self.medium)), n - 1)

    def test_zz_clear_then_setting_off(self):
        # runs last: it empties the store and turns the setting off
        ids = self.ids("View")
        self.preview(ids["a.jpg"])
        thumbs = blobs(os.path.join(self.hub.home, ".cache", "thumbs"))
        st, obj, _ = self.hub.post("/api/cache/clear", {"device": "hub", "what": "medium"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(blobs(self.medium), [])
        self.assertEqual(self.medium_bytes(), 0)
        self.assertEqual(blobs(os.path.join(self.hub.home, ".cache", "thumbs")), thumbs, "thumbnails stay")
        # made again, then the setting goes off: the copies go and none are made
        self.preview(ids["a.jpg"])
        self.assertTrue(wait_for(lambda: blobs(self.medium), timeout=30),  # saved just after it's served
                        (self.hub.request("GET", "/api/storage")[1].get("devices"), self.hub.read_log()[-3000:]))
        st, obj, _ = self.hub.post("/api/local/settings", {"keep_medium": False})
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["keep_medium"])
        self.assertEqual(blobs(self.medium), [])
        self.preview(ids["a.jpg"])
        self.ids("Bulk")
        time.sleep(2)
        self.assertEqual(blobs(self.medium), [])
        view = os.path.join(self.hub.home, ".cache", "view")
        self.assertTrue(blobs(view), "a viewing copy while open")
        self.hub.post("/api/view/done", {"ids": [ids["a.jpg"]]})
        self.assertEqual(blobs(view), [])


@unittest.skipIf(Image is None, "needs Pillow")
class RemoteMedium(unittest.TestCase):
    """A linked computer's photos (and Drive's, the same path on the hub): the
    medium copy is kept on the hub, only for folders that were opened."""

    @classmethod
    def setUpClass(cls):
        from hubtest import Laptop
        cls.hub = Hub(cfg={"medium_backfill_delay": 3600})
        cls.hub.login()
        try:
            cls.lap = Laptop(cls.hub, {"Docs": False}, files={
                "Docs/Open/a.jpg": noisy_jpeg(), "Docs/Open/b.jpg": noisy_jpeg(),
                "Docs/Closed/c.jpg": noisy_jpeg(), "Docs/Closed/d.jpg": noisy_jpeg(),
                "Docs/Far/far.jpg": noisy_jpeg(), "Docs/Guard/g.jpg": noisy_jpeg()})
        except Exception:
            cls.hub.stop()
            raise
        cls.medium = os.path.join(cls.hub.home, ".cache", "medium")

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def ids(self, path, cookie=None):
        st, obj, _ = self.hub.post("/api/list", {"share": self.lap.share("Docs"), "path": path}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        return {e["name"]: e["id"] for e in obj["entries"]}

    def test_only_opened_folders(self):
        before = len(blobs(self.medium))
        self.ids("Open")
        self.assertTrue(wait_for(lambda: len(blobs(self.medium)) >= before + 2, timeout=60),
                        f"{len(blobs(self.medium)) - before} of 2 made")
        time.sleep(3)
        self.assertEqual(len(blobs(self.medium)), before + 2, "Closed/ was never opened")
        self.assertEqual(blobs(os.path.join(self.lap.home, ".cache", "medium")), [],
                         "the linked computer keeps nothing")
        self.assertTrue(wait_for(lambda: not blobs(os.path.join(self.lap.home, ".cache", "view")), timeout=20),
                        "its own viewing copies were let go")

    def test_guard_still_applies(self):
        ids = self.ids("Guard")
        r, _ = self.hub.request("GET", f"/p/{ids['g.jpg']}", raw=True, timeout=60)
        self.assertEqual(r.status, 200)
        self.hub.post("/api/view/done", {"ids": [ids["g.jpg"]]})  # the viewer closes, as the page does
        h = self.hub
        h.post("/api/stepup", {"pin": "482913"})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        self.assertEqual(st, 200, obj)
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        dev = ck.split(".", 1)[0]
        h.post("/api/stepup", {"pin": "482913"})
        st, obj, _ = h.post("/api/access", {"dev": dev, "share": self.lap.share("Docs"), "path": "Guard", "level": "none"})
        self.assertEqual(st, 200, obj)
        r, _ = h.request("GET", f"/p/{ids['g.jpg']}", raw=True, cookie=ck, timeout=60)
        self.assertNotEqual(r.status, 200)

    def test_zz_laptop_preview_kept_on_hub(self):
        # runs last: it stops the laptop
        ids = self.ids("Far")
        r, first = self.hub.request("GET", f"/p/{ids['far.jpg']}", raw=True, timeout=60)
        self.assertEqual(r.status, 200)
        self.lap.proc.kill()
        r, again = self.hub.request("GET", f"/p/{ids['far.jpg']}", raw=True, timeout=60)
        self.assertEqual(r.status, 200)
        self.assertEqual(again, first)


@unittest.skipIf(Image is None, "needs Pillow")
class Backfill(unittest.TestCase):
    def test_backfill_reaches_unlisted_folders(self):
        hub = Hub(cfg={"medium_backfill_delay": 1}, files={"Pictures/Never/opened.jpg": noisy_jpeg()})
        try:
            medium = os.path.join(hub.home, ".cache", "medium")
            self.assertTrue(wait_for(lambda: blobs(medium), timeout=60), "the photo nobody opened has a medium copy")
        finally:
            hub.stop()


class MediumHomeThroughLinks(unittest.TestCase):
    """A shared folder named through a link (macOS /var is /private/var; a
    Windows temp folder can be a short 8.3 name) is still home: resolve()
    hands medium_home the real path, so both sides compare real paths."""

    def test_share_named_through_a_link(self):
        import tempfile
        import stargate
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        real = os.path.join(tmp.name, "real")
        os.makedirs(real)
        link = os.path.join(tmp.name, "link")
        try:
            os.symlink(real, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            if sys.platform != "win32":
                raise
            import _winapi
            _winapi.CreateJunction(real, link)
        # the link goes first (cleanups run last-in, first-out); rmdir on a
        # junction or unlink on a symlink leaves the folder it points at
        self.addCleanup(os.rmdir if sys.platform == "win32" else os.unlink, link)
        photo = os.path.join(os.path.realpath(link), "a.jpg")
        cfg, hub = stargate.CFG, stargate.IS_HUB
        stargate.CFG, stargate.IS_HUB = {"keep_medium": True, "_shares": {"Pictures": link}}, True
        try:
            self.assertTrue(stargate.medium_home(photo))
            self.assertTrue(stargate.medium_home(os.path.join(link, "a.jpg")))
        finally:
            stargate.CFG, stargate.IS_HUB = cfg, hub


class MediumWaitsItsTurn(unittest.TestCase):
    """Medium copies never hold up thumbnails, and the
    backfill goes through the same low-priority queue and off switch."""

    class Recorder:
        def __init__(self):
            self.got = []

        def submit(self, kind, fn, *args, prio=None, key=None, lifo=False):
            self.got.append((kind, prio))

    def setUp(self):
        import stargate
        import stargate_queue
        self.sg, self.q = stargate, stargate_queue
        self.real = stargate_queue.QUEUE
        self.rec = stargate_queue.QUEUE = self.Recorder()
        self.cfg, self.hub = stargate.CFG, stargate.IS_HUB
        stargate.CFG, stargate.IS_HUB = {"keep_medium": True}, True

    def tearDown(self):
        self.q.QUEUE = self.real
        self.sg.CFG, self.sg.IS_HUB = self.cfg, self.hub

    def test_after_thumbnails(self):
        self.sg.queue_medium(["C:/x/a.jpg"])
        if self.sg.HAVE_PIL:
            self.sg.queue_remote_medium("@link:abc:Docs", [{"name": "b.jpg", "kind": "image", "size": 5 << 20}], "")
        self.assertTrue(self.rec.got)
        for kind, prio in self.rec.got:
            self.assertEqual(kind, "medium")
            self.assertGreater(prio, self.q.LOW, "behind thumbnails, which are LOW")

    def test_backfill_uses_the_queue(self):
        import inspect
        src = inspect.getsource(self.sg.medium_backfill)
        self.assertIn('QUEUE.submit("medium"', src)
        self.assertIn('CFG.get("warm_thumbs")', src)


@unittest.skipIf(Image is None, "needs Pillow")
class BackfillOffSwitch(unittest.TestCase):
    def test_warm_thumbs_off_means_no_backfill(self):
        hub = Hub(cfg={"medium_backfill_delay": 1, "warm_thumbs": False}, files={"Pictures/Never/opened.jpg": noisy_jpeg()})
        try:
            time.sleep(10)
            self.assertEqual(blobs(os.path.join(hub.home, ".cache", "medium")), [], "the same off switch as thumbnails")
        finally:
            hub.stop()


class FakeIndex:
    def __init__(self, rows, indexed=True):
        self.rows, self.indexed = rows, indexed

    def has(self, dev):
        return self.indexed

    def timeline(self, kinds, devs, before, limit):
        rows = self.rows if before is None else [r for r in self.rows if (r["date"], r["id"]) < before]
        return rows[:limit]


@unittest.skipIf(Image is None, "needs Pillow")
class MediumTidy(unittest.TestCase):
    """Medium copies whose photo was moved, renamed or
    deleted outside Stargate go in the daily sweep; "This PC" photos get a
    viewing copy only; half-written files go at start."""

    def setUp(self):
        import tempfile
        import stargate
        import stargate_cache
        self.sg = stargate
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.root = os.path.join(t, "Pictures")
        os.makedirs(self.root)
        self.a, self.b = os.path.join(self.root, "a.jpg"), os.path.join(self.root, "b.jpg")
        for p in (self.a, self.b):
            with open(p, "wb") as f:
                f.write(noisy_jpeg(1400, 1100))
        self.vc = stargate_cache.ViewCache(os.path.join(t, "cache"), os.path.join(t, "secrets"))
        self.saved = (stargate.CFG, stargate.IS_HUB, stargate.VIEWCACHE, stargate.SEARCH)
        stargate.CFG = {"keep_medium": True, "_shares": {"Pictures": self.root}}
        stargate.IS_HUB, stargate.VIEWCACHE = True, self.vc
        rows = [{"share": "Pictures", "path": n, "size": os.path.getsize(p), "date": 10 - i, "id": i}
                for i, (n, p) in enumerate((("a.jpg", self.a), ("b.jpg", self.b)))]
        stargate.SEARCH = FakeIndex(rows)

    def tearDown(self):
        self.sg.CFG, self.sg.IS_HUB, self.sg.VIEWCACHE, self.sg.SEARCH = self.saved
        self.tmp.cleanup()

    def put(self, name, days=2):
        p = self.vc.put("medium", name, b"x" * 100)
        t = time.time() - days * 86400
        os.utime(p, (t, t))
        return p

    def test_gone_photos_lose_their_copies(self):
        keep = self.put(self.sg.medium_name(self.a))
        gone = self.put(self.sg.medium_name(self.b))
        moved = self.put("ab" + "0" * 62)  # an old name: the photo moved or changed
        fresh = self.put("ef" + "0" * 62, days=0)  # made today: its photo may not be indexed yet
        os.remove(self.b)
        self.sg.medium_sweep()
        self.assertTrue(os.path.exists(keep))
        self.assertFalse(os.path.exists(gone))
        self.assertFalse(os.path.exists(moved))
        self.assertTrue(os.path.exists(fresh))

    def test_nothing_goes_while_a_share_is_missing(self):
        # a missing folder is left out of _shares at start; the index still has its photos
        self.sg.SEARCH.rows.append({"share": "Unplugged", "path": "x.jpg", "size": 5 << 20, "date": 1, "id": 9})
        moved = self.put("ab" + "0" * 62)
        self.sg.medium_sweep()
        self.assertTrue(os.path.exists(moved), "an unplugged drive's photos keep their copies")

    def test_nothing_goes_before_the_first_index(self):
        self.sg.SEARCH.indexed = False
        moved = self.put("ab" + "0" * 62)
        self.sg.medium_sweep()
        self.assertTrue(os.path.exists(moved))

    def test_other_computers_copies_go_when_unused(self):
        old = self.put("r" + "1" * 63, days=100)
        new = self.put("r" + "2" * 63, days=30)
        self.sg.medium_sweep()
        self.assertFalse(os.path.exists(old), "unopened for 90 days: fetched again if it's opened")
        self.assertTrue(os.path.exists(new))

    def test_other_computers_copies_are_named_apart(self):
        real = self.sg.remote_thumb_name
        self.sg.remote_thumb_name = lambda s, r: "x"
        try:
            with self.sg.REMOTE_SEEN_LOCK:
                self.sg.REMOTE_SEEN[("@link:abc:Docs", "b.jpg")] = (5 << 20, 123)
            self.assertTrue(self.sg.remote_medium_name("@link:abc:Docs", "b.jpg").startswith("r"))
        finally:
            self.sg.remote_thumb_name = real
            with self.sg.REMOTE_SEEN_LOCK:
                self.sg.REMOTE_SEEN.pop(("@link:abc:Docs", "b.jpg"), None)

    def test_this_pc_photos_get_a_viewing_copy_only(self):
        elsewhere = os.path.join(self.tmp.name, "Desktop", "c.jpg")
        os.makedirs(os.path.dirname(elsewhere))
        with open(elsewhere, "wb") as f:
            f.write(noisy_jpeg(1400, 1100))
        kinds = []
        real = self.sg.thumbnail
        self.sg.thumbnail = lambda full, px, q, kind: kinds.append(kind) or b"jpeg"
        try:
            self.sg.preview_of(elsewhere)
            self.sg.preview_of(self.a)
        finally:
            self.sg.thumbnail = real
        self.assertEqual(kinds, ["p", "m"])

    def test_half_written_copies_go_at_start(self):
        kept = self.put("cd" + "0" * 62)
        half = kept + ".1234abcd.tmp"
        with open(half, "wb") as f:
            f.write(b"half")
        self.vc.sweep()
        self.assertFalse(os.path.exists(half))
        self.assertTrue(os.path.exists(kept))


if __name__ == "__main__":
    unittest.main()
