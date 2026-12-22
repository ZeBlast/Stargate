"""Hub backup and restore.

One encrypted file holds what makes the hub *this* hub: config.json and the
.secrets folder (the certificate authority and its key, paired devices and
their certificate records, linked computers, guest links, the vault's keys,
the thumbnail key, favourites and albums, wormholes and what they've already
copied, the Trash records, the flight log...). The search index goes in only
if the owner asks (it's big and rebuilt by itself). Shared folders' contents
are never in it.

What is left out on purpose, because it belongs to one PC or is rebuilt:
the server certificate (re-issued from the same CA for the new PC's address),
the launcher's one-time keys, logs, the file-fingerprint cache, a linked
computer's own link files, and Google sign-ins (cloud.json: on Windows they're
encrypted for this PC's Windows account, so they couldn't be read elsewhere;
sign in again after a restore, the vault's keys do come across).

File format (".sgb"):

    b"SGB1" | u32 header length | header (JSON, no names of anything) |
    segments: u32 length | AES-256-GCM(ciphertext of up to 1 MiB)

The key comes from the passphrase with Argon2id, the same parameters as the
vault's password lock (64 MiB, 3 passes, 4 lanes). Each segment's nonce is a
random 8-byte prefix plus its number, and its associated data binds the
header (by hash), its number and whether it's the last one, so segments
can't be reordered, dropped, cut off or moved to another file. A short check
value in the header tells a wrong passphrase apart from a damaged file.
There is no unencrypted export.

Restore is all or nothing: the whole file is decrypted and checked before a
single byte is written, then the new folder is put in place with renames,
and the previous state (if any) is first saved to a timestamped backup with
the same passphrase.
"""
import datetime
import hashlib
import hmac
import io
import json
import os
import secrets
import shutil
import sqlite3
import struct
import tempfile
import time
import zipfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

MAGIC = b"SGB1"
SEG = 1 << 20
ARGON = {"memory_kib": 64 * 1024, "iterations": 3, "lanes": 4}   # = stargate_vault.ARGON
MIN_PASSPHRASE = 10

# Never in a backup (see the module notes).
SKIP_NAMES = {"app-token", "control-token", "server.pem", "server-key.pem", "cloud.json", "link.json",
              "hub-ca.pem", "link-cert.pem", "link-key.pem", "moved.json", "hashes.db", "away-copied.json",
              "auto-backup.json"}  # the automatic backup's sealing key belongs to this PC (Windows-protected)
SKIP_SUFFIXES = (".log", "-shm", "-wal", "-journal", ".tmp", ".lock", ".part")
SKIP_PREFIXES = ("deps-", "hub-", "backup-out")
OPTIONAL = {"search.db"}


class BackupError(Exception):
    """Something the owner should be told, in plain words."""


class WrongPassphrase(BackupError):
    pass


class Damaged(BackupError):
    pass


def _key(passphrase, salt, p=ARGON):
    return Argon2id(salt=salt, length=32, iterations=p["iterations"], lanes=p["lanes"],
                    memory_cost=p["memory_kib"]).derive(passphrase.encode("utf-8"))


def _check_value(key):
    return hmac.new(key, b"stargate-backup passphrase check", hashlib.sha256).digest()[:16]


def _aad(header_hash, i, last):
    return MAGIC + header_hash + struct.pack(">QB", i, 1 if last else 0)


def _skip(rel):
    name = rel.rsplit("/", 1)[-1]
    if name in SKIP_NAMES or name.endswith(SKIP_SUFFIXES) or name.startswith(SKIP_PREFIXES):
        return True
    return rel.split("/", 1)[0] in ("backup-out", "restore-in")


def _is_sqlite(path):
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _sqlite_copy(src, dst):
    """A consistent copy of a database that may be in use (WAL included)."""
    a = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=10)
    b = sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()


def ca_fingerprint(pem_bytes):
    return hashlib.sha256(pem_bytes).hexdigest() if pem_bytes else None


def build_payload(data_dir, secrets_dir, include_index=False, version=""):
    """The plain ZIP (in a temporary file) and a summary of what's in it."""
    out = tempfile.SpooledTemporaryFile(max_size=64 << 20)
    counts = {"files": 0, "bytes": 0, "index": False}
    with tempfile.TemporaryDirectory(prefix="sgb-") as tmp, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        cfg_path = os.path.join(data_dir, "config.json")
        if not os.path.exists(cfg_path):
            raise BackupError("This computer has no settings to back up yet.")
        z.write(cfg_path, "config.json")
        ca = b""
        for root, dirs, files in os.walk(secrets_dir):
            dirs[:] = sorted(d for d in dirs if not _skip(os.path.relpath(os.path.join(root, d), secrets_dir).replace(os.sep, "/")))
            for f in sorted(files):
                full = os.path.join(root, f)
                rel = os.path.relpath(full, secrets_dir).replace(os.sep, "/")
                if _skip(rel) or os.path.islink(full):
                    continue
                if rel in OPTIONAL and not include_index:
                    continue
                src = full
                if _is_sqlite(full):
                    src = os.path.join(tmp, f"db{counts['files']}")
                    _sqlite_copy(full, src)
                z.write(src, "secrets/" + rel)
                counts["files"] += 1
                counts["bytes"] += os.path.getsize(src)
                if rel == "ca.pem":
                    with open(full, "rb") as fh:
                        ca = fh.read()
                if rel == "search.db":
                    counts["index"] = True
        if not ca:
            raise BackupError("This computer isn't a hub yet, so there's nothing to back up.")
        z.writestr("manifest.json", json.dumps({"format": 1, "app": version, "ca": ca_fingerprint(ca),
                                                "made": datetime.date.today().isoformat(), "index": counts["index"]}))
    out.seek(0)
    return out, counts


def seal_key(passphrase):
    """For automatic backups: the passphrase is typed once and only the key
    made from it (with its own salt) is kept, so the hub can write backups
    later without knowing the passphrase. Backups made with it open with the
    same passphrase as any other."""
    if len(passphrase or "") < MIN_PASSPHRASE:
        raise BackupError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters.")
    salt = secrets.token_bytes(16)
    return salt, _key(passphrase, salt)


def encrypt(plain, dst, passphrase, version="", sealed=None):
    """Encrypt the file object `plain` into the open binary file `dst`.
    sealed=(salt, key) from seal_key() instead of a passphrase."""
    prefix = secrets.token_bytes(8)  # a fresh nonce prefix for every file, also with a kept key
    if sealed:
        salt, key = sealed
        if len(salt) != 16 or len(key) != 32:
            raise BackupError("The automatic backup's key is damaged. Set it up again.")
    else:
        if len(passphrase or "") < MIN_PASSPHRASE:
            raise BackupError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters.")
        salt = secrets.token_bytes(16)
        key = _key(passphrase, salt)
    header = json.dumps({"v": 1, "kdf": "argon2id", "argon2id": ARGON, "salt": salt.hex(), "nonce": prefix.hex(),
                         "seg": SEG, "check": _check_value(key).hex(), "app": version}, sort_keys=True).encode()
    hh = hashlib.sha256(header).digest()
    gcm = AESGCM(key)
    dst.write(MAGIC + struct.pack(">I", len(header)) + header)
    i, chunk = 0, plain.read(SEG)
    while True:
        nxt = plain.read(SEG)
        last = not nxt
        ct = gcm.encrypt(prefix + struct.pack(">I", i), chunk, _aad(hh, i, last))
        dst.write(struct.pack(">I", len(ct)) + ct)
        if last:
            break
        i, chunk = i + 1, nxt


def decrypt(src, passphrase, out):
    """Decrypt the open binary file `src` into `out`. Raises WrongPassphrase
    or Damaged; `out` may then hold part of the data, so callers write it to
    a temporary place only."""
    if src.read(4) != MAGIC:
        raise Damaged("This isn't a Stargate backup file.")
    try:
        (n,) = struct.unpack(">I", src.read(4))
        if n > 4096:
            raise ValueError
        header_raw = src.read(n)
        h = json.loads(header_raw)
        p = h["argon2id"]
        if h.get("v") != 1 or not (8 * 1024 <= p["memory_kib"] <= 1024 * 1024 and 1 <= p["iterations"] <= 10 and 1 <= p["lanes"] <= 16):
            raise ValueError
        salt, prefix, check = bytes.fromhex(h["salt"]), bytes.fromhex(h["nonce"]), bytes.fromhex(h["check"])
    except (ValueError, KeyError, TypeError, struct.error):
        raise Damaged("The backup file is damaged (its header can't be read).") from None
    key = _key(passphrase or "", salt, p)
    if not hmac.compare_digest(_check_value(key), check):
        raise WrongPassphrase("That passphrase doesn't open this backup.")
    hh = hashlib.sha256(header_raw).digest()
    gcm = AESGCM(key)
    i = 0
    while True:
        raw = src.read(4)
        if len(raw) < 4:
            raise Damaged("The backup file is incomplete (it was cut short).")
        (m,) = struct.unpack(">I", raw)
        if m > SEG + 64:
            raise Damaged("The backup file is damaged.")
        ct = src.read(m)
        if len(ct) != m:
            raise Damaged("The backup file is incomplete (it was cut short).")
        nonce = prefix + struct.pack(">I", i)
        try:
            pt, last = gcm.decrypt(nonce, ct, _aad(hh, i, False)), False
        except InvalidTag:
            try:
                pt, last = gcm.decrypt(nonce, ct, _aad(hh, i, True)), True
            except InvalidTag:
                raise Damaged("The backup file has been changed or damaged, so it wasn't used.") from None
        out.write(pt)
        if last:
            if src.read(1):
                raise Damaged("The backup file has extra data after its end, so it wasn't used.")
            return h
        i += 1


def export(data_dir, secrets_dir, dst_path, passphrase, include_index=False, version="", sealed=None):
    """Write an encrypted backup to dst_path (atomically). Returns counts."""
    if not sealed and len(passphrase or "") < MIN_PASSPHRASE:
        raise BackupError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters.")
    plain, counts = build_payload(data_dir, secrets_dir, include_index, version)
    tmp = dst_path + ".part"
    try:
        with plain, open(tmp, "wb") as f:
            encrypt(plain, f, passphrase, version, sealed=sealed)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dst_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    counts["size"] = os.path.getsize(dst_path)
    return counts


def file_name(when=None):
    """A name that says nothing about the hub, its folders or its devices."""
    return f"stargate-backup-{(when or datetime.date.today()).isoformat()}.sgb"


class _Payload(zipfile.ZipFile):
    """The decrypted ZIP; closing it also drops the decrypted data."""

    def __init__(self, plain):
        super().__init__(plain)
        self._plain = plain

    def close(self):
        try:
            super().close()
        finally:
            self._plain.close()


def _open_payload(src_path, passphrase):
    """Decrypt and check a backup completely, in memory or a temporary file.
    Returns (ZipFile, manifest). Nothing is written anywhere else."""
    plain = tempfile.SpooledTemporaryFile(max_size=64 << 20)
    try:
        with open(src_path, "rb") as f:
            decrypt(f, passphrase, plain)
        plain.seek(0)
        z = _Payload(plain)
        names = z.namelist()
        for n in names:
            if n.startswith("/") or "\\" in n or ".." in n.split("/") or not (n in ("config.json", "manifest.json") or n.startswith("secrets/")):
                raise Damaged("The backup file holds something it shouldn't, so it wasn't used.")
        if z.testzip() is not None:
            raise Damaged("The backup file is damaged.")
        man = json.loads(z.read("manifest.json"))
        json.loads(z.read("config.json"))
        for need in ("secrets/ca.pem", "secrets/ca-key.pem", "secrets/state.json"):
            if need not in names:
                raise Damaged("The backup file is missing the hub's keys, so it can't be used.")
        if ca_fingerprint(z.read("secrets/ca.pem")) != man.get("ca"):
            raise Damaged("The backup file doesn't match itself, so it wasn't used.")
        return z, man
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        plain.close()
        if isinstance(e, BackupError):
            raise
        raise Damaged("The backup file is damaged.") from None
    except BaseException:
        plain.close()
        raise


def inspect(data_dir, secrets_dir, src_path, passphrase):
    """What a restore would do, without doing it."""
    z, man = _open_payload(src_path, passphrase)
    with z:
        cfg = json.loads(z.read("config.json"))
    return _plan(data_dir, secrets_dir, cfg, man)


def _current_identity(data_dir, secrets_dir):
    """"none" (a fresh install), "same" (this very hub), "other" (a different
    hub, or a computer linked to one)."""
    ca = os.path.join(secrets_dir, "ca.pem")
    if os.path.exists(ca):
        with open(ca, "rb") as f:
            return "same:" + ca_fingerprint(f.read())
    if os.path.exists(os.path.join(secrets_dir, "link.json")):
        return "other:link"
    return "none"


def _plan(data_dir, secrets_dir, cfg, man):
    cur = _current_identity(data_dir, secrets_dir)
    if cur == "none":
        identity = "none"
    elif cur == "same:" + str(man.get("ca")):
        identity = "same"
    else:
        identity = "other"
    shares = cfg.get("shares") or {}
    missing = sorted(n for n, p in shares.items() if not os.path.isdir(p))
    return {"identity": identity, "shares": len(shares), "missing": missing, "made": man.get("made"),
            "app": man.get("app"), "index": bool(man.get("index"))}


CONFIRM = "replace this hub"


def restore(data_dir, secrets_dir, src_path, passphrase, confirm="", version="", lock=None):
    """Put a backup in place. All or nothing.

    Over an existing, different identity (another hub, or a linked computer)
    `confirm` must be CONFIRM. Whatever was there is first saved, encrypted
    with the same passphrase, as stargate-replaced-<time>.sgb next to the
    settings. `lock` is the caller's function to lock .secrets down again
    (owner-only access) once it's in place. Returns the plan plus "saved"."""
    z, man = _open_payload(src_path, passphrase)
    with z:
        cfg = json.loads(z.read("config.json"))
        plan = _plan(data_dir, secrets_dir, cfg, man)
        if plan["identity"] == "other" and confirm.strip().lower() != CONFIRM:
            raise BackupError(f'This computer already has a different identity. To replace it, type "{CONFIRM}".')
        saved = None
        if plan["identity"] != "none":
            saved = os.path.join(data_dir, f"stargate-replaced-{time.strftime('%Y%m%d-%H%M%S')}.sgb")
            try:
                if os.path.exists(os.path.join(secrets_dir, "ca.pem")):
                    export(data_dir, secrets_dir, saved, passphrase, include_index=False, version=version)
                else:
                    _export_any(data_dir, secrets_dir, saved, passphrase, version)
            except (OSError, BackupError) as e:
                raise BackupError(f"Couldn't save what's here before replacing it ({e}), so nothing was changed.") from None
        stage = secrets_dir + ".restore-" + secrets.token_hex(4)
        old = secrets_dir + ".old-" + secrets.token_hex(4)
        os.makedirs(stage, mode=0o700)
        try:
            for n in z.namelist():
                if not n.startswith("secrets/") or n.endswith("/"):
                    continue
                dst = os.path.join(stage, *n[len("secrets/"):].split("/"))
                os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
                with z.open(n) as s, open(dst, "wb") as d:
                    shutil.copyfileobj(s, d)
                if os.name == "posix":
                    os.chmod(dst, 0o600)
            cfg["role"], cfg["mode"] = "hub", "hub"
            cfg_tmp = os.path.join(data_dir, "config.json.restore")
            with open(cfg_tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
    # Swap in: the old folder aside, the new one in, then the settings.
    moved = False
    try:
        if os.path.exists(secrets_dir):
            os.replace(secrets_dir, old)
            moved = True
        os.replace(stage, secrets_dir)
        os.replace(cfg_tmp, os.path.join(data_dir, "config.json"))
    except BaseException:
        if os.path.exists(stage) or not os.path.exists(secrets_dir):
            if moved and not os.path.exists(secrets_dir):
                os.replace(old, secrets_dir)
        shutil.rmtree(stage, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    if lock:
        lock()
    plan["saved"] = saved
    return plan


def _export_any(data_dir, secrets_dir, dst, passphrase, version):
    """Save a computer that isn't a hub (a linked computer) before it is
    replaced: everything in .secrets and its settings, as they are."""
    out = tempfile.SpooledTemporaryFile(max_size=64 << 20)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        cfg = os.path.join(data_dir, "config.json")
        if os.path.exists(cfg):
            z.write(cfg, "config.json")
        for root, dirs, files in os.walk(secrets_dir):
            if root == secrets_dir:
                dirs[:] = [d for d in dirs if d not in ("backup-out", "restore-in")]
            for f in files:
                full = os.path.join(root, f)
                if not os.path.islink(full):
                    z.write(full, "secrets/" + os.path.relpath(full, secrets_dir).replace(os.sep, "/"))
        z.writestr("manifest.json", json.dumps({"format": 1, "app": version, "ca": None, "kind": "replaced-computer"}))
    out.seek(0)
    tmp = dst + ".part"
    with out, open(tmp, "wb") as f:
        encrypt(out, f, passphrase, version)
    os.replace(tmp, dst)
