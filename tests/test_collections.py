"""Favourites and albums: references, not copies, that follow renames."""
import os
import time
import unittest

from hubtest import Hub, Laptop, wait_for


class CollectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/a.jpg": "photo a", "Pictures/b.jpg": "photo b", "Pictures/c.jpg": "photo c"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def coll(self, cookie=None):
        st, obj, _ = self.hub.request("GET", "/api/collections", cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj

    def test_favourites_follow_rename(self):
        h = self.hub
        self.assertEqual(h.post("/api/favs", {"items": [{"share": "Pictures", "path": "a.jpg"}], "on": True})[0], 200)
        favs = self.coll()["favs"]
        self.assertEqual([(f["path"], f["exists"]) for f in favs], [("a.jpg", True)])
        self.assertTrue(favs[0]["id"])
        # renamed in Stargate: followed at once
        self.assertEqual(h.post("/api/rename", {"share": "Pictures", "path": "a.jpg", "name": "best.jpg"})[0], 200)
        self.assertEqual([f["path"] for f in self.coll()["favs"]], ["best.jpg"])
        # renamed outside Stargate (in Explorer): found again by its fingerprint
        pics = h.shares["Pictures"]
        os.makedirs(os.path.join(pics, "2026"), exist_ok=True)
        wait_for(lambda: "sha" in (h.state_json("collections.json").get("favs") or [{}])[0], timeout=10)
        os.rename(os.path.join(pics, "best.jpg"), os.path.join(pics, "2026", "renamed.jpg"))
        favs = self.coll()["favs"]
        self.assertEqual([(f["path"], f["exists"]) for f in favs], [("2026/renamed.jpg", True)])
        h.post("/api/favs", {"items": [{"share": "Pictures", "path": "2026/renamed.jpg"}], "on": False})
        self.assertEqual(self.coll()["favs"], [])

    def test_albums(self):
        h = self.hub
        st, obj, _ = h.post("/api/albums/new", {"name": "Holiday", "items": [{"share": "Pictures", "path": "b.jpg"}]})
        self.assertEqual(st, 200, obj)
        aid = obj["id"]
        h.post("/api/albums/add", {"id": aid, "items": [{"share": "Pictures", "path": "c.jpg"},
                                                         {"share": "Pictures", "path": "b.jpg"}]})
        al = next(a for a in self.coll()["albums"] if a["id"] == aid)
        self.assertEqual((al["name"], al["count"]), ("Holiday", 2))
        self.assertTrue(al["cover"])
        st, got, _ = h.post("/api/albums/get", {"id": aid})
        self.assertEqual([i["path"] for i in got["items"]], ["b.jpg", "c.jpg"])
        h.post("/api/albums/remove", {"id": aid, "items": [{"share": "Pictures", "path": "b.jpg"}]})
        h.post("/api/albums/rename", {"id": aid, "name": "Summer"})
        st, got, _ = h.post("/api/albums/get", {"id": aid})
        self.assertEqual((got["album"]["name"], [i["path"] for i in got["items"]]), ("Summer", ["c.jpg"]))
        # files outside shared folders can't be added
        self.assertIn(h.post("/api/albums/add", {"id": aid, "items": [{"share": "Pictures", "path": "../x"}]})[0],
                      (400, 404))
        # deleting the album deletes only the list
        self.assertEqual(h.post("/api/albums/delete", {"id": aid})[0], 200)
        self.assertTrue(os.path.exists(os.path.join(h.shares["Pictures"], "c.jpg")))
        self.assertEqual(h.post("/api/albums/get", {"id": aid})[0], 404)
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("album.created", acts)
        self.assertIn("album.deleted", acts)

    def test_view_only_reads_but_cant_change(self):
        h = self.hub
        aid = h.post("/api/albums/new", {"name": "Shared", "items": [{"share": "Pictures", "path": "c.jpg"}]})[1]["id"]
        tok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertIn(aid, [a["id"] for a in self.coll(cookie=ck)["albums"]])
        self.assertEqual(h.post("/api/albums/get", {"id": aid}, cookie=ck)[0], 200)
        for path, body in (("/api/favs", {"items": [{"share": "Pictures", "path": "c.jpg"}]}),
                           ("/api/albums/new", {"name": "x"}), ("/api/albums/delete", {"id": aid}),
                           ("/api/albums/add", {"id": aid, "items": []})):
            self.assertEqual(h.post(path, body, cookie=ck)[0], 403, path)


class LinkedCollectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": True}, files={"Docs/p.jpg": "laptop photo"})

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_album_across_devices_follows_rename_and_goes_offline(self):
        h, share = self.hub, self.lap.share("Docs")
        aid = h.post("/api/albums/new", {"name": "Mixed", "items": [{"share": share, "path": "p.jpg"}]})[1]["id"]
        h.post("/api/rename", {"share": share, "path": "p.jpg", "name": "q.jpg"})
        items = h.post("/api/albums/get", {"id": aid})[1]["items"]
        self.assertEqual([(i["path"], i["device"], i["online"]) for i in items], [("q.jpg", "Laptop", True)])
        r, data = h.request("GET", f"/f/{items[0]['id']}", raw=True)
        self.assertEqual(data, b"laptop photo")


if __name__ == "__main__":
    unittest.main()
