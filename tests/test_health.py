"""Experimental: the Health page and automatic encrypted backup to a USB drive."""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stargate_autobackup as sab  # noqa: E402
import stargate_backup  # noqa: E402
import stargate_health as sh  # noqa: E402
import stargate_volumes  # noqa: E402

from hubtest import Hub, wait_for  # noqa: E402
from test_drives import plug, unplug  # noqa: E402

DAY = 86400
NOW = 2_000_000_000


def facts(**kw):
    f = {"now": NOW, "security": {"https": True, "lan_only": True, "mtls": True, "devices": 2},
         "certs": {"server": NOW + 300 * DAY, "ca": NOW + 3000 * DAY, "devices": []},
         "backup": {"last": NOW - DAY, "auto": {}}, "disks": [], "drives": [], "pipelines": [], "jobs": [],
         "landing": {"scanner": True, "require_scan": True, "held": 0}, "computers": []}
    f.update(kw)
    return f


def ids(rep, level=None):
    return {c["id"] for a in rep["areas"] for c in a["checks"] if level is None or c["level"] == level}


class HealthRules(unittest.TestCase):
    def test_all_well_shows_every_area_ok(self):
        rep = sh.evaluate(facts())
        self.assertEqual(rep["level"], "ok")
        self.assertEqual(rep["count"], 0)
        self.assertEqual([a["id"] for a in rep["areas"]], [a[0] for a in sh.AREAS])
        self.assertTrue(all(a["level"] == "ok" and a["go"].startswith("#/") for a in rep["areas"]))

    def test_certificates(self):
        rep = sh.evaluate(facts(certs={"server": NOW + 3 * DAY, "ca": NOW + 20 * DAY, "devices": [
            {"name": "Phone", "exp": NOW - 1}, {"name": "Tablet", "exp": NOW + 5 * DAY}, {"name": "Old", "exp": None}]}))
        self.assertIn("certs.server", ids(rep, "bad"))
        self.assertIn("certs.ca", ids(rep, "warn"))
        self.assertIn("certs.dev_gone", ids(rep, "warn"))
        self.assertIn("certs.dev_soon", ids(rep, "info"))
        self.assertEqual(rep["level"], "bad")
        rep = sh.evaluate(facts(certs={"server": NOW - 1}))
        self.assertIn("expired", next(c for a in rep["areas"] for c in a["checks"] if c["id"] == "certs.server")["title"])

    def test_backup_age_and_failures(self):
        self.assertIn("backup.none", ids(sh.evaluate(facts(backup={}))))
        self.assertIn("backup.old", ids(sh.evaluate(facts(backup={"last": NOW - 45 * DAY}))))
        self.assertNotIn("backup.old", ids(sh.evaluate(facts(backup={"last": NOW - 10 * DAY}))))
        rep = sh.evaluate(facts(backup={"last": NOW - DAY, "auto": {"on": True, "error": "Disk full",
                                                                     "drive_name": "T7", "drive_known": False}}))
        self.assertIn("backup.auto_err", ids(rep, "bad"))
        self.assertIn("backup.drive", ids(rep, "warn"))

    def test_disks_drives_wormholes_jobs(self):
        g = 1 << 30
        rep = sh.evaluate(facts(
            disks=[{"label": "C:", "total": 500 * g, "free": 20 * g, "shares": ["Pictures"]},
                   {"label": "D:", "total": 500 * g, "free": 1 * g}],
            min_free=2 * g,
            drives=[{"id": "a", "name": "T7", "approved": True, "connected": True, "total": 100 * g, "free": 5 * g},
                    {"id": "b", "name": "Stick", "approved": True, "connected": False, "backup_target": True,
                     "last_seen": NOW - 40 * DAY},
                    {"id": "c", "name": "New", "approved": False, "connected": True}],
            pipelines=[{"id": "p1", "name": "Photos", "paused": {"why": "3 of 4 files failed"}},
                       {"id": "p2", "name": "Docs", "last": {"status": "done", "errors": 2}},
                       {"id": "p3", "name": "Fresh", "needs_review": True},
                       {"id": "p4", "name": "Off", "enabled": False, "needs_review": True}],
            jobs=[{"status": "failed", "finished": NOW - DAY}, {"status": "failed", "finished": NOW - 30 * DAY},
                  {"status": "paused", "created": NOW}]))
        bad, warn = ids(rep, "bad"), ids(rep, "warn")
        self.assertIn("storage.D:", bad)
        self.assertIn("storage.C:", warn)
        self.assertIn("drives.a.full", warn)
        self.assertIn("drives.b.away", warn)
        self.assertIn("drives.new", ids(rep, "info"))
        self.assertIn("wormholes.p1.paused", bad)
        self.assertIn("wormholes.p2.failed", bad)
        self.assertIn("wormholes.p3.review", warn)
        self.assertNotIn("wormholes.p4.review", ids(rep), "a wormhole that's off doesn't nag")
        t = next(c for a in rep["areas"] for c in a["checks"] if c["id"] == "transfers.failed")
        self.assertTrue(t["title"].startswith("1 transfer"), "failures older than a week are left out")

    def test_security_and_arrivals(self):
        rep = sh.evaluate(facts(security={"https": False, "lan_only": False, "remote": True, "allow_vpn": True},
                                landing={"scanner": False, "require_scan": False, "held": 3},
                                vault={"exists": True, "locked": True, "confirmed": False}))
        self.assertTrue({"security.https", "arrivals.scanner"} <= ids(rep, "bad"))
        self.assertTrue({"security.lan", "security.vpn", "security.vault", "security.vault_confirm", "arrivals.held"}
                        <= ids(rep, "warn"))
        self.assertIn("security.remote", ids(rep, "info"))

    def test_wrong_pins(self):
        sec = {"https": True, "lan_only": True, "mtls": True, "devices": 1}
        self.assertNotIn("security.pin", ids(sh.evaluate(facts(security={**sec, "pin": {"failed_24h": 2}}))))
        rep = sh.evaluate(facts(security={**sec, "pin": {"failed_24h": 7, "addresses": 2}}))
        self.assertIn("security.pin", ids(rep, "warn"))
        rep = sh.evaluate(facts(security={**sec, "pin": {"failed_24h": 20, "locked_now": True}}))
        self.assertIn("security.pin_lock", ids(rep, "bad"))

    def test_a_broken_rule_does_not_hide_the_others(self):
        rep = sh.evaluate(facts(disks="not a list", landing={"scanner": False}))
        self.assertIn("storage.error", ids(rep))
        self.assertIn("arrivals.scanner", ids(rep))

    def test_badge(self):
        self.assertEqual(sh.badge(sh.evaluate(facts(backup={}))), {"level": "warn", "count": 1})


class AutoBackupUnit(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="sg-ab-")
        self.secrets = os.path.join(self.home, ".secrets")
        os.makedirs(self.secrets)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"name": "Hub"}, f)
        with open(os.path.join(self.secrets, "ca.pem"), "wb") as f:
            f.write(b"-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----\n")
        with open(os.path.join(self.secrets, "state.json"), "w") as f:
            f.write("{}")
        self.drive = os.path.join(self.home, "drive")
        os.makedirs(self.drive)
        self.ab = sab.AutoBackup(self.secrets)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_backups_open_with_the_passphrase_and_old_ones_are_pruned(self):
        self.assertFalse(self.ab.due())
        with self.assertRaises(stargate_backup.BackupError):
            self.ab.setup("vol-1", "short")
        self.ab.setup("vol-1", "correct horse battery", every_h=24, keep=2)
        with open(self.ab.key_path) as f:
            kept = json.load(f)
        self.assertNotIn("correct horse", json.dumps(kept), "the passphrase itself is never stored")
        self.assertTrue(self.ab.due())
        names = [self.ab.run(self.home, self.drive, "x", now=NOW + i * 3600) for i in range(3)]
        folder = os.path.join(self.drive, sab.FOLDER)
        with open(os.path.join(folder, "my own notes.txt"), "w") as f:
            f.write("keep me")
        self.ab.run(self.home, self.drive, "x", now=NOW + 4 * 3600)
        left = sorted(os.listdir(folder))
        self.assertEqual(len([n for n in left if n.endswith(".sgb")]), 2, left)
        self.assertIn("my own notes.txt", left, "files Stargate didn't make are never removed")
        self.assertNotIn(names[0], left)
        newest = os.path.join(folder, sorted(n for n in left if n.endswith(".sgb"))[-1])
        out = io.BytesIO()
        with open(newest, "rb") as f:
            stargate_backup.decrypt(f, "correct horse battery", out)
        self.assertGreater(len(out.getvalue()), 100)
        with open(newest, "rb") as f, self.assertRaises(stargate_backup.WrongPassphrase):
            stargate_backup.decrypt(f, "wrong horse battery", io.BytesIO())
        with open(newest, "rb") as f:
            raw = f.read()
        self.assertNotIn(b"Hub", raw, "nothing readable about the hub in the file")
        st = self.ab.public()
        self.assertEqual((st["on"], st["last_how"], st["keep"]), (True, "auto", 2))
        self.assertFalse(self.ab.due(now=NOW + 5 * 3600), "not again until a day has passed")
        self.assertTrue(self.ab.due(now=NOW + 29 * 3600))

    def test_failure_is_recorded_and_retried_later(self):
        self.ab.setup("vol-1", "correct horse battery")
        with self.assertRaises(stargate_backup.BackupError):
            self.ab.run(self.home, os.path.join(self.home, "missing"), now=NOW)
        st = self.ab.public()
        self.assertIn("isn't plugged in", st["error"])
        self.assertFalse(self.ab.due(now=NOW + 60), "waits an hour after a failure")
        self.assertTrue(self.ab.due(now=NOW + 3700))
        self.ab.run(self.home, self.drive, now=NOW + 3700)
        self.assertIsNone(self.ab.public()["error"])

    def test_the_key_file_never_goes_into_a_backup(self):
        self.ab.setup("vol-1", "correct horse battery")
        self.ab.made("manual")
        plain, _ = stargate_backup.build_payload(self.home, self.secrets)
        import zipfile
        with plain, zipfile.ZipFile(plain) as z:
            names = z.namelist()
        self.assertNotIn("secrets/auto-backup.json", names)
        self.assertIn("secrets/backup-status.json", names)

    def test_a_linked_folder_on_the_drive_is_refused(self):
        self.ab.setup("vol-1", "correct horse battery")
        elsewhere = os.path.join(self.home, "elsewhere")
        os.makedirs(elsewhere)
        try:
            os.symlink(elsewhere, os.path.join(self.drive, sab.FOLDER))
        except (OSError, NotImplementedError):  # Windows without Developer Mode or admin rights
            self.skipTest("symlinks not available")
        with self.assertRaises(stargate_backup.BackupError):
            self.ab.run(self.home, self.drive, now=NOW)
        self.assertEqual(os.listdir(elsewhere), [])

    def test_turn_off(self):
        self.ab.setup("vol-1", "correct horse battery")
        self.ab.turn_off()
        self.assertFalse(self.ab.public()["on"])
        self.assertFalse(os.path.exists(self.ab.key_path))


class HubHealthAndAutoBackup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vols = tempfile.mkdtemp(prefix="stargate-hvols-")
        cls.hub = Hub(env={stargate_volumes.FAKE_ENV: cls.vols}, cfg={"drive_check_seconds": 1})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()
        shutil.rmtree(cls.vols, ignore_errors=True)

    def test_health_page_and_automatic_backup(self):
        h = self.hub
        st, rep, _ = h.request("GET", "/api/health?fresh=1")
        self.assertEqual(st, 200, rep)
        self.assertIn("backup.none", ids(rep), "a new hub has no backup yet")
        self.assertIn(rep["level"], ("warn", "bad"))
        self.assertGreater(next(a for a in rep["areas"] if a["id"] == "certs")["checks"].__len__() + 1, 0)
        self.assertEqual(h.request("GET", "/api/shares")[1]["health"]["level"], rep["level"])

        # a drive: approved read-only first, which automatic backup refuses
        plug(self.vols, "stick", "5555BBBB", "Backup stick")
        vid = "vol-5555bbbb"
        self.assertTrue(wait_for(lambda: any(d["id"] == vid for d in h.request("GET", "/api/drives")[1]["drives"])))
        self.assertEqual(h.post("/api/drives/save", {"id": vid, "approved": True, "readonly": True})[0], 200)
        st, obj, _ = h.post("/api/autobackup/setup", {"drive": vid, "passphrase": "correct horse battery"})
        self.assertEqual(st, 400, obj)
        self.assertIn("read-only", obj["error"])
        self.assertEqual(h.post("/api/drives/save", {"id": vid, "approved": True, "readonly": False})[0], 200)

        # setting it up needs the PIN again: a fresh sign-in without it is refused
        tok = h.post("/api/pair/new")[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        self.assertEqual(h.post("/api/autobackup/setup", {"drive": vid, "passphrase": "correct horse battery"},
                                cookie=ck)[0], 403)
        st, obj, _ = h.post("/api/autobackup/setup", {"drive": vid, "passphrase": "correct horse battery", "keep": 3})
        self.assertEqual(st, 200, obj)
        self.assertTrue(obj["on"])
        folder = os.path.join(self.vols, "stick", sab.FOLDER)
        # it's due and the drive is here: the hub backs up by itself
        self.assertTrue(wait_for(lambda: os.path.isdir(folder) and any(n.endswith(".sgb") for n in os.listdir(folder)),
                                 timeout=30), h.read_log())
        self.assertTrue(wait_for(lambda: h.request("GET", "/api/autobackup")[1].get("auto_last"), timeout=10))
        f = os.path.join(folder, next(n for n in os.listdir(folder) if n.endswith(".sgb")))
        plan = stargate_backup.inspect(h.home, os.path.join(h.home, ".secrets"), f, "correct horse battery")
        self.assertTrue(plan)
        rep = h.request("GET", "/api/health?fresh=1")[1]
        self.assertNotIn("backup.none", ids(rep))
        self.assertTrue(rep["autobackup"]["drive_here"])
        acts = [e["do"] for e in h.post("/api/activity", {})[1]["events"]]
        self.assertIn("backup.auto_on", acts)
        self.assertIn("backup.auto", acts)

        # unplugged: "back up now" says so
        unplug(self.vols, "stick")
        self.assertTrue(wait_for(lambda: not h.request("GET", "/api/autobackup")[1]["drive_here"]))
        st, obj, _ = h.post("/api/autobackup/now", {})
        self.assertEqual(st, 400)
        self.assertEqual(h.post("/api/autobackup/off", {})[0], 200)
        self.assertFalse(h.request("GET", "/api/autobackup")[1]["on"])

    def test_wrong_pins_show_up_and_pages_get_a_permissions_policy(self):
        h = self.hub
        st, _, r = h.request("GET", "/api/me")
        pp = r.getheader("Permissions-Policy") or ""
        self.assertIn("camera=()", pp)
        self.assertIn("microphone=()", pp)
        for _ in range(5):
            h.post("/api/login", {"pin": "000000"}, cookie="")
        rep = h.request("GET", "/api/health?fresh=1")[1]
        self.assertIn("security.pin", ids(rep, "warn"))

    def test_recovery_sheet_has_nothing_secret(self):
        h = self.hub
        st, r, _ = h.request("GET", "/api/recovery")
        self.assertEqual(st, 200, r)
        self.assertEqual(r["name"], "Test hub")
        self.assertEqual(len(r["ca_fingerprint"]), 64)
        self.assertEqual({x["name"] for x in r["shares"]}, set(h.shares))
        raw = json.dumps(r)
        self.assertNotIn("482913", raw, "never the PIN")
        with open(os.path.join(h.home, ".secrets", "state.json")) as f:
            state = json.load(f)
        for d in state.get("devices", {}).values():
            self.assertNotIn(d.get("token_hash", "-"), raw)

    def test_view_only_device_cant_read_health(self):
        h = self.hub
        tok = h.post("/api/pair/new", {"role": "view"})[1]["url"].rsplit("/", 1)[1]
        ck = h.post("/api/pair/redeem", {"token": tok}, cookie="")[2].getheader("Set-Cookie").split(";")[0].split("=", 1)[1]
        self.assertEqual(h.request("GET", "/api/health", cookie=ck)[0], 403)
        self.assertEqual(h.request("GET", "/api/recovery", cookie=ck)[0], 403)
        self.assertIsNone(h.request("GET", "/api/shares", cookie=ck)[1].get("health"))


if __name__ == "__main__":
    unittest.main()
