"""py -m unittest tools/test_build.py : the build script's path rewriting, shim
insertion, missing-file check and privacy scan."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_demo as bd  # noqa: E402


class RewritePaths(unittest.TestCase):
    def test_picture_address_becomes_relative(self):
        self.assertEqual(bd.rewrite_paths('im.src = "/t/" + k'), 'im.src = "./t/" + k')

    def test_api_calls_are_left_for_the_shim(self):
        self.assertEqual(bd.rewrite_paths('fetch("/api/me")'), 'fetch("/api/me")')

    def test_css_font_url(self):
        self.assertEqual(bd.rewrite_paths('url(/fonts/Geist.woff2)'), 'url(./fonts/Geist.woff2)')

    def test_script_tag(self):
        self.assertEqual(bd.rewrite_paths('<script src="/app.js">'), '<script src="./app.js">')

    def test_unrelated_root_path_untouched(self):
        self.assertEqual(bd.rewrite_paths('a = "/tmp/x"'), 'a = "/tmp/x"')

    def test_backtick_and_vendor(self):
        self.assertEqual(bd.rewrite_paths('import(`/vendor/pdfjs/a.mjs`)'), 'import(`./vendor/pdfjs/a.mjs`)')


    def test_previews_can_point_at_originals(self):
        self.assertEqual(bd.rewrite_paths('return "/p/" + entry.id', {"p/": "f/"}), 'return "./f/" + entry.id')


class Scrub(unittest.TestCase):
    def test_demo_home_in_every_spelling_becomes_a_neutral_path(self):
        home = "C:\\Temp\\stargate-test-abc"
        text = '{"path": "C:\\\\Temp\\\\stargate-test-abc\\\\shares\\\\Pictures", "b": "C:/Temp/stargate-test-abc/x"}'
        out = bd.scrub(text, home)
        self.assertNotIn("stargate-test-abc", out)
        self.assertIn("C:\\\\Users\\\\you\\\\Stargate\\\\shares\\\\Pictures", out)

    def test_user_folder_becomes_you(self):
        out = bd.scrub('{"rel": "C:/Users/bob/Desktop", "p": "C:\\\\Users\\\\bob\\\\Music"}', "x:\\none", "C:\\Users\\bob")
        self.assertEqual(out, '{"rel": "C:/Users/you/Desktop", "p": "C:\\\\Users\\\\you\\\\Music"}')

    def test_home_network_address_becomes_a_documentation_address(self):
        out = bd.scrub('"urls": ["https://192.168.50.23:44536", "https://10.0.0.5:1"], "l": "https://127.0.0.1:9"', "x:\\none")
        self.assertEqual(out, '"urls": ["https://192.0.2.10:44536", "https://192.0.2.10:1"], "l": "https://127.0.0.1:9"')

    def test_graphics_card_name_is_generic(self):
        self.assertEqual(bd.scrub('"70 of 70 photos · AMD Radeon RX 9070"', "x:\\none"), '"70 of 70 photos · graphics card"')


class ScrubData(unittest.TestCase):
    def test_real_disk_figures_become_made_up_ones(self):
        data = {"devices": [{"disks": [{"id": "C:\\", "total": 1959482568704, "used": 1676495351808, "free": 282987216896}]}]}
        d = bd.scrub_data(data)["devices"][0]["disks"][0]
        self.assertEqual((d["total"], d["used"], d["free"]), (1000000000000, 400000000000, 600000000000))

    def test_only_the_usual_places_are_kept(self):
        data = {"places": [{"name": "Home", "rel": "C:/Users/you", "kind": "place"},
                           {"name": "OneDrive", "rel": "C:/Users/you/OneDrive", "kind": "place"},
                           {"name": "C:", "rel": "C:", "kind": "drive"}]}
        self.assertEqual([p["name"] for p in bd.scrub_data(data)["places"]], ["Home", "C:"])


class PickSuggested(unittest.TestCase):
    def test_searches_with_too_few_results_are_dropped(self):
        def rec(q, n):
            return {f'POST /api/search#{{"q":"{q}"}}': {"status": 200, "type": "json",
                    "body": {"total": 0, "smart": {"results": [{"id": str(i)} for i in range(n)]}}}}
        resp = {**rec("sunset", 31), **rec("snow", 1), **rec("forest", 0)}
        self.assertEqual(bd.pick_suggested(resp, ["sunset", "snow", "forest"]), ["sunset"])


class InsertShim(unittest.TestCase):
    def test_shim_scripts_first_and_css_after_style(self):
        out = bd.insert_shim('<head><link rel="stylesheet" href="./style.css"><script src="./theme.js"></script>')
        self.assertLess(out.index("demo-key.js"), out.index("demo-shim.js"))
        self.assertLess(out.index("demo-shim.js"), out.index("theme.js"))
        self.assertLess(out.index("style.css"), out.index("demo.css"))


class MissingFiles(unittest.TestCase):
    def test_reports_then_clears(self):
        resp = {"POST /api/list#{\"path\":\"Sky\",\"share\":\"Pictures\"}": {"status": 200, "type": "json",
                "body": {"entries": [{"id": "x1", "kind": "image", "name": "a.jpg", "dir": False}]}}}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sorted(bd.missing_files(resp, d)), ["f/x1", "p/x1", "t/x1"])
            for k in "tpf":
                os.makedirs(os.path.join(d, k), exist_ok=True)
                open(os.path.join(d, k, "x1"), "wb").close()
            self.assertEqual(bd.missing_files(resp, d), [])

    def test_search_and_timeline_call_pictures_photo(self):
        resp = {"k": {"status": 200, "type": "json", "body": {"results": [{"id": "s1", "kind": "photo"}]}}}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sorted(bd.missing_files(resp, d)), ["f/s1", "p/s1", "t/s1"])

    def test_preview_alias_is_satisfied_by_the_original(self):
        resp = {"k": {"status": 200, "type": "json", "body": {"entries": [{"id": "a1", "kind": "image"}]}}}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sorted(bd.missing_files(resp, d, {"p/": "f/"})), ["f/a1", "t/a1"])

    def test_documents_need_only_the_original(self):
        resp = {"k": {"status": 200, "type": "json", "body": {"entries": [{"id": "d1", "kind": "doc", "dir": False}]}}}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(bd.missing_files(resp, d), ["f/d1"])


class PrivacyProblems(unittest.TestCase):
    def scan(self, text, extra=()):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.json"), "w", encoding="utf-8") as f:
                f.write(text)
            return bd.privacy_problems(d, extra)

    def test_flags_real_email_and_private_ip(self):
        found = self.scan('{"a": "me@gmail.com", "b": "10.1.2.3"}')
        self.assertEqual(len(found), 2, found)

    def test_allows_placeholders(self):
        self.assertEqual(self.scan('{"a": "alex@gmail.com", "b": "192.0.2.4", "c": "127.0.0.1"}'), [])

    def test_flags_extra_strings_like_the_demo_home(self):
        self.assertEqual(len(self.scan("path C:/Temp/stargate-test-abc/x", ["stargate-test-abc"])), 1)

    def test_flags_user_folder_and_keys(self):
        self.assertEqual(len(self.scan("C:\\Users\\bob\\x\n-----BEGIN PRIVATE KEY-----")), 2)


if __name__ == "__main__":
    unittest.main()
