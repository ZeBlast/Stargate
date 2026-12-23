"""Text in photos and scans in the page script: the setting on This computer
(with its progress line), the words in Info, and the Storage row. These keep
the pieces from going missing; they haven't been tried in a real browser."""
import re
import unittest

from test_smart_js import body, read


class Setting(unittest.TestCase):
    def test_switch_after_smart_search(self):
        comp = body(read("app.js"), "async function renderComputer(")
        self.assertIn('sw("ocr"', comp)
        self.assertLess(comp.index('sw("smart"'), comp.index('sw("ocr"'))
        self.assertIn('id="ocrTxt"', comp)

    def test_line_says_what_it_downloads_and_names_waiting_computers(self):
        line = body(read("app.js"), "function ocrLine(")
        self.assertIn("Downloads about 115 MB once", line)
        self.assertIn("everything stays on this PC", line)
        self.assertIn("oc.waiting", line)
        self.assertIn("oc.offline", line)
        self.assertIn("esc(oc.message", line)
        self.assertIn("Search inside documents", line)

    def test_the_line_keeps_up_while_it_works(self):
        watch = body(read("app.js"), "function smartWatch(")
        self.assertIn("ocrLine(s.ocr", watch)
        self.assertRegex(watch, r"bgWorking\(s\.ocr\)")


class Info(unittest.TestCase):
    def test_words_shown_with_a_copy_button(self):
        info = body(read("app.js"), "function renderInfo(")
        self.assertIn("meta.text_in_photo", info)
        self.assertIn("esc(meta.text_in_photo)", info, "the words are escaped")
        self.assertIn("ocrCopy", info)

    def test_storage_row(self):
        self.assertIn("Text in photos and scans", read("app.js"))
        self.assertTrue(re.search(r"d\.ocr \? row\(", read("app.js")))


if __name__ == "__main__":
    unittest.main()
