"""The Timeline. Every file on the hub and linked computers, newest
first, from the hub's search index alone.

  TimelineIndex  the index keeps a stored date (taken, else modified) and
                 pages through it newest first; per-day counts for the bar.
  TimelineApi    POST /api/timeline over that, with Search's folder rules.
"""
import datetime
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_search  # noqa: E402

DAY = 86400
T0 = 1_700_000_000  # Nov 2023


def all_pages(ix, limit, **kw):
    out, before = [], None
    for _ in range(1000):
        rows = ix.timeline(kw.get("kinds"), kw.get("devs"), before, limit)
        out += rows
        if len(rows) < limit:
            return out
        before = (rows[-1]["date"], rows[-1]["id"])
    raise AssertionError("paging never ended")


def real_jpeg():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (40, 120, 200)).save(buf, "JPEG")
    return buf.getvalue()


class TimelineIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "search.db")
        self.ix = stargate_search.SearchIndex(self.path)

    def tearDown(self):
        self.ix.db.close()
        self.tmp.cleanup()

    def sync(self, files, dev="hub"):
        self.ix.sync(dev, dev, [("Photos", p, False, 10, m) for p, m in files])

    def fid(self, path):
        return self.ix.db.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()[0]

    def test_orders_by_taken_else_mtime(self):
        self.sync([("a.jpg", T0 + 300), ("b.jpg", T0 + 200), ("c.jpg", T0 + 100)])
        self.ix.set_extracted(self.fid("b.jpg"), "", T0 + 400)
        names = [r["name"] for r in self.ix.timeline(None, None, None, 10)]
        self.assertEqual(names, ["b.jpg", "a.jpg", "c.jpg"])
        self.assertEqual(self.ix.timeline(None, None, None, 1)[0]["date"], T0 + 400)

    def test_keyset_paging_is_stable(self):
        self.sync([(f"p{i}.jpg", T0 + i * 10) for i in range(7)])
        whole = [r["id"] for r in self.ix.timeline(None, None, None, 100)]
        page1 = self.ix.timeline(None, None, None, 3)
        self.sync([(f"p{i}.jpg", T0 + i * 10) for i in range(7)] + [("new.jpg", T0 + 999)])
        rest = all_pages_from(self.ix, (page1[-1]["date"], page1[-1]["id"]), 3)
        self.assertEqual([r["id"] for r in page1] + [r["id"] for r in rest], whole)

    def test_moved_row_seen_at_most_twice(self):
        self.sync([(f"p{i}.jpg", T0 + i * 10) for i in range(9)])
        page1 = self.ix.timeline(None, None, None, 3)
        self.ix.set_extracted(self.fid("p1.jpg"), "", T0 - 10_000)  # was on page 3, now the oldest
        rest = all_pages_from(self.ix, (page1[-1]["date"], page1[-1]["id"]), 3)
        seen = [r["id"] for r in page1 + rest]
        every = {i for (i,) in self.ix.db.execute("SELECT id FROM files WHERE dir=0")}
        self.assertEqual(set(seen), every)
        self.assertLessEqual(max(seen.count(i) for i in seen), 2)

    def test_days_counts(self):
        self.sync([("a.jpg", T0), ("b.jpg", T0 + 60), ("c.jpg", T0 + 3 * DAY), ("d.jpg", T0 + 40 * DAY)])
        days = self.ix.timeline_days(None, None)
        self.assertEqual(sum(n for _, n in days), 4)
        want = sorted({datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d")
                       for t in (T0, T0 + 60, T0 + 3 * DAY, T0 + 40 * DAY)}, reverse=True)
        self.assertEqual([d for d, _ in days], want)

    def test_kind_and_dev_filters(self):
        self.ix.sync("hub", "hub", [("S", "a.jpg", False, 1, T0), ("S", "b.pdf", False, 1, T0 + 1),
                                    ("S", "c.mp4", False, 1, T0 + 2)])
        self.ix.sync("lid1", "Laptop", [("S", "d.jpg", False, 1, T0 + 3)])
        media = self.ix.timeline_kinds["media"]
        names = {r["name"] for r in self.ix.timeline(media, None, None, 10)}
        self.assertEqual(names, {"a.jpg", "c.mp4", "d.jpg"})
        names = {r["name"] for r in self.ix.timeline(None, {"hub"}, None, 10)}
        self.assertEqual(names, {"a.jpg", "b.pdf", "c.mp4"})
        self.assertEqual({r["name"] for r in self.ix.timeline(self.ix.timeline_kinds["docs"], None, None, 10)},
                         {"b.pdf"})
        self.assertEqual(sum(n for _, n in self.ix.timeline_days(media, {"lid1"})), 1)

    def test_other_kind_is_everything_else(self):
        self.ix.sync("hub", "hub", [("S", "a.jpg", False, 1, T0), ("S", "b.pdf", False, 1, T0 + 1),
                                    ("S", "c.zip", False, 1, T0 + 2), ("S", "d.mp3", False, 1, T0 + 3)])
        names = {r["name"] for r in self.ix.timeline(self.ix.timeline_kinds["other"], None, None, 10)}
        self.assertEqual(names, {"c.zip", "d.mp3"})

    def test_folders_excluded(self):
        self.ix.sync("hub", "hub", [("S", "Trip", True, 0, T0 + 50), ("S", "Trip/a.jpg", False, 1, T0)])
        self.assertEqual([r["name"] for r in self.ix.timeline(None, None, None, 10)], ["a.jpg"])
        self.assertEqual(sum(n for _, n in self.ix.timeline_days(None, None)), 1)

    def test_row_shape(self):
        self.sync([("Trip/a.jpg", T0)])
        r = self.ix.timeline(None, None, None, 1)[0]
        for k in ("id", "dev", "share", "path", "parent", "name", "kind", "size", "mtime", "taken", "date"):
            self.assertIn(k, r)
        self.assertEqual((r["parent"], r["name"], r["kind"]), ("Trip", "a.jpg", "photo"))

    def test_existing_db_gets_date_column(self):
        self.ix.db.close()
        old = os.path.join(self.tmp.name, "old.db")
        db = sqlite3.connect(old)
        db.executescript("""
            CREATE TABLE files (
              id INTEGER PRIMARY KEY, dev TEXT NOT NULL, share TEXT NOT NULL, path TEXT NOT NULL,
              name TEXT NOT NULL, dir INTEGER NOT NULL, ext TEXT, kind TEXT, size INTEGER, mtime INTEGER,
              taken INTEGER, extracted INTEGER DEFAULT 0, UNIQUE(dev, share, path));
            INSERT INTO files (dev, share, path, name, dir, kind, size, mtime, taken)
              VALUES ('hub', 'S', 'a.jpg', 'a.jpg', 0, 'photo', 1, 100, 500), ('hub', 'S', 'b.jpg', 'b.jpg', 0, 'photo', 1, 200, NULL);
        """)
        db.commit()
        db.close()
        self.ix = stargate_search.SearchIndex(old)
        got = dict(self.ix.db.execute("SELECT name, date FROM files"))
        self.assertEqual(got, {"a.jpg": 500, "b.jpg": 200})


class FilteredScan(unittest.TestCase):
    """A device with folder rules sees every row it may,
    however many newer rows it may not (no cap before the filter)."""

    def test_pages_until_the_end(self):
        d = tempfile.mkdtemp()
        idx = stargate_search.SearchIndex(os.path.join(d, "s.db"))
        try:
            idx.sync("hub", "hub", [("P", ("Hidden/" if i >= 4 else "Seen/") + f"{i}.jpg", False, 1, T0 + i) for i in range(10)])
            keep = lambda e: e["parent"] == "Seen"  # noqa: E731 - the 6 newest are hidden
            got = idx.timeline_visible({"photo"}, {"hub"}, keep, chunk=3)
            self.assertEqual([e["name"] for e in got], ["3.jpg", "2.jpg", "1.jpg", "0.jpg"])
        finally:
            idx.db.close()


class TimelineApi(unittest.TestCase):
    """The endpoint, on a real test hub with a linked laptop."""

    @classmethod
    def setUpClass(cls):
        import hubtest
        cls.hubtest = hubtest
        cls.hub = hubtest.Hub(files={
            "Pictures/one.jpg": b"1", "Pictures/two.jpg": b"22", "Pictures/Private/secret.jpg": b"333",
            "Pictures/notes.pdf": b"4444"})
        cls.hub.login()
        try:
            cls.lap = hubtest.Laptop(cls.hub, shares={"Docs": True}, files={"Docs/lap.jpg": b"55555", "Docs/Far/real.jpg": real_jpeg()})
        except Exception:
            cls.hub.stop()
            raise
        names = {"one.jpg", "two.jpg", "secret.jpg", "notes.pdf", "lap.jpg", "real.jpg"}
        ok = hubtest.wait_for(lambda: names <= {e["name"] for e in cls.hub.post(
            "/api/search", {"q": "", "sort": "new"})[1].get("results", [])}, timeout=60)
        if not ok:
            cls.lap.stop()
            cls.hub.stop()
            raise RuntimeError("the index never had every file")

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    @classmethod
    def page(cls, body, cookie=None):
        st, obj, _ = cls.hub.post("/api/timeline", body, cookie=cookie)
        return st, obj

    def test_a_page_can_start_at_a_day(self):
        # The date bar jumps anywhere; "day" starts the page at
        # the end of that day (the hub's own local days), and every row says its day
        import time as _t
        today = _t.strftime("%Y-%m-%d")
        yesterday = _t.strftime("%Y-%m-%d", _t.localtime(_t.time() - 86400))
        st, obj = self.page({"kind": "all", "day": today})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["results"])
        self.assertEqual({e["day"] for e in obj["results"]}, {today})
        st, obj = self.page({"kind": "all", "day": yesterday})
        self.assertEqual((st, obj["results"]), (200, []))
        st, obj = self.page({"kind": "all", "day": "not a day"})
        self.assertEqual(st, 400)

    def test_malformed_requests_are_refused_not_crashed(self):
        # deferred minor: a bad limit/before/kind/devs/day answered 500
        for body in ({"limit": "lots"}, {"before": ["x", "y"]}, {"before": [None, 1]},
                     {"kind": ["media"]}, {"devs": 5}, {"devs": "hub"}, {"day": "9999-12-31"},
                     {"day": 20240101}, {"summary": True, "limit": {"n": 1}}):
            st, obj = self.page(body)
            self.assertEqual(st, 400, (body, obj))

    def test_laptop_thumbnails_kept_from_the_timeline(self):
        # The Timeline gives the hub what it needs to keep a
        # linked computer's thumbnails, as a folder listing does
        thumbs = os.path.join(self.hub.home, ".cache", "thumbs")
        count = lambda: sum(len(n) for _, _, n in os.walk(thumbs))  # noqa: E731
        st, obj = self.page({"kind": "media"})
        real = next(e for e in obj["results"] if e["name"] == "real.jpg")
        before = count()
        r, _ = self.hub.request("GET", f"/t/{real['id']}", raw=True, timeout=60)
        self.assertEqual(r.status, 200)
        self.assertTrue(self.hubtest.wait_for(lambda: count() > before, timeout=20), "kept on the hub")

    def test_newest_first_across_hub_and_laptop(self):
        st, obj = self.page({"kind": "all"})
        self.assertEqual(st, 200, obj)
        dates = [e["date"] for e in obj["results"]]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual({e["dev"] for e in obj["results"]}, {"hub", self.lap.id})
        lap = next(e for e in obj["results"] if e["name"] == "lap.jpg")
        self.assertEqual(lap["share"], self.lap.share("Docs"))
        self.assertTrue(lap["id"])
        self.assertEqual(lap["cursor"], [lap["date"], lap["cursor"][1]])

    def test_media_is_the_default_kind(self):
        st, obj = self.page({})
        self.assertEqual(st, 200, obj)
        self.assertNotIn("notes.pdf", {e["name"] for e in obj["results"]})

    def test_summary_days_and_total(self):
        st, obj = self.page({"kind": "all", "summary": True})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["total"], sum(n for _, n in obj["days"]))
        self.assertEqual(obj["total"], 6)

    def test_paging_with_next(self):
        seen, before = [], None
        for _ in range(10):
            st, obj = self.page({"kind": "all", "limit": 2, **({"before": before} if before else {})})
            self.assertEqual(st, 200, obj)
            seen += [e["name"] for e in obj["results"]]
            before = obj["next"]
            if before is None:
                break
        self.assertEqual(sorted(seen), sorted({"one.jpg", "two.jpg", "secret.jpg", "notes.pdf", "lap.jpg", "real.jpg"}))

    def test_limited_user_sees_only_their_folders(self):
        h = self.hub
        h.post("/api/stepup", {"pin": self.hubtest.PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        dev = ck.split(".", 1)[0]
        self.addCleanup(lambda: (h.post("/api/stepup", {"pin": self.hubtest.PIN}),
                                 h.post("/api/devices/revoke", {"id": dev})))
        h.post("/api/stepup", {"pin": self.hubtest.PIN})
        st, obj, _ = h.post("/api/access", {"dev": dev, "share": "Pictures", "path": "Private", "level": "none"})
        self.assertEqual(st, 200, obj)
        st, obj = self.page({"kind": "all", "summary": True}, cookie=ck)
        self.assertEqual(st, 200, obj)
        names = {e["name"] for e in obj["results"]}
        self.assertNotIn("secret.jpg", names)
        self.assertIn("one.jpg", names)
        self.assertEqual(obj["total"], len(obj["results"]))
        self.assertEqual(sum(n for _, n in obj["days"]), len(obj["results"]))

    def test_zz_no_request_to_laptop_for_listing(self):
        # runs last: it stops the laptop
        import time
        self.lap.proc.kill()
        self.hubtest.wait_for(lambda: not any(l["online"] for l in self.hub.request("GET", "/api/links")[1].get("links", [])),
                              timeout=30)
        t = time.time()
        st, obj = self.page({"kind": "all"})
        self.assertLess(time.time() - t, 2)
        self.assertEqual(st, 200, obj)
        lap = [e for e in obj["results"] if e["dev"] == self.lap.id]
        self.assertTrue(lap)
        self.assertFalse(any(e["online"] for e in lap))


def all_pages_from(ix, before, limit):
    out = []
    for _ in range(1000):
        rows = ix.timeline(None, None, before, limit)
        out += rows
        if len(rows) < limit:
            return out
        before = (rows[-1]["date"], rows[-1]["id"])
    raise AssertionError("paging never ended")


if __name__ == "__main__":
    unittest.main()
