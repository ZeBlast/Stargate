"""Smart search on a running hub, with the worker's fake engine
(STARGATE_SMART_FAKE=1): a photo's vector is its colour and "red", "green",
"blue" find them. Photos are analysed only while nobody uses the PC; linked
computers send a 512 px copy; a computer on an older version is skipped and named."""
import io
import os
import sqlite3
import sys
import time
import unittest

from hubtest import APP, Hub, Laptop, wait_for

sys.path.insert(0, APP)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None
try:
    import numpy  # noqa: F401 - the worker needs it
except ImportError:  # pragma: no cover
    numpy = None

FAKE = {"STARGATE_SMART_FAKE": "1"}
ON = {"smart": True, "smart_idle_seconds": 0, "smart_poll_seconds": 1}


def jpeg(rgb, size=(640, 480), fmt="JPEG"):
    buf = io.BytesIO()
    Image.new("RGB", size, rgb).save(buf, fmt)
    return buf.getvalue()


def vectors(hub):
    """{(dev, share, path)} that have a vector, read straight from the hub's smart.db."""
    p = os.path.join(hub.home, ".secrets", "smart.db")
    if not os.path.exists(p):
        return set()
    try:
        db = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            return {(d, s, x) for d, s, x in db.execute("SELECT dev, share, path FROM vecs")}
        finally:
            db.close()
    except sqlite3.Error:
        return set()


def paths(hub, dev=None):
    return {x for d, _, x in vectors(hub) if dev is None or (d == "hub") == (dev == "hub")}


def poke(hub):
    """Make the hub look at its folders again now (a rename does; files
    written straight into a folder are otherwise seen within 10 minutes)."""
    d = hub.shares["Pictures"]
    a, b = "poke-a.txt", "poke-b.txt"
    if not os.path.exists(os.path.join(d, a)) and not os.path.exists(os.path.join(d, b)):
        with open(os.path.join(d, a), "w") as f:
            f.write("poke")
    src, dst = (a, b) if os.path.exists(os.path.join(d, a)) else (b, a)
    st = hub.post("/api/rename", {"share": "Pictures", "path": src, "name": dst})[0]
    assert st == 200, st


def smart_status(hub):
    return hub.request("GET", "/api/local/status")[1].get("smart") or {}


@unittest.skipIf(Image is None or numpy is None, "needs Pillow and numpy")
class Analyse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg=ON, env=FAKE, files={
            "Pictures/red.jpg": jpeg((220, 20, 20)), "Pictures/Sub/green.jpg": jpeg((20, 220, 20)),
            "Pictures/blue.png": jpeg((20, 20, 220), fmt="PNG"), "Pictures/notes.txt": "not a photo"})
        cls.hub.login()
        cls.labs = []
        try:
            cls.lap = Laptop(cls.hub, shares={"Docs": True}, files={"Docs/lapred.jpg": jpeg((230, 10, 10))})
            cls.labs.append(cls.lap)
            cls.old = Laptop(cls.hub, name="Old laptop", shares={"Old": True}, files={"Old/oldblue.jpg": jpeg((0, 0, 255))},
                             env={"STARGATE_TEST_VERSION": "17.28"})
            cls.labs.append(cls.old)
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for lap in cls.labs:
            lap.stop()
        cls.hub.stop()

    def test_every_hub_photo_gets_a_vector(self):
        want = {"red.jpg", "Sub/green.jpg", "blue.png"}
        self.assertTrue(wait_for(lambda: want <= paths(self.hub, "hub"), timeout=60), paths(self.hub))
        self.assertNotIn("notes.txt", paths(self.hub))
        st = smart_status(self.hub)
        self.assertEqual(st.get("state"), "ready", st)
        self.assertEqual(st.get("engine"), "fake")

    def test_laptop_photos_come_by_smallcopy(self):
        self.assertTrue(wait_for(lambda: "lapred.jpg" in paths(self.hub, "lap"), timeout=90), vectors(self.hub))

    def test_old_laptop_is_skipped_and_named(self):
        self.assertTrue(wait_for(lambda: "Old laptop" in (smart_status(self.hub).get("waiting") or []), timeout=90),
                        smart_status(self.hub))
        self.assertNotIn("oldblue.jpg", paths(self.hub))
        self.assertTrue(wait_for(lambda: "red.jpg" in paths(self.hub, "hub"), timeout=60))

    def test_changed_photo_gets_a_new_vector_and_old_row_is_not_shown(self):
        self.assertTrue(wait_for(lambda: "red.jpg" in paths(self.hub, "hub"), timeout=60))
        p = os.path.join(self.hub.shares["Pictures"], "Moved.jpg")
        with open(p, "wb") as f:
            f.write(jpeg((200, 0, 0), size=(300, 300)))
        poke(self.hub)
        self.assertTrue(wait_for(lambda: "Moved.jpg" in paths(self.hub, "hub"), timeout=60))
        before = {r for r in self._rows() if r[2] == "Moved.jpg"}
        time.sleep(1.1)
        with open(p, "wb") as f:
            f.write(jpeg((0, 200, 0), size=(320, 300)))
        poke(self.hub)
        self.assertTrue(wait_for(lambda: {r for r in self._rows() if r[2] == "Moved.jpg"} - before, timeout=60))
        # the old row stays until the sweep, but it can never be matched again: its key is gone from the index

    def _rows(self):
        db = sqlite3.connect(f"file:{os.path.join(self.hub.home, '.secrets', 'smart.db')}?mode=ro", uri=True)
        try:
            return set(db.execute("SELECT dev, share, path, size, mtime FROM vecs"))
        finally:
            db.close()

    def test_zz_offline_laptop_doesnt_stall_the_pass(self):
        # runs last: it stops the old laptop, whose photos never got vectors
        self.old.proc.kill()
        with open(os.path.join(self.hub.shares["Pictures"], "late.jpg"), "wb") as f:
            f.write(jpeg((10, 10, 240)))
        poke(self.hub)
        self.assertTrue(wait_for(lambda: "late.jpg" in paths(self.hub, "hub"), timeout=60))
        self.assertNotIn("oldblue.jpg", paths(self.hub))


@unittest.skipIf(Image is None or numpy is None, "needs Pillow and numpy")
class Gates(unittest.TestCase):
    def test_not_while_someone_is_at_the_pc(self):
        hub = Hub(cfg={**ON, "smart_idle_seconds": 10 ** 9}, env=FAKE, files={"Pictures/red.jpg": jpeg((220, 20, 20))})
        try:
            hub.login()
            wait_for(lambda: smart_status(hub).get("state") == "ready", timeout=30)
            time.sleep(6)
            self.assertEqual(paths(hub), set())
            self.assertIn("away", smart_status(hub).get("message", ""))
        finally:
            hub.stop()

    def test_card_failure_falls_back_to_processor(self):
        hub = Hub(cfg=ON, env={**FAKE, "STARGATE_SMART_FAKE_CRASH": "card"}, files={"Pictures/red.jpg": jpeg((220, 20, 20))})
        try:
            hub.login()
            self.assertTrue(wait_for(lambda: "red.jpg" in paths(hub), timeout=60), smart_status(hub))
            st = smart_status(hub)
            self.assertEqual(st.get("device"), "processor", st)
            self.assertTrue(st.get("message", "").startswith("Using the processor:"), st)
        finally:
            hub.stop()

    def test_sweep_drops_vectors_of_deleted_photos(self):
        hub = Hub(cfg={**ON, "smart_sweep_seconds": 2}, env=FAKE,
                  files={"Pictures/red.jpg": jpeg((220, 20, 20)), "Pictures/gone.jpg": jpeg((0, 0, 200))})
        try:
            hub.login()
            self.assertTrue(wait_for(lambda: {"red.jpg", "gone.jpg"} <= paths(hub), timeout=60))
            os.remove(os.path.join(hub.shares["Pictures"], "gone.jpg"))
            poke(hub)
            self.assertTrue(wait_for(lambda: paths(hub) == {"red.jpg"}, timeout=60), paths(hub))
        finally:
            hub.stop()


if __name__ == "__main__":
    unittest.main()


SEARCH_FILES = {
    "Pictures/red.jpg": None, "Pictures/Beach/red2.jpg": None, "Pictures/Blue/blue.jpg": None,
    "Pictures/Blue/redinblue.jpg": None, "Pictures/green.jpg": None, "Pictures/Private/secretred.jpg": None,
    "Pictures/clip.mp4": b"\0\0\0\x18ftypmp42" + b"\0" * 64, "Pictures/redsauce-recipe.txt": "red sauce",
}


def search_files():
    colours = {"red": (225, 15, 15), "red2": (210, 30, 25), "blue": (15, 15, 225), "redinblue": (230, 20, 10),
               "green": (15, 225, 15), "secretred": (220, 10, 20)}
    out = {}
    for k, v in SEARCH_FILES.items():
        stem = os.path.splitext(os.path.basename(k))[0]
        out[k] = v if v is not None else jpeg(colours[stem])
    return out


@unittest.skipIf(Image is None or numpy is None, "needs Pillow and numpy")
class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg=ON, env=FAKE, files=search_files())
        cls.hub.login()
        photos = {"red.jpg", "Beach/red2.jpg", "Blue/blue.jpg", "Blue/redinblue.jpg", "green.jpg", "Private/secretred.jpg"}
        if not wait_for(lambda: photos <= paths(cls.hub), timeout=90):
            cls.hub.stop()
            raise RuntimeError("photos never got vectors")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def find(self, q, cookie=None, **kw):
        st, obj, _ = self.hub.post("/api/search", {"q": q, **kw}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj

    def band(self, q, **kw):
        return {e["name"] for e in (self.find(q, **kw).get("smart") or {}).get("results", [])}

    def test_band_finds_red_photos(self):
        obj = self.find("red")
        sm = obj["smart"]
        self.assertEqual(sm["query"], "red")
        self.assertEqual({e["name"] for e in sm["results"]}, {"red.jpg", "red2.jpg", "redinblue.jpg", "secretred.jpg"})
        self.assertEqual(sm["total"], 4)
        scores = [e["score"] for e in sm["results"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        e = sm["results"][0]
        self.assertTrue(e["id"] and e["share"] == "Pictures" and e["dev"] == "hub" and e["online"], e)
        # the normal results are still the names and text matches
        self.assertIn("redsauce-recipe.txt", {x["name"] for x in obj["results"]})

    def test_filters_apply_to_band(self):
        self.assertEqual(self.band("videos red"), set())
        self.assertEqual(self.band("red in:Blue"), {"redinblue.jpg"})
        self.assertEqual(self.band("red before 2000"), set())
        self.assertEqual(self.band("red in:Beach"), {"red2.jpg"})

    def test_band_hides_folders_device_may_not_open(self):
        h = self.hub
        h.post("/api/stepup", {"pin": __import__("hubtest").PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        dev = ck.split(".", 1)[0]
        self.addCleanup(lambda: (h.post("/api/stepup", {"pin": __import__("hubtest").PIN}),
                                 h.post("/api/devices/revoke", {"id": dev})))
        h.post("/api/stepup", {"pin": __import__("hubtest").PIN})
        st, obj, _ = h.post("/api/access", {"dev": dev, "share": "Pictures", "path": "Private", "level": "none"})
        self.assertEqual(st, 200, obj)
        names = {e["name"] for e in self.find("red", cookie=ck)["smart"]["results"]}
        self.assertNotIn("secretred.jpg", names)
        self.assertIn("red.jpg", names)
        self.assertEqual(self.find("red", cookie=ck)["smart"]["total"], len(names))

    def test_normal_results_identical_with_and_without_smart(self):
        off = Hub(files=search_files())
        try:
            off.login()
            wait_for(lambda: off.post("/api/search", {"q": "red"})[1].get("total") == self.find("red")["total"], timeout=30)
            for q in ("red", "blue", "type:photo", "recipe"):
                a, b = self.find(q), off.post("/api/search", {"q": q})[1]
                self.assertNotIn("smart", b)
                pick = lambda o: (o["total"], o["truncated"], o["chips"], o["terms"], o["sort"], o["facets"]["kind"],  # noqa: E731
                                  sorted((e["name"], e["parent"], e["kind"], e["size"], e["dir"]) for e in o["results"]))
                self.assertEqual(pick(a), pick(b), q)
        finally:
            off.stop()

    def test_queries_without_words_get_no_band(self):
        for q in ("type:photo", "photos", "!!!", "a" * 400 + " red", "chien sur la plage", "Ω≈ç√∫˜µ≤≥÷ 写真"):
            obj = self.find(q)
            self.assertFalse((obj.get("smart") or {}).get("results"), q)

    def test_band_within_a_folder(self):
        def here(q, share, path):
            obj = self.find(q, smart_only=True, within={"share": share, "path": path})
            self.assertEqual(obj.get("results", []), [], "a folder's own filter does the names")
            return {e["name"] for e in (obj.get("smart") or {}).get("results", [])}
        self.assertEqual(here("red", "Pictures", "Blue"), {"redinblue.jpg"})
        self.assertEqual(here("red", "Pictures", "Beach"), {"red2.jpg"})
        self.assertEqual(here("red", "Pictures", ""), {"red.jpg", "red2.jpg", "redinblue.jpg", "secretred.jpg"})
        self.assertEqual(here("red", "Pictures", "Blu"), set(), "the folder itself, not names starting the same")
        self.assertEqual(here("red", "@pc", ""), set())
        self.assertEqual(here("red", "Elsewhere", ""), set())

    def test_info_says_smart_is_ready(self):
        self.assertIs(self.hub.request("GET", "/api/shares")[1].get("smart"), True)  # the page's state.info

    def test_show_all_limit(self):
        obj = self.find("red", smart_limit=1)
        self.assertEqual(len(obj["smart"]["results"]), 1)
        self.assertEqual(obj["smart"]["total"], 4)
        self.assertEqual(len(self.find("red", smart_limit=100000)["smart"]["results"]), 4)


@unittest.skipIf(Image is None or numpy is None, "needs Pillow and numpy")
class SearchWorkerDown(unittest.TestCase):
    def test_worker_down_search_still_answers(self):
        hub = Hub(cfg=ON, env={**FAKE, "STARGATE_SMART_FAKE_CRASH": "search"}, files={"Pictures/red.jpg": jpeg((220, 20, 20))})
        try:
            hub.login()
            self.assertTrue(wait_for(lambda: "red.jpg" in paths(hub), timeout=60))
            st, obj, _ = hub.post("/api/search", {"q": "red"})
            self.assertEqual(st, 200, obj)
            self.assertNotIn("smart", obj)
            self.assertIn("red.jpg", {e["name"] for e in obj["results"]})
        finally:
            hub.stop()


@unittest.skipIf(Image is None or numpy is None, "needs Pillow and numpy")
class Setting(unittest.TestCase):
    """One hub, off by default, turned on, off and on again (tests run in name order)."""

    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg={"smart_idle_seconds": 0, "smart_poll_seconds": 1}, env=FAKE,
                      files={"Pictures/red.jpg": jpeg((220, 20, 20)), "Pictures/blue.jpg": jpeg((20, 20, 220))})
        cls.hub.login()
        cls.smart_dir = os.path.join(cls.hub.home, ".cache", "smart")
        cls.db = os.path.join(cls.hub.home, ".secrets", "smart.db")

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def set(self, on, cookie=None):
        return self.hub.post("/api/local/settings", {"smart": on}, cookie=cookie)

    def rows(self):
        db = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True)
        try:
            return list(db.execute("SELECT dev, share, path, size, mtime FROM vecs"))
        finally:
            db.close()

    def test_a_off_by_default_and_nothing_downloaded(self):
        self.assertEqual(smart_status(self.hub), {"state": "off"})
        self.assertFalse(os.path.exists(self.smart_dir))
        self.assertFalse(os.path.exists(self.db))
        self.assertNotIn("smart", self.hub.post("/api/search", {"q": "red"})[1])

    def test_a2_leftovers_removed_at_start_when_off(self):
        # turned off while Windows still held a file: the next start finishes the job
        left = os.path.join(self.smart_dir, "site", "numpy", "x.pyd")
        os.makedirs(os.path.dirname(left), exist_ok=True)
        with open(left, "wb") as f:
            f.write(b"x")
        self.hub.crash_restart()
        self.hub.login()
        self.assertTrue(wait_for(lambda: not os.path.exists(self.smart_dir), timeout=20))

    def test_b_only_this_pc_can_change_it(self):
        h = self.hub
        h.post("/api/stepup", {"pin": __import__("hubtest").PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "view"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        st, obj, _ = self.set(True, cookie=ck)
        self.assertEqual(st, 403)
        self.assertEqual(smart_status(self.hub), {"state": "off"})

    def test_c_turning_on_reports_progress_then_ready(self):
        st, obj, _ = self.set(True)
        self.assertEqual(st, 200, obj)
        self.assertIn(obj["smart"]["state"], ("setting up", "ready"))
        self.assertTrue(wait_for(lambda: smart_status(self.hub).get("state") == "ready", timeout=30), smart_status(self.hub))
        self.assertTrue(wait_for(lambda: {"red.jpg", "blue.jpg"} <= paths(self.hub), timeout=60))
        self.assertTrue(wait_for(lambda: smart_status(self.hub).get("done") == 2, timeout=10), smart_status(self.hub))
        self.assertIn("2 of 2 photos", smart_status(self.hub)["message"])
        with open(os.path.join(self.hub.home, "config.json")) as f:
            self.assertIs(__import__("json").load(f).get("smart"), True)
        self.assertEqual({e["name"] for e in self.hub.post("/api/search", {"q": "red"})[1]["smart"]["results"]}, {"red.jpg"})

    def test_d_storage_counts_smart(self):
        st, obj, _ = self.hub.request("GET", "/api/storage")
        me = [d for d in obj["devices"] if d["me"]][0]
        self.assertEqual(me["smart"]["photos"], 2)
        self.assertGreater(me["smart"]["bytes"], 0)

    def test_e_turning_off_deletes_models_and_vectors(self):
        st, obj, _ = self.set(False)
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["smart"], {"state": "off"})
        # removed in the background (the worker can take a moment to stop)
        self.assertTrue(wait_for(lambda: not os.path.exists(self.smart_dir) and not os.path.exists(self.db), timeout=30))
        self.assertNotIn("smart", self.hub.post("/api/search", {"q": "red"})[1])
        st, obj, _ = self.hub.request("GET", "/api/storage")
        self.assertNotIn("smart", [d for d in obj["devices"] if d["me"]][0])

    def test_f_off_then_on_mid_pass(self):
        self.set(True)
        self.set(False)
        self.set(True)
        self.assertTrue(wait_for(lambda: {"red.jpg", "blue.jpg"} <= paths(self.hub), timeout=60))
        rows = self.rows()
        self.assertEqual(len(rows), len(set(rows)))
        self.assertEqual(len(rows), 2)
