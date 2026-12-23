"""Sharing files to Stargate from another app (the share sheet), and pasting files or a screenshot
into the open folder. The browser parts were written against the Web Share Target and Clipboard
specs; these tests keep the pieces and their privacy rules from going missing."""
import json
import os
import re
import unittest

from hubtest import APP, Hub

STATIC = os.path.join(APP, "static")


def read(name):
    if name == "app.js":  # the page script is split over app.js and the files after it
        import hubtest
        return hubtest.page_script()
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def body(js, head):
    i = js.index(head)
    m = re.compile(r"\n\S").search(js, i + len(head))
    return js[i:m.start() if m else len(js)]


class ShareTarget(unittest.TestCase):
    def test_manifest_offers_a_share_target(self):
        m = json.loads(read("manifest.webmanifest"))
        st = m["share_target"]
        self.assertEqual((st["action"], st["method"], st["enctype"]), ("/share-in", "POST", "multipart/form-data"))
        self.assertEqual(st["params"]["files"][0]["name"], "files")

    def test_worker_keeps_shares_in_memory_only_and_hands_them_over_once(self):
        sw = read("sw.js")
        self.assertIn('"/share-in"', sw)
        self.assertIn('Response.redirect("/#/share", 303)', sw)
        self.assertNotIn("indexedDB", sw)
        self.assertNotIn(".put(", sw)
        take = sw[sw.index('addEventListener("message"'):]
        take = take[:take.index("});") + 3]
        self.assertIn("shared = null", take, "taken once")
        self.assertIn("SHARE_KEEP_MS", take, "and not kept for long")
        self.assertIn("shared.done()", take, "taking it lets the worker stop again")
        share = sw[sw.index('pathname === "/share-in"'):]
        share = share[:share.index("return;")]
        self.assertIn("e.waitUntil(", share, "the browser can't stop the worker (and lose the files) before they're taken")
        self.assertIn("const SHARE_KEEP_MS = 4 * 60000;", sw, "under the five minutes a browser gives one event")

    def test_page_takes_the_share_and_uploads_where_chosen(self):
        js = read("app.js")
        self.assertIn('"share"].includes(h)', js)
        self.assertIn('if (page === "share") return renderShareIn();', js)
        r = body(js, "async function renderShareIn(")
        self.assertIn("sharedFromWorker()", r)
        self.assertIn("enqueue(files, here)", r, "through the usual duplicate check and resumable upload")
        self.assertIn("isView()", r)


class PasteIntoFolder(unittest.TestCase):
    def test_paste_uploads_into_the_open_folder(self):
        js = read("app.js")
        i = js.index('document.addEventListener("paste"')
        h = js[i:js.index("\n});", i)]
        self.assertIn("input, textarea, select, [contenteditable]", h, "typing in a box is left alone")
        self.assertIn("clipboardData", h)
        self.assertIn("writable(state.share)", h)
        self.assertIn("enqueue(files.map(pastedName), destOf(state.share, state.path))", h)
        self.assertIn("Screenshot ", body(js, "function pastedName("))

    def test_stargates_own_copy_still_comes_first(self):
        js = read("app.js")
        self.assertIn('if (mod && e.key.toLowerCase() === "v" && state.clip) { e.preventDefault(); return runAction("paste", []); }', js)


class ShareInWithoutWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_post_without_the_worker_goes_to_the_page_and_keeps_nothing(self):
        r, data = self.hub.request("POST", "/share-in", b"--x\r\n", cookie="", raw=True,
                                   headers={"Content-Type": "multipart/form-data; boundary=x", "X-Stargate": ""})
        self.assertEqual(r.status, 303)
        self.assertEqual(r.getheader("Location"), "/#/share")
        self.assertEqual(data, b"")


if __name__ == "__main__":
    unittest.main()
