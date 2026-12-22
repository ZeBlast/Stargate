"""Opening a photo stays quick. The flight from the tile is drawn by
the graphics card (transform and clip, no layout per frame); a slow preview no
longer keeps the photo hidden for 1.6 s; zooming, dragging or a key hands over
at once; the zoom buttons' listener doesn't pile up on the stage."""
import os
import re
import unittest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "app.js")


def src():
    with open(APP, encoding="utf-8") as f:
        return f.read()


def fn(s, name):
    i = s.index("function " + name + "(")
    j = s.find("\nfunction ", i + 10)
    return s[i:j]


class FlightIsComposited(unittest.TestCase):
    def test_flights_move_transform_and_clip_only(self):
        s = src()
        ff = fn(s, "flyFrames")
        self.assertIn("transform:", ff)
        self.assertIn("clipPath:", ff)
        for name in ("vFlyOpen", "vFlyClose"):
            body = fn(s, name)
            self.assertIn("flyFrames(", body, name)
            self.assertNotIn("rectFrames(", body, name)
            self.assertNotRegex(body, r"borderRadius:\s*i\s*\?", name)
        self.assertNotIn("function rectFrames(", s)


class PhotoNotHiddenLong(unittest.TestCase):
    def test_flown_copy_gives_way_soon_after_landing(self):
        body = fn(src(), "vFlyOpen")
        self.assertNotIn("1600", body)
        self.assertIn("FLY_MS + 250", body)

    def test_any_zoom_or_drag_hands_over_at_once(self):
        body = fn(src(), "imageZoom")
        self.assertRegex(body, r"const land = \(\) => \{ if \(state\.vFly\) vFlyDrop\(true\); \}")
        self.assertRegex(body, r'\["wheel", "pointerdown", "dblclick"\]\.forEach\(\(t\) => box\.addEventListener\(t, land, \{ capture: true')
        self.assertRegex(body, r"const step = \(d\) => \{ if \(state\.vFly\) vFlyDrop\(true\);")


class NoListenerPileUp(unittest.TestCase):
    def test_zoom_buttons_listener_removed_with_the_photo(self):
        body = fn(src(), "imageZoom")
        self.assertIn('stage.addEventListener("click", onCtl)', body)
        self.assertIn('stage.removeEventListener("click", onCtl)', body)


if __name__ == "__main__":
    unittest.main()
