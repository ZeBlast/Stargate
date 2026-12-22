"""The offline page and its service worker."""
import os
import re
import sys
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)


def read(rel):
    with open(os.path.join(APP, rel), encoding="utf-8") as f:
        return f.read()


class WorkerRules(unittest.TestCase):
    """The worker may keep only the offline page's own files, and must leave
    every file, link and API path to the network."""

    def test_keeps_only_the_offline_files(self):
        sw = read("static/sw.js")
        keep = re.search(r"const KEEP = \[(.*?)\];", sw).group(1)
        self.assertEqual(re.findall(r'"([^"]+)"', keep), ["/offline.html", "/offline.css", "/offline.js", "/icon.svg"])
        self.assertEqual(sw.count("c.addAll("), 1)
        self.assertNotIn("cache.put", sw.replace(" ", ""))
        self.assertNotIn(".put(", sw)

    def test_leaves_every_dynamic_path_to_the_network(self):
        sw = read("static/sw.js")
        dyn = set(re.findall(r'"([^"]+)"', re.search(r"const DYNAMIC = \[(.*?)\];", sw).group(1)))
        src = read("stargate.py")
        hub = re.search(r'if not path\.startswith\(\((.*?)\)\):\s*\n\s*return self\.serve_static', src).group(1)
        self.assertTrue(set(re.findall(r'"([^"]+)"', hub)) <= dyn, "a path the hub answers itself isn't excluded in sw.js")
        self.assertIn("/ca.crt", dyn)
        self.assertIn('req.mode !== "navigate"', sw)

    def test_offline_page_follows_the_csp(self):
        html = read("static/offline.html")
        self.assertNotIn("style=", html)
        self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)", html), "inline script")
        self.assertNotRegex(html, r'(src|href)="(https?:)?//')


class HubServesIt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import hubtest
        cls.hub = hubtest.Hub()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def test_files_are_served_with_the_app_csp(self):
        for path, ctype in (("/sw.js", "javascript"), ("/offline.html", "text/html"),
                            ("/offline.css", "text/css"), ("/offline.js", "javascript")):
            r, data = self.hub.request("GET", path, raw=True, cookie="")
            self.assertEqual(r.status, 200, path)
            self.assertIn(ctype, r.getheader("Content-Type"), path)
            self.assertIn("script-src 'self'", r.getheader("Content-Security-Policy"), path)
            self.assertTrue(data, path)


if __name__ == "__main__":
    unittest.main()
