"""On this day (photos taken on today's date in earlier years) and Places
(photos grouped by the town they were taken in, named on the hub from its
own list of towns, off until it's turned on)."""
import io
import os
import sys
import time
import unittest

from hubtest import APP, PIN, Hub, wait_for

sys.path.insert(0, APP)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

import stargate_places  # noqa: E402

LISBON = ("N", (38.0, 43.0, 20.28), "W", (9.0, 8.0, 21.48))
TOKYO = ("N", (35.0, 41.0, 0.0), "E", (139.0, 41.0, 30.0))


def photo(when=None, gps=None, rgb=(200, 100, 50)):
    im = Image.new("RGB", (64, 48), rgb)
    ex = Image.Exif()
    if when:
        stamp = time.strftime("%Y:%m:%d %H:%M:%S", time.localtime(when))
        ex[306] = stamp
        ex.get_ifd(0x8769)[36867] = stamp
    if gps:
        g = ex.get_ifd(0x8825)
        g[1], g[2], g[3], g[4] = gps
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex)
    return buf.getvalue()


def years_ago(n, days=0):
    t = time.localtime()
    return time.mktime((t.tm_year - n, t.tm_mon, t.tm_mday, 12, 0, 0, 0, 0, -1)) + days * 86400


class PlaceNames(unittest.TestCase):
    def test_towns_and_countries(self):
        p = stargate_places.PLACES
        self.assertEqual(p.name_of(38.7223, -9.1393), "Lisbon, Portugal")
        self.assertEqual(p.name_of(51.5074, -0.1278), "London, United Kingdom")
        self.assertEqual(p.name_of(35.68, 139.69), "Tokyo, Japan")

    def test_no_fix_or_open_sea_is_nowhere(self):
        p = stargate_places.PLACES
        self.assertIsNone(p.name_of(0, 0))
        self.assertIsNone(p.name_of(-30, -140))
        self.assertIsNone(p.name_of("x", None))
        self.assertIsNone(p.name_of(91, 0))

    def make(self, lines, raw=None):
        import gzip
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        path = os.path.join(d, "places.tsv.gz")
        if raw is not None:
            with open(path, "wb") as f:
                f.write(raw)
        else:
            with gzip.open(path, "wt", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        return stargate_places.Places(path)

    def test_a_town_up_to_250_km_north_or_south_gives_its_country(self):
        p = self.make(["@XX\tExampleland", "13.05\t20.0\tFarville\t0\tXX"])
        self.assertEqual(p.name_of(10.9, 20.0), "Exampleland")  # about 239 km due south

    def test_a_broken_list_names_nothing_and_does_not_raise(self):
        import gzip
        whole = gzip.compress(("@XX\tExampleland\n" + "10.0\t20.0\tTown\t0\tXX\n" * 2000).encode())
        p = self.make(None, raw=whole[: len(whole) // 2])
        self.assertIsNone(p.name_of(10.0, 20.0))
        self.assertFalse(p.ready())

    @unittest.skipIf(Image is None, "needs Pillow")
    def test_gps_from_a_photo(self):
        ex = Image.open(io.BytesIO(photo(gps=LISBON))).getexif()
        lat, lon = stargate_places.photo_gps(ex)
        self.assertAlmostEqual(lat, 38.72230, places=4)
        self.assertAlmostEqual(lon, -9.13930, places=4)
        self.assertIsNone(stargate_places.photo_gps(Image.open(io.BytesIO(photo())).getexif()))


@unittest.skipIf(Image is None, "needs Pillow")
class IndexQueries(unittest.TestCase):
    """The index's queries behind On this day and Places, on their own."""

    def setUp(self):
        import shutil
        import tempfile
        import stargate_search
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ix = stargate_search.SearchIndex(os.path.join(self.dir, "s.db"))
        self.addCleanup(self.ix.db.close)

    def add(self, rows):
        """rows: (path, taken, place)"""
        self.ix.db.executemany(
            "INSERT INTO files (dev, share, path, name, dir, kind, size, mtime, taken, place) "
            "VALUES ('hub', 'Pictures', ?, ?, 0, 'photo', 10, ?, ?, ?)",
            [(p, p.rsplit("/", 1)[-1], t, t, place) for p, t, place in rows])
        self.ix.db.commit()

    def test_on_this_day_keeps_every_year_however_many_photos_the_newest_has(self):
        last = years_ago(1)
        self.add([(f"busy/{n}.jpg", last + n, None) for n in range(2100)] + [("old.jpg", years_ago(9), None)])
        got = self.ix.on_this_day(time.localtime().tm_mon, time.localtime().tm_mday, time.localtime().tm_year, limit=50)
        self.assertEqual(sorted(got), sorted({time.localtime(last).tm_year, time.localtime(years_ago(9)).tm_year}))
        self.assertTrue(all(len(v) <= 50 for v in got.values()))

    def test_places_are_counted_in_one_go_with_their_newest_visible_photo(self):
        self.add([(f"Lisbon/{n}.jpg", 1000 + n, "Lisbon") for n in range(6000)]
                 + [("Private/newest.jpg", 99999, "Lisbon"), ("Tokyo/t.jpg", 500, "Tokyo")])
        calls = []
        real = self.ix.db
        self.addCleanup(setattr, self.ix, "db", real)

        class Counting:
            def execute(self, *a):
                calls.append(a[0])
                return real.execute(*a)
        self.ix.db = Counting()
        got = self.ix.place_summary(lambda e: not e["path"].startswith("Private/"))
        self.assertEqual(len(calls), 1)
        self.assertEqual([(p, n) for p, n, _ in got], [("Lisbon", 6000), ("Tokyo", 1)])
        self.assertEqual(got[0][2]["path"], "Lisbon/5999.jpg")


class OnTheHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={
            "Pictures/Trips/lisbon-1.jpg": photo(years_ago(2), LISBON),
            "Pictures/Trips/lisbon-2.jpg": photo(years_ago(2, 3), LISBON),
            "Pictures/Trips/tokyo.jpg": photo(years_ago(5), TOKYO),
            "Pictures/Private/secret.jpg": photo(years_ago(5), TOKYO),
            "Pictures/other-day.jpg": photo(years_ago(1, 40)),
            "Pictures/no-date.jpg": photo(),
        })
        cls.hub.login()
        # every dated photo read, not just one of each year (the index reads them in the background)
        ok = wait_for(lambda: [(y["ago"], y["count"]) for y in cls.hub.request("GET", "/api/memories")[1].get("years", [])]
                      == [(2, 1), (5, 2)], timeout=60)
        if not ok:
            cls.hub.stop()
            raise RuntimeError("the photos' dates were never read")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_a_on_this_day_by_year(self):
        st, obj, _ = self.hub.request("GET", "/api/memories")
        self.assertEqual(st, 200, obj)
        self.assertEqual([(y["ago"], y["count"]) for y in obj["years"]], [(2, 1), (5, 2)])
        self.assertEqual({f["name"] for f in obj["years"][0]["files"]}, {"lisbon-1.jpg"})
        f = obj["years"][1]["files"][0]
        self.assertTrue(f["id"] and f["share"] == "Pictures" and f["online"], f)

    def test_b_places_are_off_until_turned_on(self):
        st, obj, _ = self.hub.request("GET", "/api/places")
        self.assertEqual((st, obj["on"], obj["places"]), (200, False, []))
        # nothing about where photos were taken is in the index while it's off
        import sqlite3
        db = sqlite3.connect(f"file:{os.path.join(self.hub.home, '.secrets', 'search.db')}?mode=ro", uri=True)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM files WHERE lat IS NOT NULL OR place IS NOT NULL").fetchone()[0], 0)
        finally:
            db.close()

    def test_c_turning_places_on_names_the_towns(self):
        h = self.hub
        st, obj, _ = h.post("/api/local/settings", {"places": True})
        self.assertEqual(st, 200, obj)

        def places():
            return {p["place"]: p["count"] for p in h.request("GET", "/api/places")[1].get("places", [])}
        self.assertTrue(wait_for(lambda: places() == {"Lisbon, Portugal": 2, "Tokyo, Japan": 2}, timeout=60), places())
        st, obj, _ = h.request("GET", "/api/places?place=" + "Lisbon%2C%20Portugal")
        self.assertEqual(sorted(f["name"] for f in obj["files"]), ["lisbon-1.jpg", "lisbon-2.jpg"])

    def test_d_a_device_sees_only_the_places_it_may_open(self):
        h = self.hub
        h.post("/api/local/settings", {"places": True})
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        dev = ck.split(".", 1)[0]
        self.addCleanup(lambda: (h.post("/api/stepup", {"pin": PIN}), h.post("/api/devices/revoke", {"id": dev})))
        h.post("/api/stepup", {"pin": PIN})
        h.post("/api/access", {"dev": dev, "share": "Pictures", "path": "Private", "level": "none"})
        wait_for(lambda: len(h.request("GET", "/api/places")[1].get("places", [])) == 2, timeout=60)
        mine = {p["place"]: p["count"] for p in h.request("GET", "/api/places", cookie=ck)[1]["places"]}
        self.assertEqual(mine.get("Tokyo, Japan"), 1)
        years = h.request("GET", "/api/memories", cookie=ck)[1]["years"]
        self.assertEqual([(y["ago"], y["count"]) for y in years], [(2, 1), (5, 1)])

    def test_e_turning_places_off_forgets_them(self):
        h = self.hub
        h.post("/api/local/settings", {"places": True})
        wait_for(lambda: h.request("GET", "/api/places")[1].get("places"), timeout=60)
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/local/settings", {"places": False})
        self.assertEqual(st, 200, obj)
        self.assertEqual(h.request("GET", "/api/places")[1], {"on": False, "places": []})
        import sqlite3
        db = sqlite3.connect(f"file:{os.path.join(self.hub.home, '.secrets', 'search.db')}?mode=ro", uri=True)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM files WHERE lat IS NOT NULL OR place IS NOT NULL").fetchone()[0], 0)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
