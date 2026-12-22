"""Motion in the page: a photo grows out of its tile and shrinks back
into it, menus and dialogs fade out as they close, the smart band's photos
arrive in a stagger and Show all grows it, pages slide the way you went, and
letting go of the date bar says where you landed. Every one is off with
reduced motion."""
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


class ViewerFly(unittest.TestCase):
    def test_open_grows_from_the_tile(self):
        js = read("app.js")
        self.assertIn("vFlyOpen(", body(js, "function openViewer("))
        fly = body(js, "function vFlyOpen(")
        self.assertIn("reducedMotion()", fly)
        self.assertIn("fitRect(", fly)
        self.assertIn("v-landing", fly)

    def test_close_shrinks_back(self):
        js = read("app.js")
        close = body(js, "function closeViewer(")
        self.assertIn("vFlyClose(", close)
        # the flight is taken before the stage is emptied
        self.assertLess(close.index("vFlyClose("), close.index('$("#vStage").innerHTML = ""'))
        fly = body(js, "function vFlyClose(")
        self.assertIn("reducedMotion()", fly)
        self.assertIn("v-ghost", fly)

    def test_sharp_copy_stays_until_the_preview_is_in(self):
        js = read("app.js")
        show = body(js, "function showMedia(")
        self.assertIn("vFlyDrop(", show)
        css = read("style.css")
        self.assertIn("opacity: 0", rule(css, ".viewer.v-landing .v-zoom-box img"))
        self.assertIn("position: fixed", rule(css, ".v-fly"))


class Leaving(unittest.TestCase):
    def test_closing_leaves_a_fading_copy(self):
        js = read("app.js")
        self.assertIn("leaveCopy(this)", body(js, "function armLeave("))
        leave = body(js, "function leaveCopy(")
        self.assertIn("cloneNode(true)", leave)
        self.assertIn("inert", leave)
        self.assertIn("reducedMotion()", leave)
        for el in ("#menu", "#ctx", "#sheet", "#dialog", "#cmdk"):
            self.assertIn(f'"{el}"', js[js.index("armLeave(") - 200:js.index("function armLeave(") + 3000])

    def test_leaving_styles(self):
        css = read("style.css")
        for sel in (".menu.leaving", ".ctx.leaving", ".sheet.leaving", ".dialog.leaving", ".cmdk.leaving"):
            self.assertIn(sel, css)
        self.assertIn("@keyframes fade-out", css)


class BandMotion(unittest.TestCase):
    def test_new_query_staggers_in(self):
        js = read("app.js")
        band = body(js, "function smartBand(")
        self.assertIn("SBAND.seen", band)
        self.assertIn(" enter", band)
        css = read("style.css")
        self.assertIn(".sband.enter .sband-row > .tile", css)
        self.assertIn(".sband.enter .sband-row > :nth-child(2)", css)

    def test_show_all_grows(self):
        js = read("app.js")
        i = js.index("[data-sband-all]")
        click = js[i - 200:i + 900]
        self.assertIn("sbandGrow(", click)
        grow = body(js, "function sbandGrow(")
        self.assertIn(".animate(", grow)
        self.assertIn("reducedMotion()", grow)


class PageDirection(unittest.TestCase):
    def test_deeper_slides_from_the_right(self):
        js = read("app.js")
        self.assertIn("pageNav.dir", body(js, "function routeChanged("))
        self.assertIn("pageNav.dir", body(js, "function pageEnter("))
        css = read("style.css")
        self.assertIn("page-fwd", rule(css, "#main.page-in.page-fwd"))
        self.assertIn("page-back", rule(css, "#main.page-in.page-back"))


class Landing(unittest.TestCase):
    def test_letting_go_says_where(self):
        js = read("app.js")
        i = js.index("const end = () => { if (!drag) return;")
        self.assertIn("landAt(", js[i:i + 300])
        land = js[js.index("function landAt("):]
        land = land[:land.index("\n  }\n") + 4]
        self.assertIn("day-head", land)
        self.assertIn("date-land", land)
        self.assertIn("reducedMotion()", land)
        css = read("style.css")
        self.assertIn("animation", rule(css, ".date-land"))
        self.assertIn("animation", rule(css, ".day-head.land"))


class Calm(unittest.TestCase):
    def test_reduced_motion_turns_it_off(self):
        css = read("style.css")
        i = css.index("Motion */")
        tail = css[i:]
        self.assertIn("prefers-reduced-motion: reduce", tail)


if __name__ == "__main__":
    unittest.main()
