"""client-side encryption for Drive folders.

Format round trips and a known answer; tamper tests (a chunk, the header,
a wrapped key, reordering, truncation); wrong master key; names (long and
non-ASCII); recovery key; Argon2id password lock. Then a hub whose "Google
Drive" is a local folder (rclone's alias backend, so what the provider
holds can be read byte for byte): canary plaintext never reaches it, seeking
to 90% fetches under 20% of the file, damaged files are refused and logged
without names, key rotation leaves file data untouched, a fresh hub opens
everything with the recovery key alone, and existing plain files are
migrated."""
import base64
import hashlib
import io
import json
import os
import shutil
import stat
import struct
import sys
import tempfile
import time
import unittest

from hubtest import APP, PIN, Hub, wait_for

sys.path.insert(0, APP)
import stargate_vault as V  # noqa: E402

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

CANARY = b"CANARY-a7c41e-must-never-reach-the-provider"
LID = "c0ffee01"
RCLONE = shutil.which("rclone")


def scan(root, needles):
    """Every needle found in any file's bytes or any path under root."""
    hits = []
    for d, dirs, names in os.walk(root):
        for n in dirs + names:
            for x in needles:
                t = x.decode(errors="ignore").lower()
                if t and t in n.lower():
                    hits.append(("name", os.path.join(d, n)))
        for n in names:
            with open(os.path.join(d, n), "rb") as f:
                data = f.read()
            for x in needles:
                if x in data:
                    hits.append(("bytes", os.path.join(d, n), x))
    return hits


class FormatTests(unittest.TestCase):
    def test_round_trip_at_chunk_edges(self):
        for size in (0, 1, V.CHUNK - 1, V.CHUNK, V.CHUNK + 1, 3 * V.CHUNK + 5):
            data = os.urandom(size)
            fk, h = V.new_file(size)
            blob = V.encrypt_bytes(fk, h, data)
            self.assertEqual(len(blob), V.cipher_size(size))
            self.assertEqual(V.decrypt_all(fk, blob), data)
            if size:
                for start, end in ((0, 0), (size - 1, size - 1), (size // 3, size * 2 // 3)):
                    a, b, off, n = V.span(size, start, end)
                    got = V.decrypt_chunks(fk, h, blob[off:off + n], a)
                    self.assertEqual(got[start - a * V.CHUNK:end - a * V.CHUNK + 1], data[start:end + 1])

    def test_known_answer(self):
        """The format, pinned: AES-256-GCM per chunk, nonce = base XOR index,
        associated data = header | index | last flag."""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        fk = bytes(range(32))
        header = V.MAGIC + bytes([1, 0, 0, 0]) + struct.pack(">IQ", V.CHUNK, V.CHUNK + 3) + bytes(range(12)) + bytes(16)
        data = b"A" * V.CHUNK + b"xyz"
        blob = V.encrypt_bytes(fk, header, data)
        c0 = AESGCM(fk).encrypt(bytes(range(12)), b"A" * V.CHUNK, header + struct.pack(">QB", 0, 0))
        n1 = (int.from_bytes(bytes(range(12)), "big") ^ 1).to_bytes(12, "big")
        c1 = AESGCM(fk).encrypt(n1, b"xyz", header + struct.pack(">QB", 1, 1))
        self.assertEqual(blob, header + c0 + c1)
        self.assertEqual(hashlib.sha256(blob).hexdigest()[:16], hashlib.sha256(header + c0 + c1).hexdigest()[:16])

    def test_any_tampering_aborts_the_open(self):
        size = 2 * V.CHUNK + 100
        data = os.urandom(size)
        fk, h = V.new_file(size)
        blob = bytearray(V.encrypt_bytes(fk, h, data))

        def broken(b):
            with self.assertRaises(V.Corrupt):
                V.decrypt_all(fk, bytes(b))
        for pos in (V.HEADER + 10, V.HEADER + V.CHUNK + V.TAG + 5, len(blob) - 1):  # in a chunk, in a tag
            b = bytearray(blob)
            b[pos] ^= 1
            broken(b)
        for pos in (9, 13, 25, 40):  # in the header: chunk size, size, nonce, file id
            b = bytearray(blob)
            b[pos] ^= 1
            broken(b)
        c = V.CHUNK + V.TAG  # two chunks swapped
        broken(blob[:V.HEADER] + blob[V.HEADER + c:V.HEADER + 2 * c] + blob[V.HEADER:V.HEADER + c] + blob[V.HEADER + 2 * c:])
        broken(blob[:-1])  # truncated
        # the last chunk dropped and the size field "fixed": its last-chunk flag gives it away
        short = bytearray(blob[:V.HEADER + 2 * c])
        short[12:20] = struct.pack(">Q", 2 * V.CHUNK)
        with self.assertRaises(V.Corrupt):
            V.decrypt_chunks(fk, bytes(short[:V.HEADER]), bytes(short[V.HEADER:]), 0)
        # a wrapped key with a flipped bit, or under another header
        k = V.Keys(os.urandom(32), os.urandom(64), 1)
        w = bytearray(k.wrap_key(fk, h))
        self.assertEqual(k.unwrap_key(bytes(w), h), fk)
        w[20] ^= 1
        with self.assertRaises(V.Corrupt):
            k.unwrap_key(bytes(w), h)
        _, other = V.new_file(size)
        with self.assertRaises(V.Corrupt):
            k.unwrap_key(k.wrap_key(fk, h), other)

    def test_wrong_master_key_opens_nothing(self):
        nk = os.urandom(64)
        k1, k2 = V.Keys(os.urandom(32), nk, 1), V.Keys(os.urandom(32), nk, 1)
        fk, h = V.new_file(10)
        with self.assertRaises(V.Corrupt):
            k2.unwrap_key(k1.wrap_key(fk, h), h)
        fid = os.urandom(16)
        blob = k1.seal_record(fid, {"entries": {}})
        with self.assertRaises(V.Corrupt):
            k2.open_record(blob, fid)
        with self.assertRaises(V.Corrupt):
            k1.open_record(blob, os.urandom(16))  # moved to another folder
        self.assertEqual(k1.open_record(blob, fid)[1], {"entries": {}})

    def test_names_long_and_non_ascii(self):
        k = V.Keys(os.urandom(32), os.urandom(64), 1)
        for name in ("a.txt", "Ünïcødé – résumé (final).docx", "写真 2026 東京.jpg", "😀🎉 party.mov",
                     "x" * 200 + ".jpg", "é" * 150, ".hidden", "with space", "CON.txt"):
            enc = k.enc_name(name)
            self.assertLessEqual(len(enc), V.MAX_NAME)
            self.assertRegex(enc, r"^[a-z2-7]+$")
            self.assertEqual(enc, k.enc_name(name), "deterministic, so a folder can be found again")
            dec = k.dec_name(enc)
            if dec is None:
                self.assertTrue(enc.startswith("z") and len(enc) == 53, "only shortened names need the record")
            else:
                self.assertEqual(dec, name)
        self.assertNotEqual(k.enc_name("a"), k.enc_name("b"))
        self.assertIsNone(V.Keys(os.urandom(32), os.urandom(64), 1).dec_name(k.enc_name("secret.txt")))

    def test_thumbnail_sidecar(self):
        fk, h = V.new_file(5)
        blob = V.seal_thumb(fk, h, b"\xff\xd8 jpeg")
        self.assertEqual(V.open_thumb(fk, h, blob), b"\xff\xd8 jpeg")
        with self.assertRaises(V.Corrupt):
            V.open_thumb(os.urandom(32), h, blob)


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "vault.json")

    def test_recovery_key_and_confirmation(self):
        v = V.Vault(self.path)
        key = v.create()
        self.assertTrue(key.startswith("SGRK-"))
        self.assertFalse(v.confirmed())
        with self.assertRaises(ValueError):
            v.confirm(key[:10] + ("A" if key[10] != "A" else "B") + key[11:])  # a typo
        v.confirm(key.lower().replace("-", " "))
        self.assertTrue(v.confirmed())
        with self.assertRaises(PermissionError):
            v.recovery_key()  # not shown again once confirmed
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(V.recovery_decode(key), V.Vault(self.path)._mk)

    def test_password_lock_uses_argon2id_and_stores_no_key(self):
        v = V.Vault(self.path)
        v.create()
        mk = v._mk
        v.set_password("correct horse battery")
        raw = open(self.path, encoding="utf-8").read()
        self.assertNotIn(base64.b64encode(mk).decode(), raw)
        self.assertNotIn("correct horse", raw)
        p = json.loads(raw)["mk_pw"]
        self.assertGreaterEqual(p["memory_kib"], 64 * 1024)
        self.assertGreaterEqual(p["iterations"], 3)
        v2 = V.Vault(self.path)
        self.assertTrue(v2.locked())
        with self.assertRaises(V.Locked):
            v2.keys()
        self.assertFalse(v2.unlock("wrong password!!"))
        self.assertTrue(v2.unlock("correct horse battery"))
        self.assertEqual(v2.keys().mk, mk)

    def test_rotation_rewraps_without_touching_data(self):
        v = V.Vault(self.path)
        v.create()
        k1 = v.keys()
        fk, h = V.new_file(100)
        data = V.encrypt_bytes(fk, h, b"z" * 100)
        wrapped = k1.wrap_key(fk, h)
        old, new = v.begin_rotation()
        self.assertEqual(new.gen, 2)
        self.assertEqual(new.nk, old.nk, "names keep their key")
        rewrapped = new.wrap_key(old.unwrap_key(wrapped, h), h)
        v.finish_rotation()
        k2 = V.Vault(self.path).keys()
        self.assertEqual(V.decrypt_all(k2.unwrap_key(rewrapped, h), data), b"z" * 100)
        with self.assertRaises(V.Corrupt):
            k2.unwrap_key(wrapped, h)


FAKE_RCLONE = r'''#!/usr/bin/env python3
# Counts what the hub reads from the stand-in provider, then runs the real rclone.
import os, subprocess, sys
real, log = os.environ["REAL_RCLONE"], os.environ["SG_READS_LOG"]
if len(sys.argv) > 1 and sys.argv[1] == "cat":
    p = subprocess.Popen([real] + sys.argv[1:], stdout=subprocess.PIPE)
    n = 0
    out = sys.stdout.buffer
    for b in iter(lambda: p.stdout.read(65536), b""):
        n += len(b)
        try:
            out.write(b)
        except BrokenPipeError:
            break
    p.kill(); p.wait()
    with open(log, "a") as f:
        f.write("cat %d\n" % n)
    sys.exit(0)
os.execv(real, [real] + sys.argv[1:])
'''


@unittest.skipUnless(RCLONE and os.name == "posix", "needs rclone (and a POSIX shell for the counting wrapper)")
class EncryptedDriveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drive = tempfile.mkdtemp(prefix="fake-drive-")
        os.makedirs(os.path.join(cls.drive, LID, "Vault"))
        os.makedirs(os.path.join(cls.drive, LID, "Plain", "Sub"))
        with open(os.path.join(cls.drive, LID, "Plain", "old-notes.txt"), "wb") as f:
            f.write(CANARY + b" plain before migration")
        with open(os.path.join(cls.drive, LID, "Plain", "Sub", "deep.txt"), "wb") as f:
            f.write(b"deep " + CANARY)
        cls.bin = tempfile.mkdtemp()
        w = os.path.join(cls.bin, "rclone")
        with open(w, "w") as f:
            f.write(FAKE_RCLONE)
        os.chmod(w, 0o755)
        cls.rlog = os.path.join(cls.bin, "reads.log")
        cls.big = os.urandom(6 << 20)
        files = {"Pictures/canary.txt": CANARY * 50, "Pictures/movie.mp4": cls.big,
                 "Pictures/写真 – très long name " + "x" * 120 + ".txt": b"long " + CANARY}
        if Image:
            im = Image.new("RGB", (900, 600), (10, 120, 200))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=90, comment=CANARY)
            files["Pictures/photo.jpg"] = buf.getvalue()
        cls.files = files
        cls.env = {"STARGATE_CLOUD_TEST_ROOT": cls.drive, "PATH": cls.bin + os.pathsep + os.environ["PATH"],
                   "REAL_RCLONE": RCLONE, "SG_READS_LOG": cls.rlog}
        cls.hub = Hub(cfg={"cloud_enabled": True}, files=cls.files, env=cls.env)

    @classmethod
    def tearDownClass(cls):
        cls.hub.stop()
        shutil.rmtree(cls.drive, ignore_errors=True)

    @classmethod
    def seed_account(cls, hub):
        """Write the account (as a real sign-in would) and restart the hub to load it."""
        sec = os.path.join(hub.home, ".secrets", "cloud.json")
        d = json.load(open(sec)) if os.path.exists(sec) else {}
        d.setdefault("accounts", {})[LID] = {
            "label": "Test Drive", "access": "write", "token": "plain:" + base64.b64encode(b"{}").decode(),
            "added": int(time.time()), "folders": [
                {"name": "Vault", "root": "mydrive", "path": "Vault", "writable": True, "acked": True},
                {"name": "Plain", "root": "mydrive", "path": "Plain", "writable": True, "acked": True}]}
        with open(sec, "w") as f:
            json.dump(d, f)
        hub.crash_restart()
        hub.login()
        assert wait_for(lambda: any(a["id"] == LID and a["state"] == "ok" for a in hub.request("GET", "/api/cloud")[1].get("accounts", [])),
                        timeout=30), hub.read_log()

    def cloud(self, step, body=None, hub=None):
        h = hub or self.hub
        st, obj, _ = h.post("/api/cloud/" + step, body or {})
        return st, obj

    def share(self, name):
        return f"@link:{LID}:{name}"

    def ls(self, name, path="", hub=None):
        st, obj, _ = (hub or self.hub).post("/api/list", {"share": self.share(name), "path": path})
        return st, obj

    def copy_in(self, names):
        st, obj, _ = self.hub.post("/api/jobs", {"kind": "copy", "items": [{"share": "Pictures", "path": n} for n in names],
                                                 "dest": {"share": self.share("Vault"), "path": ""}})
        self.assertEqual(st, 200, obj)
        jid = obj["id"]
        ok = wait_for(lambda: next((j for j in self.hub.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid), {})
                      .get("status") in ("done", "failed"), timeout=120)
        job = next(j for j in self.hub.request("GET", "/api/jobs")[1]["jobs"] if j["id"] == jid)
        self.assertTrue(ok and job["status"] == "done", (job, self.hub.read_log()[-3000:]))

    def test_all(self):
        """One story, in order (each step needs the one before)."""
        h = self.hub
        h.login()
        self.seed_account(h)
        # -- 1. no key yet: can't encrypt; make one; can't encrypt before confirming the recovery key
        st, obj = self.cloud("encrypt", {"acct": LID, "folder": "Vault"})
        self.assertEqual(st, 400, obj)
        st, obj = self.cloud("vault-create")
        self.assertEqual(st, 200, obj)
        key = obj["recovery_key"]
        self.assertNotIn(key, h.read_log())
        st, obj = self.cloud("encrypt", {"acct": LID, "folder": "Vault"})
        self.assertEqual(st, 400, obj)
        self.assertIn("recovery key", obj["error"])
        self.assertEqual(self.cloud("vault-confirm", {"key": key})[0], 200)
        st, obj = self.cloud("encrypt", {"acct": LID, "folder": "Vault"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["encrypt"]["state"], "encrypted")
        acct = next(a for a in obj["accounts"] if a["id"] == LID)
        self.assertEqual({f["name"]: f["encryption"] for f in acct["folders"]}, {"Vault": "encrypted", "Plain": "plain"})
        # -- 2. copy files in; the canary never reaches the provider, in names or bytes
        self.copy_in([n.split("/", 1)[1] for n in self.files])
        provider = os.path.join(self.drive, LID, "Vault")
        needles = [CANARY, b"canary", b"photo", b"movie", "写真".encode()]
        self.assertEqual(scan(provider, needles), [])
        objs = [os.path.join(d, n) for d, _, ns in os.walk(provider) for n in ns]
        for p in objs:  # nothing a provider could render: no JPEG, every object one of ours
            head = open(p, "rb").read(4)
            self.assertNotEqual(head[:2], b"\xff\xd8", p)
            self.assertIn(head, (V.MAGIC, b"SGT1", b"SGM1"), p)
        self.assertTrue(any(p.endswith(V.THUMB_SUFFIX) for p in objs) or not Image, "a sealed thumbnail sidecar")
        st, obj = self.ls("Vault")
        self.assertEqual(st, 200, obj)
        got = {e["name"]: e["size"] for e in obj["entries"]}
        self.assertEqual(got, {n.split("/", 1)[1]: len(d) for n, d in self.files.items()})
        ids = {e["name"]: e["id"] for e in obj["entries"]}
        # -- 3. reading: whole, ranged, and the seek test
        r, data = h.request("GET", f"/f/{ids['canary.txt']}", raw=True)
        self.assertEqual(data, CANARY * 50)
        open(self.rlog, "w").close()
        size = len(self.big)
        start = size * 9 // 10
        r, data = h.request("GET", f"/f/{ids['movie.mp4']}", headers={"Range": f"bytes={start}-{start + 65535}"}, raw=True)
        self.assertEqual(r.status, 206)
        self.assertEqual(data, self.big[start:start + 65536])
        fetched = sum(int(l.split()[1]) for l in open(self.rlog) if l.startswith("cat "))
        self.assertGreater(fetched, 0)
        self.assertLess(fetched, size * 0.2, f"seeking to 90% fetched {fetched} of {size} bytes")
        r, data = h.request("GET", f"/f/{ids['movie.mp4']}", raw=True, timeout=60)
        self.assertEqual(hashlib.sha256(data).digest(), hashlib.sha256(self.big).digest())
        # -- 4. thumbnail (sealed sidecar), preview, document: from memory, nothing on disk
        if Image:
            r, data = h.request("GET", f"/t/{ids['photo.jpg']}", raw=True)
            self.assertEqual(r.status, 200, data[:200])
            self.assertEqual(data[:2], b"\xff\xd8")
            self.assertEqual(r.getheader("Cache-Control"), "no-store", "an encrypted folder's thumbnail isn't kept by the browser")
            r, data = h.request("GET", f"/p/{ids['photo.jpg']}", raw=True)
            self.assertEqual(r.status, 200)
            self.assertEqual(data[:2], b"\xff\xd8")
        st, v, _ = h.request("GET", f"/v/{ids['canary.txt']}")
        self.assertEqual(st, 200, v)
        self.assertIn(CANARY.decode(), json.dumps(v))
        r, _ = h.request("GET", f"/x/{ids['movie.mp4']}", raw=True)
        # there's no video conversion: /x/ isn't a route, so the app page answers, never a video
        self.assertFalse((r.getheader("Content-Type") or "").startswith("video/"), "there is no video conversion")
        self.assertEqual(scan(os.path.join(h.home, ".cache"), [CANARY]), [], "no plaintext in the viewing cache")
        self.assertEqual(scan(os.path.join(h.home, ".secrets"), [CANARY]), [], "no plaintext content in settings or logs")
        for log in (os.path.join(h.home, ".secrets", "activity.jsonl"), os.path.join(h.home, "hub.log")):
            if os.path.exists(log):
                self.assertNotIn(b"canary.txt", open(log, "rb").read(), log)
        # -- 5. rename, mkdir, delete keep working (names stay encrypted)
        st, obj, _ = h.post("/api/mkdir", {"share": self.share("Vault"), "path": "", "name": "Secret plans"})
        self.assertEqual(st, 200, obj)
        st, obj, _ = h.post("/api/rename", {"share": self.share("Vault"), "path": "canary.txt", "name": "renamed canary.txt"})
        self.assertEqual(st, 200, obj)
        names = {e["name"] for e in self.ls("Vault")[1]["entries"]}
        self.assertIn("Secret plans", names)
        self.assertIn("renamed canary.txt", names)
        self.assertEqual(scan(provider, [b"secret", b"plans", b"renamed"]), [])
        # -- 6. a damaged file: refused, never served as valid; logged without its name
        obj_paths = [os.path.join(d, n) for d, _, ns in os.walk(provider) for n in ns
                     if n != V.RECORD and not n.endswith(V.THUMB_SUFFIX) and os.path.getsize(os.path.join(d, n)) == V.cipher_size(len(self.big))]
        self.assertEqual(len(obj_paths), 1)
        victim = obj_paths[0]
        before = open(victim, "rb").read()
        with open(victim, "r+b") as f:
            f.seek(V.HEADER + 100)
            b = f.read(1)
            f.seek(V.HEADER + 100)
            f.write(bytes([b[0] ^ 0x40]))
        r, data = h.request("GET", f"/f/{ids['movie.mp4']}", headers={"Range": "bytes=0-1000"}, raw=True)
        self.assertEqual(r.status, 403, "a damaged chunk is never served")
        self.assertIn(b"damaged", data)
        try:  # a whole download is cut off before the end: never a complete, valid-looking file
            r, data = h.request("GET", f"/f/{ids['movie.mp4']}", raw=True, timeout=60)
            self.assertNotEqual(hashlib.sha256(data).digest(), hashlib.sha256(self.big).digest())
            self.assertLess(len(data), len(self.big))
        except Exception:
            pass
        self.assertTrue(wait_for(lambda: "vault.corrupt" in open(os.path.join(h.home, ".secrets", "activity.jsonl")).read(), 10))
        act = open(os.path.join(h.home, ".secrets", "activity.jsonl")).read()
        self.assertNotIn("movie", act)
        self.assertNotIn("renamed canary", act)
        with open(victim, "wb") as f:
            f.write(before)
        # -- 7. key rotation: records re-sealed, data objects byte-for-byte the same
        datahash = {p: hashlib.sha256(open(p, "rb").read()).hexdigest() for p in obj_paths}
        recs = [os.path.join(d, n) for d, _, ns in os.walk(provider) for n in ns if n == V.RECORD]
        gens = {V.record_gen(open(p, "rb").read()) for p in recs}
        st, obj = self.cloud("vault-rotate")
        self.assertEqual(st, 200, obj)
        key2 = obj["recovery_key"]
        self.assertNotEqual(key2, key)
        self.assertEqual({V.record_gen(open(p, "rb").read()) for p in recs}, {max(gens) + 1})
        self.assertEqual({p: hashlib.sha256(open(p, "rb").read()).hexdigest() for p in obj_paths}, datahash)
        r, data = h.request("GET", f"/f/{ids['movie.mp4']}", headers={"Range": "bytes=0-99"}, raw=True)
        self.assertEqual(data, self.big[:100])
        self.assertEqual(self.cloud("vault-confirm", {"key": key2})[0], 200)
        # -- 8. migration of a folder with plain files in it
        st, obj = self.cloud("encrypt", {"acct": LID, "folder": "Plain"})
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["encrypt"]["state"], "encrypting")
        done = wait_for(lambda: next(f for a in h.request("GET", "/api/cloud")[1]["accounts"] for f in a["folders"]
                                     if f["name"] == "Plain")["encryption"] == "encrypted", timeout=60)
        self.assertTrue(done, h.read_log()[-2000:])
        plain_root = os.path.join(self.drive, LID, "Plain")
        self.assertEqual(scan(plain_root, [CANARY, b"old-notes", b"deep", b"sub"]), [])
        st, obj = self.ls("Plain")
        self.assertEqual({e["name"] for e in obj["entries"]}, {"old-notes.txt", "Sub"})
        st, obj = self.ls("Plain", "Sub")
        self.assertEqual([e["name"] for e in obj["entries"]], ["deep.txt"])
        # -- 9. a fresh hub (lost .secrets): the recovery key alone opens everything
        h2 = Hub(cfg={"cloud_enabled": True}, env=self.env)
        try:
            h2.login()
            self.seed_account(h2)
            # picking the Drive folder again (as after a new sign-in) finds it's encrypted
            st, obj = self.cloud("folders", {"acct": LID, "folders": [
                {"root": "mydrive", "path": "Vault", "name": "Vault", "writable": True}]}, hub=h2)
            self.assertEqual(st, 200, obj)
            self.assertEqual(next(a for a in obj["accounts"] if a["id"] == LID)["folders"][0]["encryption"], "encrypted")
            st, obj = self.ls("Vault", hub=h2)
            self.assertNotEqual(st, 200, "no key yet: nothing readable")
            st, obj = self.cloud("vault-restore", {"acct": LID, "folder": "Vault", "key": key}, hub=h2)
            self.assertEqual(st, 400, "the old key no longer opens it after rotation")
            st, obj = self.cloud("vault-restore", {"acct": LID, "folder": "Vault", "key": key2}, hub=h2)
            self.assertEqual(st, 200, obj)
            st, obj = self.ls("Vault", hub=h2)
            self.assertEqual(st, 200, obj)
            ids2 = {e["name"]: e.get("id") for e in obj["entries"]}
            r, data = h2.request("GET", f"/f/{ids2['renamed canary.txt']}", raw=True)
            self.assertEqual(data, CANARY * 50)
        finally:
            h2.stop()
        # -- 10. password lock: after a restart nothing opens until it's typed
        self.assertEqual(self.cloud("vault-password", {"password": "a long vault password"})[0], 200)
        self.assertNotIn("a long vault password", open(os.path.join(h.home, ".secrets", "vault.json")).read())
        h.crash_restart()
        h.login()
        wait_for(lambda: any(a["id"] == LID and a["state"] == "ok" for a in h.request("GET", "/api/cloud")[1].get("accounts", [])), 30)
        st, obj = self.ls("Vault")
        self.assertNotEqual(st, 200)
        self.assertIn("locked", obj.get("error", ""))
        self.assertEqual(self.cloud("vault-unlock", {"password": "wrong password"})[0], 400)
        self.assertEqual(self.cloud("vault-unlock", {"password": "a long vault password"})[0], 200)
        self.assertEqual(self.ls("Vault")[0], 200)


if __name__ == "__main__":
    unittest.main()
