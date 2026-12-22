"""Guest links for one folder (or album), read-only, expiring."""
import io
import json
import os
import time
import unittest
import zipfile

import hubtest
from hubtest import Hub, Laptop


class GuestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/private.txt": "not for guests"})
        cls.hub.login()
        p = cls.hub.shares["Pictures"]
        os.makedirs(os.path.join(p, "Party", "sub"))
        for rel, data in (("Party/a.jpg", "jpeg-a"), ("Party/sub/b.txt", "bee"), ("Party/.hidden", "no")):
            with open(os.path.join(p, rel), "w") as f:
                f.write(data)

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def setUp(self):
        self.hub.login()

    def new(self, **kw):
        st, obj, _ = self.hub.post("/api/guests/new", {"share": "Pictures", "path": "Party", "for": "1h", **kw})
        self.assertEqual(st, 200, obj)
        return obj

    def open(self, link):
        secret = link["url"].split("#t=", 1)[1]
        st, obj, r = self.hub.post("/g/api/open", {"t": secret}, cookie="")
        self.assertEqual(st, 200, obj)
        ck = r.getheader("Set-Cookie")
        self.assertIn("HttpOnly", ck)
        self.assertIn("Path=/g/", ck)
        return obj, ck.split(";", 1)[0]

    def g(self, method, path, gck, body=None, raw=False):
        return self.hub.request(method, path, body, cookie="", headers={"Cookie": gck}, raw=raw)

    def test_guest_sees_only_its_folder(self):
        h = self.hub
        link = self.new(zip=True, label="Party photos")
        self.assertIn("/g/#t=", link["url"])
        info, gck = self.open(link)
        self.assertEqual((info["name"], info["kind"], info["zip"]), ("Party photos", "folder", True))
        st, lst, _ = self.g("POST", "/g/api/list", gck, {"path": ""})
        self.assertEqual(st, 200, lst)
        names = {e["name"] for e in lst["entries"]}
        self.assertEqual(names, {"a.jpg", "sub"})
        fid = next(e["id"] for e in lst["entries"] if e["name"] == "a.jpg")
        r, data = self.g("GET", f"/g/f/{fid}", gck, raw=True)
        self.assertEqual((r.status, data), (200, b"jpeg-a"))
        # nothing outside it: not the parent, not other shares, no hub API
        for bad in ("..", "../", "sub/../..", ".."):
            self.assertIn(self.g("POST", "/g/api/list", gck, {"path": bad})[0], (400, 404))
        plist = h.post("/api/list", {"share": "Pictures", "path": ""})[1]["entries"]
        priv = next(e["id"] for e in plist if e["name"] == "private.txt")
        self.assertEqual(self.g("GET", f"/g/f/{priv}", gck, raw=True)[0].status, 404)
        self.assertEqual(self.g("GET", f"/f/{priv}", gck, raw=True)[0].status, 401)
        self.assertEqual(self.g("GET", "/api/shares", gck)[0], 401)
        self.assertEqual(self.g("GET", "/api/clip", gck)[0], 401)
        self.assertEqual(self.g("GET", "/api/inbox", gck)[0], 401)
        # ZIP, when the owner ticked it
        st, z, _ = self.g("POST", "/g/api/zip", gck, {"paths": [""]})
        self.assertEqual((st, z["files"]), (200, 2), z)
        r, data = self.g("GET", f"/g/z/{z['token']}", gck, raw=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(set(zipfile.ZipFile(io.BytesIO(data)).namelist()) >= {"Party/a.jpg", "Party/sub/b.txt"}, True)
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        for a in ("guest.created", "guest.opened", "guest.zip"):
            self.assertIn(a, acts)

    def test_zip_only_if_allowed(self):
        _, gck = self.open(self.new(zip=False))
        self.assertEqual(self.g("POST", "/g/api/zip", gck, {"paths": [""]})[0], 403)

    def test_revoke_and_expiry_end_it(self):
        h = self.hub
        link = self.new()
        _, gck = self.open(link)
        lst = h.request("GET", "/api/guests")[1]["guests"]
        self.assertIn(link["id"], [g["id"] for g in lst])
        self.assertEqual(h.post("/api/guests/revoke", {"id": link["id"]})[0], 200)
        self.assertEqual(self.g("POST", "/g/api/list", gck, {"path": ""})[0], 401)
        self.assertEqual(h.post("/g/api/open", {"t": link["url"].split("#t=")[1]}, cookie="")[0], 404)
        # expiry: the hub checks the time on every request
        link = self.new()
        _, gck = self.open(link)
        path = os.path.join(h.home, ".secrets", "state.json")
        with open(path) as f:
            st = json.load(f)
        st["guests"][link["id"]]["exp"] = time.time() - 1
        with open(path, "w") as f:
            json.dump(st, f)
        self.assertEqual(self.g("POST", "/g/api/list", gck, {"path": ""})[0], 401)
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("guest.revoked", acts)

    def test_needs_pin_full_device_and_a_folder(self):
        h = self.hub
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        st, obj, _ = h.post("/api/guests/new", {"share": "Pictures", "path": "Party", "for": "1h"}, cookie=ck)
        self.assertEqual((st, obj.get("stepup")), (403, True))
        vtok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": vtok}, cookie="")[2]
        vck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(h.post("/api/guests/new", {"share": "Pictures", "for": "1h"}, cookie=vck)[0], 403)
        self.assertEqual(h.request("GET", "/api/guests", cookie=vck)[0], 403)
        self.assertEqual(h.post("/api/guests/new", {"share": "Pictures", "path": "Party/a.jpg", "for": "1h"})[0], 400)
        self.assertEqual(h.post("/api/guests/new", {"share": "@inbox", "for": "1h"})[0], 400)
        self.assertEqual(h.post("/api/guests/new", {"share": "Pictures", "for": "forever"})[0], 400)
        self.assertEqual(h.post("/g/api/open", {"t": "abc.def"}, cookie="")[0], 404)

    def test_one_time_file_link(self):
        """Works on the first device to open it, ends when the download finishes."""
        h = self.hub
        link = self.new(path="Party/a.jpg", once=True)
        self.assertEqual((link["once"], link["kind"]), (True, "file"))
        secret = link["url"].split("#t=", 1)[1]
        info, gck = self.open(link)
        self.assertEqual((info["kind"], info["once"], info["name"]), ("file", True, "a.jpg"))
        # a second device: refused, even with the right secret
        st, obj, _ = h.post("/g/api/open", {"t": secret}, cookie="")
        self.assertEqual(st, 410, obj)
        self.assertIn("already", obj["error"])
        # the same browser reloading the page: let back in
        st, again, _ = self.g("POST", "/g/api/open", gck, {"t": secret})
        self.assertEqual((st, again.get("kind")), (200, "file"), again)
        ents = self.g("POST", "/g/api/list", gck, {"path": ""})[1]["entries"]
        self.assertEqual([e["name"] for e in ents], ["a.jpg"])
        # nothing else in the folder
        others = h.post("/api/list", {"share": "Pictures", "path": "Party/sub"})[1]["entries"]
        bid = next(e["id"] for e in others if e["name"] == "b.txt")
        self.assertEqual(self.g("GET", f"/g/f/{bid}?dl=1", gck, raw=True)[0].status, 404)
        # a part of the file (a player seeking) doesn't use it up
        r, data = self.hub.request("GET", f"/g/f/{ents[0]['id']}?dl=1", None, cookie="", headers={"Cookie": gck, "Range": "bytes=0-1"}, raw=True)
        self.assertEqual((r.status, data), (206, b"jp"))
        self.assertEqual(self.g("GET", "/g/api/info", gck)[0], 200)
        # the whole download: then it's gone
        r, data = self.g("GET", f"/g/f/{ents[0]['id']}?dl=1", gck, raw=True)
        self.assertEqual((r.status, data), (200, b"jpeg-a"))
        self.assertEqual(self.g("GET", "/g/api/info", gck)[0], 401)
        self.assertEqual(self.g("GET", f"/g/f/{ents[0]['id']}?dl=1", gck, raw=True)[0].status, 401)
        self.assertNotIn(link["id"], [g["id"] for g in h.request("GET", "/api/guests")[1]["guests"]])
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("guest.spent", acts)
        self.assertIn("guest.refused", acts)

    def test_one_time_folder_link_is_one_zip(self):
        h = self.hub
        link = self.new(once=True)
        self.assertEqual(link["kind"], "folder")
        info, gck = self.open(link)
        self.assertEqual((info["once"], info["zip"]), (True, True))
        lst = self.g("POST", "/g/api/list", gck, {"path": ""})[1]["entries"]
        fid = next(e["id"] for e in lst if e["name"] == "a.jpg")
        self.assertEqual(self.g("GET", f"/g/f/{fid}?dl=1", gck, raw=True)[0].status, 403)  # one file at a time: no
        self.assertEqual(self.g("GET", f"/g/f/{fid}", gck, raw=True)[0].status, 200)       # looking: yes
        z = self.g("POST", "/g/api/zip", gck, {"paths": [""]})[1]
        r, data = self.g("GET", f"/g/z/{z['token']}", gck, raw=True)
        self.assertEqual(r.status, 200)
        self.assertIn("Party/sub/b.txt", zipfile.ZipFile(io.BytesIO(data)).namelist())
        self.assertEqual(self.g("POST", "/g/api/list", gck, {"path": ""})[0], 401)
        # albums aren't offered one-time links; a plain guest link still needs a folder
        self.assertEqual(h.post("/api/guests/new", {"album": "x", "for": "1h", "once": True})[0], 400)

    def test_album_link(self):
        h = self.hub
        st, a, _ = h.post("/api/albums/new", {"name": "Best", "items": [{"share": "Pictures", "path": "Party/a.jpg"}]})
        self.assertEqual(st, 200, a)
        st, link, _ = h.post("/api/guests/new", {"album": a["id"], "for": "tonight", "zip": True})
        self.assertEqual(st, 200, link)
        self.assertGreater(link["exp"], time.time() + 3000)
        info, gck = self.open(link)
        self.assertEqual((info["kind"], info["name"]), ("album", "Best"))
        ents = self.g("POST", "/g/api/list", gck, {"path": ""})[1]["entries"]
        self.assertEqual([e["name"] for e in ents], ["a.jpg"])
        z = self.g("POST", "/g/api/zip", gck, {})[1]
        self.assertEqual(z["files"], 1)
        # deleting the album ends its guest links
        h.post("/api/albums/delete", {"id": a["id"]})
        self.assertEqual(self.g("POST", "/g/api/list", gck, {"path": ""})[0], 401)


class GuestPageTests(unittest.TestCase):
    def test_guest_page_sends_the_csrf_header(self):
        """The hub refuses any POST without X-Stargate (cross-site guard), so
        the guest page's own POSTs (open, zip) must send it."""
        with open(os.path.join(hubtest.APP, "static", "guest.js"), encoding="utf-8") as f:
            js = f.read()
        posts = js.count('method: "POST"')
        self.assertGreater(posts, 0)
        self.assertEqual(js.count('"X-Stargate": "1"'), posts)


class LinkedGuestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": False}, files={"Docs/trip/x.txt": "from the laptop", "Docs/other.txt": "o"})

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_laptop_folder(self):
        h = self.hub
        st, link, _ = h.post("/api/guests/new", {"share": self.lap.share("Docs"), "path": "trip", "for": "1h"})
        self.assertEqual(st, 200, link)
        r = h.post("/g/api/open", {"t": link["url"].split("#t=")[1]}, cookie="")[2]
        gck = r.getheader("Set-Cookie").split(";", 1)[0]
        ents = h.request("POST", "/g/api/list", {"path": ""}, cookie="", headers={"Cookie": gck})[1]["entries"]
        self.assertEqual([e["name"] for e in ents], ["x.txt"])
        r, data = h.request("GET", f"/g/f/{ents[0]['id']}", cookie="", headers={"Cookie": gck}, raw=True)
        self.assertEqual(data, b"from the laptop")


if __name__ == "__main__":
    unittest.main()
