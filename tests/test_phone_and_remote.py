"""Phone updates, and opening files from the VM and Drive.

  1  A linked computer's requests wait in line by priority: opening a file
     or folder goes ahead of thumbnails, and what nobody waits for any more
     isn't sent on.
  2  Opening a file from another computer or Drive says how far it has got
     (/api/opening), and the viewer shows it.
  3  Thumbnails from a linked computer (and plain Drive folders) are kept on
     the hub, so a folder seen before shows them without asking again.
  4  "Is this file on the hub already?" (/api/upload/check), so the phone
     doesn't send a file twice; the app keeps a record of what it sent.
  5  The app: the full keyboard for the PIN, the hub page's colours, and its
     menu in the page (More › This phone) instead of Android's title bar.
  6  The folder filter is one box like the buttons beside it.
"""
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import types
import unittest

from hubtest import APP, Hub, Laptop, PIN, wait_for

import stargate_link
import stargate_opening
from stargate_jobs import HashCache

STATIC = os.path.join(APP, "static")
ANDROID = os.path.join(APP, "android")
SRC = os.path.join(ANDROID, "src", "local", "stargate", "app")


def read(*parts):
    if parts[-1] == "app.js":  # the page script is split over app.js and the files after it
        import hubtest
        return hubtest.page_script()
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def jpeg(color=(200, 60, 40), size=(900, 600)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "JPEG", quality=85)
    return b.getvalue()


# ---------------------------------------------------------------- 1 priority

class LinkQueueOrder(unittest.TestCase):
    def broker(self):
        st = types.SimpleNamespace(data={"links": {"aaaa0001": {"name": "VM", "remote": True, "token_hash": "x"}}},
                                   lock=threading.Lock(), reload=lambda force=False: None, save=lambda: None)
        b = stargate_link.LinkBroker(st)
        b.seen["aaaa0001"] = (time.time(), ["Published"])
        return b

    def ask(self, b, op, wait=30):
        t = threading.Thread(target=lambda: self._call(b, op, wait), daemon=True)
        t.start()
        wait_for(lambda: any(p.op == op for p in list(b.pending.values())), timeout=5, step=0.01)
        return t

    def _call(self, b, op, wait):
        try:
            b.call("aaaa0001", op, {"share": "Published", "path": "x"}, wait=wait)
        except stargate_link.LinkOffline:
            pass

    def test_opening_a_file_goes_ahead_of_thumbnails(self):
        b = self.broker()
        for _ in range(3):
            self.ask(b, "thumb")
        self.ask(b, "file")
        got = [b.poll("aaaa0001", ["Published"]).op for _ in range(4)]
        self.assertEqual(got, ["file", "thumb", "thumb", "thumb"])

    def test_listing_a_folder_goes_ahead_too_and_order_is_kept_within_a_kind(self):
        b = self.broker()
        self.ask(b, "thumb")
        self.ask(b, "list")
        self.ask(b, "view")
        self.assertEqual([b.poll("aaaa0001", ["Published"]).op for _ in range(3)], ["list", "view", "thumb"])

    def test_a_request_nobody_waits_for_any_more_is_not_sent(self):
        b = self.broker()
        self.ask(b, "thumb")
        with b.lock:  # whoever asked gave up (timed out)
            b.pending.clear()
        self.ask(b, "file")
        self.assertEqual(b.poll("aaaa0001", ["Published"]).op, "file")

    def test_background_work_is_named(self):
        for op in ("thumb", "dirsize", "index", "extract", "hash"):
            self.assertIn(op, stargate_link.BACKGROUND_OPS)
        for op in ("list", "file", "view", "viewpart", "preview", "meta", "put", "search"):
            self.assertNotIn(op, stargate_link.BACKGROUND_OPS)


# ---------------------------------------------------------------- 2 progress

class OpeningProgress(unittest.TestCase):
    def test_bytes_rate_and_time_left(self):
        o = stargate_opening.Opening()
        k = ("aaaa0001", "Published", "a.pdf")
        o.begin(k)
        self.assertEqual(o.get(k)["stage"], "waiting")
        o.update(k, done=0, total=10_000_000, stage="receiving")
        o.items[k]["samples"] = [(time.time() - 2, 0)]  # 2 MB in 2 s
        o.add(k, 2_000_000)
        s = o.get(k)
        self.assertEqual((s["stage"], s["done"], s["total"]), ("receiving", 2_000_000, 10_000_000))
        self.assertAlmostEqual(s["rate"], 1_000_000, delta=150_000)
        self.assertAlmostEqual(s["left"], 8, delta=1.5)

    def test_a_download_into_a_file_is_measured_by_its_size(self):
        o = stargate_opening.Opening()
        k = ("aaaa0002", "Drive", "big.pdf")
        with tempfile.TemporaryDirectory() as d:
            part = os.path.join(d, "x.part")
            with open(part, "wb") as f:
                f.write(b"z" * 4096)
            o.begin(k)
            o.watch_file(k, part, 8192)
            s = o.get(k)
            self.assertEqual((s["stage"], s["done"], s["total"]), ("fetching", 4096, 8192))

    def test_shared_by_two_requests_and_gone_soon_after(self):
        o = stargate_opening.Opening()
        k = ("aaaa0003", "F", "p.jpg")
        o.begin(k)
        o.begin(k)
        o.end(k)
        self.assertNotEqual(o.get(k)["stage"], "done", "one request still waits")
        o.end(k)
        self.assertEqual(o.get(k)["stage"], "done")
        o.items[k]["ended"] -= stargate_opening.KEEP_DONE + 1
        o._trim()
        self.assertIsNone(o.get(k))

    def test_unknown_is_none(self):
        self.assertIsNone(stargate_opening.Opening().get(("x", "y", "z")))


# ---------------------------------------------------------------- 4 lookups

class Lookups(unittest.TestCase):
    def test_hash_cache_by_size(self):
        with tempfile.TemporaryDirectory() as d:
            hc = HashCache(os.path.join(d, "h.db"))
            p = os.path.join(d, "a.bin")
            with open(p, "wb") as f:
                f.write(b"x" * 1234)
            hc.get(p)
            self.assertEqual(hc.paths_by_size(1234), [p])
            self.assertEqual(hc.paths_by_size(99), [])
            hc.db.close()

    def test_search_index_same_size(self):
        import stargate_search
        with tempfile.TemporaryDirectory() as d:
            ix = stargate_search.SearchIndex(os.path.join(d, "s.db"))
            ix.sync("hub", "Hub", [("Pictures", "a.jpg", False, 500, 1), ("Pictures", "b.jpg", False, 501, 2),
                                   ("Phone uploads", "Camera", True, 0, 3), ("Phone uploads", "Camera/c.jpg", False, 500, 4)])
            self.assertEqual(sorted(ix.same_size("hub", 500)), [("Phone uploads", "Camera/c.jpg"), ("Pictures", "a.jpg")])
            self.assertEqual(ix.same_size("laptop", 500), [])
            ix.db.close()


# ---------------------------------------------------------------- 3, 2, 4 with a real hub

class WithAHubAndALaptop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo = jpeg()
        cls.hub = Hub(files={"Pictures/Trips/beach.jpg": cls.photo})  # the stand-in scanner: uploads land
        cls.hub.login()
        try:
            cls.lap = Laptop(cls.hub, {"Photos": False}, files={"Photos/p1.jpg": jpeg((10, 120, 200))})
        except Exception:
            cls.hub.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_a_laptops_thumbnail_is_kept_on_the_hub(self):
        h = self.hub
        st, ls, _ = h.post("/api/list", {"share": self.lap.share("Photos"), "path": ""})
        self.assertEqual(st, 200, ls)
        fid = next(e["id"] for e in ls["entries"] if e["name"] == "p1.jpg")
        r, first = h.request("GET", "/t/" + fid, raw=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "image/jpeg")
        self.assertLess(len(first), 200_000, "a thumbnail, not the photo")
        # the laptop goes away: the thumbnail is still there for the next visit
        self.lap.proc.kill()
        self.lap.proc.wait(10)
        r, again = h.request("GET", "/t/" + fid, raw=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(again, first)
        # the original isn't: it was never kept (the hub gives up on the vanished laptop)
        r, _ = h.request("GET", "/f/" + fid, raw=True, timeout=60)
        self.assertNotEqual(r.status, 200)

    def test_opening_progress_for_an_unknown_or_local_file_is_empty(self):
        st, obj, _ = self.hub.request("GET", "/api/opening?id=nope")
        self.assertEqual((st, obj), (200, {}))
        st, ls, _ = self.hub.post("/api/list", {"share": "Pictures", "path": "Trips"})
        fid = ls["entries"][0]["id"]
        self.assertEqual(self.hub.request("GET", "/api/opening?id=" + fid)[1], {})

    def check(self, **kw):
        body = {"share": "Phone uploads", "path": "Camera", "name": "IMG_1.jpg", "size": len(self.photo), **kw}
        st, obj, _ = self.hub.post("/api/upload/check", body)
        self.assertEqual(st, 200, obj)
        return obj

    def test_already_on_the_hub(self):
        sha = hashlib.sha256(self.photo).hexdigest()
        # the same photo is in Pictures/Trips under another name
        self.assertTrue(self.check()["maybe"], "a file of that size is on the hub")
        have = wait_for(lambda: self.check(sha256=sha)["have"], timeout=20)
        self.assertEqual(have, {"share": "Pictures", "path": "Trips/beach.jpg"})
        # a pipeline only counts its own place
        self.assertIsNone(self.check(sha256=sha, anywhere=False)["have"])
        # other content of the same size isn't a copy
        self.assertIsNone(self.check(sha256="0" * 64)["have"])
        # nothing of that size: no need to read the file on the phone
        self.assertFalse(self.check(size=len(self.photo) + 7)["maybe"])

    def test_sent_once_then_known_where_it_went(self):
        data = b"phone video " * 5000
        sha = hashlib.sha256(data).hexdigest()
        st, obj, _ = self.hub.request("PUT", "/api/upload", data, headers={
            "X-Share": "Phone%20uploads", "X-Path": "Camera", "X-Name": "VID_9.mp4", "X-Content-SHA256": sha,
            "Content-Type": "application/octet-stream"})
        self.assertEqual(st, 200, obj)
        body = {"share": "Phone uploads", "path": "Camera", "name": "VID_9.mp4", "size": len(data)}
        st, obj, _ = self.hub.post("/api/upload/check", body)
        self.assertTrue(obj["maybe"])
        st, obj, _ = self.hub.post("/api/upload/check", {**body, "sha256": sha})
        self.assertEqual(obj["have"], {"share": "Phone uploads", "path": "Camera/VID_9.mp4"})

    def test_a_read_only_folder_is_refused(self):
        st, obj, _ = self.hub.post("/api/upload/check", {"share": "Locked", "path": "", "name": "a", "size": 5})
        self.assertEqual(st, 403, obj)


# ---------------------------------------------------------------- 5 the app

class TheApp(unittest.TestCase):
    def test_pin_takes_letters_and_symbols(self):
        ui = read(SRC, "Ui.java")
        ask = ui[ui.index("static void askPin"):]
        self.assertIn("InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD", ask)
        self.assertNotIn("TYPE_CLASS_NUMBER", ask)

    def test_the_hub_pages_colours(self):
        css = read(STATIC, "style.css")
        man = read(ANDROID, "AndroidManifest.xml")
        self.assertIn('android:theme="@style/Stargate"', man)
        for night, sel in (("values", ":root {"), ("values-night", "@media (prefers-color-scheme: dark)")):
            colors = read(ANDROID, "res", night, "colors.xml")
            styles = read(ANDROID, "res", night, "styles.xml")
            self.assertIn('<style name="Stargate"', styles)
            for item in ("statusBarColor", "navigationBarColor", "alertDialogTheme", "colorAccent", "windowBackground"):
                self.assertIn(f'name="android:{item}"', styles)
            block = css[css.index(sel):]
            bg = re.search(r'<color name="sg_bg">#([0-9A-F]{6})</color>', colors).group(1).lower()
            self.assertIn(f"--background: #{bg};", block[:3000], f"{night}: the page's background")

    def test_the_menu_is_in_the_page(self):
        main = read(SRC, "MainActivity.java")
        self.assertIn('web.addJavascriptInterface(new Phone(), "StargateApp")', main)
        phone = main[main.index("final class Phone"):main.index("void paintBars")]
        n = phone.count("@JavascriptInterface")
        self.assertEqual(n, 4)
        self.assertEqual(phone.count("if (!isHub(pageUrl))"), n, "only the hub's own page may ask")
        self.assertIn("showBar(true)", main[main.index("onReceivedError"):], "the offline page keeps Android's menu")
        self.assertIn("noHello", main, "an older hub's page keeps it too")
        html, js = read(STATIC, "index.html"), read(STATIC, "app.js")
        for act in ("backup", "clipboard", "settings", "cache", "reload"):
            self.assertIn(f'data-phone="{act}"', html)
            self.assertIn(f'"{act}".equals(what)', main)
        self.assertIn('id="phoneGroup" hidden', html, "a phone browser never shows it")
        self.assertIn("PHONE.hello(1)", js)
        self.assertIn("phoneTheme();", js[js.index("function applyTheme"):js.index("function applyTheme") + 600])

    def test_nothing_is_sent_twice(self):
        share = read(SRC, "ShareActivity.java")
        self.assertIn('"/api/upload/check"', share)
        self.assertIn("sent.has(key)", share)
        self.assertIn("sha256(cr, u)", share, "fingerprinted on the phone only if the hub might have it")
        self.assertIn('"X-Content-SHA256"', share)
        self.assertIn("e.status != 404", share, "an older hub: sent as before")
        self.assertIn("true);", read(SRC, "BackupJob.java")[read(SRC, "BackupJob.java").index("ShareActivity.upload"):][:200])
        self.assertIn("policy, true, false)", read(SRC, "Pipelines.java"), "a pipeline counts only its own place")
        self.assertIn("CREATE TABLE sent", read(SRC, "Sent.java"))
        self.assertIn("sentSummary(ui)", read(SRC, "SettingsActivity.java"))

    def test_login_keyboard_switch(self):
        html, js = read(STATIC, "index.html"), read(STATIC, "app.js")
        self.assertIn('id="pinKbd"', html)
        self.assertIn('inp.inputMode = full ? "text" : "numeric"', js)


# ---------------------------------------------------------------- 2, 6 the page

class ThePage(unittest.TestCase):
    def test_viewer_progress(self):
        js = read(STATIC, "app.js")
        self.assertIn('"/api/opening?id="', js)
        self.assertIn('vLoading(stage, "", m)', js[js.index("async function showData"):][:200])
        pdf = js[js.index("async function showPdf"):][:1800]
        self.assertIn('vLoading(stage, "Opening PDF…", m)', pdf)
        self.assertIn("disableRange: whole", pdf)
        self.assertIn("prog.local(p.loaded, p.total)", pdf)
        self.assertIn("const prog = vProgress(m, stage)", js)

    def test_filter_is_one_box(self):
        css = read(STATIC, "style.css")
        inp = re.search(r"\.ffind input \{([^}]*)\}", css).group(1)
        for k in ("background: transparent !important", "box-shadow: none !important", "border: 0 !important"):
            self.assertIn(k, inp)
        self.assertIn("::-webkit-search-cancel-button", css)
        box = re.search(r"\.ffind \{([^}]*)\}", css).group(1)
        self.assertIn("border-radius: 10px", box, "the same corners as the view and sort buttons")
        self.assertIn("background: var(--muted)", box)
        self.assertIn('class="ffind-x" data-ff-clear', read(STATIC, "index.html"))


if __name__ == "__main__":
    unittest.main()
