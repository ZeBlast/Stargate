"""A phone that shares its folders is one shuttle, not a shuttle
plus a planet. The hub remembers which paired phone made each folder link;
the page folds the link into that phone everywhere it lists devices."""
import json
import os
import re
import sys
import time
import unittest

from hubtest import APP, Hub

sys.path.insert(0, APP)


def js(name):
    if name == "app.js":  # the page script is split over app.js and the files after it
        import hubtest
        return hubtest.page_script()
    with open(os.path.join(APP, "static", name), encoding="utf-8") as f:
        return f.read()


class HubKnowsWhichPhone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Hub()

    @classmethod
    def tearDownClass(cls):
        cls.h.stop()

    def link_phone(self, name):
        import stargate_mtls
        _, csr = stargate_mtls.make_csr()
        cookie = self.h.login()
        st, obj, _ = self.h.post("/api/links/device", {"csr": csr, "name": name}, cookie=cookie)
        self.assertEqual(st, 200, obj)
        return cookie.split(".", 1)[0], obj["id"], cookie

    def summary(self, lid, cookie):
        _, obj, _ = self.h.request("GET", "/api/links", cookie=cookie)
        return next(l for l in obj["links"] if l["id"] == lid)

    def test_link_remembers_its_phone(self):
        dev, lid, cookie = self.link_phone("Pixel A")
        self.assertEqual(self.h.state()["links"][lid]["phone"], dev)
        self.assertEqual(self.summary(lid, cookie)["phone"], dev)

    def test_computer_links_have_no_phone(self):
        cookie = self.h.login()
        _, obj, _ = self.h.request("GET", "/api/links", cookie=cookie)
        for l in obj["links"]:
            if l["id"] in self.h.state()["links"] and "phone" not in self.h.state()["links"][l["id"]]:
                self.assertIsNone(l.get("phone"))

    def test_linking_again_replaces_the_phones_old_link(self):
        dev, first, cookie = self.link_phone("Pixel B")
        cookie2 = cookie
        import stargate_mtls
        _, csr = stargate_mtls.make_csr()
        st, obj, _ = self.h.post("/api/links/device", {"csr": csr, "name": "Pixel B"}, cookie=cookie2)
        self.assertEqual(st, 200, obj)
        links = self.h.state()["links"]
        self.assertNotIn(first, links)
        self.assertEqual(links[obj["id"]]["phone"], dev)

    def test_removing_the_phone_ends_its_folder_link(self):
        dev, lid, _ = self.link_phone("Pixel C")
        owner = Hub.login(self.h)  # a different sign-in removes the phone
        st, obj, _ = self.h.post("/api/devices/revoke", {"id": dev}, cookie=owner)
        self.assertEqual(st, 200, obj)
        self.assertNotIn(lid, self.h.state()["links"])

    def test_phone_links_are_not_counted_as_computers(self):
        dev, lid, cookie = self.link_phone("Pixel D")
        _, obj, _ = self.h.request("GET", "/api/devices", cookie=cookie)
        n_comp = 1 + sum(1 for l in self.h.state()["links"].values() if not l.get("remote") and not l.get("phone"))
        self.assertEqual(obj["summary"]["computers"], n_comp)


class OlderPhoneLinksAreMatched(unittest.TestCase):
    """Older links carry no phone: the hub matches them once,
    from the activity log, or failing that by a unique name."""

    def test_matched_from_log_and_by_name_after_restart(self):
        h = Hub()
        try:
            import stargate_mtls
            _, csr = stargate_mtls.make_csr()
            cookie = h.login()
            dev = cookie.split(".", 1)[0]
            st, obj, _ = h.post("/api/links/device", {"csr": csr, "name": "Galaxy"}, cookie=cookie)
            self.assertEqual(st, 200, obj)
            by_log = obj["id"]
            path = os.path.join(h.home, ".secrets", "state.json")
            h.proc.kill()
            h.proc.wait(10)
            with open(path) as f:
                s = json.load(f)
            s["links"][by_log].pop("phone", None)
            s["devices"][dev]["name"] = "Galaxy"
            s["devices"][dev].pop("host", None)  # signed in on the test machine: make it a phone
            # a link named like a paired phone but never logged (the log was cleared)
            s["devices"]["devnamed1"] = {**s["devices"][dev], "name": "Old Tab", "certs": []}
            s["links"]["aa11bb22"] = {"name": "Old Tab", "token_hash": "x", "created": int(time.time())}
            # a computer whose name matches nothing
            s["links"]["cc33dd44"] = {"name": "Desk PC", "token_hash": "y", "created": int(time.time())}
            # two phones named alike: no guess
            s["devices"]["twin1"] = {**s["devices"][dev], "name": "Twin", "certs": []}
            s["devices"]["twin2"] = {**s["devices"][dev], "name": "Twin", "certs": []}
            s["links"]["ee55ff66"] = {"name": "Twin", "token_hash": "z", "created": int(time.time())}
            with open(path, "w") as f:
                json.dump(s, f)
            h._spawn()
            links = h.state()["links"]
            self.assertEqual(links[by_log].get("phone"), dev)
            self.assertEqual(links["aa11bb22"].get("phone"), "devnamed1")
            self.assertNotIn("phone", links["cc33dd44"])
            self.assertNotIn("phone", links["ee55ff66"])
        finally:
            h.stop()


class PageFoldsPhoneIntoShuttle(unittest.TestCase):
    def test_devices_carry_phone(self):
        a = js("app.js")
        fn = a[a.index("function devices()"):a.index("function deviceOf(")]
        self.assertIn("phone: l.phone || null", fn)

    def test_starmap_model(self):
        a = js("app.js")
        m = a[a.index("async function smModel()"):a.index("const podIds")]
        self.assertIn('kind === "link" && !d.remote && !(d.phone && paired.has(d.phone))', m)
        self.assertIn("folders:", m)      # the shuttle carries its folders
        self.assertIn("link:", m)

    def test_wormholes_from_phone_folders_start_at_the_shuttle(self):
        a = js("app.js")
        place = a[a.index("const place = (share)"):a.index("const TRIG")]
        self.assertIn("phoneOf", place)

    def test_shuttle_panel_browses_its_folders(self):
        s = js("starmap.js")
        sh = s[s.index('case "shuttle": kind ='):s.index('case "hold": kind =')]
        self.assertIn('btn("browse", "Browse its folders", true, o.link)', sh)
        self.assertIn("o.folders", sh)

    def test_devices_page(self):
        a = js("app.js")
        page = a[a.index("async function renderDevices()"):a.index('$("#main").addEventListener("click", async (e) => {\n  const u = e.target.closest("[data-unlink]")')]
        self.assertIn("phoneLink", page)
        self.assertRegex(page, r"links\.filter\(\(x\) => !x\.remote && !x\.phone\)")
        self.assertIn("Shares folders with the hub", page)

    def test_sidebar_chip_is_a_phone(self):
        a = js("app.js")
        chip = a[a.index("function chip(dev)"):a.index("function folderName(")]
        self.assertIn("dev.phone ? ICONS.phone", chip)

    def test_starmap_heading_counts_computers_only(self):
        a = js("app.js")
        home = a[a.index("function renderHome()"):a.index("const mapOff")]
        self.assertIn("comps = devs.filter((d) => !d.phone)", home)
        self.assertIn("${online} of ${comps.length} computer", a)

    def test_computer_page_counts(self):
        with open(os.path.join(APP, "stargate_control.py"), encoding="utf-8") as f:
            c = f.read()
        self.assertRegex(c, r'"links": len\(comps\)')


if __name__ == "__main__":
    unittest.main()
