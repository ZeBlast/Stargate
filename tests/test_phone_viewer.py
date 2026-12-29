"""Three phone fixes — the ⋯ menu fits on screen, the photo viewer
zooms with two fingers / pans / double-taps by itself, and there's one scroll
bar that stops above the bottom tab bar. (Checked in a phone-sized browser
too; these pin the pieces in place.)"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    if name == "app.js":  # the page script is split over app.js and the files after it
        import hubtest
        return hubtest.page_script()
    with open(os.path.join(ROOT, "static", name), encoding="utf-8") as f:
        return f.read()


class MenuFits(unittest.TestCase):
    def test_phone_menu_is_capped_and_scrolls(self):
        css = read("style.css")
        phone = css[css.index("@media (max-width: 860px) {"):]
        rule = re.search(r"\n  \.menu \{[^}]*\}", phone).group(0)
        self.assertIn("max-height: calc(100dvh", rule)
        self.assertIn("var(--tabbar)", rule)
        self.assertIn("overflow-y: auto", rule)
        self.assertIn("overscroll-behavior: contain", rule)


class ViewerTouchZoom(unittest.TestCase):
    def setUp(self):
        a = read("app.js")
        self.zoom = a[a.index("function imageZoom("):a.index("function paintStrip(")]
        self.swipe = a[a.index('st.addEventListener("touchend"'):a.index("/* ------------------------------------------------------------ transfers */")]

    def test_photo_box_takes_every_touch(self):
        css = read("style.css")
        box = re.search(r"\.v-zoom-box \{[^}]*\}", css).group(0)
        self.assertIn("touch-action: none", box)

    def test_pinch_pan_and_double_tap(self):
        for name in ("onTDown", "onTMove", "onTUp", "startPinch", "startPan"):
            self.assertIn(f"const {name} = ", self.zoom)
        for ev in ("pointerdown", "pointermove", "pointerup", "pointercancel"):
            self.assertIn(f'box.addEventListener("{ev}", onT', self.zoom)
        self.assertIn("zoomAt(TAP_ZOOM", self.zoom)
        self.assertIn("clearTimeout(state.vTapTimer)", self.zoom)

    def test_a_fingers_dblclick_is_not_the_mouse_one(self):
        dbl = self.zoom[self.zoom.index("const onDbl"):self.zoom.index("const fingers")]
        self.assertIn('lastPointer === "touch"', dbl)

    def test_side_tap_on_a_photo_waits_for_a_second_tap(self):
        self.assertIn("state.vTapTimer = setTimeout(act, DOUBLE_TAP_MS)", self.swipe)
        self.assertIn("state.vTapEaten", self.swipe)


class OneScrollBar(unittest.TestCase):
    def setUp(self):
        a = read("app.js")
        self.bar = a[a.index("const dateBar = (function () {"):]

    def test_system_bar_hidden_on_touch_too(self):
        self.assertIn('document.documentElement.classList.toggle("sg-bar", on());', self.bar)
        self.assertNotIn('"sg-bar", on() && !touch()', self.bar)

    def test_rail_stops_above_the_tab_bar(self):
        paint = self.bar[self.bar.index("function paint(force)"):]
        self.assertIn('document.querySelector(".tabbar")', paint)
        self.assertIn("tr.top : innerHeight) - top - 6", paint)


if __name__ == "__main__":
    unittest.main()
