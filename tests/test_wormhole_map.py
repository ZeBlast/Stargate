"""The wormhole map. Two-way wormholes (two pipelines that name
each other), where the map's boxes sit (saved on the hub only), and the map
page's own script."""
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_pipelines as sp  # noqa: E402

from hubtest import APP, Hub, wait_for  # noqa: E402


class PairUnitTests(unittest.TestCase):
    def test_a_two_way_half_only_copies_and_never_keeps_both(self):
        p = sp.clean({"id": "aaa", "pair": "bbb", "trigger": {"type": "manual"}, "action": "move", "conflict": "keep_both",
                      "sources": [{"share": "A", "path": "x"}], "dest": {"share": "B", "path": "y"}})
        self.assertEqual((p["pair"], p["action"], p["conflict"]), ("bbb", "copy", "skip"))
        p = sp.clean({"id": "aaa", "pair": "bbb", "trigger": {"type": "manual"}, "conflict": "replace",
                      "sources": [{"share": "A"}], "dest": {"share": "B"}})
        self.assertEqual(p["conflict"], "replace")
        self.assertNotIn("pair", sp.clean({"id": "aaa", "pair": "aaa", "trigger": {"type": "manual"},
                                           "sources": [{"share": "A"}], "dest": {"share": "B"}}), "can't pair with itself")
        ph = sp.clean({"pair": "bbb", "trigger": {"type": "phone", "dev": "abcd1234"}, "dest": {"share": "B"}})
        self.assertNotIn("pair", ph, "a phone's camera roll only sends")

    def test_b_the_way_back(self):
        p = sp.clean({"id": "aaa", "name": "Docs", "trigger": {"type": "folder", "share": "A", "path": "in", "settle": 12},
                      "dest": {"share": "B", "path": "out"}, "kinds": ["docs"], "older_days": 3})
        back = sp.clean(sp.reverse_of(p, "bbb"))
        self.assertEqual((back["id"], back["pair"], back["name"]), ("bbb", "aaa", "Docs (back)"))
        self.assertEqual(back["sources"], [{"share": "B", "path": "out"}])
        self.assertEqual(back["dest"], {"share": "A", "path": "in"})
        self.assertEqual(back["trigger"], {"type": "folder", "share": "B", "path": "out", "settle": 12}, "the back half watches the other end")
        self.assertEqual((back["kinds"], back["older_days"]), (["docs"], 3), "the same filters each way")
        two = sp.clean({"trigger": {"type": "manual"}, "sources": [{"share": "A"}, {"share": "C"}], "dest": {"share": "B"}})
        with self.assertRaises(sp.Invalid):
            sp.reverse_of(two)
        ph = sp.clean({"trigger": {"type": "phone", "dev": "abcd1234"}, "dest": {"share": "B"}})
        with self.assertRaises(sp.Invalid):
            sp.reverse_of(ph)

    def test_c_map_keeps_only_placement(self):
        nodes = sp.clean_map([
            {"t": "dev", "id": "hub", "x": 10.6, "y": -20},
            {"t": "dev", "id": "hub", "x": 99, "y": 99},                       # the same box twice
            {"t": "drive", "id": "vol-7777aaaa", "x": 1e12, "y": "5"},          # far away: clamped
            {"t": "folder", "share": "Pictures", "path": "/Scans/", "x": 0, "y": 0, "secret": "no"},
            {"t": "folder", "share": "Pictures", "path": "", "x": 0, "y": 0},  # a whole folder is a device's row
            {"t": "phone", "id": "../../etc", "x": 0, "y": 0},
            {"t": "planet", "id": "x", "x": 0, "y": 0}, "junk", {"t": "dev", "id": "abc", "x": "nan?"},
        ])
        self.assertEqual(nodes, [{"t": "dev", "x": 10, "y": -20, "id": "hub"},
                                 {"t": "drive", "x": 100000, "y": 5, "id": "vol-7777aaaa"},
                                 {"t": "folder", "x": 0, "y": 0, "share": "Pictures", "path": "Scans"}])
        self.assertEqual(len(sp.clean_map([{"t": "dev", "id": f"d{i}", "x": i, "y": 0} for i in range(900)])), sp.MAP_MAX)


class HubPairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(cfg={"watch_seconds": 1})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def setUp(self):
        self.hub.login()

    def pipes(self):
        return {p["id"]: p for p in self.hub.request("GET", "/api/pipelines")[1]["pipelines"]}

    def test_a_save_change_and_delete_a_two_way_wormhole(self):
        h = self.hub
        base = {"name": "Share docs", "trigger": {"type": "manual"}, "sources": [{"share": "Pictures", "path": "Mine"}],
                "dest": {"share": "Phone uploads", "path": "Theirs"}, "conflict": "keep_both"}
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": base, "both": True})
        self.assertEqual(st, 200, obj)
        fwd, back = obj["pipeline"], obj["back"]
        ps = self.pipes()
        self.assertEqual((ps[fwd["id"]]["pair"], ps[back["id"]]["pair"]), (back["id"], fwd["id"]))
        self.assertEqual(ps[back["id"]]["sources"], [{"share": "Phone uploads", "path": "Theirs"}])
        self.assertEqual(ps[back["id"]]["name"], "Share docs (back)")
        self.assertEqual(ps[fwd["id"]]["conflict"], "skip", "never 'keep both' on a two-way wormhole")
        # saving again keeps the same two ids (and doesn't pile up "(back)")
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": {**ps[fwd["id"]], "name": "Share docs (back)"}, "both": True})
        self.assertEqual((obj["pipeline"]["id"], obj["back"]["id"], obj["back"]["name"]), (fwd["id"], back["id"], "Share docs (back)"))
        self.assertEqual(obj["pipeline"]["name"], "Share docs")
        # one way again: the way back goes
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": {**self.pipes()[fwd["id"]]}, "both": False})
        self.assertEqual(st, 200, obj)
        ps = self.pipes()
        self.assertNotIn(back["id"], ps)
        self.assertNotIn("pair", ps[fwd["id"]])
        # both ways again, then delete one half: both go
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": ps[fwd["id"]], "both": True})
        back = obj["back"]
        self.assertEqual(h.post("/api/pipelines/delete", {"id": back["id"]})[0], 200)
        ps = self.pipes()
        self.assertNotIn(fwd["id"], ps)
        self.assertNotIn(back["id"], ps)
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("pipeline.deleted", acts)

    def test_b_both_ends_must_take_files(self):
        h = self.hub
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": {
            "name": "x", "trigger": {"type": "manual"}, "sources": [{"share": "Locked", "path": ""}],
            "dest": {"share": "Pictures", "path": "From locked"}}, "both": True})
        self.assertEqual(st, 400, obj)
        self.assertIn("read-write", obj.get("error", ""))
        # one way from a read-only folder is fine
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": {
            "name": "x", "trigger": {"type": "manual"}, "sources": [{"share": "Locked", "path": ""}],
            "dest": {"share": "Pictures", "path": "From locked"}}, "both": False})
        self.assertEqual(st, 200, obj)
        h.post("/api/pipelines/delete", {"id": obj["pipeline"]["id"]})

    def test_c_files_go_each_way_once(self):
        """New files cross in both directions, and what arrived doesn't come
        back as a second copy ("a (1).txt") on the next run."""
        h = self.hub
        a = os.path.join(h.shares["Pictures"], "Sync")
        b = os.path.join(h.shares["Phone uploads"], "Sync")
        os.makedirs(a, exist_ok=True)
        os.makedirs(b, exist_ok=True)
        with open(os.path.join(a, "from-a.txt"), "w") as f:
            f.write("A" * 300)
        with open(os.path.join(b, "from-b.txt"), "w") as f:
            f.write("B" * 400)
        st, obj, _ = h.post("/api/pipelines/pair", {"pipeline": {
            "name": "Sync", "trigger": {"type": "manual"}, "sources": [{"share": "Pictures", "path": "Sync"}],
            "dest": {"share": "Phone uploads", "path": "Sync"}, "cooldown_min": 0}, "both": True})
        self.assertEqual(st, 200, obj)
        ids = [obj["pipeline"]["id"], obj["back"]["id"]]
        for pid in ids:  # dry run, then approve, each way
            self.assertIsNone(h.post("/api/pipelines/run", {"id": pid})[1]["job"])
            self.assertEqual(h.post("/api/pipelines/ack", {"id": pid})[0], 200)

        def run_all():
            for pid in ids:
                st, obj, _ = h.post("/api/pipelines/run", {"id": pid})
                self.assertEqual(st, 200, obj)
                wait_for(lambda: not self.pipes()[pid].get("running"), timeout=30)
        run_all()
        for d in (a, b):
            self.assertTrue(wait_for(lambda: sorted(os.listdir(d)) == ["from-a.txt", "from-b.txt"], timeout=20), os.listdir(d))
        time.sleep(1.1)
        run_all()
        run_all()
        for d in (a, b):
            self.assertEqual(sorted(os.listdir(d)), ["from-a.txt", "from-b.txt"], "nothing bounced back as a second copy")
        with open(os.path.join(b, "from-a.txt")) as f:
            self.assertEqual(f.read(), "A" * 300)

    def test_d_the_map_is_saved_on_the_hub_only(self):
        h = self.hub
        nodes = [{"t": "dev", "id": "hub", "x": 12, "y": 34}, {"t": "folder", "share": "Pictures", "path": "Sync", "x": 400, "y": 0}]
        st, obj, _ = h.post("/api/pipelines/map", {"nodes": nodes + [{"t": "evil", "x": 0, "y": 0}]})
        self.assertEqual(st, 200, obj)
        self.assertEqual(h.request("GET", "/api/pipelines")[1]["map"], [
            {"t": "dev", "x": 12, "y": 34, "id": "hub"}, {"t": "folder", "x": 400, "y": 0, "share": "Pictures", "path": "Sync"}])
        # a View-only device sees it but can't move anything
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        self.assertEqual(h.post("/api/devices/role", {"id": ck.split(".")[0], "role": "view"})[0], 200)
        st, obj, _ = h.request("GET", "/api/pipelines", cookie=ck)
        self.assertEqual(len(obj["map"]), 2)
        self.assertEqual(h.post("/api/pipelines/map", {"nodes": []}, cookie=ck)[0], 403)
        self.assertEqual(h.post("/api/pipelines/pair", {"pipeline": {}}, cookie=ck)[0], 403)


class MapScriptTests(unittest.TestCase):
    def test_the_map_page_loads_nothing_from_outside(self):
        with open(os.path.join(APP, "static", "wormmap.js"), encoding="utf-8") as f:
            src = f.read()
        self.assertIsNone(re.search(r"""["'`](?:https?:)?//(?!localhost|127\.0\.0\.1)[a-z0-9.-]+\.[a-z]{2,}""", src, re.I))
        self.assertNotIn("fetch(", src, "the map talks to the hub only through app.js's api helpers")
        self.assertNotRegex(src, r"localStorage\.", "browser storage only through app.js's localGet/localSet (view and panel, no file names)")


if __name__ == "__main__":
    unittest.main()
