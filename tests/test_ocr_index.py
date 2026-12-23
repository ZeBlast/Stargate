"""Text in photos and scans in the search index: which files are still to
read, the words found going in beside the file's name so an ordinary search
finds them, a changed file read again, and the words leaving when either
setting is turned off (photos' words belong to Text in photos; a scanned
PDF's to Search inside documents too)."""
import os
import shutil
import sys
import tempfile
import unittest

from hubtest import APP

sys.path.insert(0, APP)

import stargate_search as S  # noqa: E402

PHOTOS = ("jpg", "png", "heic")


class Index(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ocr-index-")
        self.ix = S.SearchIndex(os.path.join(self.dir, "search.db"))
        self.ix.sync("hub", "Hub", [("P", "old.jpg", False, 100, 1000), ("P", "new.png", False, 200, 2000),
                                    ("P", "Sub", True, 0, 1500), ("P", "notes.txt", False, 10, 1800),
                                    ("D", "scan.pdf", False, 300, 1700), ("D", "anim.gif", False, 5, 1900)])
        self.ix.sync("lap", "Laptop", [("L", "lap.jpg", False, 50, 1600)])
        for fid, *_ in self.ix.todo(["hub", "lap"], 100):
            self.ix.set_extracted(fid, "", None)
        self.ids = {p: i for i, p in self.ix.db.execute("SELECT id, path FROM files")}

    def tearDown(self):
        self.ix.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def todo(self, **kw):
        return [r["path"] for r in self.ix.ocr_todo(kw.pop("devs", ["hub", "lap"]), PHOTOS, **kw)]

    def read(self, path, text):
        r = next(r for r in self.ix.ocr_todo(["hub", "lap"], PHOTOS, ["hub"], 100) if r["path"] == path)
        return self.ix.set_ocr(r["id"], r["size"], r["mtime"], text)

    def find(self, q):
        return {e["name"] for e in self.ix.search(S.parse(q))["results"]}

    def test_photos_newest_first_and_pdfs_only_where_asked(self):
        self.assertEqual(self.todo(), ["new.png", "lap.jpg", "old.jpg"])
        self.assertEqual(self.todo(pdf_devs=["hub"]), ["new.png", "scan.pdf", "lap.jpg", "old.jpg"])
        self.assertEqual(self.todo(devs=["hub"]), ["new.png", "old.jpg"])

    def test_skipped_computers_and_folders_are_left_out(self):
        self.assertEqual(self.todo(skip={"lap"}), ["new.png", "old.jpg"])
        self.assertEqual(self.todo(skip={("hub", "P")}, pdf_devs=["hub"]), ["scan.pdf", "lap.jpg"])

    def test_words_found_are_searchable_and_shown_in_info(self):
        self.assertTrue(self.read("new.png", "Flight QX7R2P\nGate B42"))
        self.assertIn("new.png", self.find("QX7R2P"))
        self.assertEqual(self.ix.ocr_text("hub", "P", "new.png"), "Flight QX7R2P\nGate B42")
        self.assertNotIn("new.png", self.todo())
        self.assertEqual(self.ix.ocr_counts(["hub", "lap"], PHOTOS), (1, 3))

    def test_a_photo_with_no_words_is_read_once(self):
        self.assertTrue(self.read("old.jpg", ""))
        self.assertNotIn("old.jpg", self.todo())
        self.assertIsNone(self.ix.ocr_text("hub", "P", "old.jpg"))

    def test_a_file_changed_while_it_was_read_isnt_marked(self):
        r = next(r for r in self.ix.ocr_todo(["hub"], PHOTOS) if r["path"] == "new.png")
        self.ix.sync("hub", "Hub", [("P", "old.jpg", False, 100, 1000), ("P", "new.png", False, 201, 2100),
                                    ("D", "scan.pdf", False, 300, 1700)])
        self.assertFalse(self.ix.set_ocr(r["id"], r["size"], r["mtime"], "stale words"))
        self.assertNotIn("new.png", self.find("stale"))

    def test_a_changed_photo_is_read_again(self):
        self.read("new.png", "first words")
        self.ix.sync("hub", "Hub", [("P", "old.jpg", False, 100, 1000), ("P", "new.png", False, 222, 2200),
                                    ("D", "scan.pdf", False, 300, 1700)])
        self.assertEqual(self.find("first"), set())
        self.ix.set_extracted(self.ids["new.png"], "", None)
        self.assertIn("new.png", self.todo())

    def test_a_scanned_pdf_keeps_its_own_text_first(self):
        self.ix.set_extracted(self.ids["scan.pdf"], "cover page words", None)
        self.read("scan.pdf", "LEASE AGREEMENT Oak Avenue")
        body = self.ix.db.execute("SELECT body FROM fts WHERE rowid=?", (self.ids["scan.pdf"],)).fetchone()[0]
        self.assertEqual(body, "cover page words\nLEASE AGREEMENT Oak Avenue")
        self.assertIsNone(self.ix.ocr_text("hub", "D", "scan.pdf"), "Info shows only a photo's words")

    def test_search_inside_documents_off_keeps_photo_words(self):
        self.read("new.png", "Flight QX7R2P")
        self.ix.set_extracted(self.ids["notes.txt"], "shopping list", None)
        self.read("scan.pdf", "LEASE AGREEMENT")
        self.assertTrue(self.ix.has_text())
        self.ix.clear_text()
        self.assertIn("new.png", self.find("QX7R2P"))
        self.assertEqual(self.find("shopping"), set())
        self.assertEqual(self.find("LEASE"), set())
        self.assertFalse(self.ix.has_text(), "a photo's words alone don't count as document text")
        ocr = dict(self.ix.db.execute("SELECT path, ocr FROM files"))
        self.assertEqual((ocr["scan.pdf"], ocr["new.png"]), (0, 2), "the scan is read again once its own text is")

    def test_text_in_photos_off_forgets_every_word_it_found(self):
        self.ix.set_extracted(self.ids["scan.pdf"], "cover page words", None)
        self.read("new.png", "Flight QX7R2P")
        self.read("scan.pdf", "LEASE AGREEMENT")
        self.read("old.jpg", "")
        self.assertTrue(self.ix.has_ocr())
        self.ix.clear_ocr()
        self.assertFalse(self.ix.has_ocr())
        self.assertEqual(self.find("QX7R2P") | self.find("LEASE"), set())
        # the PDF is read again for its own words by the search reader
        self.assertIn(self.ids["scan.pdf"], [r[0] for r in self.ix.todo(["hub"], 100)])
        self.assertEqual(self.todo(), ["new.png", "lap.jpg", "old.jpg"])

    def test_a_document_read_again_has_its_scanned_pages_read_again(self):
        self.read("scan.pdf", "LEASE AGREEMENT")
        self.ix.set_extracted(self.ids["scan.pdf"], "new own text", None)
        self.assertIn("scan.pdf", self.todo(pdf_devs=["hub"]))


if __name__ == "__main__":
    unittest.main()
