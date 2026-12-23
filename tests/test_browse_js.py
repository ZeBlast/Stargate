"""Browsing, in the page script. These keep the pieces from going
missing; each was checked in a real browser (Chrome, through Playwright)
while it was made.

  return   coming back from a photo doesn't reload the folder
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


def body(js, head):
    """The text of a top-level function, from its head to the next top-level line."""
    i = js.index(head)
    m = re.compile(r"\n\S").search(js, i + len(head))
    return js[i:m.start() if m else len(js)]


class ComingBack(unittest.TestCase):
    def test_close_viewer_expects_its_pop(self):
        js = read("app.js")
        close = body(js, "function closeViewer(")
        self.assertIn("state.expectPop", close, "closing the viewer says which history step is its own")
        nav = body(js, "function onNav(")
        self.assertIn("state.expectPop", nav)
        self.assertLess(nav.index("state.expectPop"), nav.index("render("), "checked before drawing anything")

    def test_render_draws_from_what_it_has(self):
        js = read("app.js")
        r = body(js, "async function render(")
        self.assertIn("sameFolder", r, "the folder on screen is kept while it's asked for again")

    def test_browser_does_not_put_back_an_old_scroll(self):
        js = read("app.js")
        op = body(js, "function openViewer(")
        self.assertLess(op.index('history.scrollRestoration = "manual"'), op.index("history.pushState"),
                        "set on the folder's own history step, before the viewer's")
        self.assertIn("overflow-anchor: none", read("style.css"), "the page keeps its place itself")

    def test_place_is_kept_when_the_file_area_narrows(self):
        js = read("app.js")
        self.assertIn("restorePlace();", js)
        m = re.search(r"new ResizeObserver\(\(es\) => \{(.*?)\}\)\.observe\(\$\(\"#main\"\)\)", js, re.S)
        self.assertIn("restorePlace()", m.group(1))

    def test_double_click_opens_what_was_clicked_first(self):
        js = read("app.js")
        self.assertIn("lastClick", body(js, '$("#main").addEventListener("dblclick"'))

    def test_film_strip_does_not_scroll_the_page(self):
        strip = body(read("app.js"), "function paintStrip(")
        self.assertNotIn("scrollIntoView", strip, "scrollIntoView also moved the folder behind the viewer")


class Videos(unittest.TestCase):
    def test_no_video_element_in_peek(self):
        peek = body(read("app.js"), "function paintPeek(")
        self.assertNotIn("<video", peek, "selecting a video shouldn't start downloading it")
        self.assertIn('posterHtml(f, "peek")', peek)

    def test_strip_never_asks_hub_for_video_thumb(self):
        strip = body(read("app.js"), "function paintStrip(")
        self.assertIn('posterHtml(f, "v-strip")', strip)
        self.assertNotIn('f.kind === "video") && f.id', strip, "the hub's thumbnail address is for pictures only")

    def test_poster_helper_never_uses_thumb_url(self):
        self.assertNotIn("thumbUrl", body(read("app.js"), "function posterHtml("))

    def test_video_fits_the_stage(self):
        css = read("style.css")
        m = re.search(r"\.v-stage > video \{([^}]*)\}", css)
        self.assertIsNotNone(m)
        for rule in ("inset: 0", "width: 100%", "height: 100%", "object-fit: contain"):
            self.assertIn(rule, m.group(1))


class SwipeFromAnywhere(unittest.TestCase):
    def test_mouse_drag_starts_beside_the_photo_too(self):
        js = read("app.js")
        z = body(js, "function imageZoom(")
        down = z[z.index("const onDown"):z.index("const onMove")]
        self.assertIn("e.target !== box", down, "a press on the space around the photo starts a drag too")
        self.assertIn("state.vDragged = Date.now()", z, "the end of a drag isn't a click that closes")

    def test_mouse_swipes_videos_and_cards_too(self):
        # deferred minor: checked in Chrome by check28_swipe2.js
        js = read("app.js")
        i = js.index("The mouse swipes videos and file cards too")
        part = js[i:js.index("})();", i)]
        self.assertIn('t.tagName === "VIDEO"', part, "anywhere on a video above its controls")
        self.assertIn("t !== st", part, "beside a card, never on a document's text")
        self.assertIn("state.vDragged = Date.now()", part)


class FolderWindow(unittest.TestCase):
    # deferred minors: checked in Chrome by check28_stalevw.js and measure_days.js
    def test_left_behind_window_is_not_used(self):
        js = read("app.js")
        self.assertIn("function vwLive()", js)
        self.assertIn("vwLive()", body(js, "function placeTop("))
        self.assertIn('addEventListener("resize", () => { if (vwLive())', js)

    def test_scrolling_looks_only_near_the_screen(self):
        js = read("app.js")
        paint = body(js, "function vwPaint(")
        self.assertIn("while (lo < hi)", paint, "a binary search, not every section each frame")
        self.assertIn("VW.drawn", paint, "sections that scrolled away are emptied")
        self.assertIn("x.rel =", body(js, "function vwMeasure("))
        self.assertIn("vwStart(", body(js, "function renderWindowed("))
        self.assertIn('querySelectorAll("[data-vw]")', body(js, "function vwStart("))  # shared with the date stream

    def test_day_labels_use_formatters_made_once(self):
        g = body(read("app.js"), "function dayGroups(")
        self.assertNotIn("toLocaleDateString", g)
        self.assertIn("DAY_FMT", g)


class DateBar(unittest.TestCase):
    def test_pagebar_replaced(self):
        js, css = read("app.js"), read("style.css")
        self.assertNotIn(".sgbar", css)
        self.assertNotIn('"sgbar"', js)
        self.assertIn(".datebar", css)
        self.assertIn("const dateBar = ", js)

    def test_setting_kept(self):
        js = read("app.js")
        self.assertIn('localGet("pageBar")', body(js, "const dateBar = "))
        self.assertIn('id="sysBarToggle"', read("index.html"))

    def test_size_bands_exact(self):
        js = read("app.js")
        for band in ("> 1 GB", "100 MB–1 GB", "10–100 MB", "1–10 MB", "< 1 MB"):
            self.assertIn(f'"{band}"', js)

    def test_forced_colours_turn_it_off(self):
        self.assertIn("@media (forced-colors: active) { .datebar { display: none; } }", read("style.css"))

    def test_announcer_adds_no_scroll(self):
        self.assertIn("#liveSay { top: 0; left: 0; }", read("style.css"))


class DayGroups(unittest.TestCase):
    def test_toggle_beside_the_view_switch(self):
        html = read("index.html")
        self.assertIn('id="groupDaysBtn"', html)
        self.assertIn('aria-label="Group by date"', html)
        self.assertLess(html.index('id="viewSeg"'), html.index('id="groupDaysBtn"'))
        self.assertLess(html.index('id="groupDaysBtn"'), html.index('id="sortGroup"'))

    def test_off_unless_sorted_by_date(self):
        js = read("app.js")
        self.assertIn('"Sort by date to group by day"', js)
        self.assertIn('groupDays: localGet("groupDays") === "1"', js)
        self.assertIn('localSet("groupDays"', js)

    def test_day_groups_and_heading(self):
        js, css = read("app.js"), read("style.css")
        self.assertIn("function dayGroups(items)", js)
        self.assertIn("--day-head-h: 28px", css)
        self.assertIn(".day-head {", css)
        # big folders: one windowed section per day, measured from the first
        self.assertIn("x.same", body(js, "function vwMeasure"))


class Timeline(unittest.TestCase):
    def test_timeline_in_sidebar(self):
        js = read("app.js")
        self.assertIn('sideLink("#/timeline", ICONS.timeline, "Timeline", page === "timeline")', js)
        self.assertIn('"timeline"', body(js, "function parseHash"))
        self.assertIn('if (page === "timeline") return renderTimeline();', js)

    def test_kind_chips_exact(self):
        js = read("app.js")
        self.assertIn('[["all", "All"], ["media", "Photos & videos"], ["docs", "Documents"], ["other", "Other"]]', js)

    def test_viewer_pages_instead_of_wrapping(self):
        js = read("app.js")
        self.assertIn("state.vSource", body(js, "function showMedia"))
        self.assertIn("loadMore", body(js, "function showMedia"))


class SteadyPanel(unittest.TestCase):
    def test_wide_only(self):
        js = read("app.js")
        self.assertIn("const PANEL_WIDE = 1100;", js)
        self.assertIn('localGet("panelHidden")', js)
        self.assertIn('"panel-steady"', body(js, "function paintPeek"))

    def test_three_modes(self):
        p = body(read("app.js"), "function paintPeek")
        for mode in ('"summary"', '"one"', '"many"'):
            self.assertIn(mode, p)

    def test_steady_width_and_edge(self):
        css = read("style.css")
        self.assertIn("body.panel-steady .pane { padding-right: 320px; }", css)
        self.assertIn("body.panel-tucked .peek { width: 28px;", css)
