"""Hub backup and restore.

The file is always encrypted; a wrong passphrase or a changed byte writes
nothing; a restored hub keeps its identity, so paired devices and guest
links carry on without pairing again; a folder that isn't there is kept and
flagged; replacing a different identity takes a typed confirmation and saves
what was there first."""
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

import hubtest
from hubtest import APP, PIN, Hub, free_port, wait_for

sys.path.insert(0, APP)
import stargate_backup as sb  # noqa: E402

PASS = "correct horse battery"
CANARIES = ("Grandma-Laptop-7731", "Secret-Holiday-Folder-4410", "Jons-Pixel-Phone-2290")


def fake_hub(root, ca=b"-----BEGIN CERTIFICATE-----\nCA-ONE\n-----END CERTIFICATE-----\n", shares=None):
    """A hub's settings folder as it is on disk, with names worth looking for."""
    data = os.path.join(root, "home")
    sec = os.path.join(data, ".secrets")
    os.makedirs(os.path.join(sec, "away"))
    folder = os.path.join(root, CANARIES[1])
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(data, "config.json"), "w") as f:
        json.dump({"name": "Hub", "shares": shares if shares is not None else {CANARIES[1]: folder}}, f)
    files = {
        "ca.pem": ca, "ca-key.pem": b"CA-KEY", "server.pem": b"SERVER", "server-key.pem": b"SERVER-KEY",
        "state.json": json.dumps({"pin_hash": "x", "devices": {"d1": {"name": CANARIES[2]}},
                                  "guests": {"g1": {"label": "party"}}}).encode(),
        "vault.json": b'{"wrapped": "k"}', "cache.key": b"K" * 32, "collections.json": b'{"albums": {}}',
        "app-token": b"tok", "control-token": b"tok", "cloud.json": b"dpapi", "activity.jsonl": CANARIES[0].encode(),
        "hub.log": b"log", "away/away.log": b"x",
    }
    for rel, data_ in files.items():
        with open(os.path.join(sec, rel), "wb") as f:
            f.write(data_)
    for name, rows in (("pipelines.db", [("seen-" + CANARIES[1],)]), ("search.db", [(CANARIES[1] + "/a.jpg",)])):
        con = sqlite3.connect(os.path.join(sec, name))
        con.execute("create table t (v text)")
        con.executemany("insert into t values (?)", rows)
        con.commit()
        con.close()
    return data, sec


def real_ca(sec):
    """A working certificate authority, for a hub that will really start."""
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate test CA")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(key, hashes.SHA256()))
    with open(os.path.join(sec, "ca-key.pem"), "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    with open(os.path.join(sec, "ca.pem"), "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(os.path.join(sec, "state.json"), "w") as f:
        json.dump({"pin_hash": None, "devices": {}, "pairing": {}}, f)


def tree(path):
    out = {}
    for root, _dirs, files in os.walk(path):
        for f in files:
            full = os.path.join(root, f)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, path)] = fh.read()
    return out


class BackupFileTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="sgb-test-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.data, self.sec = fake_hub(os.path.join(self.root, "a"))
        self.file = os.path.join(self.root, sb.file_name())

    def export(self, **kw):
        return sb.export(self.data, self.sec, self.file, PASS, version="17.2", **kw)

    def fresh(self, name="b"):
        d = os.path.join(self.root, name, "home")
        os.makedirs(d)
        return d, os.path.join(d, ".secrets")

    def test_name_is_generic_and_there_is_no_plain_export(self):
        self.assertRegex(sb.file_name(), r"^stargate-backup-\d{4}-\d\d-\d\d\.sgb$")
        with self.assertRaises(sb.BackupError):
            sb.export(self.data, self.sec, self.file, "short")
        with self.assertRaises(sb.BackupError):
            sb.export(self.data, self.sec, self.file, "")
        self.assertFalse(os.path.exists(self.file))

    def test_round_trip_into_a_fresh_install(self):
        c = self.export()
        self.assertFalse(c["index"])
        dst, dsec = self.fresh()
        plan = sb.restore(dst, dsec, self.file, PASS)
        self.assertEqual((plan["identity"], plan["shares"], plan["missing"], plan["saved"]), ("none", 1, [], None))
        got = tree(dsec)
        for keep in ("ca.pem", "ca-key.pem", "state.json", "vault.json", "cache.key", "collections.json",
                     "pipelines.db", "activity.jsonl"):
            self.assertIn(keep, got)
        # per-PC or rebuilt things stay out; the index only when asked
        for out in ("server.pem", "server-key.pem", "app-token", "control-token", "cloud.json", "hub.log",
                    "search.db", os.path.join("away", "away.log")):
            self.assertNotIn(out, got)
        self.assertEqual(got["ca-key.pem"], b"CA-KEY")
        self.assertEqual(json.loads(got["state.json"])["guests"], {"g1": {"label": "party"}})
        con = sqlite3.connect(os.path.join(dsec, "pipelines.db"))
        self.assertEqual(con.execute("select v from t").fetchall(), [("seen-" + CANARIES[1],)])
        con.close()
        with open(os.path.join(dst, "config.json")) as f:
            cfg = json.load(f)
        self.assertEqual((cfg["role"], cfg["name"]), ("hub", "Hub"))
        if os.name == "posix":
            self.assertEqual(os.stat(os.path.join(dsec, "ca-key.pem")).st_mode & 0o777, 0o600)

    def test_index_only_when_ticked(self):
        c = self.export(include_index=True)
        self.assertTrue(c["index"])
        dst, dsec = self.fresh()
        self.assertTrue(sb.restore(dst, dsec, self.file, PASS)["index"])
        self.assertIn("search.db", os.listdir(dsec))

    def test_canary_scan_finds_no_names_in_the_file(self):
        self.export(include_index=True)
        with open(self.file, "rb") as f:
            raw = f.read()
        for c in CANARIES + ("ca-key", "state.json", "Hub", "vault"):
            for enc in (c.encode(), c.encode("utf-16-le")):
                self.assertNotIn(enc, raw, c)
        header = json.loads(raw[8:8 + int.from_bytes(raw[4:8], "big")])
        self.assertEqual(sorted(header), ["app", "argon2id", "check", "kdf", "nonce", "salt", "seg", "v"])
        self.assertEqual(header["argon2id"], {"memory_kib": 65536, "iterations": 3, "lanes": 4})

    def test_wrong_passphrase_writes_nothing(self):
        self.export()
        dst, dsec = self.fresh()
        before = tree(dst)
        with self.assertRaises(sb.WrongPassphrase):
            sb.restore(dst, dsec, self.file, "not the passphrase")
        self.assertEqual(tree(dst), before)
        self.assertEqual(os.listdir(os.path.dirname(dst)), ["home"])

    def test_tampering_anywhere_writes_nothing(self):
        self.export()
        with open(self.file, "rb") as f:
            good = f.read()
        hl = 8 + int.from_bytes(good[4:8], "big")
        cases = {
            "body byte": lambda b: b[:hl + 40] + bytes([b[hl + 40] ^ 1]) + b[hl + 41:],
            "last byte": lambda b: b[:-1] + bytes([b[-1] ^ 1]),
            "header": lambda b: b.replace(b'"seg": 1048576', b'"seg": 1048577'),
            "cut short": lambda b: b[:-20],
            "extra data": lambda b: b + b"\0" * 8,
            "magic": lambda b: b"XXXX" + b[4:],
        }
        dst, dsec = self.fresh()
        before = tree(dst)
        for name, fn in cases.items():
            with self.subTest(name):
                bad = os.path.join(self.root, "bad.sgb")
                with open(bad, "wb") as f:
                    f.write(fn(good))
                self.assertNotEqual(fn(good), good)
                with self.assertRaises(sb.BackupError) as cm:
                    sb.restore(dst, dsec, bad, PASS)
                self.assertNotIsInstance(cm.exception, sb.WrongPassphrase) if name != "header" else None
                self.assertEqual(tree(dst), before)
                self.assertEqual(sorted(os.listdir(os.path.dirname(dst))), ["home"])

    def test_multi_segment_files_and_segment_swaps(self):
        big = os.path.join(self.sec, "storage-history.json")
        with open(big, "wb") as f:
            f.write(os.urandom(sb.SEG * 2 + 1234))  # incompressible: three segments
        self.export()
        dst, dsec = self.fresh()
        sb.restore(dst, dsec, self.file, PASS)
        with open(big, "rb") as a, open(os.path.join(dsec, "storage-history.json"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        # dropping or swapping whole segments is caught too
        with open(self.file, "rb") as f:
            raw = f.read()
        hl = 8 + int.from_bytes(raw[4:8], "big")
        segs, i = [], hl
        while i < len(raw):
            n = int.from_bytes(raw[i:i + 4], "big")
            segs.append(raw[i:i + 4 + n])
            i += 4 + n
        self.assertGreaterEqual(len(segs), 3)
        for name, body in (("dropped last", segs[:-1]), ("swapped", [segs[1], segs[0]] + segs[2:])):
            with self.subTest(name):
                bad = os.path.join(self.root, "bad.sgb")
                with open(bad, "wb") as f:
                    f.write(raw[:hl] + b"".join(body))
                d2, s2 = self.fresh("c-" + name.replace(" ", ""))
                with self.assertRaises(sb.Damaged):
                    sb.restore(d2, s2, bad, PASS)
                self.assertFalse(os.path.exists(s2))

    def test_missing_folder_is_kept_and_flagged(self):
        shutil.rmtree(os.path.join(self.root, "a", CANARIES[1]))
        self.export()
        dst, dsec = self.fresh()
        plan = sb.restore(dst, dsec, self.file, PASS)
        self.assertEqual(plan["missing"], [CANARIES[1]])
        with open(os.path.join(dst, "config.json")) as f:
            cfg = json.load(f)
        self.assertEqual(cfg["shares"], {CANARIES[1]: os.path.join(self.root, "a", CANARIES[1])})

    def test_same_hub_restores_and_saves_what_was_there(self):
        self.export()
        with open(os.path.join(self.sec, "state.json"), "w") as f:
            f.write('{"devices": {}, "pin_hash": "changed"}')
        plan = sb.restore(self.data, self.sec, self.file, PASS)
        self.assertEqual(plan["identity"], "same")
        self.assertTrue(plan["saved"] and os.path.exists(plan["saved"]))
        with open(os.path.join(self.sec, "state.json")) as f:
            self.assertEqual(json.load(f)["pin_hash"], "x")
        self.assertFalse([n for n in os.listdir(self.data) if ".restore-" in n or ".old-" in n])

    def test_other_identity_needs_typed_confirmation_and_is_saved_first(self):
        self.export()
        other_data, other_sec = fake_hub(os.path.join(self.root, "o"), ca=b"CA-TWO")
        before = tree(other_data)
        with self.assertRaises(sb.BackupError) as cm:
            sb.restore(other_data, other_sec, self.file, PASS, confirm="yes")
        self.assertIn(sb.CONFIRM, str(cm.exception))
        self.assertEqual(tree(other_data), before)
        plan = sb.restore(other_data, other_sec, self.file, PASS, confirm="Replace this hub ")
        self.assertEqual(plan["identity"], "other")
        saved = plan["saved"]
        self.assertTrue(os.path.basename(saved).startswith("stargate-replaced-"))
        with open(os.path.join(other_sec, "ca.pem"), "rb") as f:
            self.assertIn(b"CA-ONE", f.read())
        # and the saved file brings the replaced hub back
        d3, s3 = self.fresh("back")
        sb.restore(d3, s3, saved, PASS)
        with open(os.path.join(s3, "ca.pem"), "rb") as f:
            self.assertEqual(f.read(), b"CA-TWO")

    def test_linked_computer_counts_as_another_identity(self):
        self.export()
        d, s = self.fresh("linked")
        os.makedirs(s)
        with open(os.path.join(s, "link.json"), "w") as f:
            f.write('{"hub": "https://x"}')
        with open(os.path.join(d, "config.json"), "w") as f:
            f.write('{"role": "member", "mode": "linked"}')
        with self.assertRaises(sb.BackupError):
            sb.restore(d, s, self.file, PASS)
        plan = sb.restore(d, s, self.file, PASS, confirm=sb.CONFIRM)
        self.assertTrue(os.path.exists(plan["saved"]))
        self.assertNotIn("link.json", os.listdir(s))

    def test_a_file_holding_other_paths_is_refused(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("config.json", "{}")
            z.writestr("manifest.json", json.dumps({"ca": sb.ca_fingerprint(b"C")}))
            for n in ("secrets/ca.pem", "secrets/ca-key.pem", "secrets/state.json"):
                z.writestr(n, "C" if n.endswith("ca.pem") else "{}")
            z.writestr("secrets/../../evil.txt", "x")
        buf.seek(0)
        with open(self.file, "wb") as f:
            sb.encrypt(buf, f, PASS)
        dst, dsec = self.fresh()
        with self.assertRaises(sb.Damaged):
            sb.restore(dst, dsec, self.file, PASS)
        self.assertFalse(os.path.exists(os.path.join(self.root, "b", "evil.txt")))


def cookie_of(r):
    return r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]


class HubRoundTripTests(unittest.TestCase):
    """Export from a running hub, wipe it, restore with the command line, and
    the paired phone and the guest link still work."""

    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(files={"Pictures/Party/a.jpg": "jpeg-a"})
        cls.hub.login()

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()

    def cli(self, *args, env=None):
        e = dict(self.hub.env, STARGATE_BACKUP_PASSPHRASE=PASS)
        e.update(env or {})
        return subprocess.run([sys.executable, os.path.join(APP, "stargate.py"), *args], cwd=APP, env=e,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def test_round_trip_devices_and_guest_links_carry_on(self):
        h = self.hub
        # a phone, paired the usual way
        st, obj, _ = h.post("/api/pair/new", {"role": "full"})
        tok = obj["url"].rsplit("/", 1)[1]
        st, obj, r = h.post("/api/pair/redeem", {"token": tok}, cookie="",
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/120"})
        self.assertEqual(st, 200, obj)
        phone = cookie_of(r)
        # a guest link
        st, link, _ = h.post("/api/guests/new", {"share": "Pictures", "path": "Party", "for": "1h"})
        self.assertEqual(st, 200, link)
        secret = link["url"].split("#t=", 1)[1]

        # the backup asks for the PIN, then is a generic encrypted download
        st, obj, _ = h.post("/api/local/backup", {"passphrase": PASS}, cookie=phone)
        self.assertEqual((st, obj.get("stepup")), (403, True), obj)
        self.assertEqual(h.post("/api/stepup", {"pin": PIN})[0], 200)
        self.assertEqual(h.post("/api/local/backup", {"passphrase": "short"})[0], 400)
        st, obj, _ = h.post("/api/local/backup", {"passphrase": PASS})
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["index"])
        r, data = h.request("GET", obj["url"], raw=True)
        self.assertEqual(r.status, 200)
        self.assertIn(f"filename*=UTF-8''{sb.file_name()}", r.getheader("Content-Disposition"))
        self.assertEqual(data[:4], b"SGB1")
        for c in ("Test hub", "Pictures", "Party"):
            self.assertNotIn(c.encode(), data)
        # only the browser that made it can fetch it, even with the link
        self.assertEqual(h.request("GET", obj["url"], cookie=phone, raw=True)[0].status, 404)
        f = os.path.join(tempfile.mkdtemp(prefix="sgb-dl-"), sb.file_name())
        self.addCleanup(shutil.rmtree, os.path.dirname(f), True)
        with open(f, "wb") as fh:
            fh.write(data)

        # the PC is lost: Stargate stops, its settings folder is gone
        hubtest._end(h.proc)
        shutil.rmtree(os.path.join(h.home, ".secrets"))
        with open(os.path.join(h.home, "config.json")) as fh:
            port_cfg = {k: v for k, v in json.load(fh).items() if k in ("port", "drive_port", "bind")}
        os.remove(os.path.join(h.home, "config.json"))
        os.rename(h.shares["Locked"], h.shares["Locked"] + "-elsewhere")  # one folder didn't come back
        self.addCleanup(lambda: os.path.isdir(h.shares["Locked"] + "-elsewhere") and os.rename(h.shares["Locked"] + "-elsewhere", h.shares["Locked"]))

        # wrong passphrase: nothing written
        r = self.cli("--restore", f, env={"STARGATE_BACKUP_PASSPHRASE": "wrong passphrase!"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("passphrase", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(h.home, ".secrets", "ca.pem")))

        r = self.cli("--restore", f)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Folder "Locked"', r.stdout)
        with open(os.path.join(h.home, "config.json")) as fh:
            cfg = json.load(fh)
        self.assertIn("Locked", cfg["shares"])  # kept, not dropped or repointed
        cfg.update(port_cfg)
        with open(os.path.join(h.home, "config.json"), "w") as fh:
            json.dump(cfg, fh)

        # restoring while it runs is refused
        h._spawn()
        r = self.cli("--restore", f)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Stop Stargate", r.stderr)

        # the same phone, the same guest link, no pairing again
        st, obj, _ = h.request("GET", "/api/shares", cookie=phone)
        self.assertEqual(st, 200, obj)
        st, obj, r2 = h.post("/g/api/open", {"t": secret}, cookie="")
        self.assertEqual(st, 200, obj)
        gck = r2.getheader("Set-Cookie").split(";", 1)[0]
        st, lst, _ = h.request("POST", "/g/api/list", {"path": ""}, cookie="", headers={"Cookie": gck})
        self.assertEqual({e["name"] for e in lst["entries"]}, {"a.jpg"})
        # the missing folder shows as missing on This computer
        h.login()
        st, obj, _ = h.request("GET", "/api/local/status")
        self.assertEqual(st, 200, obj)
        row = next(s for s in obj["shares"] if s["name"] == "Locked")
        self.assertTrue(row["missing"])


class MemberRestoreTests(unittest.TestCase):
    """A fresh install's own page: Restore from a backup."""

    def test_fresh_install_restores_and_becomes_that_hub(self):
        root = tempfile.mkdtemp(prefix="sgb-member-")
        self.addCleanup(shutil.rmtree, root, True)
        data, sec = fake_hub(os.path.join(root, "src"))
        real_ca(sec)
        f = os.path.join(root, "b.sgb")
        sb.export(data, sec, f, PASS)
        home = os.path.join(root, "fresh")
        os.makedirs(home)
        with open(os.path.join(home, "config.json"), "w") as fh:
            json.dump({"name": "New PC", "scanner": "none", "require_scan": False, "min_free_mb": 0}, fh)
        cport, hport = free_port(), free_port()
        env = dict(os.environ, STARGATE_HOME=home, STARGATE_CONTROL_PORT=str(cport), STARGATE_PORT=str(hport),
                   PYTHONUNBUFFERED="1")
        log = open(os.path.join(root, "svc.log"), "w")
        self.addCleanup(log.close)
        proc = subprocess.Popen([sys.executable, os.path.join(APP, "stargate.py"), "--service"], cwd=APP, env=env,
                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        hubtest._LIVE.add(proc)
        self.addCleanup(hubtest._end, proc)

        def up():
            try:
                with socket.create_connection(("127.0.0.1", cport), timeout=.3):
                    return os.path.exists(os.path.join(home, ".secrets", "control-token"))
            except OSError:
                return False
        self.assertTrue(wait_for(up, timeout=20))
        cookie = {}

        def req(method, path, body=None, raw=None):
            c = http.client.HTTPConnection("127.0.0.1", cport, timeout=60)
            hd = {"Host": f"127.0.0.1:{cport}", "X-Stargate": "1"}
            if cookie:
                hd["Cookie"] = f"sgc={cookie['v']}"
            if raw is not None:
                hd["Content-Type"] = "application/octet-stream"
                c.request(method, path, body=raw, headers=hd)
            else:
                c.request(method, path, body=json.dumps(body or {}).encode(), headers=hd)
            r = c.getresponse()
            out = json.loads(r.read() or b"{}")
            c.close()
            return r.status, out, r

        with open(os.path.join(home, ".secrets", "control-token")) as fh:
            key = fh.read().strip()  # closed before the request: Windows can't replace a file that's open
        st, obj, r = req("POST", "/api/m/login", {"k": key})
        self.assertEqual(st, 200, obj)
        cookie["v"] = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        cookie_saved = dict(cookie)
        cookie.clear()
        with open(f, "rb") as fh:
            body = fh.read()
        self.assertEqual(req("POST", "/api/m/restore-upload", raw=body)[0], 401)
        cookie.update(cookie_saved)
        self.assertEqual(req("POST", "/api/m/restore-upload", raw=b"not a backup")[0], 400)
        self.assertEqual(req("POST", "/api/m/restore", {"passphrase": PASS, "check": True})[0], 409)
        st, obj, _ = req("POST", "/api/m/restore-upload", raw=body)
        self.assertEqual(st, 200, obj)
        st, obj, _ = req("POST", "/api/m/restore", {"passphrase": "wrong one!!", "check": True})
        self.assertEqual(st, 403, obj)
        self.assertFalse(os.path.exists(os.path.join(home, ".secrets", "ca.pem")))
        st, plan, _ = req("POST", "/api/m/restore", {"passphrase": PASS, "check": True})
        self.assertEqual((st, plan["identity"], plan["shares"], plan["missing"]), (200, "none", 1, []), plan)
        st, obj, _ = req("POST", "/api/m/restore", {"passphrase": PASS})
        self.assertEqual(st, 200, obj)
        self.assertIn(f"https://localhost:{hport}/#/pair/", obj["next"])
        # it starts again as that hub, with that hub's certificate authority
        with open(os.path.join(sec, "ca.pem"), "rb") as a, open(os.path.join(home, ".secrets", "ca.pem"), "rb") as b:
            self.assertEqual(a.read(), b.read())

        def hub_up():
            try:
                with socket.create_connection(("127.0.0.1", hport), timeout=.3):
                    return True
            except OSError:
                return False
        if not wait_for(hub_up, timeout=30):
            with open(os.path.join(root, "svc.log")) as fh:
                self.fail(fh.read())
        self.assertFalse(os.path.exists(os.path.join(home, ".secrets", "restore-in")))


if __name__ == "__main__":
    unittest.main()
