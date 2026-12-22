"""Stargate's Trash, with restore, for the hub's folders, the network
drive and linked computers."""
import base64
import http.client
import os
import time
import unittest

from hubtest import PIN, Hub, Laptop, wait_for


class TrashTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub({"network_drive": True}, files={"Pictures/a.txt": "first", "Pictures/b.txt": "bee"})
        cls.hub.login()
        os.makedirs(os.path.join(cls.hub.shares["Pictures"], "trip", "day1"))
        with open(os.path.join(cls.hub.shares["Pictures"], "trip", "day1", "p.jpg"), "wb") as f:
            f.write(b"x" * 1000)

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def setUp(self):
        self.hub.login()  # a fresh PIN step-up for each test

    def trash(self, cookie=None):
        st, obj, _ = self.hub.request("GET", "/api/trash", cookie=cookie)
        self.assertEqual(st, 200, obj)
        return obj["items"]

    def find(self, name):
        return next(i for i in self.trash() if i["name"] == name)

    def test_delete_lists_and_restores(self):
        h = self.hub
        pics = h.shares["Pictures"]
        st, obj, _ = h.post("/api/delete", {"items": [{"share": "Pictures", "path": "a.txt"}]})
        self.assertEqual(st, 200, obj)
        self.assertFalse(os.path.exists(os.path.join(pics, "a.txt")))
        it = self.find("a.txt")
        self.assertEqual((it["share"], it["path"], it["size"], it["computer"]), ("Pictures", "", 5, "Test hub"))
        self.assertEqual(it["where"], "trash")
        # it's hidden: not in listings or search
        names = [e["name"] for e in h.post("/api/list", {"share": "Pictures", "path": ""})[1]["entries"]]
        self.assertNotIn(".stargate-trash", names)
        # the name is taken by a new file: Restore asks, then keeps both
        with open(os.path.join(pics, "a.txt"), "w") as f:
            f.write("newer")
        st, obj, _ = h.post("/api/trash/restore", {"id": it["id"]})
        self.assertEqual(st, 409)
        self.assertTrue(obj.get("exists"))
        st, obj, _ = h.post("/api/trash/restore", {"id": it["id"], "policy": "keep_both"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["done"][0]["name"], "a (2).txt")
        with open(os.path.join(pics, "a (2).txt")) as f:
            self.assertEqual(f.read(), "first")
        self.assertNotIn("a.txt", [i["name"] for i in self.trash() if i["path"] == ""])

    def test_folder_restored_into_missing_parent(self):
        h = self.hub
        pics = h.shares["Pictures"]
        h.post("/api/delete", {"items": [{"share": "Pictures", "path": "trip/day1"}]})
        it = self.find("day1")
        self.assertTrue(it["dir"])
        self.assertEqual(it["size"], 1000)
        os.rmdir(os.path.join(pics, "trip"))  # its folder went too
        st, obj, _ = h.post("/api/trash/restore", {"id": it["id"]})
        self.assertEqual(st, 200, obj)
        self.assertTrue(os.path.isfile(os.path.join(pics, "trip", "day1", "p.jpg")))

    def test_delete_permanently_needs_pin(self):
        h = self.hub
        h.post("/api/delete", {"items": [{"share": "Pictures", "path": "b.txt"}]})
        it = self.find("b.txt")
        # a device paired by QR hasn't typed the PIN
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        st, obj, _ = h.post("/api/trash/purge", {"id": it["id"]}, cookie=ck)
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("stepup"))
        st, obj, _ = h.post("/api/trash/purge", {"id": it["id"]})
        self.assertEqual(st, 200, obj)
        self.assertNotIn("b.txt", [i["name"] for i in self.trash()])
        trash = os.path.join(h.shares["Pictures"], ".stargate-trash")
        self.assertFalse(any("b.txt" in f for _, _, fs in os.walk(trash) for f in fs))
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("trash.deleted", acts)
        self.assertIn("deleted", acts)

    def test_view_only_sees_no_trash(self):
        h = self.hub
        tok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2]
        ck = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        self.assertEqual(h.request("GET", "/api/trash", cookie=ck)[0], 403)

    def test_drive_delete_goes_to_trash_and_view_only_drive_reads(self):
        h = self.hub
        st, obj, _ = h.post("/api/drive/password")
        user, pw = obj["username"], obj["password"]

        def dav(method, path, body=None, u=user, p=pw):
            c = http.client.HTTPSConnection("127.0.0.1", h.drive_port, context=h.ctx(), timeout=30)
            c.request(method, path, body=body, headers={
                "Host": f"127.0.0.1:{h.drive_port}",
                "Authorization": "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()})
            r = c.getresponse()
            r.read()
            c.close()
            return r.status
        self.assertIn(dav("PUT", "/Pictures/drive.txt", b"via drive"), (200, 201, 204))
        self.assertIn(dav("DELETE", "/Pictures/drive.txt"), (200, 204))
        it = self.find("drive.txt")
        me = next(d for d in h.request("GET", "/api/devices")[1]["devices"] if d["current"])
        self.assertEqual(it["by"], me["name"])
        # make this device View-only: its drive password now reads only
        other = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        r = h.post("/api/pair/redeem", {"token": other}, cookie="")[2]
        full = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        h.post("/api/stepup", {"pin": PIN}, cookie=full)
        self.assertEqual(h.post("/api/devices/role", {"id": me["id"], "role": "view"}, cookie=full)[0], 200)
        try:
            self.assertEqual(dav("PUT", "/Pictures/nope.txt", b"x"), 403)
            self.assertIn(dav("PROPFIND", "/Pictures/"), (207,))
        finally:
            h.post("/api/devices/role", {"id": me["id"], "role": "full"}, cookie=full)


class LinkedTrashTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub()
        cls.hub.login()
        cls.lap = Laptop(cls.hub, {"Docs": True}, files={"Docs/notes.txt": "laptop notes"})

    @classmethod
    def tearDownClass(cls):
        cls.lap.stop()
        cls.hub.stop()

    def test_linked_delete_restore(self):
        h, lap = self.hub, self.lap
        share = lap.share("Docs")
        st, obj, _ = h.post("/api/delete", {"items": [{"share": share, "path": "notes.txt"}]})
        self.assertEqual(st, 200, obj)
        self.assertFalse(os.path.exists(os.path.join(lap.shares["Docs"], "notes.txt")))
        it = next(i for i in h.request("GET", "/api/trash")[1]["items"] if i["name"] == "notes.txt")
        self.assertEqual((it["computer"], it["where"], it["share"]), ("Laptop", "trash", "Docs"))
        st, obj, _ = h.post("/api/trash/restore", {"id": it["id"]})
        self.assertEqual(st, 200, obj)
        with open(os.path.join(lap.shares["Docs"], "notes.txt")) as f:
            self.assertEqual(f.read(), "laptop notes")
        # and for good
        h.post("/api/delete", {"items": [{"share": share, "path": "notes.txt"}]})
        it = next(i for i in h.request("GET", "/api/trash")[1]["items"] if i["name"] == "notes.txt")
        st, obj, _ = h.post("/api/trash/purge", {"id": it["id"]})
        self.assertEqual(st, 200, obj)
        left = [f for _, _, fs in os.walk(os.path.join(lap.shares["Docs"], ".stargate-trash")) for f in fs]
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
