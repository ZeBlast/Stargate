"""The page script: the smart band is a grid of the best
50 with Show all at its end; sorted by date, a folder's grid is one stream of
every file; dragging the date bar shows a wheel of months."""
import os
import re
import sys
import unittest

from hubtest import APP

sys.path.insert(0, APP)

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


def rule(css, sel):
    m = re.search(r"(?m)^" + re.escape(sel) + r"\s*\{([^}]*)\}", css)
    return m.group(1) if m else ""


class Band(unittest.TestCase):
    def test_best_50_first(self):
        import stargate_smart
        self.assertEqual(stargate_smart.SMART_BAND, 50)
        js = read("app.js")
        self.assertIn("SBAND.all ? 500 : 50", body(js, "async function runSearch("))
        self.assertIn("SBAND.all ? 500 : 50", body(js, "async function ffSmart("))

    def test_band_is_a_grid_with_show_all_at_its_end(self):
        band = body(read("app.js"), "function smartBand(")
        self.assertIn("data-sband-all", band)
        self.assertLess(band.index('class="sband-row"'), band.index("${more}"), "Show all comes after the photos")
        css = read("style.css")
        row = rule(css, ".sband-row")
        self.assertNotIn("grid-auto-flow: column", row, "no sideways strip to scroll")
        self.assertIn("auto-fill", row)
        self.assertNotIn("nth-child(n+9)", css, "phones show the same 50")


class DateStream(unittest.TestCase):
    def test_sorted_by_date_every_file_joins_the_stream(self):
        js = read("app.js")
        self.assertIn("dateStream(opts)", body(js, "function renderListing("))
        self.assertIn("dateStream(opts)", body(js, "function renderWindowed("))
        s = body(js, "function streamOf(")
        self.assertIn("sorted([...media, ...files])", s)
        self.assertIn("iconTileHtml", s)

    def test_file_tiles_are_photo_sized_in_the_stream(self):
        css = read("style.css")
        self.assertIn("aspect-ratio: 1", rule(css, ".grid.mixed .tile.icon-tile"))
        self.assertIn("height: auto", rule(css, ".vwin .grid.mixed .tile.icon-tile"))


class Wheel(unittest.TestCase):
    def test_drag_shows_a_wheel_of_neighbours(self):
        js = read("app.js")
        bar = body(js, "const dateBar = (function")
        self.assertIn("function wheelAt(", bar)
        self.assertIn("datebar-wheel", bar)
        drag = bar[bar.index('thumb.addEventListener("pointermove"'):]
        self.assertIn("wheelAt(", drag[:400])
        w = body(js, "  function wheelAt(")
        w = w[:w.index("\n  function", 10)]  # just wheelAt
        self.assertNotIn("clientY", w, "centred on the bar's thumb, where the date comes from, not on the pointer")
        self.assertIn("frac", w, "it rolls with the scroll, between one month and the next")
        r = int(re.search(r"WHEEL_R = (\d+)", bar).group(1))
        self.assertLessEqual(r, 40, "it stays close to the bar")
        css = read("style.css")
        self.assertTrue(rule(css, ".datebar-wheel"), "the wheel has its style")
        self.assertIn("transition", rule(css, ".datebar-wheel"), "it fades and slides in")
        self.assertTrue(rule(css, ".datebar-wheel.show"))
        self.assertIn(".datebar-wheel", css[css.index("prefers-reduced-motion: reduce) { .datebar"):][:300])


if __name__ == "__main__":
    unittest.main()
