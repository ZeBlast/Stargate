"""Folder access per device (Edit / View / Hidden on any shared folder
or sub-folder), pinned folders, and This PC remembering its drives."""
import os
import sys
import time
import unittest

import hubtest
from hubtest import PIN, Hub, wait_for

sys.path.insert(0, hubtest.APP)


def cookie_of(r):
    return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]


class AccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={
            "Pictures/open.txt": "visible",
            "Pictures/Private/secret-plan.txt": "hidden words",
            "Pictures/Private/Deeper/also.txt": "x",
            "Pictures/Family/photo-note.txt": "family",
            "Pictures/Family/Kids/drawing.txt": "kids",
            "Phone uploads/up.txt": "u",
        })
        cls.hub.login()
        cls.stepup()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    @classmethod
    def stepup(cls, cookie=None):
        st, obj, _ = cls.hub.post("/api/stepup", {"pin": PIN}, cookie=cookie)
        assert st == 200, obj

    def pair(self, role="full"):
        h = self.hub
        self.stepup()
        st, obj, _ = h.post("/api/pair/new", {"role": role})
        self.assertEqual(st, 200, obj)
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        ck = cookie_of(r)
        dev = ck.split(".", 1)[0]
        self.addCleanup(lambda: (self.stepup(), self.hub.post("/api/devices/revoke", {"id": dev})))
        return ck, dev

    def rule(self, dev, share, path, level, expect=200):
        self.stepup()
        st, obj, _ = self.hub.post("/api/access", {"dev": dev, "share": share, "path": path, "level": level})
        self.assertEqual(st, expect, obj)
        return obj

    def names(self, ck, share, path=""):
        st, obj, _ = self.hub.post("/api/list", {"share": share, "path": path}, cookie=ck)
        return st, obj, {e["name"] for e in obj.get("entries", [])}

    # ---------------------------------------------------------------- hidden
    def test_hidden_subfolder_is_gone_everywhere_for_that_device_only(self):
        ck, dev = self.pair()
        self.rule(dev, "Pictures", "Private", "none")
        st, obj, names = self.names(ck, "Pictures")
        self.assertEqual(st, 200)
        self.assertNotIn("Private", names)
        self.assertIn("Family", names)
        # opening it, or something inside it, looks the same as a folder that isn't there
        gone = self.names(ck, "Pictures", "No such folder")[:2]
        self.assertEqual(self.names(ck, "Pictures", "Private")[:2], gone)
        self.assertEqual(self.names(ck, "Pictures", "Private/Deeper")[:2], gone)
        # a ZIP of the parent leaves it out; a ZIP of it is refused
        st, obj, _ = self.hub.post("/api/zip", {"items": [{"share": "Pictures", "path": "Private"}]}, cookie=ck)
        self.assertNotEqual(st, 200, obj)
        # the owner's device still sees it
        _, _, mine = self.names(None, "Pictures")
        self.assertIn("Private", mine)
        # search: the index (or the live search) never shows it
        def found():
            st, obj, _ = self.hub.post("/api/search", {"q": "secret"}, cookie=None)
            return obj if st == 200 and obj.get("results") else None
        wait_for(found, timeout=20)
        st, obj, _ = self.hub.post("/api/search", {"q": "secret"}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertEqual([e for e in obj["results"] if "secret" in e["name"]], [])

    def test_hidden_whole_folder_leaves_the_folder_list(self):
        ck, dev = self.pair()
        self.rule(dev, "Phone uploads", "", "none")
        st, obj, _ = self.hub.request("GET", "/api/shares", cookie=ck)
        self.assertEqual(st, 200)
        self.assertNotIn("Phone uploads", [s["name"] for s in obj["shares"]])
        self.assertIn("Pictures", [s["name"] for s in obj["shares"]])
        self.assertEqual(obj["access"], {"Phone uploads": "none"})
        st, obj, _ = self.names(ck, "Phone uploads")
        self.assertEqual((st, obj), self.names(ck, "No such folder")[:2])
        # back to the default
        self.rule(dev, "Phone uploads", "", "default")
        st, obj, _ = self.names(ck, "Phone uploads")
        self.assertEqual(st, 200, obj)

    # ---------------------------------------------------------------- view only
    def test_view_rule_refuses_changes_but_allows_reading(self):
        ck, dev = self.pair()
        self.rule(dev, "Pictures", "Family", "read")
        st, obj, names = self.names(ck, "Pictures", "Family")
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["readonly"])
        self.assertIn("Kids", names)
        st, obj, _ = self.hub.post("/api/mkdir", {"share": "Pictures", "path": "Family", "name": "New"}, cookie=ck)
        self.assertEqual(st, 403, obj)
        st, obj, _ = self.hub.post("/api/mkdir", {"share": "Pictures", "path": "Family/Kids", "name": "New"}, cookie=ck)
        self.assertEqual(st, 403, obj)
        # elsewhere in the same folder it can still change things
        st, obj, _ = self.hub.post("/api/mkdir", {"share": "Pictures", "path": "", "name": "Made-by-phone"}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertTrue(os.path.isdir(os.path.join(self.hub.shares["Pictures"], "Made-by-phone")))
        st, obj, _ = self.names(ck, "Pictures")
        self.assertFalse(obj["readonly"])
        # the closest rule wins: Edit on a sub-folder of a View folder
        self.rule(dev, "Pictures", "Family/Kids", "write")
        st, obj, _ = self.hub.post("/api/mkdir", {"share": "Pictures", "path": "Family/Kids", "name": "Ok"}, cookie=ck)
        self.assertEqual(st, 200, obj)
        # a file moved out of a View folder is a change there too
        st, obj, _ = self.names(ck, "Pictures", "Family")
        fid = next(e["id"] for e in obj["entries"] if e["name"] == "photo-note.txt")
        st, obj, _ = self.hub.post("/api/rename", {"share": "Pictures", "path": "Family/photo-note.txt", "name": "x.txt"}, cookie=ck)
        self.assertEqual(st, 403, obj)
        self.assertTrue(fid)

    def test_a_rule_never_raises_a_device_above_its_role_or_the_folder(self):
        ck, dev = self.pair("view")
        self.rule(dev, "Pictures", "", "write")
        st, obj, _ = self.hub.post("/api/mkdir", {"share": "Pictures", "path": "", "name": "Nope"}, cookie=ck)
        self.assertEqual(st, 403, obj)
        ck2, dev2 = self.pair()
        self.rule(dev2, "Locked", "", "write")
        st, obj, _ = self.hub.post("/api/mkdir", {"share": "Locked", "path": "", "name": "Nope"}, cookie=ck2)
        self.assertNotEqual(st, 200, obj)
        self.assertFalse(os.path.exists(os.path.join(self.hub.shares["Locked"], "Nope")))

    # ---------------------------------------------------------------- the rules themselves
    def test_setting_rules_needs_the_pin_and_a_full_device(self):
        ck, dev = self.pair()
        # a fresh pairing hasn't typed the PIN
        st, obj, _ = self.hub.post("/api/access", {"dev": dev, "share": "Pictures", "path": "", "level": "none"}, cookie=ck)
        self.assertEqual(st, 403, obj)
        self.assertTrue(obj.get("stepup"), obj)
        ckv, devv = self.pair("view")
        st, obj, _ = self.hub.request("GET", "/api/access", cookie=ckv)
        self.assertEqual(st, 403, obj)
        st, obj, _ = self.hub.post("/api/access", {"dev": devv, "share": "Pictures", "path": "", "level": "write"}, cookie=ckv)
        self.assertEqual(st, 403, obj)

    def test_bad_rules_are_refused(self):
        _, dev = self.pair()
        self.rule(dev, "Nowhere", "", "none", expect=404)
        self.rule(dev, "Pictures", "../etc", "none", expect=400)
        self.rule(dev, "Pictures", ".secrets", "none", expect=400)
        self.rule(dev, "Pictures", "", "everything", expect=400)
        self.rule("not-a-device", "Pictures", "", "none", expect=404)
        # this device can't hide a whole folder from itself (it would lose the way back)
        st, obj, _ = self.hub.request("GET", "/api/access")
        me = next(d["id"] for d in obj["devices"] if d["me"])
        self.rule(me, "Pictures", "", "none", expect=400)

    def test_access_lists_devices_and_folders_and_logs_changes(self):
        _, dev = self.pair()
        self.rule(dev, "Pictures", "Family", "read")
        self.stepup()
        st, obj, _ = self.hub.request("GET", "/api/access")
        self.assertEqual(st, 200, obj)
        d = next(x for x in obj["devices"] if x["id"] == dev)
        self.assertEqual(d["access"], {"Pictures/Family": "read"})
        self.assertIn("Pictures", [f["share"] for f in obj["folders"]])
        self.assertTrue(next(f for f in obj["folders"] if f["share"] == "Locked")["readonly"])
        st, devs, _ = self.hub.request("GET", "/api/devices")
        self.assertEqual(next(x for x in devs["devices"] if x["id"] == dev)["rules"], 1)
        self.stepup()
        st, act, _ = self.hub.post("/api/activity", {})
        self.assertEqual(st, 200, act)
        self.assertIn("access.changed", str(act))
        # rules are kept on the device's record, nothing else changes
        self.assertEqual(self.hub.state()["devices"][dev]["access"], {"Pictures/Family": "read"})

    def test_a_device_without_rules_is_unchanged(self):
        ck, _ = self.pair()
        st, obj, names = self.names(ck, "Pictures")
        self.assertEqual(st, 200)
        self.assertIn("Private", names)
        self.assertFalse(obj["readonly"])

    # ---------------------------------------------------------------- pins
    def test_pins(self):
        h = self.hub
        st, obj, _ = h.post("/api/pins", {"op": "add", "share": "Pictures", "path": "Family"})
        self.assertEqual(st, 200, obj)
        st, obj, _ = h.post("/api/pins", {"op": "add", "share": "Pictures", "path": "Private"})
        self.assertEqual(st, 200, obj)
        h.post("/api/pins", {"op": "add", "share": "Pictures", "path": "Family"})  # twice is once
        st, info, _ = h.request("GET", "/api/shares")
        self.assertEqual(info["pins"], [{"share": "Pictures", "path": "Family"}, {"share": "Pictures", "path": "Private"}])
        st, obj, _ = h.post("/api/pins", {"op": "move", "share": "Pictures", "path": "Private", "to": 0})
        self.assertEqual([p["path"] for p in obj["pins"]], ["Private", "Family"])
        # a device that may not see a pinned folder doesn't get it
        ck, dev = self.pair()
        self.rule(dev, "Pictures", "Private", "none")
        st, info, _ = h.request("GET", "/api/shares", cookie=ck)
        self.assertEqual(info["pins"], [{"share": "Pictures", "path": "Family"}])
        # bad ones
        st, obj, _ = h.post("/api/pins", {"op": "add", "share": "Pictures", "path": "Nope"})
        self.assertEqual(st, 404, obj)
        st, obj, _ = h.post("/api/pins", {"op": "add", "share": "Pictures", "path": "../.."})
        self.assertNotEqual(st, 200, obj)
        st, obj, _ = h.post("/api/pins", {"op": "add", "share": "Pictures", "path": "Private"}, cookie=ck)
        self.assertEqual(st, 404, obj)
        ckv, _ = self.pair("view")
        st, obj, _ = h.post("/api/pins", {"op": "remove", "share": "Pictures", "path": "Family"}, cookie=ckv)
        self.assertEqual(st, 403, obj)
        for p in ("Family", "Private"):
            h.post("/api/pins", {"op": "remove", "share": "Pictures", "path": p})
        st, info, _ = h.request("GET", "/api/shares")
        self.assertEqual(info["pins"], [])


class LinkAccessTests(unittest.TestCase):
    """Rules on a linked computer's folders are checked by the hub before it
    asks that computer for anything."""

    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        try:
            cls.lap = hubtest.Laptop(cls.hub, shares={"Docs": True}, files={
                "Docs/Work/report.txt": "r", "Docs/Home/list.txt": "l"})
        except Exception:
            cls.hub.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_link_rules(self):
        h, sh = self.hub, self.lap.share("Docs")
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="")
        ck = cookie_of(r)
        dev = ck.split(".", 1)[0]
        st, acc, _ = h.request("GET", "/api/access")
        self.assertIn(sh, [f["share"] for f in acc["folders"]])
        h.post("/api/stepup", {"pin": PIN})
        st, obj, _ = h.post("/api/access", {"dev": dev, "share": sh, "path": "Work", "level": "none"})
        self.assertEqual(st, 200, obj)
        st, obj, _ = h.post("/api/access", {"dev": dev, "share": sh, "path": "Home", "level": "read"})
        self.assertEqual(st, 200, obj)
        st, obj, _ = h.post("/api/list", {"share": sh, "path": ""}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertEqual({e["name"] for e in obj["entries"]}, {"Home"})
        st, obj, _ = h.post("/api/list", {"share": sh, "path": "Work"}, cookie=ck)
        self.assertEqual(st, 404, obj)
        st, obj, _ = h.post("/api/mkdir", {"share": sh, "path": "Home", "name": "X"}, cookie=ck)
        self.assertEqual(st, 403, obj)
        st, obj, _ = h.post("/api/mkdir", {"share": sh, "path": "", "name": "Y"}, cookie=ck)
        self.assertEqual(st, 200, obj)
        self.assertFalse(os.path.exists(os.path.join(self.lap.shares["Docs"], "Home", "X")))
        st, info, _ = h.request("GET", "/api/shares", cookie=ck)
        link = next(l for l in info["links"] if l["id"] == self.lap.id)
        self.assertIn("Docs", link["shares"])


class DriveAccessTests(unittest.TestCase):
    """The network drive answers to the same rules as the page."""

    def test_drive_guard(self):
        import stargate_drive
        levels = {"Pictures": "write", "Pictures/Private": "none", "Pictures/Family": "read"}

        def access(dev, share, rel="", base=None):
            k = f"{share}/{rel}" if rel else share
            for p in [k] + [k.rsplit("/", i)[0] for i in range(1, k.count("/") + 1)]:
                if p in levels:
                    return levels[p]
            return base
        import base64
        import types
        env = {"HTTP_AUTHORIZATION": "Basic " + base64.b64encode(b"device-d1:pw").decode()}
        old = stargate_drive.HUB
        stargate_drive.HUB = types.SimpleNamespace(access=access)
        try:
            self.assertEqual(stargate_drive._device_of(env), "d1")
            self.assertEqual(stargate_drive._level(env, "/Pictures/Private/x.txt"), "none")
            self.assertEqual(stargate_drive._level(env, "/Pictures/Family/Kids"), "read")
            self.assertEqual(stargate_drive._level(env, "/Pictures/open.txt"), "write")
            self.assertEqual(stargate_drive._level({}, "/Pictures/Private"), "write")  # no device named: the drive's own checks
        finally:
            stargate_drive.HUB = old


class DrivesCacheTests(unittest.TestCase):
    def test_drives_are_remembered_and_looked_at_again_in_the_background(self):
        import stargate_local
        calls = []
        real_name, real_probe = os.name, stargate_local._probe_drives
        stargate_local._probe_drives = lambda: calls.append(1) or ["C:", "D:"]
        stargate_local._DRIVES.update({"at": 0.0, "list": [], "busy": False})
        try:
            stargate_local.os.name = "nt"
            self.assertEqual(stargate_local.windows_drives(), ["C:", "D:"])
            self.assertEqual(stargate_local.windows_drives(), ["C:", "D:"])
            self.assertEqual(len(calls), 1)  # the second look used what it remembered
            stargate_local._DRIVES["at"] = time.time() - stargate_local.DRIVES_TTL - 1
            self.assertEqual(stargate_local.windows_drives(), ["C:", "D:"])  # answers at once...
            wait_for(lambda: len(calls) == 2, timeout=5)  # ...and looks again behind the scenes
            stargate_local.windows_drives(refresh=True)
            self.assertEqual(len(calls), 3)
        finally:
            stargate_local.os.name = real_name
            stargate_local._probe_drives = real_probe
            stargate_local._DRIVES.update({"at": 0.0, "list": [], "busy": False})

    def test_drive_root(self):
        import stargate_local
        self.assertTrue(stargate_local.is_drive_root("/"))
        self.assertFalse(stargate_local.is_drive_root(os.path.expanduser("~")))


if __name__ == "__main__":
    unittest.main()
