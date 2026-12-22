"""Client-side encryption for cloud folders.

Google Drive (or any rclone remote) only ever receives what this module
produces: ciphertext, encrypted names, encrypted folder records and
encrypted thumbnails. Everything is built from the `cryptography` package's
maintained primitives (AES-256-GCM, AES-SIV, HKDF-SHA256, Argon2id); nothing
here is a home-made cipher or KDF.

Why not rclone crypt: one data key per remote, derived from a password
with scrypt (this wants a random master key and a fresh key per file,
wrapped); changing that key means re-encrypting everything; its name encryption (EME) is unauthenticated; there are no
per-folder metadata records or thumbnail sidecars. See ARCHITECTURE.md.

Keys
  master key (MK)  32 random bytes, one per hub ("the vault"). Kept in
                   .secrets/vault.json (private to this account, like the CA
                   key), or, with a password lock, only wrapped under a key
                   that Argon2id derives from the password (64 MiB, 3 passes,
                   4 lanes). The password itself is never stored.
  wrap/meta keys   HKDF-SHA256(MK, "stargate-vault wrap|meta", generation):
                   wrap each file's key; seal each folder's record.
  name key (NK)    64 random bytes (AES-256-SIV), made once. Stored wrapped
                   under MK, locally and inside every encrypted folder's
                   root record, so a recovery key alone restores everything.
                   Rotation keeps it (renaming every object isn't rotation).
  file key (FK)    32 random bytes per file, wrapped under the wrap key and
                   kept in the folder's record (not in the object), so a
                   new master key re-wraps keys without touching file data.

A stored file ("data object")
  header  48 bytes: b"SGV1" | version | 3 zero bytes | chunk size (u32) |
          original size (u64) | base nonce (12) | file id (16)
  chunks  original data in CHUNK-byte pieces, each AES-256-GCM sealed:
          nonce = base nonce XOR chunk index (96-bit, big-endian),
          associated data = header | index (u64) | last-chunk flag (1 byte),
          so the header is authenticated with the first chunk (and every
          other), chunks can't be reordered, dropped or truncated, and
          chunk N starts at HEADER + N * (CHUNK + 16): random access
          without decrypting what comes before.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, AESSIV
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"SGV1"
VERSION = 1
CHUNK = 256 * 1024        # fixed chunk size: seeks fetch at most one extra 256 KiB
TAG = 16
HEADER = 48
ARGON = {"memory_kib": 64 * 1024, "iterations": 3, "lanes": 4}
RECORD = "_stargate.sgm"  # each encrypted folder's record (the name says nothing about its contents)
THUMB_SUFFIX = ".t"       # an encrypted thumbnail beside its file
MAX_NAME = 180            # longer encrypted names are shortened; the record keeps the real one


class Locked(Exception):
    """The vault has a password and it hasn't been typed since the hub started."""


class Corrupt(Exception):
    """Authentication failed: damaged, changed, or from another vault."""


def b64(b):
    return base64.b64encode(b).decode()


def unb64(s):
    return base64.b64decode(s.encode() if isinstance(s, str) else s)


def hkdf(key, info, n=32):
    return HKDF(algorithm=hashes.SHA256(), length=n, salt=None, info=info).derive(key)


# ---------------------------------------------------------------- recovery key

def recovery_encode(mk):
    """32 bytes -> "SGRK-XXXX-XXXX-...": base32 (no 0/1/8 confusion in
    Crockford's sense isn't needed: RFC 4648 has no 0, 1 or 8), with a
    4-byte checksum so a typo is caught before anything is tried."""
    raw = mk + hashlib.sha256(b"stargate-recovery|" + mk).digest()[:4]
    s = base64.b32encode(raw).decode().rstrip("=")
    return "SGRK-" + "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def recovery_decode(text):
    s = "".join(c for c in str(text or "").upper() if c.isalnum())
    if s.startswith("SGRK"):
        s = s[4:]
    try:
        raw = base64.b32decode(s + "=" * (-len(s) % 8))
    except (ValueError, base64.binascii.Error):
        raise ValueError("That isn't a recovery key") from None
    if len(raw) != 36 or not hmac.compare_digest(raw[32:], hashlib.sha256(b"stargate-recovery|" + raw[:32]).digest()[:4]):
        raise ValueError("That recovery key has a typo in it (its check digits don't match)")
    return raw[:32]


# ---------------------------------------------------------------- keys for one generation

class Keys:
    def __init__(self, mk, nk, gen):
        self.mk, self.nk, self.gen = mk, nk, int(gen)
        g = struct.pack(">I", self.gen)
        self.wrap = AESGCM(hkdf(mk, b"stargate-vault wrap|" + g))
        self.meta = AESGCM(hkdf(mk, b"stargate-vault meta|" + g))
        self.siv = AESSIV(nk)
        self.check = hmac.new(mk, b"stargate-vault check", hashlib.sha256).hexdigest()[:16]

    # -- names: deterministic and authenticated, so a folder can be found again
    def enc_name(self, name):
        ct = self.siv.encrypt(name.encode("utf-8"), [b"stargate-name-v1"])
        s = base64.b32encode(ct).decode().rstrip("=").lower()
        if len(s) > MAX_NAME:  # e.g. a 200-character name: the record keeps the full one
            s = "z" + base64.b32encode(hashlib.sha256(ct).digest()).decode().rstrip("=").lower()
        return s

    def dec_name(self, enc):
        if enc.startswith("z") and len(enc) == 53:
            return None  # a shortened one: only the folder record knows it
        try:
            ct = base64.b32decode(enc.upper() + "=" * (-len(enc) % 8))
            return self.siv.decrypt(ct, [b"stargate-name-v1"]).decode("utf-8")
        except (ValueError, InvalidTag, UnicodeError, base64.binascii.Error):
            return None

    # -- file keys
    def wrap_key(self, fk, header):
        n = secrets.token_bytes(12)
        return n + self.wrap.encrypt(n, fk, b"stargate-fk|" + header)

    def unwrap_key(self, wrapped, header):
        if len(wrapped) != 12 + 32 + TAG:
            raise Corrupt("bad wrapped key")
        try:
            return self.wrap.decrypt(wrapped[:12], wrapped[12:], b"stargate-fk|" + header)
        except InvalidTag:
            raise Corrupt("wrapped key") from None

    # -- folder records
    def seal_record(self, folder_id, rec):
        """A folder's record: "SGM1" | generation | folder id (16, random,
        in the clear) | nonce | AES-256-GCM(JSON), the first three bound in
        as associated data, so a record can't be moved to another folder."""
        body = json.dumps(rec, separators=(",", ":"), ensure_ascii=False).encode()
        n = secrets.token_bytes(12)
        head = b"SGM1" + struct.pack(">I", self.gen) + folder_id
        return head + n + self.meta.encrypt(n, body, b"stargate-rec|" + head)

    def open_record(self, blob, expect_id=None):
        """-> (folder id, record). Raises Corrupt on any mismatch."""
        if blob[:4] != b"SGM1" or len(blob) < 24 + 12 + TAG:
            raise Corrupt("not a folder record")
        if struct.unpack(">I", blob[4:8])[0] != self.gen:
            raise Corrupt("record from another key generation")
        head, fid = blob[:24], blob[8:24]
        if expect_id is not None and not hmac.compare_digest(fid, expect_id):
            raise Corrupt("record from another folder")
        try:
            rec = json.loads(self.meta.decrypt(blob[24:36], blob[36:], b"stargate-rec|" + head))
        except (InvalidTag, ValueError):
            raise Corrupt("folder record") from None
        return fid, rec


def record_gen(blob):
    return struct.unpack(">I", blob[4:8])[0] if blob[:4] == b"SGM1" and len(blob) >= 8 else None


# ---------------------------------------------------------------- the data format

def new_file(size):
    """A fresh key and header for a file of `size` bytes."""
    fk = secrets.token_bytes(32)
    header = MAGIC + bytes([VERSION, 0, 0, 0]) + struct.pack(">IQ", CHUNK, size) + secrets.token_bytes(12) + secrets.token_bytes(16)
    return fk, header


def parse_header(h):
    if len(h) < HEADER or h[:4] != MAGIC:
        raise Corrupt("not a Stargate encrypted file")
    if h[4] != VERSION or h[5:8] != b"\0\0\0":
        raise Corrupt("unknown format version")
    chunk, size = struct.unpack(">IQ", h[8:20])
    if chunk != CHUNK:
        raise Corrupt("unexpected chunk size")
    return {"chunk": chunk, "size": size, "nonce": h[20:32], "id": h[32:48]}


def chunks_of(size):
    return max(1, -(-size // CHUNK))


def cipher_size(size):
    return HEADER + size + chunks_of(size) * TAG


def _nonce(base, i):
    return (int.from_bytes(base, "big") ^ i).to_bytes(12, "big")


def _aad(header, i, last):
    return header[:HEADER] + struct.pack(">QB", i, 1 if last else 0)


def encrypt_stream(fk, header, read):
    """Yield the stored object, piece by piece: header, then sealed chunks.
    `read(n)` gives the original's bytes. Raises if the original turns out
    longer or shorter than the header says."""
    info = parse_header(header)
    size, n = info["size"], chunks_of(info["size"])
    gcm = AESGCM(fk)
    yield header
    done = 0
    for i in range(n):
        want = min(CHUNK, size - done)
        data = b""
        while len(data) < want:
            b = read(want - len(data))
            if not b:
                raise IOError("The file got shorter while it was being encrypted")
            data += b
        done += len(data)
        yield gcm.encrypt(_nonce(info["nonce"], i), data, _aad(header, i, i == n - 1))
    if read(1):
        raise IOError("The file got longer while it was being encrypted")


def encrypt_bytes(fk, header, data):
    import io
    return b"".join(encrypt_stream(fk, header, io.BytesIO(data).read))


def span(size, start, end):
    """Plaintext bytes start..end (inclusive) live in chunks a..b, which are
    stored at ciphertext offset `off` for `length` bytes."""
    a, b = start // CHUNK, min(end, max(size - 1, 0)) // CHUNK
    off = HEADER + a * (CHUNK + TAG)
    stop = HEADER + min((b + 1) * (CHUNK + TAG), size + chunks_of(size) * TAG)
    return a, b, off, stop - off


def decrypt_chunks(fk, header, blob, first):
    """Open consecutive sealed chunks starting at index `first`. Any failure
    raises Corrupt: nothing partial is ever returned."""
    info = parse_header(header)
    size, n = info["size"], chunks_of(info["size"])
    gcm = AESGCM(fk)
    out, pos, i = [], 0, first
    while pos < len(blob):
        plain = min(CHUNK, size - i * CHUNK) if i < n else -1
        if plain < 0:
            raise Corrupt("more data than the header says")
        piece = blob[pos:pos + plain + TAG]
        if len(piece) != plain + TAG:
            raise Corrupt("truncated")
        try:
            out.append(gcm.decrypt(_nonce(info["nonce"], i), piece, _aad(header, i, i == n - 1)))
        except InvalidTag:
            raise Corrupt(f"chunk {i}") from None
        pos += plain + TAG
        i += 1
    return b"".join(out)


def decrypt_all(fk, blob):
    header = blob[:HEADER]
    info = parse_header(header)
    if len(blob) != cipher_size(info["size"]):
        raise Corrupt("wrong length")
    return decrypt_chunks(fk, header, blob[HEADER:], 0)


def seal_thumb(fk, header, jpeg):
    """A thumbnail made on the hub before upload, sealed under the file's own key."""
    n = secrets.token_bytes(12)
    return b"SGT1" + n + AESGCM(fk).encrypt(n, jpeg, b"stargate-thumb|" + header[:HEADER])


def open_thumb(fk, header, blob):
    if blob[:4] != b"SGT1" or len(blob) < 4 + 12 + TAG:
        raise Corrupt("thumbnail")
    try:
        return AESGCM(fk).decrypt(blob[4:16], blob[16:], b"stargate-thumb|" + header[:HEADER])
    except InvalidTag:
        raise Corrupt("thumbnail") from None


# ---------------------------------------------------------------- the vault on this hub

class Vault:
    """.secrets/vault.json: the master key (or only its password-wrapped
    form), the name key wrapped under it, and whether the recovery key was
    confirmed. Nothing in it is ever logged or sent anywhere."""

    def __init__(self, path, write=None):
        self.path = path
        self.write = write
        self.data = self._load()
        self._mk = None      # unlocked master key, in memory only
        self._prev = None    # the previous generation's keys during a rotation
        if self.data.get("mk"):
            self._mk = unb64(self.data["mk"])

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        body = json.dumps(self.data, indent=1)
        if self.write:
            self.write(self.path, body)
            return
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    # -- state
    def exists(self):
        return bool(self.data.get("check"))

    def locked(self):
        return self.exists() and self._mk is None

    def confirmed(self):
        return bool(self.data.get("recovery_confirmed"))

    def has_password(self):
        return "mk_pw" in self.data

    def status(self):
        return {"exists": self.exists(), "locked": self.locked(), "confirmed": self.confirmed(),
                "password": self.has_password(), "generation": self.data.get("gen", 0),
                "rotating": bool(self.data.get("rotating")), "created": self.data.get("created"),
                "argon2id": {"memory_mib": ARGON["memory_kib"] // 1024, "iterations": ARGON["iterations"],
                             "lanes": ARGON["lanes"]} if self.has_password() else None}

    def keys(self, gen=None):
        if self._mk is None:
            raise Locked("The encryption key is locked. Type its password under Cloud accounts.")
        nk = Keys(self._mk, b"\0" * 64, self.data["gen"]).wrap.decrypt(
            unb64(self.data["nk"])[:12], unb64(self.data["nk"])[12:], b"stargate-nk")
        if gen is not None and int(gen) != int(self.data["gen"]):
            if self._prev and self._prev.gen == int(gen):
                return self._prev
            raise Corrupt("record from another key generation")
        return Keys(self._mk, nk, self.data["gen"])

    # -- making one
    def create(self):
        if self.exists():
            raise ValueError("There's already an encryption key on this hub")
        mk, nk = secrets.token_bytes(32), secrets.token_bytes(64)
        self._mk = mk
        k = Keys(mk, nk, 1)
        n = secrets.token_bytes(12)
        self.data = {"v": 1, "created": int(time.time()), "gen": 1, "mk": b64(mk), "check": k.check,
                     "nk": b64(n + k.wrap.encrypt(n, nk, b"stargate-nk")), "recovery_confirmed": False}
        self._save()
        return recovery_encode(mk)

    def recovery_key(self):
        """Shown again only while it hasn't been confirmed (and the vault is unlocked)."""
        if self._mk is None:
            raise Locked("locked")
        if self.confirmed():
            raise PermissionError("The recovery key was confirmed and isn't shown again. Make a new key to get a new one.")
        return recovery_encode(self._mk)

    def confirm(self, typed):
        mk = recovery_decode(typed)
        if self._mk is None or not hmac.compare_digest(mk, self._mk):
            raise ValueError("That isn't this hub's recovery key")
        self.data["recovery_confirmed"] = True
        self._save()

    def restore(self, typed, root_record_blob):
        """A fresh hub (or a lost .secrets): the recovery key opens an
        encrypted folder's root record, which carries the name key."""
        if self.exists():
            raise ValueError("There's already an encryption key on this hub")
        mk = recovery_decode(typed)
        gen = record_gen(root_record_blob)
        if gen is None:
            raise ValueError("That folder has no Stargate encryption record")
        probe = Keys(mk, b"\0" * 64, gen)
        try:
            _, rec = probe.open_record(root_record_blob)
        except Corrupt:
            raise ValueError("That recovery key doesn't open this folder") from None
        nk = unb64(rec["vault"]["nk"])
        self._mk = mk
        k = Keys(mk, nk, gen)
        n = secrets.token_bytes(12)
        self.data = {"v": 1, "created": int(time.time()), "gen": int(gen), "mk": b64(mk), "check": k.check,
                     "nk": b64(n + k.wrap.encrypt(n, nk, b"stargate-nk")), "recovery_confirmed": True, "restored": int(time.time())}
        self._save()
        return k

    # -- optional password
    @staticmethod
    def _kdf(password, salt, p):
        return Argon2id(salt=salt, length=32, iterations=p["iterations"], lanes=p["lanes"],
                        memory_cost=p["memory_kib"]).derive(password.encode("utf-8"))

    def set_password(self, password):
        if self._mk is None:
            raise Locked("locked")
        if password:
            if len(password) < 10:
                raise ValueError("Use at least 10 characters")
            salt, n = secrets.token_bytes(16), secrets.token_bytes(12)
            wk = self._kdf(password, salt, ARGON)
            self.data["mk_pw"] = {"salt": b64(salt), **ARGON, "nonce": b64(n),
                                  "ct": b64(AESGCM(wk).encrypt(n, self._mk, b"stargate-mk"))}
            self.data.pop("mk", None)
        else:
            self.data.pop("mk_pw", None)
            self.data["mk"] = b64(self._mk)
        self._save()

    def unlock(self, password):
        if not self.locked():
            return True
        p = self.data["mk_pw"]
        wk = self._kdf(password, unb64(p["salt"]), p)
        try:
            mk = AESGCM(wk).decrypt(unb64(p["nonce"]), unb64(p["ct"]), b"stargate-mk")
        except InvalidTag:
            return False
        if Keys(mk, b"\0" * 64, self.data["gen"]).check != self.data["check"]:
            return False
        self._mk = mk
        return True

    def lock(self):
        if self.has_password():
            self._mk = None
            self._prev = None

    # -- rotation: a new master key; file data is never re-encrypted
    def begin_rotation(self):
        """Returns (old keys, new keys). The new master key is saved at once
        (with the old one kept until every folder record is rewritten), and
        a new recovery key must be confirmed again."""
        if self.has_password():
            raise ValueError("Remove the password first, rotate, then set it again")
        if self.data.get("rotating"):
            raise ValueError("A key change is already under way")
        old = self.keys()
        mk = secrets.token_bytes(32)
        gen = int(self.data["gen"]) + 1
        new = Keys(mk, old.nk, gen)
        n = secrets.token_bytes(12)
        self.data["rotating"] = {"prev_gen": old.gen, "prev": b64(old.mk)}
        self.data.update(gen=gen, check=new.check, nk=b64(n + new.wrap.encrypt(n, old.nk, b"stargate-nk")),
                         recovery_confirmed=False)
        self._prev = old
        self._mk = mk
        self.data["mk"] = b64(mk)
        self._save()
        return old, new

    def finish_rotation(self):
        self.data.pop("rotating", None)
        self._prev = None
        self._save()
