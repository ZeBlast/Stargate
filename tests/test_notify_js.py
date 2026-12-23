"""Notifications when work finishes: off until this browser turns them on, only while the page is
in the background, and in fixed words that never name a file, folder, device or wormhole."""
import os
import re
import unittest

from hubtest import APP


def read(name):
    if name == "app.js":  # the page script is split over app.js and the files after it
        import hubtest
        return hubtest.page_script()
    with open(os.path.join(APP, "static", name), encoding="utf-8") as f:
        return f.read()


def body(js, head):
    i = js.index(head)
    m = re.compile(r"\n\S").search(js, i + len(head))
    return js[i:m.start() if m else len(js)]


class Notifications(unittest.TestCase):
    def setUp(self):
        self.js = read("app.js")

    def test_off_until_turned_on_and_only_in_the_background(self):
        self.assertIn('localGet("notify") === "1"', body(self.js, "function notifyOn("))
        n = body(self.js, "function notifyWork(")
        self.assertIn("!document.hidden", n)
        self.assertIn("Notification.requestPermission()", self.js)
        self.assertIn('id="notifyToggle"', read("index.html"))

    def test_fixed_words_only(self):
        n = body(self.js, "function notifyWork(")
        self.assertIn("NOTE_WORDS[kind]", n)
        self.assertNotIn("${", n, "nothing from the work goes into a notification")
        words = self.js[self.js.index("const NOTE_WORDS = {"):self.js.index("};", self.js.index("const NOTE_WORDS = {"))]
        self.assertNotIn("${", words)
        for call in re.findall(r"notifyWork\(([^)]*)\)", self.js):
            if call.strip() == "kind":
                continue
            self.assertRegex(call, r'^[\w.| ?:"!]+$', call)
            self.assertNotRegex(call, r"\.(name|label|path|share)", call)

    def test_hooked_to_the_work(self):
        self.assertIn("notifyWork(", body(self.js, "function onJobFinished("))
        self.assertIn("notifyWork(", body(self.js, "function onArrivalFinished("))
        self.assertIn("notifyWork(", body(self.js, "function finish("))
        self.assertIn('notifyWork("pipeline")', body(self.js, "function eventToasts("))

    def test_worker_brings_the_app_back(self):
        self.assertIn('addEventListener("notificationclick"', read("sw.js"))


if __name__ == "__main__":
    unittest.main()
