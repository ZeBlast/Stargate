"""Smart search in the page script. These keep the pieces from going
missing; the band itself was checked in a real browser (Chrome, through
Playwright) against a hub with the fake engine."""
import os
import re
import unittest

from hubtest import APP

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


class Band(unittest.TestCase):
    def test_band_drawn_before_results_only_when_results(self):
        js = read("app.js")
        run = body(js, "async function runSearch(")
        self.assertIn("smartBand(r", run)
        self.assertLess(run.index("smartBand(r"), run.index('class="res-head"'), "the band comes above the results")
        self.assertIn("smart_limit", run, "Show all asks for more")
        band = body(js, "function smartBand(")
        self.assertIn("results.length", band, "no strong match, no band")
        self.assertIn("Still looking at photos", band)
        self.assertIn("Show all", band)

    def test_band_thumbnails_are_fetched(self):
        # the tiles wait for the batched thumbnail loader (img[data-tk]); Search must start it
        run = body(read("app.js"), "async function runSearch(")
        self.assertIn("tlSoon()", run)
        self.assertLess(run.index('$("#sResults").innerHTML = html'), run.index("tlSoon()"))

    def test_band_tiles_open_viewer_with_band_list(self):
        js = read("app.js")
        op = body(js, "function openEntry(")
        self.assertIn("f.band", op)
        self.assertIn("SBAND.list", op)
        act = body(js, "async function runAction(")
        self.assertIn("SBAND.list", act, "Open from the menu steps through the band too")

    def test_band_escapes_query(self):
        band = body(read("app.js"), "function smartBand(")
        self.assertIn("esc(sm.query)", band)
        self.assertNotRegex(band, r"\$\{sm\.query\}")

    def test_offline_tiles_dimmed_like_timeline(self):
        band = body(read("app.js"), "function smartBand(")
        self.assertIn("tlineTile(", band)

    def test_band_styles(self):
        css = read("style.css")
        self.assertIn(".sband-row", css)
        self.assertRegex(css, r"@media \(max-width: 600px\)[^@]*\.sband-row")


class Setting(unittest.TestCase):
    def test_setting_row_beside_keep_medium(self):
        js = read("app.js")
        comp = body(js, "async function renderComputer(")
        self.assertIn('sw("smart"', comp)
        self.assertLess(comp.index('sw("keep_medium"'), comp.index('sw("smart"'))
        self.assertIn("smartLine(", comp)
        line = body(js, "function smartLine(")
        self.assertIn("Downloads about 630 MB once", line)
        self.assertIn("needs Stargate 17.29", line)
        self.assertIn("esc(sm.message", line)

    def test_storage_shows_smart(self):
        self.assertIn("Smart search", body(read("app.js"), "function smartStorage("))



class FolderBand(unittest.TestCase):
    def test_folder_filter_asks_for_a_band_of_this_folder(self):
        js = read("app.js")
        fetch = body(js, "async function ffSmart(")
        self.assertIn("smart_only: true", fetch)
        self.assertIn("within:", fetch)
        self.assertIn("state.info.smart", fetch, "only when smart search is on")
        self.assertIn("ffSmart(", body(js, "function ffApply("))

    def test_folder_band_drawn_above_the_listing(self):
        js = read("app.js")
        f = body(js, "function renderFolder(")
        self.assertIn("ffBand()", f)
        self.assertLess(f.index("ffBand()"), f.index("renderListing("), "the band comes above the folder's files")
        self.assertIn("tlSoon()", f)

    def test_setting_names_offline_computers(self):
        self.assertIn("sm.offline", body(read("app.js"), "function smartLine("))

    def test_show_all_goes_once_everything_it_can_show_is_shown(self):
        band = body(read("app.js"), "function smartBand(")
        self.assertIn("!SBAND.all", band)
        self.assertIn("best", band)

if __name__ == "__main__":
    unittest.main()
