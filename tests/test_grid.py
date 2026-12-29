"""The grid view.

  1  Folders over 400 items draw only the rows near the screen, with the
     column count measured once. Opening the preview panel (or folding the
     sidebar) narrows the file area without resizing the window, so the
     columns changed but the drawn rows didn't: a section ran over the next.
     #main's width is now watched and the grid measured again.
  2  Folders in grid view are wide, short cards (like Google Drive's), in
     both the normal and the big-folder grid; files and photos keep theirs.

Checked in a real browser (Chrome, through Playwright) while making it:
folder sections fit their space with the panel open, arrow keys move by
the new column count. These tests keep the pieces from going missing.
"""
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


class GridFollowsTheFileArea(unittest.TestCase):
    def test_main_width_is_watched_and_the_grid_measured_again(self):
        js = read("app.js")
        m = re.search(r"new ResizeObserver\(\(es\) => \{(.*?)\}\)\.observe\(\$\(\"#main\"\)\)", js, re.S)
        self.assertIsNotNone(m, "#main's size is watched")
        body = m.group(1)
        self.assertIn("contentRect.width", body)
        # Measured at once (not in the next frame), with the file you
        # were looking at kept in place in between: no jump to see
        self.assertIn("vwMeasure();", body)
        self.assertIn("vwPaint();", body)
        self.assertLess(body.index("vwMeasure();"), body.index("vwPaint();"))

    def test_main_exists_before_the_script_runs(self):
        html = read("index.html")
        self.assertLess(html.index('id="main"'), html.index('src="/app.js"'))


class FolderCards(unittest.TestCase):
    def test_both_grids_mark_the_folder_section(self):
        js = read("app.js")
        self.assertIn('<div class="grid icon-grid dir-grid">${dirs.map(iconTileHtml)', js)       # up to 400 items
        self.assertIn('"grid icon-grid dir-grid", iconTileHtml);', js)                          # big folders
        self.assertEqual(js.count("dir-grid"), 2, "only the folder sections, not files")

    def test_cards_are_wide_and_short(self):
        css = read("style.css")
        self.assertRegex(css, r"\.dir-grid \{ --tile: 2\d\dpx; \}")
        card = re.search(r"\.dir-grid \.tile\.icon-tile \{([^}]*)\}", css).group(1)
        self.assertIn("flex-direction: row", card)
        h = int(re.search(r"height: (\d+)px", card).group(1))
        self.assertLess(h, 80)
        # the big-folder grid fixes icon tiles at 140px for its row arithmetic; folder cards keep theirs
        self.assertRegex(css, r"\.vwin \.dir-grid \.tile\.icon-tile \{ height: %dpx; \}" % h)
        self.assertLess(css.index(".vwin .tile.icon-tile {"), css.index(".vwin .dir-grid .tile.icon-tile {"),
                        "the folder-card height comes after (and so wins over) the 140px one")

    def test_two_columns_on_a_phone(self):
        css = read("style.css")
        self.assertRegex(css, r"@media \(max-width: 699px\) \{ \.dir-grid \{ --tile: 1[0-7]\dpx; \}")

    def test_full_name_on_hover(self):
        self.assertIn('${f.dir ? ` title="${esc(f.name)}"` : ""}', read("app.js"))


if __name__ == "__main__":
    unittest.main()
