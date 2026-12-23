#!/usr/bin/env python3
"""Stargate: a small LAN-only file hub for your PC.

Run:  python stargate.py            start the hub
      python stargate.py --pair     print a new pairing QR code / link
      python stargate.py --set-pin  change the PIN
      python stargate.py --devices  list paired devices
      python stargate.py --revoke ID|all
      python stargate.py --trust-ca trust the hub's certificate on this PC

Security model (see ARCHITECTURE.md):
  * HTTPS by default. The hub creates its own small certificate authority
    (like mkcert), limited by X.509 name constraints to private IPs and
    local names, and signs a server certificate with it.
  * Devices join by scanning a one-time pairing QR code, or with the PIN.
    Each device gets its own random login token, stored only as a hash, so
    any device can be revoked on its own.
  * The PIN is stored as a scrypt hash. Wrong tries are rate limited.
  * Only devices on your local network are answered.
"""
import argparse
import base64
import datetime
import gzip
import hashlib
import hmac
import http.server
import io
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import stat
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys

# The VM runs this with `python3 -I`, which keeps PYTHONPATH,
# the user's site-packages and the current folder out of the import path, but
# also leaves out this script's own folder, so Stargate's own modules wouldn't
# import. Put back exactly that one folder (root-owned on the VM), first.
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import stargate_proc  # every child program starts without a console window
import threading
import time
import urllib.parse

from stargate_link import LinkAgent, LinkBroker, LinkError, LinkOffline
import stargate_search
import stargate_smart
import stargate_ocr
import stargate_clip
import stargate_view
import stargate_cloud
import stargate_proton
import stargate_storage as storage
import stargate_secure
import stargate_activity
import stargate_trash
import stargate_versions
import stargate_places
import stargate_zip
import stargate_collections
import stargate_rotate
import stargate_scrub
import stargate_volumes
import stargate_pipelines
import stargate_resources
import stargate_cache
import stargate_vault
import stargate_overlay as overlay
import stargate_remote
import stargate_local
import stargate_control
import stargate_queue
import stargate_health
import stargate_autobackup
import stargate_power
import stargate_guests  # guest and drop links: records and the /g/ routes
from stargate_guests import (DROP_MAX_FILES, DROP_SIZES, GUEST_CHOICES, MAX_GUESTS, drop_held, drop_hold_dir,
                             drop_public, drop_release, guest_allows, guest_claim, guest_expiry, guest_keep, guest_ok,
                             guest_spent, guest_target, guest_update, guests_all, guests_live, revoke_guest)  # noqa: F401
import stargate_live
import stargate_incoming
from stargate_opening import OPENING, Tracked
from stargate_storage import NoSpace
from stargate_jobs import (POLICIES, Cancelled, Damaged, HashCache, Jobs, copy_stream, place_file,
                           sha256_file, temp_name, write_durable, durable_replace)
import queue

# The hub, the desktop app on every computer and the Android app check
# each other's version when they pair and connect, and warn when the major
# number differs (14.x and 13.x may not understand each other).
VERSION = "17.30"


def version_mismatch(theirs, ours=VERSION):
    """A warning to show, or None when the two versions work together."""
    t = str(theirs or "").split(".")[0]
    if not t:
        return "The other side is an older Stargate (before 14) that doesn't say its version. Update it."
    if t != ours.split(".")[0]:
        return f"This is Stargate {ours}, the other side runs {theirs}. Update both to the same version."
    return None


APP_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_DIR, "static")
# Where settings, keys and caches live: next to the program, unless
# STARGATE_HOME says otherwise (the tests use this to run a throwaway hub).
DATA_DIR = os.path.abspath(os.environ.get("STARGATE_HOME") or APP_DIR)
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
SECRETS_DIR = os.path.join(DATA_DIR, ".secrets")
STATE_PATH = os.path.join(SECRETS_DIR, "state.json")
CA_CERT = os.path.join(SECRETS_DIR, "ca.pem")
CA_KEY = os.path.join(SECRETS_DIR, "ca-key.pem")
SRV_CERT = os.path.join(SECRETS_DIR, "server.pem")
SRV_KEY = os.path.join(SECRETS_DIR, "server-key.pem")
# Everything viewing leaves behind lives in this one folder
# (stargate_cache): thumbs/ (encrypted, kept) and view/ (removed on close).
CACHE_ROOT = os.path.join(DATA_DIR, ".cache")
COOKIE = "stargate_session"
CHUNK = 1024 * 1024
PAIR_TTL = 10 * 60
PHONE_PAIR_TTL = 5 * 60     # a pairing QR code for a phone or tablet: shown on request, good for 5 minutes
# Sessions: a device's sign-in ends after 30 days unused, and
# after 180 days at most; signing in again with the PIN keeps the same device.
SESSION_IDLE = 30 * 86400
SESSION_MAX = 180 * 86400
# Owner-only actions (pairing, removing devices, linking computers, drive
# passwords, releasing held files, Google sign-in...) need the PIN typed again
# on that device within the last 5 minutes ("step-up").
STEPUP_TTL = 5 * 60

RAW_EXT = {"." + e for e in stargate_view.RAW_EXT}       # camera RAW: shown via the JPEG inside
HEIF_EXT = {".heic", ".heif"} if stargate_view.HAVE_HEIF else set()  # iPhone photos, with pillow-heif
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".heic", ".heif", ".svg"} | RAW_EXT
VIDEO_EXT = {".mp4", ".mov", ".webm", ".m4v", ".mkv"}
THUMBABLE = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"} | RAW_EXT | HEIF_EXT
PREVIEWABLE = {".jpg", ".jpeg", ".png", ".webp", ".bmp"} | RAW_EXT | HEIF_EXT  # not GIF: it would stop animating
# Shown inside the browser. Everything else is sent as a download, so a file
# someone uploaded can never run as a web page on the hub's own address.
INLINE_TYPES = re.compile(r"^(image/(?!svg)|video/|audio/|application/pdf$|text/plain$)")

try:
    from PIL import ExifTags, Image, ImageOps  # type: ignore
    Image.MAX_IMAGE_PIXELS = 200_000_000
    HAVE_PIL = True
except Exception:
    HAVE_PIL = False

try:
    from send2trash import send2trash  # type: ignore
    HAVE_TRASH = True
except Exception:
    HAVE_TRASH = False

try:
    import cryptography  # noqa: F401  # type: ignore
    import stargate_mtls
    HAVE_CRYPTO = True
except Exception:
    stargate_mtls = None
    HAVE_CRYPTO = False

mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/avif", ".avif")
mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("image/heif", ".heif")
mimetypes.add_type("text/javascript", ".mjs")          # pdf.js
mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("application/octet-stream", ".bcmap")
mimetypes.add_type("application/octet-stream", ".pfb")
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("audio/flac", ".flac")
mimetypes.add_type("audio/ogg", ".opus")
mimetypes.add_type("audio/ogg", ".oga")
mimetypes.add_type("audio/aac", ".aac")

HOSTNAME = socket.gethostname()


# ================================================================ config

def default_config():
    home = os.path.expanduser("~")
    # A new hub shares only its own upload folder. You choose
    # anything else (Pictures, Documents...) yourself, in the app or config.json.
    shares = {"Phone uploads": os.path.join(home, "Stargate Uploads")}
    return {
        "name": HOSTNAME,
        "port": 8765,
        "shares": shares,
        "upload_share": "Phone uploads",
        "transfers_dir": os.path.join(home, "Stargate Transfers"),
        "allow_delete": False,
        "lan_only": True,
        "https": True,
        "peers": [],
        # Privacy switches (see ARCHITECTURE.md). All off/strict by default.
        "bind": "0.0.0.0",
        "strip_metadata": True,
        "allow_vpn": False,
        "use_hostname": False,
        "allow_insecure_http": False,
        # Network-drive mode (see docs/guide.md): laptops can map the hub as a drive.
        # Off until you turn it on: it's a second listening service.
        "network_drive": False,
        "drive_port": 8766,
        # Mutual TLS (see docs/guide.md, "Device certificates"): every phone, browser
        # and linked computer needs its own certificate from this hub to
        # connect at all. drive_client_cert applies the same to the network drive.
        "client_certs": True,
        "drive_client_cert": True,
        # Landing zone (see ARCHITECTURE.md): files arriving from other devices
        # are virus-scanned here before they reach their folder.
        "landing_dir": os.path.join(home, "Stargate Landing"),
        "scanner": "auto",
        "require_scan": True,
        # Integrity: every copy is read back from disk and checked against
        # the original's SHA-256 before it's put in place.
        "verify_copies": True,
        # On a linked computer: shared folders the hub may add files to.
        "writable": [],
        # Search: names, folders, dates and photo dates are
        # always indexed. The words INSIDE documents are copied into the
        # search index (.secrets/search.db) only if you turn this on.
        "index_contents": False,
        # The photo viewer's 2048 px copies are kept (encrypted, in
        # .cache/medium) and made ahead of time, so photos open at once. About
        # 15% on top of the originals; the Storage page shows it and clears it.
        # Off: made while viewing and deleted when the viewer closes.
        "keep_medium": True,
        # Shared clipboard (see docs/guide.md): kept in the hub's memory only, for
        # this many hours. "clipboard_sync" turns on automatic syncing in the
        # Stargate app on THIS computer (off until you choose it).
        "clipboard": True,
        "clipboard_hours": 24,
        "clipboard_sync": False,
        # ...and for documents on linked computers, this too.
        "index_linked_contents": False,
        # Hub folders that devices (and the network drive) may only read.
        "readonly_shares": [],
        # Away mode (see docs/guide.md): copy what a phone left on a linked laptop
        # while the hub was off into the hub's upload folder when it's back.
        "away_copy_back": True,
        # Storage (see docs/guide.md): every copy, move, upload and offload leaves at
        # least this much free on the drive, and folders can have size limits.
        "min_free_mb": 1024,
        "limits": [],
        # Offloading (see docs/guide.md): rules that move files off a computer, and
        # what happens to originals after a verified move, per computer:
        # "trash" (Recycle Bin, the default) or "delete".
        "offload_rules": [],
        "originals": {},
        # Keep awake (see docs/guide.md): while transfers, wormholes or an automatic
        # backup are running or waiting for tonight, ask the PC not to go to sleep by
        # itself. Off until you turn it on under This computer.
        "keep_awake": False,
        # Versions (see docs/guide.md): a file replaced or saved over on the hub is
        # kept as an older version for versions_days, at most versions_per_file
        # per file. The guard pauses a device whose network drive saves over or
        # deletes guard_files files in guard_minutes.
        # Places (see docs/guide.md): where each photo was taken, named on the hub
        # from Stargate's own list of towns. Off until you turn it on.
        "places": False,
        # Text in photos and scans (see docs/guide.md): search finds the words in
        # photos and screenshots, read on this PC. Off until you turn it on.
        "ocr": False,
        "versions": True,
        "versions_days": stargate_versions.DEFAULT_DAYS,
        "versions_per_file": stargate_versions.DEFAULT_PER_FILE,
        "guard": True,
        "guard_files": stargate_versions.GUARD_FILES,
        "guard_minutes": stargate_versions.GUARD_MINUTES,
    }


def write_json(path, data, private=False):
    """Settings, state and job files: flushed to disk, then renamed into
    place durably, so a power cut leaves the old or the new
    version, never half of one."""
    write_durable(path, json.dumps(data, indent=2), 0o600 if private else None)


def ensure_secrets_dir():
    os.makedirs(SECRETS_DIR, exist_ok=True)
    if os.name == "posix":
        os.chmod(SECRETS_DIR, 0o700)


def check_secrets_private():
    """.secrets is readable only by this account (Windows ACL or
    POSIX 0700). Prints a warning, and the app shows it, if that can't be
    applied and verified."""
    warn = stargate_secure.lock_secrets(SECRETS_DIR)
    if CFG is not None:
        CFG["_secrets_warning"] = warn
    if warn:
        print(f"  ! Couldn't make {SECRETS_DIR} private to your account ({warn}).")
        print("    Other accounts on this computer may be able to read the hub's keys. See docs/guide.md, \"Keys on disk\".")
    return warn


def load_config():
    os.makedirs(DATA_DIR, exist_ok=True)
    created = not os.path.exists(CONFIG_PATH)
    cfg = default_config()
    if not created:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            user = json.load(f)
        changed = any(k not in user for k in cfg)
        cfg.update(user)
        created = changed
    # Old versions kept these in config.json. They live in .secrets now.
    for legacy in ("secret",):
        if legacy in cfg:
            cfg.pop(legacy)
            created = True
    if created:
        write_json(CONFIG_PATH, {k: v for k, v in cfg.items() if not k.startswith("_")})
    cfg["_shares"] = compute_shares(cfg)
    # Hub folders nobody may change, from the app or over the network drive.
    cfg["_readonly"] = readonly_of(cfg)
    return cfg, created


def compute_shares(cfg):
    shares = {}
    for name, path in (cfg.get("shares") or {}).items():
        path = os.path.abspath(os.path.expanduser(path))
        if name == cfg.get("upload_share"):
            try:
                os.makedirs(path, exist_ok=True)
            except OSError:
                pass  # e.g. a restored hub whose upload folder was on a drive this PC hasn't got: shown as missing
        if os.path.isdir(path):
            shares[name] = path
        else:
            print(f"  ! Skipping share '{name}': folder not found ({path})")
    # Approved external drives plugged into this computer are folders too.
    names, ro, rw = {}, set(), []
    for name, path, vid, readonly in local_drive_shares(cfg, set(shares)):
        shares[name] = path
        names[name] = vid
        (ro.add(name) if readonly else rw.append(name))
    cfg["_drive_shares"], cfg["_drive_ro"], cfg["_drive_rw"] = names, ro, rw
    return shares


# ================================================================ state (PIN, devices, pairing)

def hash_pin(pin, salt=None):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pin.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"


def verify_pin(pin, stored):
    try:
        _, n, r, p, salt, good = stored.split("$")
        h = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(h.hex(), good)
    except (ValueError, AttributeError):
        return False


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


# Per-device roles. The certificate says which device it is; the role
# says what it may do. "view": browse, view, save, share and download as ZIP.
ROLES = ("full", "view")


def _pair_exp(v):
    return v.get("exp", 0) if isinstance(v, dict) else v


class StepUp:
    """Which devices typed their PIN in the last few minutes.
    Kept in memory: restarting the hub asks again."""

    def __init__(self, ttl=STEPUP_TTL):
        self.ttl = ttl
        self.until = {}
        self.lock = threading.Lock()

    def grant(self, dev_id):
        with self.lock:
            self.until[dev_id] = time.time() + self.ttl

    def ok(self, dev_id):
        with self.lock:
            return self.until.get(dev_id, 0) > time.time()

    def left(self, dev_id):
        with self.lock:
            return max(0, int(self.until.get(dev_id, 0) - time.time()))

    def drop(self, dev_id):
        with self.lock:
            self.until.pop(dev_id, None)


STEPUP = StepUp()


class State:
    """Small JSON store in .secrets/state.json. Re-read when the file changes,
    so CLI commands (--revoke, --pair, --set-pin) apply to a running hub."""

    def __init__(self):
        self.lock = threading.RLock()
        self.mtime = None
        self.data = {}
        self.reload(force=True)

    @staticmethod
    def _stamp():
        """What tells a change: the time alone misses a second write within
        the file system's clock tick (a CLI command just after the hub saved),
        so its size and file number count too (a save swaps in a new file)."""
        try:
            st = os.stat(STATE_PATH)
        except FileNotFoundError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def reload(self, force=False):
        with self.lock:
            m = self._stamp()
            if not force and m == self.mtime:
                return
            if m is None:
                self.data = {"pin_hash": None, "devices": {}, "pairing": {}}
            else:
                try:
                    with open(STATE_PATH, encoding="utf-8") as f:
                        self.data = json.load(f)
                except (ValueError, PermissionError):
                    # Caught half-written by another program (a CLI command, or
                    # on Windows a reader holding it): keep what we have and
                    # read it again next time. At start there's nothing to keep.
                    if force:
                        raise
                    return
            self.data.setdefault("devices", {})
            self.data.setdefault("pairing", {})
            for dev in self.data["devices"].values():
                # Browser names were once saved with a garbled middle dot
                if isinstance(dev, dict) and "\u00c2\u00b7" in str(dev.get("name", "")):
                    dev["name"] = dev["name"].replace("\u00c2\u00b7", "\u00b7")
            self.mtime = m

    def save(self):
        with self.lock:
            ensure_secrets_dir()
            write_json(STATE_PATH, self.data, private=True)
            self.mtime = self._stamp()

    # PIN ---------------------------------------------------------------
    def set_pin(self, pin):
        with self.lock:
            self.reload()
            self.data["pin_hash"] = hash_pin(pin)
            self.save()

    def check_pin(self, pin):
        self.reload()
        stored = self.data.get("pin_hash")
        return bool(stored) and verify_pin(pin, stored)

    # pairing -----------------------------------------------------------
    def new_pairing(self, need_pin=False, role="full", host=None, ttl=None):
        """A one-time pairing code. need_pin: redeeming it also takes the PIN
        (codes a linked computer asks for, so a link alone can't add a device).
        role: what the device paired with it may do: "full" or "view"."""
        tok = secrets.token_urlsafe(24)
        with self.lock:
            self.reload()
            now = time.time()
            self.data["pairing"] = {h: v for h, v in self.data["pairing"].items() if _pair_exp(v) > now}
            v = {"exp": now + (ttl or PAIR_TTL), "role": role if role in ROLES else "full"}
            if need_pin:
                v["pin"] = True
            if host:
                v["host"] = host  # "hub" or "link:<id>": which computer the browser is on
            self.data["pairing"][sha(tok)] = v
            self.save()
        return tok

    def pairing_needs_pin(self, tok):
        self.reload()
        v = self.data["pairing"].get(sha(tok or ""))
        return isinstance(v, dict) and bool(v.get("pin"))

    def redeem_pairing(self, tok, full=False):
        """Use a pairing code once. Returns the role it gives ("full" or
        "view"), or None if it's unknown, used or expired. full=True: the
        whole record ({"role", "host"...})."""
        with self.lock:
            self.reload()
            v = self.data["pairing"].pop(sha(tok or ""), None)
            if v is None:
                return None
            self.save()
            if _pair_exp(v) <= time.time():
                return None
            v = v if isinstance(v, dict) else {}
            role = v.get("role") or "full"
            return {**v, "role": role} if full else role

    def find_device(self, host, name, role="full"):
        """A device already signed in from this same browser on this
        same computer (the hub itself, or one linked computer), with the
        same role: signing in with the PIN never lands on a View-only
        device that happens to share the browser's name."""
        if not host:
            return None
        self.reload()
        best = None
        for k, d in self.data["devices"].items():
            if d.get("host") == host and d.get("name") == name[:60] and (d.get("role") if d.get("role") in ROLES else "full") == role:
                if best is None or d.get("last_seen", 0) > self.data["devices"][best].get("last_seen", 0):
                    best = k
        return best

    def pairing_open(self):
        """Is any unused pairing code still valid?"""
        self.reload()
        now = time.time()
        return any(_pair_exp(v) > now for v in self.data["pairing"].values())

    # devices -----------------------------------------------------------
    def add_device(self, name, ip, **extra):
        dev_id = secrets.token_hex(4)
        tok = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.lock:
            self.reload()
            self.data["devices"][dev_id] = {
                "name": name[:60], "token_hash": sha(tok),
                "created": now, "last_seen": now, "tok_at": now, "ip": ip, **extra,
            }
            self.save()
        return f"{dev_id}.{tok}"

    def renew_device(self, dev_id, ip, keep_other=False):
        """A new sign-in token for a device that already exists (signing in
        again after its session ended). Returns the cookie value, or None.
        keep_other: another browser window on the same computer is
        reusing this device, so the window that's already signed in stays
        signed in (up to 6 extra sign-ins; they end with the device's)."""
        tok = secrets.token_urlsafe(32)
        now = int(time.time())
        with self.lock:
            self.reload(force=True)
            dev = self.data["devices"].get(dev_id)
            if not dev:
                return None
            if keep_other and dev.get("tok_at") and now - dev.get("tok_at", 0) <= SESSION_MAX:
                dev["alt_hashes"] = ([dev["token_hash"]] + (dev.get("alt_hashes") or []))[:6]
            else:
                dev.pop("alt_hashes", None)
            dev.update(token_hash=sha(tok), tok_at=now, last_seen=now, ip=ip)
            self.save()
        return f"{dev_id}.{tok}"

    def match_cookie(self, cookie):
        """The device a cookie belongs to, even if its session has ended."""
        if not cookie or "." not in cookie:
            return None
        dev_id, tok = cookie.split(".", 1)
        self.reload()
        dev = self.data["devices"].get(dev_id)
        if not dev:
            return None
        h = sha(tok)
        if hmac.compare_digest(dev["token_hash"], h) or any(hmac.compare_digest(a, h) for a in dev.get("alt_hashes") or []):
            return dev_id
        return None

    @staticmethod
    def session_live(dev, now=None):
        now = now or time.time()
        if now - dev.get("last_seen", 0) > SESSION_IDLE:
            return False
        return now - dev.get("tok_at", now) <= SESSION_MAX

    def check_session(self, cookie, ip):
        dev_id = self.match_cookie(cookie)
        if not dev_id:
            return None
        with self.lock:
            dev = self.data["devices"].get(dev_id)
            if not dev:
                return None
            now = int(time.time())
            if "tok_at" not in dev:  # signed in before sessions had a lifetime: it starts now
                dev["tok_at"] = now
                self.save()
            if not self.session_live(dev, now):
                return None
            if now - dev.get("last_seen", 0) > 300 or dev.get("ip") != ip:
                dev["last_seen"], dev["ip"] = now, ip
                self.save()
            return dev_id

    def set_enroll(self, dev_id, ip):
        """Just paired or signed in with the PIN: this device may get its
        certificate in the next 15 minutes, and connect without one from
        this address meanwhile."""
        with self.lock:
            self.reload(force=True)
            dev = self.data["devices"].get(dev_id)
            if dev:
                dev["enroll_until"], dev["ip"] = int(time.time() + stargate_mtls.ENROLL_GRACE), ip
                self.save()

    def add_cert(self, kind, owner, rec):
        """Remember a certificate's fingerprint for a device or linked
        computer. The older ones stay valid until the new one is first used."""
        with self.lock:
            self.reload(force=True)
            box = self.data["devices"] if kind == "device" else self.data.setdefault("links", {})
            item = box.get(owner)
            if item is None:
                return False
            item["certs"] = [c for c in (item.get("certs") or []) if c.get("exp", 0) > time.time()][-2:] + [rec]
            self.save()
            return True

    def cert_owner(self, fp):
        """("device", id) or ("link", id) for a certificate this hub issued
        and nobody has revoked; None otherwise."""
        if not fp:
            return None
        self.reload()
        now = time.time()
        for kind, box in (("device", self.data["devices"]), ("link", self.data.get("links") or {})):
            for oid, item in box.items():
                for c in item.get("certs") or ():
                    if c.get("fp") == fp and c.get("exp", 0) > now:
                        return kind, oid
        return None

    def cert_used(self, kind, oid, fp):
        """A certificate was used: note when, and once the newest one is in
        use, drop the older ones (a lost or replaced certificate stops working)."""
        with self.lock:
            self.reload()  # a --revoke from another window must not be written away
            box = self.data["devices"] if kind == "device" else (self.data.get("links") or {})
            item = box.get(oid)
            if not item:
                return
            certs = item.get("certs") or []
            now = int(time.time())
            changed = False
            if certs and certs[-1].get("fp") == fp and len(certs) > 1:
                item["certs"] = certs[-1:]
                changed = True
            if item.get("enroll_until") and certs and certs[-1].get("fp") == fp:
                item.pop("enroll_until", None)
                changed = True
            if now - item.get("cert_seen", 0) > 300:
                item["cert_seen"] = now
                changed = True
            if changed:
                self.save()

    def cert_fps(self, kind, oid):
        self.reload()
        box = self.data["devices"] if kind == "device" else (self.data.get("links") or {})
        return [c.get("fp") for c in (box.get(oid) or {}).get("certs") or []]

    def sign_out(self, dev_id):
        """Log out but keep the device and its certificate: signing in again
        with the PIN on it brings back the same device."""
        with self.lock:
            self.reload(force=True)
            dev = self.data["devices"].get(dev_id)
            if dev:
                dev["token_hash"], dev["tok_at"] = sha(secrets.token_urlsafe(32)), 0
                dev.pop("alt_hashes", None)
                self.save()

    def revoke(self, dev_id):
        with self.lock:
            self.reload()
            if dev_id == "all":
                n = len(self.data["devices"])
                self.data["devices"] = {}
            else:
                n = 1 if self.data["devices"].pop(dev_id, None) else 0
            self.save()
            return n

    def devices(self):
        self.reload()
        return self.data["devices"]

    def role(self, dev_id):
        """"full" or "view". Devices paired before roles existed are full."""
        d = self.devices().get(dev_id) or {}
        return d.get("role") if d.get("role") in ROLES else "full"

    def set_device(self, dev_id, **fields):
        with self.lock:
            self.reload(force=True)
            dev = self.data["devices"].get(dev_id)
            if not dev:
                return False
            dev.update(fields)
            self.save()
            return True


# ================================================================ certificates (local CA)

# 100.64.0.0/10 is where Tailscale (and other mesh VPNs) put devices.
PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
                "fc00::/7", "fe80::/10", "::1/128"]


def local_names():
    """Names the hub answers to. The PC's own name is left out unless
    use_hostname is on, so it never appears in the certificate that any
    device on the network can see."""
    names = {"localhost"}
    if CFG and CFG.get("use_hostname"):
        h = HOSTNAME.lower()
        names.add(h)
        if "." not in h:
            names.add(h + ".local")
    return sorted(names)


def lan_ips():
    # Asks the operating system which local address it would use to reach
    # each private range. A UDP "connect" only looks at the routing table:
    # no packet is sent and no DNS lookup is made.
    ips = set()
    for target in ("10.255.255.255", "172.31.255.255", "192.168.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 9))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    # Home routers use 192.168.x.x (or 10.x.x.x); 172.16-31.x.x is
    # usually a virtual adapter (WSL, Hyper-V, Docker, VirtualBox) that other
    # devices can't reach, so it goes last. The first address is the one put
    # in links and QR codes made on the hub PC itself.
    rank = lambda ip: (0 if ip.startswith("192.168.") else 1 if ip.startswith("10.") else 2, ip)  # noqa: E731
    good = sorted((ip for ip in ips if not ip.startswith("127.") and is_lan(ip)), key=rank)
    return good or ["127.0.0.1"]


def ensure_certs():
    """Create the hub's own CA once, and (re)issue the server certificate when
    it is missing, close to expiry, or the PC's IP address changed. The phone
    only has to trust the CA once; new server certificates are trusted
    automatically."""
    import datetime
    from cryptography import x509  # type: ignore
    from cryptography.hazmat.primitives import hashes, serialization  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import ec  # type: ignore
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # type: ignore

    ensure_secrets_dir()
    now = datetime.datetime.now(datetime.timezone.utc)

    def write_key(path, key):
        with open(path, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        if os.name == "posix":
            os.chmod(path, 0o600)

    if not (os.path.exists(CA_CERT) and os.path.exists(CA_KEY)):
        print("  Creating this hub's certificate authority (one time)...")
        ca_key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Stargate (home network)"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"Stargate local CA {secrets.token_hex(3)}"),
        ])
        constraints = x509.NameConstraints(
            permitted_subtrees=[x509.DNSName(n) for n in ("localhost", "local")]
            + [x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVATE_NETS],
            excluded_subtrees=None,
        )
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
              .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now - datetime.timedelta(days=1))
              .not_valid_after(now + datetime.timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                           data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                           crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
              .add_extension(constraints, critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
              .sign(ca_key, hashes.SHA256()))
        write_key(CA_KEY, ca_key)
        with open(CA_CERT, "wb") as f:
            f.write(ca.public_bytes(serialization.Encoding.PEM))
        for p in (SRV_CERT, SRV_KEY):
            if os.path.exists(p):
                os.remove(p)

    with open(CA_CERT, "rb") as f:
        ca = x509.load_pem_x509_certificate(f.read())
    with open(CA_KEY, "rb") as f:
        ca_key = serialization.load_pem_private_key(f.read(), None)

    extra = [channel_address()] if channel_cfg() and stargate_remote.overlay_host(channel_address()) else []
    ips = [ipaddress.ip_address(i) for i in sorted(set(lan_ips() + ["127.0.0.1"] + extra))]
    # Only put names on the certificate that the CA is allowed to vouch for.
    # (Matters when several PCs share one CA, see ARCHITECTURE.md.)
    try:
        nc = ca.extensions.get_extension_for_class(x509.NameConstraints).value
        allowed = [t.value.lower() for t in (nc.permitted_subtrees or []) if isinstance(t, x509.DNSName)]
        names = [n for n in local_names() if any(n == a or n.endswith("." + a) for a in allowed)]
        nets = [t.value for t in nc.permitted_subtrees or [] if isinstance(t, x509.IPAddress)]
        ips = [i for i in ips if any(i in net for net in nets if net.version == i.version)]
    except x509.ExtensionNotFound:
        names = local_names()
    need = True
    if os.path.exists(SRV_CERT) and os.path.exists(SRV_KEY):
        with open(SRV_CERT, "rb") as f:
            cur = x509.load_pem_x509_certificate(f.read())
        try:
            san = cur.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            have_ips = set(san.get_values_for_type(x509.IPAddress))
            fresh = cur.not_valid_after_utc - now > datetime.timedelta(days=30)
            same_ca = cur.issuer == ca.subject
            need = not (fresh and same_ca and set(ips) <= have_ips)
        except x509.ExtensionNotFound:
            need = True
    if need:
        key = ec.generate_private_key(ec.SECP256R1())
        san = x509.SubjectAlternativeName([x509.DNSName(n) for n in names] + [x509.IPAddress(i) for i in ips])
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate")]))
                .issuer_name(ca.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=397))
                .add_extension(san, critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                             data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                             crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256()))
        write_key(SRV_KEY, key)
        with open(SRV_CERT, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
            f.write(ca.public_bytes(serialization.Encoding.PEM))
    fp = ca.fingerprint(hashes.SHA256()).hex().upper()
    global CA_FP
    CA_FP = fp.lower()
    return SRV_CERT, SRV_KEY, ":".join(fp[i:i + 2] for i in range(0, 16, 2))


AWAY_HOTSPOT_IPS = (["192.168.137.1"]                                   # Windows "Mobile hotspot" on the laptop
                    + [f"172.20.10.{i}" for i in range(1, 15)])           # iPhone Personal Hotspot


AWAY_CERT_DAYS = 30        # renewed automatically while the laptop is linked and at home
AWAY_CERT_RENEW_DAYS = 10


def issue_away_cert(csr_pem, name, seen_ip):
    """Sign a certificate a linked laptop uses for away mode, so a phone
    that already trusts this hub trusts the laptop too, with no extra setup.

    It covers only addresses that belong to away mode, never
    whatever the laptop asks for: the address the hub itself sees the laptop
    connect from (seen_ip), the fixed hotspot addresses (Windows Mobile
    hotspot 192.168.137.1, iPhone Personal Hotspot 172.20.10.1-14),
    127.0.0.1, localhost and <laptop-name>.local. It lasts 30 days and is
    renewed while the laptop is linked."""
    import datetime
    from cryptography import x509  # type: ignore
    from cryptography.hazmat.primitives import hashes, serialization  # type: ignore
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # type: ignore
    csr = x509.load_pem_x509_csr(csr_pem.encode())
    if not csr.is_signature_valid:
        raise PathError("Bad certificate request")
    with open(CA_CERT, "rb") as f:
        ca = x509.load_pem_x509_certificate(f.read())
    with open(CA_KEY, "rb") as f:
        ca_key = serialization.load_pem_private_key(f.read(), None)
    addrs = set()
    for i in ["127.0.0.1"] + AWAY_HOTSPOT_IPS + [seen_ip]:
        try:
            a = ipaddress.ip_address(str(i))
        except ValueError:
            continue
        if a.version == 4 and (a.is_private or a.is_loopback) and not a.is_unspecified:
            addrs.add(a)
    try:  # only names the hub's certificate authority may vouch for
        nc = ca.extensions.get_extension_for_class(x509.NameConstraints).value
        nets = [t.value for t in nc.permitted_subtrees or [] if isinstance(t, x509.IPAddress)]
        addrs = {a for a in addrs if any(a in n for n in nets if n.version == a.version)}
    except x509.ExtensionNotFound:
        pass
    label = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:40]
    dns = ["localhost"] + ([label + ".local"] if label else [])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate away mode")]))
            .issuer_name(ca.subject).public_key(csr.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=AWAY_CERT_DAYS))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in dns]
                                                       + [x509.IPAddress(a) for a in sorted(addrs)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM)).decode()


_away_checked = {}


def away_copy_back_soon(lid, share):
    """A linked laptop is back: copy what a phone left there in away mode
    into the hub's upload folder. Checked when it reconnects, then every 30
    minutes. Files already on the hub (same name and size) are skipped; the
    rest go through the landing zone and fingerprint checks like any copy."""
    now = time.time()
    if now - _away_checked.get(lid, 0) < 1800:
        return
    _away_checked[lid] = now

    def run():
        time.sleep(3)  # let the laptop's other connections settle
        try:
            n = away_copy_back(lid, share)
            if n:
                print(f"  Copying {n} file(s) collected in away mode from {INDEX.dev_name(lid)}.")
        except Exception as e:
            _away_checked[lid] = now - 1500  # try again in about 5 minutes
            print(f"  ! Away mode copy-back from {lid}: {e}")
    threading.Thread(target=run, name="stargate-away-back", daemon=True).start()


def away_copy_back(lid, share):
    up = CFG.get("upload_share")
    if up not in CFG["_shares"]:
        return 0
    files = [(rel, size, int(mtime or 0)) for sh, rel, size, mtime in LINKS.call_json(lid, "index", {}, wait=180).get("files", [])
             if sh == share and size]
    if not files:
        return 0
    # Remember what was already queued, so a file still waiting in the landing
    # zone (or since moved elsewhere on the PC) isn't copied a second time.
    rec_path = os.path.join(SECRETS_DIR, "away-copied.json")
    try:
        with open(rec_path, encoding="utf-8") as f:
            record = json.load(f)
    except (OSError, ValueError):
        record = {}
    done = set(record.get(lid, []))
    base = safe_filename(f"From {INDEX.dev_name(lid)} (away)")
    root = os.path.join(CFG["_shares"][up], base)
    by_dir = {}
    for rel, size, mtime in files:
        key = f"{rel}|{size}|{mtime}"
        if key in done:
            continue
        done.add(key)
        here = os.path.join(root, *rel.split("/"))
        try:
            if os.path.getsize(here) == size:
                continue  # already copied
        except OSError:
            pass
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        by_dir.setdefault(parent, []).append((rel, size))
    n = 0
    for parent, items in by_dir.items():
        os.makedirs(os.path.join(root, *parent.split("/")) if parent else root, exist_ok=True)
        dpath = "/".join(p for p in (base, parent) if p)
        JOBS.add({"kind": "copy", "items": [{"share": f"@link:{lid}:{share}", "path": rel, "dir": False, "size": size}
                                            for rel, size in items],
                  "dest": {"share": up, "path": dpath}, "policy": "keep_both", "policies": {}, "run_at": None,
                  "by": "away", "label": f"Away mode: {len(items)} file{'s' if len(items) != 1 else ''} from {INDEX.dev_name(lid)}",
                  "to_label": share_label(up, dpath), "bytes_total": sum(sz for _, sz in items)})
        n += len(items)
    record[lid] = sorted(done)
    try:
        write_durable(rec_path, json.dumps(record))
    except OSError:
        pass
    INDEX.mark_dirty("hub")
    return n


# ================================================================ globals

CFG = None
STATE = None
DRIVE = None
LANDING = None
REMOTE_PIECE = 8 << 20
LINKS = None      # linked computers (stargate_link.LinkBroker)
CLOUD = None      # Google Drive accounts, opt-in (stargate_cloud.Cloud)
PROTON = None     # sharing through Proton Drive, opt-in (stargate_proton.Proton)
CA_FP = None      # sha256 of the hub's CA certificate, for link codes
CLIP = None       # the shared clipboard (stargate_clip.Clipboard), memory only
ACTIVITY = None   # the local activity log (stargate_activity.Activity), made on first use
TRASH = None      # what's in Stargate's Trash (stargate_trash.Records), T2
VERSIONS = None   # older versions of replaced files (stargate_versions.Versions)
GUARD = None      # pauses a device that changes lots of files over the drive (stargate_versions.Guard)
COLL = None       # favourites and albums (stargate_collections.Collections), T6
SCRUB = None      # integrity scrub results (stargate_scrub.Report), T8
SCRUB_REFUSED = {}  # linked computer -> when to ask it again, after it said it doesn't do the scrub
HISTORY = None    # daily free space per disk (stargate_storage.History), T9
LAST_BUSY = [0.0]
LINK_VERSIONS = {}  # linked computer -> the Stargate version it said it runs  # when a file last went in or out (the scrub waits for quiet)
ZIPS = stargate_zip.Tokens()  # prepared "Save as ZIP" downloads, memory only
ZIP_MAX_FILES = 100_000
APP_TOKEN = None  # lets the Stargate app on this computer use the clipboard (loopback only)
MTLS_CTX = {}     # TLS setups by client-certificate mode (stargate_mtls.contexts)
P12 = stargate_mtls.Pending() if stargate_mtls else None
CERT_CONNS = stargate_mtls.Connections() if stargate_mtls else None


# ================================================================ device certificates (mutual TLS)

def hub_macs():
    """This computer's network card addresses, for Wake-on-LAN from the
    Android app. "wol_mac" in config.json overrides the guess."""
    if CFG.get("wol_mac"):
        return [str(CFG["wol_mac"])]
    macs = []
    try:
        if sys.platform.startswith("linux"):
            for n in sorted(os.listdir("/sys/class/net")):
                if n == "lo" or n.startswith(("docker", "veth", "br-", "virbr", "tun", "tap", "wg", "tailscale")):
                    continue
                with open(f"/sys/class/net/{n}/address") as f:
                    m = f.read().strip()
                if m and m != "00:00:00:00:00:00":
                    macs.append(m)
        elif os.name == "nt":
            out = stargate_proc.run(["getmac", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=10,
                                 creationflags=0x08000000).stdout
            macs = [m.replace("-", ":").lower() for m in re.findall(r'"([0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5})"', out)]
    except (OSError, subprocess.SubprocessError):
        pass
    if not macs:
        import uuid
        node = uuid.getnode()
        if not (node >> 40) & 1:  # a real address, not a random stand-in
            macs.append(":".join(f"{(node >> s) & 0xff:02x}" for s in range(40, -8, -8)))
    return macs[:4]


def is_loopback(ip):
    try:
        a = ipaddress.ip_address(ip)
        return a.is_loopback or (a.version == 6 and bool(a.ipv4_mapped) and a.ipv4_mapped.is_loopback)
    except ValueError:
        return False


def cert_exempt(ip):
    """Connections from the hub computer itself (127.0.0.1 / ::1) don't
    need a device certificate: only software already running on this PC can
    make them, and it could read .secrets anyway. Set "client_certs_loopback"
    to true in config.json to require one here too (then the browser on this
    PC needs its own certificate as well)."""
    return is_loopback(ip) and not CFG.get("client_certs_loopback")


def away_client_certs():
    """In away mode: the hub's list of device certificates, copied to this
    laptop over the link while at home (see away_sync_client_certs)."""
    try:
        with open(os.path.join(AWAY_DIR, "client-certs.json"), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mtls_on():
    """Do connections need a device certificate?"""
    if not (CFG and CFG.get("https") and MTLS_CTX.get("required")):
        return False
    if CFG.get("_away"):
        return bool(away_client_certs().get("required"))
    return CFG.get("client_certs", True) is not False


def cert_owner(fp):
    if not fp:
        return None
    if CFG.get("_away"):
        return ("device", None) if fp in set(away_client_certs().get("fps") or []) else None
    return STATE.cert_owner(fp)


def mtls_transition_until():
    """Phones and computers paired before certificates were turned on can
    still connect without one for 14 days (or until they all have one).
    Returns when that ends, or 0."""
    if CFG.get("_away"):
        return 0
    since = int(CFG.get("client_certs_since") or 0)
    end = since + stargate_mtls.TRANSITION_DAYS * 86400
    if not since or time.time() > end:
        return 0
    STATE.reload()
    for box in (STATE.data["devices"], STATE.data.get("links") or {}):
        if any(v.get("created", 0) < since and not v.get("certs") for v in box.values()):
            return end
    return 0


def enroll_ips():
    now = time.time()
    return {d.get("ip") for d in STATE.devices().values() if d.get("enroll_until", 0) > now}


def handshake_mode(ip):
    """How this connection's TLS handshake treats client certificates:
    "none" (not asked), "optional" (asked, and checked if sent) or
    "required" (none, no connection). Devices without a certificate get in
    only while a pairing window or link code is open, in the 15 minutes
    after pairing (from that address), or during the 14-day changeover."""
    if not mtls_on() or cert_exempt(ip):
        return "none"
    if (STATE.pairing_open() or (LINKS is not None and LINKS.codes_open()) or ip in enroll_ips()
            or mtls_transition_until() or guests_live()):
        return "optional"
    return "required"


def close_cert_connections(fps):
    if CERT_CONNS and fps:
        CERT_CONNS.close([f for f in fps if f])


def setup_client_certs():
    """At start: turning certificates on (also by upgrading) starts the
    14-day changeover for devices paired before."""
    if CFG.get("_away") or CFG.get("client_certs", True) is False or CFG.get("client_certs_since"):
        return
    CFG["client_certs_since"] = int(time.time())
    if not CFG.get("_no_save"):
        save_cfg()


# Paths a device without a certificate may use (when the handshake let it in).
CERTLESS_PATHS = {"/api/me", "/api/login", "/api/pair/redeem", "/api/moved/redeem", "/api/stepup", "/api/logout",
                  "/api/cert", "/api/cert/new", "/api/cert/csr", "/link/join", "/link/cert"}


# ================================================================ rate limiting

class Limiter:
    """Per-address backoff after 5 wrong PINs, plus a hub-wide lock after 20
    wrong PINs in 10 minutes (so changing IP address doesn't help)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.per_ip = {}
        self.recent = []
        self.free, self.cap = 5, 20  # the remote channel's own limiter uses 3 and 10
        self.day = []        # experimental: wrong PINs in the last 24 hours, for the Health page
        self.day_ips = {}
        self.locks = []      # when the hub-wide lock closed

    def allowed(self, ip):
        with self.lock:
            now = time.time()
            self.recent = [t for t in self.recent if now - t < 600]
            if len(self.recent) >= self.cap:
                return False
            n, until = self.per_ip.get(ip, (0, 0))
            return now >= until

    def failed(self, ip):
        with self.lock:
            n, _ = self.per_ip.get(ip, (0, 0))
            n += 1
            now = time.time()
            self.per_ip[ip] = (n, now + (30 * 2 ** min(n - self.free, 8) if n >= self.free else 0))
            self.recent.append(now)
            self.day = [t for t in self.day if now - t < 86400][-10_000:] + [now]
            if len(self.day_ips) > 1000:
                self.day_ips.clear()
            self.day_ips[ip] = now
            locked = len([t for t in self.recent if now - t < 600]) == self.cap
            if locked:
                self.locks = [t for t in self.locks if now - t < 86400] + [now]
        if locked:
            log_event("hub", "pin.locked", ip, note="20 wrong PINs in 10 minutes: PIN sign-in paused")

    def stats(self):
        with self.lock:
            now = time.time()
            return {"failed_24h": sum(1 for t in self.day if now - t < 86400),
                    "addresses": sum(1 for t in self.day_ips.values() if now - t < 86400),
                    "locks_24h": sum(1 for t in self.locks if now - t < 86400),
                    "locked_now": len([t for t in self.recent if now - t < 600]) >= self.cap}

    def ok(self, ip):
        with self.lock:
            self.per_ip.pop(ip, None)


LIMITER = Limiter()


class Rate:
    """At most `n` requests per `per` seconds for each key (a device, an
    address). Every new endpoint has one."""

    def __init__(self, n, per=60):
        self.n, self.per = n, per
        self.lock = threading.Lock()
        self.hits = {}

    def allow(self, key):
        now = time.time()
        with self.lock:
            if len(self.hits) > 10_000:
                self.hits.clear()
            q = [t for t in self.hits.get(key, ()) if now - t < self.per]
            if len(q) >= self.n:
                self.hits[key] = q
                return False
            q.append(now)
            self.hits[key] = q
            return True


AUTOBACKUP_RATE = Rate(20)   # experimental: automatic backup settings and "back up now"
HEALTH_RATE = Rate(30)       # experimental: "Check again" on the Health page
PERMISSIONS_POLICY = ("camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), hid=(), "
                      "bluetooth=(), midi=(), display-capture=(), browsing-topics=()")
VAULT_RATE = Rate(10, 600)  # typing the vault password or a recovery key: 10 tries per 10 minutes
VIEW_RATE = Rate(120)    # viewer closed / still open: a few a minute is normal
CACHE_RATE = Rate(10)    # clear the cache, change its cap


def is_lan(ip):
    try:
        a = ipaddress.ip_address(ip)
        if a.version == 6 and a.ipv4_mapped:
            a = a.ipv4_mapped
        if a in ipaddress.ip_network("100.64.0.0/10") or a in ipaddress.ip_network("fd7a:115c:a1e0::/48"):
            return bool(CFG and CFG.get("allow_vpn"))  # Tailscale and other mesh VPNs (IPv4 and IPv6)
        return a.is_private or a.is_loopback or a.is_link_local
    except ValueError:
        return False


_LOCAL_IPS = {"t": 0, "ips": frozenset()}


def local_ips():
    """This computer's own addresses on the home network (cached briefly)."""
    now = time.time()
    if now - _LOCAL_IPS["t"] > 30:
        ips = set(lan_ips())
        bind = (CFG or {}).get("bind")
        if bind and bind not in ("0.0.0.0", "::", ""):
            ips.add(bind)
        _LOCAL_IPS.update(t=now, ips=frozenset(ips))
    return _LOCAL_IPS["ips"]


def host_allowed(host, local_ip=None):
    """Blocks DNS rebinding and misdirected requests: the
    browser must be talking to us by one of THIS computer's own addresses
    (the one the connection arrived on, its home-network address, or
    loopback) or by its own local name / a configured extra_hostnames entry.
    Any other IP address in the Host header is refused (421)."""
    if not host:
        return False
    h = host.strip().lower()
    if h.startswith("["):
        h = h[1:h.find("]")] if "]" in h else h[1:]
    else:
        h = h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    try:
        a = ipaddress.ip_address(h)
    except ValueError:
        return h in local_names() or h in [n.lower() for n in (CFG or {}).get("extra_hostnames", [])]
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    if a.is_loopback:
        return True
    if local_ip:
        try:
            la = ipaddress.ip_address(local_ip.split("%", 1)[0])
            if la.version == 6 and la.ipv4_mapped:
                la = la.ipv4_mapped
            if la == a:
                return True
        except ValueError:
            pass
    return str(a) in local_ips()


def device_summary(devs):
    """What the device list amounts to, counted the way people think
    of it: computers (each counted once, however many browsers it has signed
    in) and phones/tablets/other browsers. Older entries that look like the
    same phone paired again are pointed out."""
    links = LINKS.summary(include_cloud=False) if LINKS else []
    hub_browsers = [d for d in devs if d.get("host") == "hub"]
    on_links = {}
    for d in devs:
        h = d.get("host") or ""
        if h.startswith("link:"):
            on_links.setdefault(h[5:], []).append(d)
    others = [d for d in devs if not d.get("host")]
    seen, dups = {}, []
    for d in sorted(others, key=lambda d: -d["last_seen"]):
        k = (d["name"], d.get("role"))
        if k in seen and time.time() - d["last_seen"] > 14 * 86400:
            dups.append({"id": d["id"], "like": seen[k]})
        seen.setdefault(k, d["id"])
    return {"computers": 1 + len([l for l in links if not l.get("remote") and not l.get("phone")]), "linked": len(links),
            "hub_browsers": len(hub_browsers), "link_browsers": {k: len(v) for k, v in on_links.items()},
            "other": len(others), "sign_ins": len(devs), "maybe_duplicates": dups}


def host_label(host):
    """Which computer a browser is on, for people: None for a phone or an
    unknown computer."""
    if host == "hub":
        return f"{CFG.get('name') or 'the hub'} (the hub)"
    if host and host.startswith("link:") and LINKS:
        return LINKS.name_of(host[5:]) or "a linked computer"
    return None


def device_name(ua):
    ua = ua or ""
    for key, label in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows PC"),
                       ("Macintosh", "Mac"), ("Linux", "Linux")):
        if key in ua:
            os_label = label
            break
    else:
        os_label = "Device"
    for key, label in (("Edg/", "Edge"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari")):
        if key in ua:
            return f"{os_label} · {label}"
    return os_label


# ================================================================ paths

class PathError(Exception):
    pass


# "This PC", the hub computer's whole file system as one more place.
# Only the hub's owner, in a browser on the hub computer itself, can open it
# (see Handler.local_owner): requests from any other device are refused
# here, in resolve(), whatever they ask for. Background work (a copy or a
# pipeline that owner set up) may use it.
PC_SHARE = "@pc"
_REQ = threading.local()


# ================================================================ Folder access per device
# Folder permissions per device, beyond a blanket read and write access.
# Each device may carry rules in its record,
#   "access": {"Pictures": "read", "Pictures/Private": "none", "@link:ab12cd34:Docs": "write"}
# keyed by the folder as the page names it (a shared folder, or a folder
# inside one). No rules = everything allowed. A rule can only take away:
# a View-only device or a read-only folder never becomes writable. "none" on
# a folder hides everything inside it, whatever the rules further down say;
# otherwise the closest rule wins. Enforced for every request a device
# makes: in resolve() for the hub's folders, in Links.call for linked
# computers' folders, and in every listing (folders, search, favourites,
# albums, Trash, transfers) so hidden names don't show either.
ACCESS = ("none", "read", "write")


class HiddenPath(PathError):
    """A sub-folder this device may not see: answered like a missing one."""


def access_key(share, rel=""):
    rel = (rel or "").replace("\\", "/").strip("/")
    return f"{share}/{rel}" if rel else share


def device_rules(dev):
    d = STATE.devices().get(dev) or {}
    r = d.get("access")
    return r if isinstance(r, dict) and r else None


def access_level(dev, share, rel="", base=None):
    """What `dev` may do in share/rel: "none", "read" or "write"."""
    if base is None:
        base = "write" if STATE.role(dev) == "full" and is_writable(share) else "read"
    rules = device_rules(dev)
    if not rules or share == PC_SHARE or str(share).startswith("@inbox:"):
        return base
    parts = [p for p in (rel or "").replace("\\", "/").split("/") if p]
    found = None
    for i in range(len(parts) + 1):
        lv = rules.get(access_key(share, "/".join(parts[:i])))
        if lv == "none":
            return "none"
        if lv in ACCESS:
            found = lv
    if found is None:
        return base
    return min(base, found, key=ACCESS.index)


def req_dev():
    """The device making the current request, if its rules apply here."""
    dev = getattr(_REQ, "dev", None)
    return dev if dev and getattr(_REQ, "in_request", False) and device_rules(dev) else None


def check_access(share, rel="", need="read"):
    dev = req_dev()
    if not dev:
        return
    lv = access_level(dev, share, rel)
    if lv == "none":
        # the same answer as a folder that isn't there
        raise HiddenPath("Not found") if (rel or "").strip("/") else PathError("Unknown folder")
    if need == "write" and lv != "write":
        raise ReadOnlyFolder("This device may only view that folder.")


def can_see(share, rel=""):
    dev = req_dev()
    return not dev or access_level(dev, share, rel) != "none"


def trash_share(r):
    c = r.get("computer", "hub")
    return r.get("share") if c == "hub" else f"@link:{c}:{r.get('share')}"


LINK_WRITE_OPS = {"put", "mkdir", "delete", "trash", "purge", "rename", "rotate", "restore", "move", "extract",
                  "upload", "up_start", "up_chunk", "up_finish", "save", "text_save", "text_new"}


def link_guard(lid, op, args):
    """Links.call asks this first: a device's rules for linked computers' folders."""
    if not req_dev() or not isinstance(args, dict) or not args.get("share"):
        return
    share = f"@link:{lid}:{args['share']}"
    need = "write" if op in LINK_WRITE_OPS else "read"
    for k in ("path", "to", "dest", "dir"):
        v = args.get(k)
        if isinstance(v, str):
            check_access(share, v, need)
    if not any(isinstance(args.get(k), str) for k in ("path", "to", "dest", "dir")):
        check_access(share, "", need)


def pc_allowed():
    return not getattr(_REQ, "in_request", False) or getattr(_REQ, "pc_ok", False)


def pc_enabled():
    return CFG.get("pc_view", True) is not False and not CFG.get("_away") and not MEMBER_MODE


def pc_forbidden(full):
    """Stargate's own keys, cache and landing zone stay out of reach even here."""
    real = os.path.normcase(os.path.realpath(full))
    for p in (SECRETS_DIR, CACHE_ROOT, CFG.get("landing_dir")):
        if p:
            r = os.path.normcase(os.path.realpath(os.path.expanduser(p)))
            if real == r or real.startswith(r.rstrip(os.sep) + os.sep):
                return True
    return False


def resolve_pc(rel):
    if not pc_enabled() or not pc_allowed():
        raise PathError("Unknown folder")
    rel = (rel or "").replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." or p.startswith(".") for p in parts):
        raise PathError("Bad path")
    try:
        full = stargate_local.pc_path("/".join(parts))
    except ValueError:
        raise PathError("Bad path") from None
    if full is None:
        return None  # Windows: the list of drives
    if pc_forbidden(full):
        raise PathError("That's Stargate's own private folder")
    return os.path.realpath(full) if os.path.exists(full) else full


def resolve(share, rel):
    if getattr(_REQ, "in_request", False) and getattr(_REQ, "dev", None):
        check_access(share, rel, "write" if share in (getattr(_REQ, "write_shares", None) or ()) else "read")
    if share == PC_SHARE:
        full = resolve_pc(rel)
        if full is None:
            raise PathError("Choose a drive")
        return full
    root = CFG["_shares"].get(share)
    if root is None and isinstance(share, str) and share.startswith("@inbox:"):
        # Each paired device has its own inbox folder for files sent to it.
        dev = share[len("@inbox:"):]
        if not re.fullmatch(r"[0-9a-f]{8}", dev):
            raise PathError("Unknown folder")
        root = os.path.join(os.path.abspath(os.path.expanduser(CFG["transfers_dir"])), dev)
        os.makedirs(root, exist_ok=True)
    if root is None:
        raise PathError("Unknown folder")
    rel = (rel or "").replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." or p.startswith(".") for p in parts):
        raise PathError("Bad path")
    full = os.path.realpath(os.path.join(root, *parts))
    root_real = os.path.realpath(root)
    if full != root_real and not full.startswith(root_real + os.sep):
        raise PathError("Bad path")
    return full


# ================================================================ Live folder updates
# Open pages learn when the folder they show changed (stargate_live). Events
# name no files: the page lists the folder again, through the same checks.
LIVE = stargate_live.Live()
# Uploads from phones and other browsers while they arrive (In transit, Starmap).
INCOMING = stargate_incoming.Incoming(on_change=lambda: LIVE.publish_transfers())
LIVE_NUDGE_PATHS = {"/api/upload", "/api/up/finish", "/api/mkdir", "/api/delete", "/api/rename", "/api/move",
                    "/api/rotate", "/api/trash/restore", "/api/copyin", "/api/send", "/api/text/save",
                    "/api/text/new", "/api/landing/release", "/api/landing/delete", "/api/meta/purge"}


def live_target(share, rel):
    """What the watcher should look at for share/rel, checked with the
    current request's device rules (raises like a listing would)."""
    rel = (rel or "").replace("\\", "/").strip("/")
    deposit_guard(share)
    ls = link_share(share)
    if ls:
        lid, name = ls
        check_access(share, rel)
        if not LINKS or LINKS.is_cloud(lid):
            return None  # cloud folders are never polled (that would ask Google)

        def remote(lid=lid, name=name, rel=rel):
            r = LINKS.call_json(lid, "list", {"share": name, "path": rel})
            if r.get("error"):
                raise FileNotFoundError
            return r.get("entries", [])
        return stargate_live.Target((share, rel), remote=remote)
    if share == PC_SHARE and resolve_pc(rel) is None:
        return None  # the list of drives
    full = resolve(share, rel)
    if not os.path.isdir(full):
        raise FileNotFoundError
    hide = stargate_local.pc_hidden if share == PC_SHARE else hidden_name
    return stargate_live.Target((share, rel), full=full, hide=hide)


def hidden_name(name):
    return name.startswith(".") or name.lower() in ("desktop.ini", "thumbs.db") or name.endswith(".part")


def link_share(share):
    """'@link:<id>:<folder>' -> (id, folder) for a linked computer's folder."""
    if isinstance(share, str) and share.startswith("@link:"):
        lid, _, name = share[6:].partition(":")
        if re.fullmatch(r"[0-9a-f]{8}", lid) and name:
            return lid, name
    return None


# Thumbnails of photos on a linked computer or in Drive are kept on
# the hub (encrypted in the viewing cache's thumbs, like its own), so a
# folder visited before shows them at once instead of asking for every one
# again (for Drive, each meant downloading the whole photo). A thumbnail is
# named by the size and date the folder's listing gave: a changed photo is
# listed differently, so its old thumbnail is never shown. Encrypted Drive
# folders are left out: their thumbnails stay only in Drive, sealed.
REMOTE_THUMB_MAX = 1 << 20
REMOTE_SEEN = {}   # (share, rel) -> (size, mtime) from the last listing
REMOTE_SEEN_LOCK = threading.Lock()


def remote_seen(share, entries, rel):
    with REMOTE_SEEN_LOCK:
        if len(REMOTE_SEEN) > 300_000:
            REMOTE_SEEN.clear()
        for e in entries:
            if not e.get("dir") and e.get("kind") == "image":
                REMOTE_SEEN[(share, "/".join(p for p in (rel, e["name"]) if p))] = (e.get("size"), e.get("mtime"))


def remote_thumb_name(share, rel):
    ls = link_share(share)
    with REMOTE_SEEN_LOCK:
        seen = REMOTE_SEEN.get((share, rel))
    if not ls or not seen or not seen[1] or LINKS is None:
        return None
    acct = LINKS.virtual.get(ls[0])
    if acct is not None and acct.encrypted(ls[1]):
        return None
    return stargate_cache.ViewCache.name_of("r", 400, share, rel, seen[0], seen[1])


REMOTE_MEDIUM_MAX = 8 << 20
MEDIUM_PRIO = stargate_queue.LOW + 5  # behind thumbnails, which someone may be waiting for


def remote_medium_name(share, rel):
    """The medium copy of a linked computer's (or Drive's) photo, kept
    on the hub, named like its thumbnail by the listing's size and date."""
    if not keep_medium() or remote_thumb_name(share, rel) is None:
        return None
    with REMOTE_SEEN_LOCK:
        seen = REMOTE_SEEN.get((share, rel))
    # "r" first: the daily sweep tells these from the hub's own (hex) names
    return "r" + stargate_cache.ViewCache.name_of("rm", PREVIEW_PX, share, rel, seen[0], seen[1])


def remote_medium_ok(share, rel, length, ctype):
    """Keep it only if it is a resized copy (smaller than the photo), not the original."""
    with REMOTE_SEEN_LOCK:
        seen = REMOTE_SEEN.get((share, rel))
    return (bool(seen) and str(ctype).startswith("image/") and 0 < length <= REMOTE_MEDIUM_MAX
            and length < int(seen[0] or 0))


def fetch_remote_medium(share, rel):
    """Background: ask the other computer for its screen-size copy, keep it
    here, and tell it the viewing is over so it keeps nothing."""
    name = remote_medium_name(share, rel)
    if not name or os.path.exists(viewcache()._blob_path("medium", name)):
        return
    lid, nm = link_share(share)
    args = {"share": nm, "path": rel}
    try:
        p = LINKS.call(lid, "preview", {**args, "range": None, "clean": False, "head": False})
        try:
            data = p.rfile.read(p.length)
            p.consumed = len(data) == p.length
        finally:
            p.done.set()
        m = p.meta
        if int(m.get("status", 200)) == 200 and p.consumed and remote_medium_ok(share, rel, len(data), m.get("ctype")):
            viewcache().put("medium", name, data)
    except Exception:  # noqa: BLE001 - offline or refused: made when it's opened instead
        pass
    finally:
        try:
            LINKS.call_json(lid, "viewdone", args, wait=20)
        except Exception:  # noqa: BLE001 - it sweeps its own cache anyway
            pass


def queue_remote_medium(share, entries, rel):
    if not keep_medium() or not HAVE_PIL:
        return
    for e in entries:
        if e.get("dir") or e.get("kind") != "image":
            continue
        ext = os.path.splitext(e["name"])[1].lower()
        if ext not in PREVIEWABLE or not (ext in RAW_EXT | HEIF_EXT or int(e.get("size") or 0) > PREVIEW_MIN_BYTES):
            continue
        r = "/".join(x for x in (rel, e["name"]) if x)
        stargate_queue.QUEUE.submit("medium", fetch_remote_medium, share, r, prio=MEDIUM_PRIO, key=("rmedium", share, r))


# What a device with folder rules may see on the Timeline, every
# row (no cap before the filter), kept 30 s per device and rules so paging
# through it doesn't scan the index again for each page
_TL_VISIBLE = {}
_TL_VISIBLE_LOCK = threading.Lock()


def timeline_visible_for(kind, kinds, devs):
    dev = req_dev()
    key = json.dumps([dev, device_rules(dev), kind, sorted(devs or [])], sort_keys=True, default=str)
    with _TL_VISIBLE_LOCK:
        hit = _TL_VISIBLE.get(key)
        if hit and time.time() - hit[0] < 30:
            return hit[1]
    rows = SEARCH.timeline_visible(kinds, devs, lambda e: index_entry_seen(e, e["dev"]))
    with _TL_VISIBLE_LOCK:
        if len(_TL_VISIBLE) > 20:
            _TL_VISIBLE.clear()
        _TL_VISIBLE[key] = (time.time(), rows)
    return rows


def index_entry_share(e, dev):
    return e["share"] if dev == "hub" else f"@link:{dev}:{e['share']}"


def index_entry_seen(e, dev):
    """May this request see an index row (Search, Timeline)? The same folder rules as listing."""
    return can_see(index_entry_share(e, dev), "/".join(p for p in (e.get("parent"), e.get("name")) if p))


def index_entry_out(e, dev, names, online):
    """An index row as the page gets it: the full share name, which computer, and a file handle."""
    share = index_entry_share(e, dev)
    e = {**e, "share": share, "dev": dev, "device": names.get(dev, "Computer"), "online": dev in online}
    if not e["dir"]:
        e["id"] = HANDLES.get_id(share, "/".join(p for p in (e["parent"], e["name"]) if p))
    return e


def search_local(q, limit=300):
    """Search file and folder names in this computer's shared folders."""
    terms = q.strip().lower().split()
    results, deadline, truncated = [], time.time() + 5, False
    if not terms:
        return {"results": [], "truncated": False}
    for share, root in CFG["_shares"].items():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
            rel_dir = "" if rel_dir == "." else rel_dir
            for name, is_dir in [(d, True) for d in dirnames] + [(f, False) for f in filenames]:
                low = name.lower()
                if name.startswith(".") or low.endswith(".part") or not all(t in low for t in terms):
                    continue
                try:
                    st = os.stat(os.path.join(dirpath, name))
                except OSError:
                    continue
                results.append({"name": name, "share": share, "parent": rel_dir, "dir": is_dir,
                                "size": 0 if is_dir else st.st_size, "mtime": int(st.st_mtime),
                                "kind": "dir" if is_dir else kind_of(name)})
                if len(results) >= limit:
                    truncated = True
                    break
            if truncated or time.time() > deadline:
                truncated = True
                break
        if truncated:
            break
    return {"results": results, "truncated": truncated}


def preview_of(full):
    """What the viewer should load: the bytes of a screen-size copy for big
    photos (kept, encrypted, only while the viewer is open), otherwise the
    original's path."""
    ext = os.path.splitext(full)[1].lower()
    # HEIC and RAW always become a JPEG: most browsers can't show them.
    if HAVE_PIL and ext in PREVIEWABLE and (os.path.getsize(full) > PREVIEW_MIN_BYTES or ext in RAW_EXT | HEIF_EXT):
        try:
            return thumbnail(full, PREVIEW_PX, 82, "m" if medium_home(full) else "p"), "image/jpeg"
        except Exception:
            pass
    return full, mimetypes.guess_type(full)[0] or "application/octet-stream"


def image_bytes(mem, px=2048, quality=82):
    """A screen-size (or thumbnail-size) JPEG of a photo held in
    memory, made in memory. Nothing is written to disk."""
    with stargate_view.open_image(mem) as im:
        im.draft("RGB", (px * 2, px * 2))
        im = ImageOps.exif_transpose(im)
        im.thumbnail((px, px))
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, (30, 30, 30))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        return buf.getvalue()


def small_copy(full, px=512, quality=95):
    """What smart search's model looks at for a linked computer's
    photo: 512 px, JPEG quality 95, upright, made in memory (the hub asks;
    this computer keeps nothing). None if it isn't a photo Pillow can read."""
    ext = os.path.splitext(full)[1].lower()
    if not HAVE_PIL or ext not in PREVIEWABLE:
        return None
    return image_bytes(full, px, quality)


VIEWCACHE = None   # stargate_cache.ViewCache, set up by start_viewcache()


def start_viewcache(background=True):
    """On start, everything a viewer left behind (a crash, a kill) is
    removed; only encrypted thumbnails stay. Then a check every minute
    removes what closed tabs never said goodbye for, and keeps the cap."""
    global VIEWCACHE
    root = os.path.join(CACHE_ROOT, "away") if (CFG or {}).get("_away") else CACHE_ROOT
    VIEWCACHE = stargate_cache.ViewCache(root, SECRETS_DIR, cap_mb=cache_cap_mb(),
                                         protect=stargate_secure.lock_secrets)
    gone = VIEWCACHE.sweep()
    VIEWCACHE.removed_total = 0
    if gone:
        print(f"  Removed {gone / 2**20:.1f} MB left from viewing before the last restart.")
    if background:
        VIEWCACHE.start()
    return VIEWCACHE


def cache_cap_mb():
    try:
        return max(50, min(100_000, int(float((CFG or {}).get("cache_mb") or stargate_cache.DEFAULT_CAP_MB))))
    except (TypeError, ValueError):
        return stargate_cache.DEFAULT_CAP_MB


def viewcache():
    return VIEWCACHE or start_viewcache(background=False)


def cache_op(args):
    """The "cache" request, answered for this computer (hub or linked)."""
    vc = viewcache()
    out = {"removed": 0}
    what = str(args.get("clear") or "")
    if what in ("view", "thumbs", "all", "medium"):
        out["removed"] += vc.clear(what)
    if args.get("cap_mb") is not None:
        out["cap_mb"] = set_cache_cap(args.get("cap_mb"))
    out["sizes"] = vc.sizes()
    return out


def set_cache_cap(mb):
    try:
        mb = max(50, min(100_000, int(float(mb))))
    except (TypeError, ValueError):
        raise PathError("Type a size in MB")
    CFG["cache_mb"] = mb
    save_cfg()
    vc = viewcache()
    vc.cap = mb << 20
    vc.trim()
    return mb


def inbox_bytes():
    """Saved files: what was sent to devices' Inboxes and is waiting there."""
    try:
        root = os.path.abspath(os.path.expanduser(CFG["transfers_dir"]))
        return storage.tree_bytes(root) if os.path.isdir(root) else 0
    except (KeyError, OSError):
        return 0


def view_done(full):
    """The viewer showing this file (on this computer) closed."""
    return viewcache().done(full)


def kind_of(name):
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    return "file"


def safe_filename(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = "".join(c for c in name if c not in '<>:"/\\|?*' and ord(c) >= 32).strip(" .")
    base = os.path.splitext(name)[0].upper()
    if base in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)\d", base):
        name = "_" + name
    return name[:200] or f"upload-{int(time.time())}"


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    candidate = os.path.join(folder, name)
    i = 1
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{base} ({i}){ext}")
        i += 1
    return candidate


# ================================================================ thumbs

# Thumbnails a page asks for are made at once, on several cores, ahead of
# the background queue (stargate_queue); ones made ahead of time wait in it.
PREVIEW_PX = 2048       # long edge of the "screen-size" copy the viewer shows
PREVIEW_MIN_BYTES = 1_200_000  # smaller originals are sent as they are


def thumbnail(full, px=400, quality=78, kind="t"):
    """A small JPEG copy, as bytes. kind "t" is the grid thumbnail: kept
    between sessions, encrypted at rest. kind "p" is the screen-size
    preview the photo viewer shows instead of the full original (typically
    5-20x smaller, so swiping over Wi-Fi feels instant): encrypted too, and
    removed when the viewer closes. Neither has hidden details
    (Pillow doesn't copy EXIF unless asked)."""
    st = os.stat(full)
    vc = viewcache()
    area = {"t": "thumbs", "m": "medium"}.get(kind, "preview")
    fid = full if kind == "p" else None
    name = vc.name_of(kind, px, full, st.st_mtime_ns, st.st_size)
    data = vc.get(area, name, file_id=fid)
    if data is not None:
        return data
    return stargate_queue.QUEUE.interactive_call(_make_thumb, full, px, quality, kind, vc, area, name, fid)


# Set when this computer starts as the hub. Medium images are kept on
# the hub only; a linked computer keeps nothing it made for viewing.
IS_HUB = False


def keep_medium():
    return IS_HUB and (CFG or {}).get("keep_medium", True) is not False


def wants_medium(full, size=None):
    """Does the viewer get a resized copy of this photo (not the original)?"""
    ext = os.path.splitext(full)[1].lower()
    if not HAVE_PIL or ext not in PREVIEWABLE:
        return False
    if ext in RAW_EXT | HEIF_EXT:
        return True
    try:
        return (size if size is not None else os.path.getsize(full)) > PREVIEW_MIN_BYTES
    except OSError:
        return False


def in_viewcache(full):
    """A file fetched for viewing (a Drive photo): its medium copy is kept by
    the Drive path (remote_medium_name), not under this temporary name."""
    root = os.path.normcase(os.path.realpath(viewcache().root))
    return os.path.normcase(os.path.realpath(full)).startswith(root + os.sep)


def medium_home(full):
    """Is this photo's medium copy kept? Only for photos in the hub's shared
    folders: a "This PC" photo (anywhere on the disk) gets a viewing copy that
    goes when the viewer closes, and so does a Drive download."""
    if not keep_medium() or in_viewcache(full):
        return False
    # real paths on both sides: resolve() hands over real paths, and a share
    # may be named through a link (macOS /var, a Windows 8.3 short name)
    p = os.path.normcase(os.path.realpath(full))
    for root in ((CFG or {}).get("_shares") or {}).values():
        r = os.path.normcase(os.path.realpath(root)).rstrip(os.sep)
        if p.startswith(r + os.sep):
            return True
    return False


MEDIUM_REMOTE_DAYS = 90


def medium_sweep():
    """Daily, medium copies nothing needs. A hub photo's copy is named by
    its path, size and date, so a photo moved, renamed, changed or deleted
    outside Stargate leaves one nobody can find: any copy that isn't named for
    a photo in the index now goes (not one made today, whose photo may not be
    indexed yet; nothing at all until the first index, or while a shared folder
    is missing, as an unplugged drive is). Another computer's copies ("r..."
    names) go once nobody has opened them for 90 days; opening the folder
    fetches them again."""
    vc = viewcache()
    shares = dict((CFG or {}).get("_shares") or {})
    now = time.time()
    removed = 0
    days = float((CFG or {}).get("medium_remote_days", MEDIUM_REMOTE_DAYS))
    mine = []
    for t, _, p in stargate_cache._walk(vc.medium):
        if os.path.basename(p).startswith("r"):
            if now - t > days * 86400:
                removed += vc._drop(p)
        elif now - t > 86400 and not p.endswith((".tmp", ".part")):
            mine.append(p)
    if not mine or not SEARCH or not SEARCH.has("hub") or not all(os.path.isdir(r) for r in shares.values()):
        return removed
    want, before = set(), None
    while True:
        rows = SEARCH.timeline({"photo"}, {"hub"}, before, 1000)
        for e in rows:
            root = shares.get(e["share"])
            if not root:
                return removed  # a folder that's away (an unplugged drive): its copies wait for it
            full = os.path.join(root, *e["path"].split("/"))
            try:
                if wants_medium(full, e["size"]):
                    want.add(os.path.normcase(vc._blob_path("medium", medium_name(full))))
            except OSError:
                pass  # gone: its copy goes
        if len(rows) < 1000:
            break
        before = (rows[-1]["date"], rows[-1]["id"])
    for p in mine:
        if os.path.normcase(p) not in want:
            removed += vc._drop(p)
    return removed


def medium_name(full):
    st = os.stat(full)
    return viewcache().name_of("m", PREVIEW_PX, full, st.st_mtime_ns, st.st_size)


def has_medium(full):
    try:
        return os.path.exists(viewcache()._blob_path("medium", medium_name(full)))
    except OSError:
        return False


def make_medium(full):
    """Background: the medium copy of one photo, if it hasn't one."""
    try:
        if keep_medium() and wants_medium(full) and not has_medium(full):
            vc = viewcache()
            _make_thumb(full, PREVIEW_PX, 82, "m", vc, "medium", medium_name(full), None)
    except Exception:  # noqa: BLE001 - one unreadable photo just has no copy yet
        pass


def queue_medium(fulls):
    if not keep_medium():
        return
    for full in fulls:
        stargate_queue.QUEUE.submit("medium", make_medium, full, prio=MEDIUM_PRIO, key=("medium", full))


def drop_medium(full):
    """A photo (or a folder of them) is being deleted: its medium copies go too."""
    try:
        if os.path.isdir(full):
            n = 0
            for d, _, names in os.walk(full):
                for nm in names:
                    if n > 50_000:
                        return
                    n += 1
                    drop_medium(os.path.join(d, nm))
            return
        if wants_medium(full):
            viewcache().drop("medium", medium_name(full))
    except OSError:
        pass


def medium_backfill():
    """Photos never browsed get their medium copy too, slowly, newest
    first, while the hub is otherwise quiet. Once soon after start, then daily."""
    time.sleep(max(0, float(CFG.get("medium_backfill_delay", 120))))
    while True:
        try:
            # the same off switch as thumbnails made ahead
            if keep_medium() and SEARCH and HAVE_PIL and CFG.get("warm_thumbs") is not False:
                before = None
                while keep_medium() and CFG.get("warm_thumbs") is not False:
                    rows = SEARCH.timeline({"photo"}, {"hub"}, before, 200)
                    for e in rows:
                        root = (CFG.get("_shares") or {}).get(e["share"])
                        if not root:
                            continue
                        full = os.path.join(root, *e["path"].split("/"))
                        if not wants_medium(full, e["size"]) or has_medium(full):
                            continue
                        while scrub_should_wait():
                            time.sleep(30)
                        # in the background queue, at its lowered priority, behind everything else
                        stargate_queue.QUEUE.submit("medium", make_medium, full, prio=MEDIUM_PRIO, key=("medium", full)).wait()
                        time.sleep(0.2)
                    if len(rows) < 200:
                        break
                    before = (rows[-1]["date"], rows[-1]["id"])
        except Exception as e:  # noqa: BLE001 - try again tomorrow
            print(f"  ! Medium images: {e}")
        try:
            if keep_medium():
                medium_sweep()  # then the copies nothing needs any more
        except Exception as e:  # noqa: BLE001 - try again tomorrow
            print(f"  ! Medium images: {e}")
        time.sleep(86400)


# How far the background has got making a folder's thumbnails, for
# the "Preparing previews" line above the folder. (share, rel) -> counts.
THUMB_WARM = {}
THUMB_WARM_LOCK = threading.Lock()
THUMB_WARMING = set()


def warm_thumbs(share, rel, entries, limit=None):
    """After a folder is listed, make the thumbnails it hasn't got yet
    in the background queue (low priority), so the next visit opens with
    every picture already there. The whole folder (no 3,000 cap), and
    counted, so the page can say how far it has got. Returns the counts."""
    if not HAVE_PIL or link_share(share) or share == PC_SHARE or CFG.get("warm_thumbs") is False:
        return None
    key = (share, rel)
    now = time.time()
    with THUMB_WARM_LOCK:
        w = THUMB_WARM.get(key)
        if w and now - w["t"] < 10 and w["seen"] == len(entries):
            return dict(w)  # listed again just now (a live update): already counted
        if key in THUMB_WARMING:
            return dict(w) if w else None  # already being counted
        THUMB_WARMING.add(key)
    try:
        return _warm_count(share, rel, entries, limit, key, now)
    finally:
        with THUMB_WARM_LOCK:
            THUMB_WARMING.discard(key)


def _warm_count(share, rel, entries, limit, key, now):
    vc = viewcache()
    w = {"total": 0, "done": 0, "t": now, "seen": len(entries), "gen": now}
    todo = []
    try:
        folder = resolve(share, rel)  # checked once for the folder, not once per photo
    except PathError:
        return None
    for e in entries:
        if limit is not None and w["total"] >= limit:
            break
        if e.get("dir") or e.get("kind") != "image" or os.path.splitext(e["name"])[1].lower() not in THUMBABLE:
            continue
        name = e["name"]
        if "/" in name or "\\" in name or name in (".", ".."):
            continue
        full = os.path.join(folder, name)
        try:
            st = os.lstat(full)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue  # links are left to the normal (checked) thumbnail request
        w["total"] += 1
        name = vc.name_of("t", 400, full, st.st_mtime_ns, st.st_size)
        if os.path.exists(vc._blob_path("thumbs", name)):
            w["done"] += 1
        else:
            todo.append(full)
    with THUMB_WARM_LOCK:
        THUMB_WARM[key] = w
        if len(THUMB_WARM) > 200:
            for k in sorted(THUMB_WARM, key=lambda k: THUMB_WARM[k]["t"])[:50]:
                THUMB_WARM.pop(k, None)
    for full in todo:
        stargate_queue.QUEUE.submit("thumbs", _warm_one, full, key, now, key=("thumb", full))
    # Then the viewer's medium copies, behind every thumbnail
    queue_medium([os.path.join(folder, e["name"]) for e in entries
                  if not e.get("dir") and e.get("kind") == "image" and "/" not in e["name"] and "\\" not in e["name"]
                  and wants_medium(os.path.join(folder, e["name"]), e.get("size"))])
    return dict(w)


def thumb_progress(share, rel):
    with THUMB_WARM_LOCK:
        w = THUMB_WARM.get((share, rel))
        return {"total": w["total"], "done": min(w["done"], w["total"])} if w else None


def _warm_one(full, key=None, gen=None):
    try:
        st = os.stat(full)
        vc = viewcache()
        name = vc.name_of("t", 400, full, st.st_mtime_ns, st.st_size)
        if not os.path.exists(vc._blob_path("thumbs", name)):
            _make_thumb(full, 400, 78, "t", vc, "thumbs", name, None)
    except Exception:  # noqa: BLE001 - a picture that can't be read just has no thumbnail yet
        pass
    finally:
        if key is not None:
            with THUMB_WARM_LOCK:
                w = THUMB_WARM.get(key)
                if w and w["gen"] == gen:
                    w["done"] += 1


def cached_poster(full):
    """A video's poster frame, if one was made (see api_poster)."""
    st = os.stat(full)
    vc = viewcache()
    return vc.get("thumbs", vc.name_of("v", 400, full, st.st_mtime_ns, st.st_size))


def cached_thumb(full):
    """The 400 px thumbnail if it's made already, else None (never makes it)."""
    st = os.stat(full)
    vc = viewcache()
    return vc.get("thumbs", vc.name_of("t", 400, full, st.st_mtime_ns, st.st_size))


EXIF_THUMB_EXT = {".jpg", ".jpeg"}
_TRANSPOSE = {2: "FLIP_LEFT_RIGHT", 3: "ROTATE_180", 4: "FLIP_TOP_BOTTOM", 5: "TRANSPOSE", 6: "ROTATE_270",
              7: "TRANSVERSE", 8: "ROTATE_90"}


def exif_thumb(full):
    """The small preview most cameras and phones store inside a JPEG
    (about 160 x 120), turned the right way up and cropped to the photo's
    shape, as a fresh JPEG with nothing else in it. Reading it touches only
    the start of the file, so a screenful shows at once while the sharp
    400 px thumbnails are made. None if the photo hasn't got one."""
    if not HAVE_PIL or os.path.splitext(full)[1].lower() not in EXIF_THUMB_EXT:
        return None
    try:
        with Image.open(full) as im:
            raw = im.info.get("exif") or b""
            if not raw:
                return None
            ex = im.getexif()
            orient = ex.get(0x0112, 1)
            w, h = im.size
            ifd1 = ex.get_ifd(ExifTags.IFD.IFD1)
        off, ln = ifd1.get(0x0201), ifd1.get(0x0202)
        tiff = raw[6:] if raw.startswith(b"Exif\x00\x00") else raw
        if not off or not ln or off + ln > len(tiff) or ln > 200_000:
            return None
        data = tiff[off:off + ln]
        if not data.startswith(b"\xff\xd8"):
            return None
        with Image.open(io.BytesIO(data)) as t:
            t = t.convert("RGB")
            # some cameras pad a 16:9 photo's preview to 4:3 with black bars: cut to the photo's shape
            tw, th = t.size
            if abs(tw / th - w / h) > 0.03:
                if tw / th > w / h:
                    nw = round(th * w / h)
                    t = t.crop(((tw - nw) // 2, 0, (tw - nw) // 2 + nw, th))
                else:
                    nh = round(tw * h / w)
                    t = t.crop((0, (th - nh) // 2, tw, (th - nh) // 2 + nh))
            if orient in _TRANSPOSE:
                t = t.transpose(getattr(Image.Transpose, _TRANSPOSE[orient]))
            buf = io.BytesIO()
            t.save(buf, "JPEG", quality=80)
            return buf.getvalue()
    except Exception:  # noqa: BLE001 - no usable preview inside: the normal thumbnail it is
        return None


# A screenful of thumbnails in one request. Ones not made yet are made
# side by side (as many at once as the queue lets someone who's waiting).
THUMB_POOL = None


def thumb_pool():
    global THUMB_POOL
    if THUMB_POOL is None:
        import concurrent.futures
        THUMB_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=max(2, min(6, os.cpu_count() or 2)),
                                                           thread_name_prefix="stargate-thumbs")
    return THUMB_POOL


def _make_thumb(full, px, quality, kind, vc, area, name, fid):
    data = vc.get(area, name, file_id=fid)
    if data is not None:
        return data
    with stargate_view.open_image(full) as im:
        im.draft("RGB", (px * 2, px * 2))  # JPEG decodes at 1/2, 1/4 or 1/8 size: much faster
        im = ImageOps.exif_transpose(im)
        im.thumbnail((px, px))
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, (30, 30, 30))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=kind == "p")
        data = buf.getvalue()
    vc.put(area, name, data, file_id=fid)
    return data


# ================================================================ HTTP handler

# ================================================================ opaque file handles

class Handles:
    """Files are fetched as /f/<random id> instead of /file/<folder>/<name>.
    The ids are random, change every time the hub restarts, and mean nothing
    outside this hub, so browser history, download lists and synced browser
    data never contain your folder or file names."""

    def __init__(self):
        self.lock = threading.Lock()
        self.by_id = {}
        self.by_path = {}

    def get_id(self, share, rel):
        deposit_guard(share)
        key = (share, rel)
        with self.lock:
            h = self.by_path.get(key)
            if h is None:
                if len(self.by_id) > 500_000:
                    self.by_id.clear()
                    self.by_path.clear()
                h = secrets.token_urlsafe(12)
                self.by_id[h] = key
                self.by_path[key] = h
            return h

    def key(self, h):
        key = self.by_id.get(h)
        if not key:
            raise FileNotFoundError
        deposit_guard(key[0])
        return key

    def lookup(self, h):
        key = self.key(h)
        if link_share(key[0]):
            raise PathError("That file is on another computer, which can only be viewed from here")
        return resolve(*key)


HANDLES = Handles()
# Folder sizes (everything inside added up) for the file list.
DIRSIZE = stargate_local.DirSizer(skip=lambda n: n == stargate_trash.TRASH_DIR,
                                  submit=lambda fn, path, k: stargate_queue.QUEUE.submit("sizes", fn, path, k,
                                                                                       key=("sizes", k), lifo=True))


_sizes_wrote = storage.SIZES.wrote


def _wrote_and_forget(path, n):
    _sizes_wrote(path, n)
    DIRSIZE.invalidate(path)


storage.SIZES.wrote = _wrote_and_forget


def dir_sizes(share, rel, names):
    """{"sizes": {name: {bytes, files, dirs, partial} | None}, "busy": bool}
    for folders in one folder of this computer."""
    out, busy = {}, False
    for n in names:
        if "/" in n or "\\" in n or n in ("", ".", ".."):
            continue
        try:
            full = resolve(share, "/".join(p for p in (rel, n) if p))
        except PathError:
            out[n] = None
            continue
        if not os.path.isdir(full) or os.path.abspath(full) in stargate_local.VIRTUAL_DIRS:
            out[n] = None
            continue
        if share == PC_SHARE:
            # A whole drive shows how full it is (instant) instead of
            # being walked file by file; other This PC folders keep their
            # total for 30 minutes and are recounted quietly after that.
            if stargate_local.is_drive_root(full):
                try:
                    du = shutil.disk_usage(full)
                    out[n] = {"bytes": du.used, "files": None, "dirs": None, "disk": True, "total": du.total}
                except OSError:
                    out[n] = None
                continue
            v = DIRSIZE.get(full, max_age=1800, stale_ok=True)
            if v is None or v.get("partial"):
                busy = True
            out[n] = v
            continue
        v = DIRSIZE.get(full)
        if v is None or v.get("partial"):
            busy = True
        out[n] = v
    return {"sizes": out, "busy": busy}


# ================================================================ photo metadata removal

def _exif_orientation(tiff):
    try:
        bo = "little" if tiff[:2] == b"II" else "big"
        off = int.from_bytes(tiff[4:8], bo)
        for k in range(int.from_bytes(tiff[off:off + 2], bo)):
            e = off + 2 + 12 * k
            if int.from_bytes(tiff[e:e + 2], bo) == 0x0112:
                v = int.from_bytes(tiff[e + 8:e + 10], bo)
                return v if 1 <= v <= 8 else 1
    except (IndexError, ValueError):
        pass
    return 1


def _orientation_segment(o):
    tiff = (b"MM\x00\x2a" + (8).to_bytes(4, "big") + (1).to_bytes(2, "big")
            + (0x0112).to_bytes(2, "big") + (3).to_bytes(2, "big") + (1).to_bytes(4, "big")
            + o.to_bytes(2, "big") + b"\x00\x00" + (0).to_bytes(4, "big"))
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body


def strip_jpeg(data):
    """Lossless: drops EXIF (GPS, camera, serial numbers, dates), XMP, IPTC,
    comments, maker data and extra embedded images, keeps the picture bytes
    and colour profile untouched, and keeps only the rotation flag."""
    if data[:2] != b"\xff\xd8":
        return None
    out, i, n, orient = [b"\xff\xd8"], 2, len(data), 1
    while i < n - 1:
        if data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m == 0xD9:  # end of image: anything after it (hidden extra images) is dropped
            out.append(b"\xff\xd9")
            break
        if 0xD0 <= m <= 0xD7 or m == 0x01:
            out.append(data[i:i + 2])
            i += 2
            continue
        seglen = int.from_bytes(data[i + 2:i + 4], "big")
        seg = data[i:i + 2 + seglen]
        body = seg[4:]
        nxt = i + 2 + seglen
        if m == 0xDA:  # image data: copy up to the next real marker
            j = nxt
            while j < n - 1 and not (data[j] == 0xFF and data[j + 1] not in (0x00, 0xFF) and not 0xD0 <= data[j + 1] <= 0xD7):
                j += 1
            out.append(data[i:j])
            i = j
            continue
        if m == 0xE1:
            if body.startswith(b"Exif\x00\x00"):
                orient = _exif_orientation(body[6:])
        elif m == 0xE2 and body.startswith(b"MPF\x00"):
            pass
        elif m in (0xE0, 0xE2, 0xEE) or not (0xE0 <= m <= 0xEF or m == 0xFE):
            out.append(seg)  # JFIF, colour profile, Adobe colour info, and all image structure
        i = nxt
    if orient != 1:
        out.insert(1, _orientation_segment(orient))
    return b"".join(out)


def strip_png(data):
    """Lossless: drops text chunks (which can hold anything), EXIF and timestamps."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    out, i = [data[:8]], 8
    while i + 8 <= len(data):
        length = int.from_bytes(data[i:i + 4], "big")
        ctype = data[i + 4:i + 8]
        chunk = data[i:i + 12 + length]
        if ctype not in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"):
            out.append(chunk)
        i += 12 + length
        if ctype == b"IEND":
            break
    return b"".join(out)


def clean_image(full, ctype):
    """Copy of a photo without hidden metadata, for sharing and saving.
    Returns None when the file type can't be cleaned (the original is sent)."""
    if isinstance(full, stargate_view.Mem):  # a decrypted file, in memory only
        data = full.data
    else:
        if os.path.getsize(full) > 200 * 1024 * 1024:
            return None
        with open(full, "rb") as f:
            data = f.read()
    if ctype == "image/jpeg":
        return strip_jpeg(data)
    if ctype == "image/png":
        return strip_png(data)
    if ctype in ("image/webp", "image/gif", "image/bmp") and HAVE_PIL:
        import io
        try:
            with Image.open(io.BytesIO(data)) as im:
                if getattr(im, "is_animated", False):
                    return None
                im = ImageOps.exif_transpose(im)
                buf = io.BytesIO()
                fmt = {"image/webp": "WEBP", "image/gif": "GIF", "image/bmp": "BMP"}[ctype]
                im.save(buf, fmt, **({"quality": 95} if fmt == "WEBP" else {}))
                return buf.getvalue()
        except Exception:
            return None
    return None


# ================================================================ metadata viewer

def _fmt_value(v):
    if isinstance(v, bytes):
        if len(v) > 64:
            return f"({len(v)} bytes of binary data)"
        try:
            t = v.decode("ascii").strip("\x00 ")
            if t.isprintable():
                return t
        except UnicodeDecodeError:
            pass
        return v.hex(" ")
    if isinstance(v, tuple):
        return ", ".join(_fmt_value(x) for x in v)
    if hasattr(v, "numerator") and hasattr(v, "denominator"):
        try:
            f = float(v)
            return str(int(f)) if f.is_integer() else f"{f:.6g}"
        except (ZeroDivisionError, ValueError):
            return str(v)
    s = str(v).strip("\x00 ")
    return s if len(s) <= 500 else s[:500] + "…"


def _gps_decimal(gps):
    def conv(vals, ref):
        d, m, sec = (float(x) for x in vals)
        val = d + m / 60 + sec / 3600
        return -val if ref in ("S", "W") else val
    try:
        lat = conv(gps[2], gps.get(1, "N"))
        lon = conv(gps[4], gps.get(3, "E"))
        return f"{abs(lat):.6f}° {'S' if lat < 0 else 'N'}, {abs(lon):.6f}° {'W' if lon < 0 else 'E'}"
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def read_metadata(full):
    """Everything we can find out about a file, grouped for display."""
    st = os.stat(full)
    groups = []
    info = [("Name", os.path.basename(full)), ("Size", f"{st.st_size:,} bytes"),
            ("Modified", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)))]
    created = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else None)
    if created:
        info.append(("Created on this PC", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(created))))
    groups.append({"title": "File", "rows": info})
    found_private = False
    purgeable = os.path.splitext(full)[1].lower() in (".jpg", ".jpeg", ".png")
    if not HAVE_PIL:
        groups.append({"title": "Photo details", "rows": [("Note", "Install Pillow on the PC to read photo details.")]})
        return {"groups": groups, "has_private": None, "purgeable": purgeable}
    from PIL import ExifTags
    try:
        im = Image.open(full)
    except Exception:
        groups.append({"title": "Photo details", "rows": [("Note", "This file type has no details the hub can read.")]})
        return {"groups": groups, "has_private": None, "purgeable": False}
    with im:
        groups.append({"title": "Image", "rows": [("Format", im.format or "?"), ("Dimensions", f"{im.width} × {im.height}"),
                                                  ("Colour mode", im.mode)]})
        exif = im.getexif()
        base, sub = [], []
        for tag, val in exif.items():
            if tag in (0x8769, 0x8825, 0xA005):
                continue
            base.append((ExifTags.TAGS.get(tag, f"Tag {tag:#06x}"), _fmt_value(val)))
        try:
            for tag, val in exif.get_ifd(0x8769).items():
                name = ExifTags.TAGS.get(tag, f"Tag {tag:#06x}")
                sub.append((name, _fmt_value(val)))
        except Exception:
            pass
        # Rotation and resolution only say how to display the picture.
        harmless = {"Orientation", "XResolution", "YResolution", "ResolutionUnit", "YCbCrPositioning"}
        if any(k not in harmless for k, _ in base + sub):
            found_private = True
        if base or sub:
            groups.append({"title": "Camera and photo (EXIF)", "rows": base + sub})
        try:
            gps = exif.get_ifd(0x8825)
        except Exception:
            gps = {}
        if gps:
            found_private = True
            rows = []
            dec = _gps_decimal(gps)
            if dec:
                rows.append(("Location", dec))
            rows += [(ExifTags.GPSTAGS.get(t, f"Tag {t}"), _fmt_value(v)) for t, v in gps.items()]
            groups.append({"title": "Location (GPS)", "rows": rows, "warn": True})
        xmp = im.info.get("xmp") or im.info.get("XML:com.adobe.xmp")
        if xmp:
            found_private = True
            txt = xmp.decode("utf-8", "replace") if isinstance(xmp, bytes) else str(xmp)
            groups.append({"title": "XMP (editing and app data)", "rows": [("Raw", txt[:4000])], "pre": True})
        extra = []
        if im.info.get("comment"):
            extra.append(("Comment", _fmt_value(im.info["comment"])))
        for k, v in (getattr(im, "text", None) or {}).items():
            if k.lower() not in ("xml:com.adobe.xmp",):
                extra.append((k, _fmt_value(v)))
        if extra:
            found_private = True
            groups.append({"title": "Text and comments", "rows": extra})
        if im.info.get("icc_profile"):
            groups.append({"title": "Colour profile", "rows": [("ICC profile", f"{len(im.info['icc_profile']):,} bytes (kept by Purge, it only describes colours)")]})
        if getattr(im, "n_frames", 1) > 1 and im.format == "MPO" or im.info.get("mpinfo"):
            found_private = True
            groups.append({"title": "Embedded images", "rows": [("Extra images", "This photo carries hidden extra images (depth map, HDR layer or preview).")]})
    return {"groups": groups, "has_private": found_private, "purgeable": purgeable}


def purge_metadata(full):
    """Remove hidden details from the file on the PC itself, without
    recompressing. Keeps the file's dates so it stays in the same place in
    date-sorted lists."""
    with open(full, "rb") as f:
        data = f.read()
    ext = os.path.splitext(full)[1].lower()
    clean = strip_jpeg(data) if ext in (".jpg", ".jpeg") else strip_png(data) if ext == ".png" else None
    if clean is None:
        raise PathError("Only JPEG and PNG files can be purged without changing the picture.")
    st = os.stat(full)
    tmp = os.path.join(os.path.dirname(full), f".{secrets.token_hex(6)}.part")
    with open(tmp, "wb") as f:
        f.write(clean)
        f.flush()
        os.fsync(f.fileno())
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
    durable_replace(tmp, full)
    return len(data) - len(clean)


APP_CSP = ("default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self'; "
           "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
           "form-action 'self'; frame-ancestors 'none'")
FILE_CSP = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox"

# Owner-level actions: these need the PIN typed again within STEPUP_TTL
#. Everyday file work (browse, upload, copy, rename, delete
# to the Recycle Bin) doesn't.
STEPUP_PATHS = {
    "/api/pair/new", "/api/devices/revoke", "/api/devices/rename", "/api/devices/role", "/api/devices/clip",
    "/api/access",  # folder access per device
    "/api/activity", "/api/activity/clear", "/api/trash/purge", "/api/trash/empty", "/api/guests/new",
    "/api/guests/drop",  # accepting files a visitor sent
    "/api/offload/ack", "/api/links/new", "/api/links/remove",
    "/api/remote/new", "/api/remote/approve", "/api/remote/remove",
    "/api/drive/password", "/api/landing/release", "/api/handover/approve", "/api/offload/originals",
    "/api/cloud/enable", "/api/cloud/client", "/api/cloud/signin", "/api/cloud/folders",
    "/api/security", "/api/links/device", "/api/drives/save", "/api/drives/forget", "/api/pipelines/ack",
    "/api/cache/cap", "/api/guard/resume",
    # The encryption key for Drive folders
    "/api/cloud/vault-create", "/api/cloud/vault-password", "/api/cloud/vault-unlock", "/api/cloud/vault-rotate",
    "/api/cloud/vault-restore", "/api/cloud/encrypt", "/api/cloud/vault-show",
    # Proton Drive sharing: turning it on, signing in or out, sharing, removing
    "/api/proton/enable", "/api/proton/signin", "/api/proton/signout", "/api/proton/share", "/api/proton/remove",
    # experimental: automatic backup to a USB drive (setting it up, changing or turning it off)
    "/api/autobackup/setup", "/api/autobackup/change", "/api/autobackup/off",
}


# What a View-only device may do. Everything else is refused on the
# server, whatever the page shows. GETs are reads, except these:
VIEW_DENY_GET = ("/api/devices", "/api/access", "/api/landing", "/api/drive", "/api/cloud", "/api/offload", "/api/activity",
                 "/api/clip", "/api/links", "/api/trash", "/api/guests", "/api/remote", "/api/pair/state",
                 "/api/proton", "/api/health", "/api/autobackup", "/api/recovery")
# ...and these POSTs are reads too (or about the device itself).
VIEW_OK_POST = {"/api/logout", "/api/stepup", "/api/cert/new", "/api/cert/csr", "/api/list", "/api/thumbs", "/api/search",
                "/api/meta", "/api/presence", "/api/storage/folder", "/api/inbox/done", "/api/zip",
                "/api/check/hash", "/api/albums/get", "/api/view/done", "/api/view/alive", "/api/cache/browser",
                "/api/live/watch", "/api/versions"}


def view_allowed(method, path):
    if method in ("GET", "HEAD"):
        return not path.startswith(VIEW_DENY_GET)
    return path in VIEW_OK_POST


def activity_log():
    global ACTIVITY
    if ACTIVITY is None or os.path.dirname(ACTIVITY.path) != SECRETS_DIR:
        ensure_secrets_dir()
        ACTIVITY = stargate_activity.Activity(os.path.join(SECRETS_DIR, "activity.jsonl"))
    return ACTIVITY


def make_refs(handler, items, check=True):
    """[{share, path, sha?, size?}] from the page's items; checks each is in a
    shared folder (and, for the hub's own files, notes its fingerprint if
    it's already known, so a rename can be followed)."""
    out = []
    for it in (items or [])[:MAX_REFS]:
        share = handler.share_of(it.get("share"))
        rel = str(it.get("path", "")).strip("/")
        if not rel:
            continue
        ref = {"share": share, "path": rel}
        if check:
            if link_share(share):
                if not LINKS or link_share(share)[0] not in [l["id"] for l in LINKS.summary()]:
                    raise PathError("Unknown folder")
            else:
                full = resolve(share, rel)
                if os.path.isfile(full):
                    known = get_hashes().known(full)
                    if known:
                        ref["sha"] = known
                    ref["size"] = os.path.getsize(full)
        out.append(ref)
    return out


MAX_REFS = 5000


def fingerprint_refs(refs):
    """In the background: hash starred or album files on the hub that the
    hash cache doesn't know yet, so a later rename or move can be followed."""
    todo = [r for r in refs if not r.get("sha") and not link_share(r["share"])]
    if not todo:
        return

    def run():
        for r in todo[:MAX_REFS]:
            try:
                full = resolve(r["share"], r["path"])
                if os.path.isfile(full):
                    COLL.set_sha((r["share"], r["path"]), get_hashes().get(full), os.path.getsize(full))
            except (OSError, PathError):
                pass
    threading.Thread(target=run, daemon=True, name="fingerprints").start()


def ref_handle(ref):
    if not ref:
        return None
    return HANDLES.get_id(ref["share"], ref["path"])


def resolve_refs(refs):
    """What the page needs to show favourites or an album: where each file
    is now, whether its computer is on, and its random file id."""
    comps = {l["id"]: l for l in (LINKS.summary() if LINKS else [])}
    out = []
    for r in refs:
        share, rel = r.get("share"), r.get("path", "")
        if not can_see(share, rel):
            continue  # in a folder this device may not see
        ls = link_share(share)
        e = {"share": share, "path": rel, "name": rel.rsplit("/", 1)[-1], "kind": kind_of(rel), "at": r.get("at")}
        if ls:
            c = comps.get(ls[0]) or {}
            e.update(device=c.get("name", "Removed computer"), online=bool(c.get("online")), exists=bool(c))
        else:
            e["device"], e["online"] = CFG["name"], True
            full = None
            try:
                full = resolve(share, rel)
            except PathError:
                pass
            if not (full and os.path.isfile(full)) and r.get("sha"):
                found = follow_sha(r["sha"], r.get("size"))
                if found and not can_see(*found):
                    continue
                if found:
                    COLL.moved((share, rel), found)
                    share, rel = found
                    e.update(share=share, path=rel, name=rel.rsplit("/", 1)[-1], kind=kind_of(rel))
                    full = resolve(share, rel)
            e["exists"] = bool(full and os.path.isfile(full))
            if e["exists"]:
                st = os.stat(full)
                e.update(size=st.st_size, mtime=int(st.st_mtime))
        if e["exists"]:
            e["id"] = HANDLES.get_id(share, rel)
        out.append(e)
    return out


def follow_sha(sha, size=None):
    """A file with this fingerprint in one of the hub's shared folders now:
    first where the hash cache last saw it, then (renamed outside Stargate)
    by hashing only the files of exactly the same size."""
    found = _follow_known(sha, size)
    if found or not size or time.time() - _LOOKED.get(sha, 0) < 600:
        return found
    _LOOKED[sha] = time.time()  # gone for good: don't walk the disks on every visit
    if len(_LOOKED) > 5000:
        _LOOKED.clear()
    seen = 0
    for share, root in CFG["_shares"].items():
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not hidden_name(d)]
            for f in files:
                seen += 1
                if seen > 200_000:
                    return None
                p = os.path.join(dirpath, f)
                try:
                    if hidden_name(f) or os.path.getsize(p) != size:
                        continue
                    if get_hashes().get(p) == sha:
                        return share, os.path.relpath(p, root).replace(os.sep, "/")
                except OSError:
                    continue
    return None


_LOOKED = {}

COPY_CANDIDATES = 12   # files of the same size hashed to answer "already on the hub?"


def find_copy(share, rel, name, size, sha="", anywhere=True):
    """Is a file of this size (and, given, this
    SHA-256) already in one of the hub's own folders? Without the
    fingerprint the answer is only whether one might be ("maybe"): a file
    of that name and size where it's going, or any file of exactly that
    size in the search index. With it: where a copy is, by the hash cache
    first (files moved or renamed with Stargate are followed), then by
    hashing the few files of exactly that size. Only places the asking
    device may see are named. anywhere=False: only where it's going
    counts (a pipeline makes its own copy in its own place)."""
    dest = os.path.join(resolve(share, rel), name)
    same_here = os.path.isfile(dest) and os.path.getsize(dest) == size
    if not sha:
        maybe = same_here
        if anywhere and not maybe:
            maybe = bool(SEARCH and SEARCH.same_size("hub", size, 1)) or any(
                os.path.isfile(p) and os.path.getsize(p) == size for p in get_hashes().paths_by_size(size, 5))
        return {"have": None, "maybe": bool(maybe)}

    def visible(s, r):
        return not s.startswith("@") and can_see(s, r)

    if same_here and get_hashes().get(dest) == sha:
        return {"have": {"share": share, "path": "/".join(p for p in (rel, name) if p)}, "maybe": True}
    if not anywhere:
        return {"have": None, "maybe": False}
    known = _follow_known(sha, size)
    if known and visible(*known):
        return {"have": {"share": known[0], "path": known[1]}, "maybe": True}
    for s, r in (SEARCH.same_size("hub", size, COPY_CANDIDATES) if SEARCH else []):
        if not visible(s, r):
            continue
        try:
            full = resolve(s, r)
            if os.path.getsize(full) == size and get_hashes().get(full) == sha:
                return {"have": {"share": s, "path": r}, "maybe": True}
        except (OSError, PathError):
            continue
    return {"have": None, "maybe": False}


def _follow_known(sha, size=None):
    for p in get_hashes().paths_with(sha):
        if not os.path.isfile(p) or (size and os.path.getsize(p) != size):
            continue
        if get_hashes().known(p) != sha:
            continue
        real = os.path.realpath(p)
        for share, root in CFG["_shares"].items():
            root = os.path.realpath(root)
            if real.startswith(root + os.sep):
                rel = os.path.relpath(real, root).replace(os.sep, "/")
                if not any(part.startswith(".") for part in rel.split("/")):
                    return share, rel
    return None


def list_entries(share, rel):
    """A folder's visible entries on any device, with random file ids."""
    deposit_guard(share)
    ls = link_share(share)
    entries = []
    if ls:
        # A folder on a linked computer: that computer lists it, the hub
        # only hands out its own random ids for the files.
        r = LINKS.call_json(ls[0], "list", {"share": ls[1], "path": rel})
        for e in r.get("entries", []):
            e = {k: e.get(k) for k in ("name", "dir", "size", "mtime", "kind")}
            if not e["dir"]:
                e["id"] = HANDLES.get_id(share, "/".join(p for p in (rel, e["name"]) if p))
            entries.append(e)
        remote_seen(share, entries, rel)
        queue_remote_medium(share, entries, rel)  # only folders someone opens
        return entries
    if share == PC_SHARE and resolve_pc(rel) is None:
        return [{"name": d, "dir": True, "size": 0, "mtime": 0, "kind": "dir", "drive": True}
                for d in stargate_local.windows_drives()]
    full = resolve(share, rel)
    if not os.path.isdir(full):
        raise FileNotFoundError
    hide = stargate_local.pc_hidden if share == PC_SHARE else hidden_name
    with os.scandir(full) as it:
        for e in it:
            if hide(e.name):
                continue
            try:
                st = e.stat()
                is_dir = e.is_dir()
            except OSError:
                continue
            entry = {"name": e.name, "dir": is_dir, "size": 0 if is_dir else st.st_size,
                     "mtime": int(st.st_mtime), "kind": "dir" if is_dir else kind_of(e.name)}
            if not is_dir:
                entry["id"] = HANDLES.get_id(share, "/".join(p for p in (rel, e.name) if p))
            entries.append(entry)
    return entries


# Codes used in the last 10 minutes, so the docking page can show
# which device just docked. In memory only.
DOCKED = {}


def dock_note(pid, name, role):
    now = time.time()
    for k in [k for k, v in DOCKED.items() if now - v["at"] > 600]:
        DOCKED.pop(k, None)
    DOCKED[pid] = {"name": name, "role": role, "at": now}


def zip_plan(items):
    """[(arcname, share, rel, size, is_dir)] for the chosen items, walking
    folders on any device. Only shared folders are reachable (resolve and
    the linked computer's own checks)."""
    plan, used = [], set()
    for share, rel in items:
        ls = link_share(share)
        if not ls:
            full = resolve(share, rel)
            if not os.path.exists(full):
                raise FileNotFoundError
            is_dir = os.path.isdir(full)
            size = 0 if is_dir else os.path.getsize(full)
        else:
            parent, _, nm = rel.rpartition("/")
            if not rel:
                is_dir, size = True, 0
            else:
                entries = LINKS.call_json(ls[0], "list", {"share": ls[1], "path": parent}).get("entries", [])
                e = next((e for e in entries if e["name"] == nm), None)
                if not e:
                    raise FileNotFoundError
                is_dir, size = bool(e.get("dir")), e.get("size", 0)
        top = stargate_zip.arc_unique((rel.rsplit("/", 1)[-1] if rel else (ls[1] if ls else share)) or "Files", used)
        if not is_dir:
            plan.append((top, share, rel, size, False))
            continue
        plan.append((top + "/", share, rel, 0, True))
        for sub, sz, d in walk_any(share, rel):
            plan.append((f"{top}/{sub}" + ("/" if d else ""), share, f"{rel}/{sub}" if rel else sub, sz, d))
            if len(plan) > ZIP_MAX_FILES:
                raise PathError(f"That's more than {ZIP_MAX_FILES:,} files. Choose fewer folders.")
    return plan


def default_zip_name(plan):
    tops = [p[0].rstrip("/") for p in plan if "/" not in p[0].rstrip("/")]
    return (tops[0] if len(tops) == 1 else f"{CFG['name']} files") + ".zip"


def zip_entries(plan):
    for arc, share, rel, size, is_dir in plan:
        if is_dir:
            yield arc, 0, 0, None
            continue

        def opener(share=share, rel=rel):
            ls = link_share(share)
            if not ls:
                full = resolve(share, rel)
                f = open(full, "rb")
                return f.read, f.close, os.fstat(f.fileno()).st_mtime
            p = LINKS.call(ls[0], "file", {"share": ls[1], "path": rel}, wait=120)
            if p.meta.get("status") != 200:
                p.rfile.read(p.length)
                p.consumed = True
                p.done.set()
                raise FileNotFoundError(rel)
            left = [p.length]

            def read(n):
                if left[0] <= 0:
                    return b""
                b = p.rfile.read(min(n, left[0]))
                left[0] -= len(b)
                if not b:
                    left[0] = 0
                return b

            def close():
                while left[0] > 0:  # stopped early: finish reading so the link stays in step
                    b = p.rfile.read(min(CHUNK, left[0]))
                    if not b:
                        break
                    left[0] -= len(b)
                p.consumed = True
                p.done.set()
            return read, close, p.meta.get("mtime")
        yield arc, size, 0, opener


def _cfg_int(key, default, low=1):
    try:
        return max(low, int(CFG.get(key) or default))
    except (TypeError, ValueError):
        return default


def places_on():
    """Places: where each photo was taken, kept in the hub's index. Off by default."""
    return IS_HUB and bool(CFG.get("places"))


def versions_on():
    return bool(VERSIONS) and CFG.get("versions", True) is not False


def share_for_path(full):
    """(share, rel) of a path inside one of this PC's shared folders, or None."""
    real = os.path.realpath(full)
    best = None
    for share, root in CFG["_shares"].items():
        root = os.path.realpath(root)
        if real.startswith(root + os.sep) and (best is None or len(root) > len(best[2])):
            best = (share, os.path.relpath(real, root).replace(os.sep, "/"), root)
    return (best[0], best[1]) if best else None


def keep_version(full, by=None, why="replaced"):
    """Move a file that's about to be replaced aside as an older version.
    True if it was; False (and the file untouched) if versions are off,
    it's not in a shared folder, or it couldn't be moved."""
    if not versions_on() or os.path.islink(full) or not os.path.isfile(full) or os.path.getsize(full) == 0:
        return False
    where = share_for_path(full)
    if not where:
        return False
    share, rel = where
    by_name = (STATE.devices().get(by) or {}).get("name") if by else None
    try:
        VERSIONS.keep(os.path.realpath(CFG["_shares"][share]), share, rel, full, by=by, by_name=by_name, why=why,
                      per_file=_cfg_int("versions_per_file", stargate_versions.DEFAULT_PER_FILE),
                      to_bin=send2trash if HAVE_TRASH else None)
    except OSError as e:
        print(f"  ! Couldn't keep the older version of {os.path.basename(full)}: {e}")
        return False
    drop_medium(full)
    return True


def replace_fn(by=None):
    """What place_file does with the file a Replace overwrites: kept as an
    older version when it can be, otherwise the Recycle Bin."""
    def gone(target):
        if keep_version(target, by=by, why="replaced"):
            return
        if not HAVE_TRASH:
            raise OSError("no Recycle Bin")
        send2trash(target)
    return gone if (versions_on() or HAVE_TRASH) else None


def drive_user_dev(user):
    return user[len("device-"):] if (user or "").startswith("device-") else None


def guard_note(dev, what):
    """A file saved over or deleted over the network drive by dev."""
    if not GUARD or CFG.get("guard", True) is False or not dev:
        return
    GUARD.set_limits(_cfg_int("guard_files", stargate_versions.GUARD_FILES, low=10),
                     _cfg_int("guard_minutes", stargate_versions.GUARD_MINUTES))
    if GUARD.note(dev, what):
        info = GUARD.all().get(dev) or {}
        name = (STATE.devices().get(dev) or {}).get("name") or "A device"
        log_event(None, "guard.paused", name, id=dev, files=info.get("count"))
        print(f"  ! {name} changed or deleted {info.get('count')} files over the network drive in "
              f"{info.get('minutes')} minutes: its drive is paused until you allow it again.")
        _HEALTH["t"] = 0


def guard_blocked(user):
    """The message a paused device's drive gets for any change, or None."""
    dev = drive_user_dev(user)
    if not GUARD or not dev or not GUARD.is_paused(dev):
        return None
    return ("Paused by Stargate: this device changed or deleted a lot of files in a few minutes. "
            "Check it, then allow it again on the hub (Devices).")


def drive_before_replace(final, from_dev):
    """A save over the network drive is about to replace a file."""
    keep_version(final, by=from_dev, why="drive")
    guard_note(from_dev, "saved over")


def versions_expire():
    """Versions older than versions_days move on to the computer's own Recycle Bin."""
    if not VERSIONS:
        return
    for r in VERSIONS.expired(_cfg_int("versions_days", stargate_versions.DEFAULT_DAYS)):
        # A folder no longer shared: its versions still move on, from where
        # they were kept; with nowhere to find them, the record goes.
        root = CFG["_shares"].get(r.get("share")) or r.get("root")
        if not root:
            VERSIONS.records.drop(r["id"])
            continue
        try:
            VERSIONS.purge(os.path.realpath(root), r, to_bin=send2trash if HAVE_TRASH else None)
        except Exception as e:  # noqa: BLE001 - keep the record, try again later
            print(f"  ! Versions: couldn't move an old version on: {e}")


def trash_days():
    try:
        return max(1, int(CFG.get("trash_days") or stargate_trash.DEFAULT_DAYS))
    except (TypeError, ValueError):
        return stargate_trash.DEFAULT_DAYS


def trash_record(computer, share, rel, by, tid, size, is_dir, where="trash"):
    parent, _, name = rel.strip("/").rpartition("/")
    by_name = (STATE.devices().get(by) or {}).get("name") if by else None
    rec = TRASH.add({"computer": computer, "share": share, "path": parent, "name": name, "tid": tid,
                     "size": size or 0, "dir": bool(is_dir), "by": by, "by_name": by_name, "where": where})
    log_event(by, "deleted", "/".join(x for x in (share, rel) if x), computer=computer,
              where=where if where != "trash" else None)
    return rec


def hub_trash(share, rel, by):
    """Move a file or folder from one of this PC's shared folders into the
    Trash; if that can't be done, into the Recycle Bin."""
    full = resolve(share, rel)
    DIRSIZE.invalidate(os.path.dirname(full))
    drop_medium(full)  # a restored photo just gets a new one
    if share == PC_SHARE:
        # This PC: straight to the computer's own Recycle Bin.
        if not HAVE_TRASH:
            raise PermissionError("Couldn't move it to the Recycle Bin (send2trash isn't installed)")
        size, is_dir = stargate_trash.tree_size(full), os.path.isdir(full)
        send2trash(full)
        return trash_record("hub", share, rel, by, None, size, is_dir, where="bin")
    root = os.path.realpath(CFG["_shares"][share])
    if full == root:
        raise PathError("Can't delete a shared folder itself")
    try:
        tid, size, is_dir = stargate_trash.move_in(root, full)
        return trash_record("hub", share, rel, by, tid, size, is_dir)
    except OSError:
        size, is_dir = stargate_trash.tree_size(full), os.path.isdir(full)
        if HAVE_TRASH:
            send2trash(full)
        elif CFG.get("allow_delete"):
            shutil.rmtree(full) if is_dir else os.remove(full)
        else:
            raise PermissionError("Couldn't move it to the Trash")
        return trash_record("hub", share, rel, by, None, size, is_dir, where="bin" if HAVE_TRASH else "gone")


def maintenance():
    """Hourly housekeeping on the hub: old Trash items move on to the
    Recycle Bin."""
    while True:
        time.sleep(60)
        for job in (trash_expire, versions_expire, storage_sample, renew_server_cert):
            try:
                job()
            except Exception as e:  # noqa: BLE001 - housekeeping must never stop the hub
                print(f"  ! {job.__name__}: {e}")
        time.sleep(3540)


def storage_sample():
    """Today's free space on each disk, once a day, for the sparkline."""
    if not HISTORY.has_today("hub"):
        HISTORY.add("hub", storage.report(CFG, CFG["_shares"], resolve)["disks"])
    for l in (LINKS.summary(include_cloud=False) if LINKS else []):
        if l.get("online") and not HISTORY.has_today(l["id"]):
            try:
                HISTORY.add(l["id"], LINKS.call_json(l["id"], "storage", {}, wait=30).get("disks") or [])
            except (LinkError, LinkOffline):
                pass


_WORKING = {"t": 0, "v": None}


def working_folders():
    """How much room Stargate's own folders take on the hub."""
    if _WORKING["v"] is not None and time.time() - _WORKING["t"] < 300:
        return _WORKING["v"]
    search = [os.path.join(SECRETS_DIR, n) for n in ("search.db", "search.db-wal", "search.db-shm")]
    trash = [stargate_trash.trash_root(r) for r in CFG["_shares"].values()]
    rows = [
        ("landing", "Landing zone", "Arrivals waiting for the virus check, and uploads in progress",
         [CFG["landing_dir"]]),
        ("thumbs", "Thumbnails", "Small encrypted pictures for the photo grid, kept between sessions; made again if cleared",
         [viewcache().thumbs]),
        ("view", "Viewed copies", "What open viewers need (previews and Drive files); removed when they close",
         [viewcache().view]),
        ("search", "Search index", "File names (and document words, if turned on) for search", search),
        ("trash", "Trash", "Deleted files kept for restore, in each shared folder", trash),
        ("secrets", ".secrets", "Settings, devices, certificates, hash cache, activity log", [SECRETS_DIR]),
    ]
    out = []
    for key, name, what, paths in rows:
        n = sum(storage.tree_bytes(p) for p in paths if os.path.exists(p))
        if key == "secrets":
            n -= sum(storage.tree_bytes(p) for p in search if os.path.exists(p))
        out.append({"key": key, "name": name, "what": what, "bytes": max(n, 0)})
    _WORKING.update(t=time.time(), v=out)
    return out


def scrub_should_wait():
    """Is anything going on that the scrub should keep out of the way of?
    (this used to be a second hub_busy() that the later one silently
    replaced, so downloads and uploads in progress didn't hold the scrub back.)"""
    if time.time() - LAST_BUSY[0] < float(CFG.get("scrub_quiet_seconds", 120)):
        return True
    if UPLOADS and UPLOADS.hashers:
        return True
    return hub_busy()


def scrub_note(cid, name, res):
    for p in SCRUB.record(cid, name, res):
        log_event("hub", "scrub.mismatch", f"{p['share']}/{p['path']}", computer=name)
        print(f"  ! Integrity check: {name}: {p['share']}/{p['path']} changed without being saved "
              "(same size and date, different contents)")


def scrub_loop():
    """Weekly, a few files a minute, only while the hub is quiet."""
    walker = stargate_scrub.Walker(lambda: dict(CFG["_shares"]), get_hashes(), hidden_name,
                                  every=float(CFG.get("scrub_days") or 7) * 86400)
    while True:
        time.sleep(float(CFG.get("scrub_tick") or 60))
        if CFG.get("scrub", True) is False or scrub_should_wait():
            continue
        per = max(1, min(int(CFG.get("scrub_files_per_minute") or 4), 60))
        every = float(CFG.get("scrub_days") or 7) * 86400
        walker.every = every
        try:
            if SCRUB.due("hub", every):
                # In the background queue, behind anything someone is waiting for
                res = stargate_queue.QUEUE.submit("scrub", walker.step, per, scrub_should_wait,
                                                  key=("scrub", "hub")).wait(3600)
                if res["checked"] or res["done"]:
                    scrub_note("hub", CFG["name"], res)
        except Exception as e:  # noqa: BLE001 - never stops the hub
            print(f"  ! integrity check: {e}")
        for l in (LINKS.summary(include_cloud=False) if LINKS else []):
            # Not a computer that dials out (the VM): its locked-down profile doesn't take
            # the scrub. Nor one that has said no (the Android app's read-only folders): asked
            # again only a day later. Before, each was asked every minute and refused every
            # minute, and the refusal ended the round, so the computers after it weren't asked.
            if (l.get("remote") or SCRUB_REFUSED.get(l["id"], 0) > time.time() or not l.get("online")
                    or not SCRUB.due(l["id"], every) or scrub_should_wait()):
                continue
            try:
                res = LINKS.call_json(l["id"], "scrub", {"budget": per, "every": every}, wait=60)
            except LinkError as e:
                if e.status in (400, 403, 404):  # it doesn't do the scrub
                    SCRUB_REFUSED[l["id"]] = time.time() + 86400
                    print(f"  Integrity check: {l.get('name', 'a linked computer')} doesn't take part ({e}).")
                else:
                    print(f"  ! integrity check: {l.get('name', 'a linked computer')}: {e}")
                continue
            except Exception as e:  # noqa: BLE001 - never stops the hub, nor the other computers
                print(f"  ! integrity check: {l.get('name', 'a linked computer')}: {e}")
                continue
            if res.get("checked") or res.get("done") or res.get("problems"):
                res["fine"] = [tuple(x) for x in res.get("fine", [])]
                scrub_note(l["id"], l.get("name", "Linked computer"), res)


def drive_trash(full, user):
    """A delete over the network drive: into the Trash, attributed to
    the device whose drive password was used."""
    real = os.path.realpath(full)
    for share, root in CFG["_shares"].items():
        root = os.path.realpath(root)
        if real.startswith(root + os.sep):
            dev = drive_user_dev(user)
            hub_trash(share, os.path.relpath(real, root).replace(os.sep, "/"), dev)
            INDEX.mark_dirty("hub")
            guard_note(dev, "deleted")
            return True
    return False


def trash_expire():
    """Items older than trash_days move on to the computer's own Recycle Bin."""
    if not TRASH:
        return
    for r in TRASH.expired(trash_days()):
        c = r.get("computer", "hub")
        try:
            if r.get("where") == "trash":
                if c == "hub":
                    root = CFG["_shares"].get(r["share"])
                    if root is not None:
                        stargate_trash.purge(root, r["tid"], to_bin=send2trash if HAVE_TRASH else None)
                else:
                    if not (LINKS and any(l["id"] == c and l["online"] for l in LINKS.summary(include_cloud=False))):
                        continue  # try again when it's on
                    LINKS.call_json(c, "purge", {"share": r["share"], "id": r["tid"], "to_bin": True})
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa: BLE001 - keep the record, try again later
            print(f"  ! Trash: couldn't move an old item on: {e}")
            continue
        TRASH.drop(r["id"])


def redact_encrypted(target):
    """Names inside encrypted Drive folders never reach the
    activity log; the folder itself is named, the file isn't."""
    t = str(target or "")
    if not (t.startswith("@link:") and CLOUD):
        return target
    try:
        lid, rest = t[6:].split(":", 1)
        folder, _, inner = rest.partition("/")
        a = CLOUD.accounts.get(lid)
        if a and inner and a.encrypted(folder):
            return f"@link:{lid}:{folder}/(a file in an encrypted folder)"
    except ValueError:
        pass
    return target


def unlink_local(lid, who):
    """Unlink a computer (or a phone's folders) on the home network: its
    files leave the index and its certificate stops working this second."""
    fps = STATE.cert_fps("link", lid)
    if SEARCH:
        SEARCH.forget(lid)
    lname = next((l["name"] for l in LINKS.summary() if l["id"] == lid), lid)
    ok = LINKS.unlink(lid)
    close_cert_connections(fps)
    if ok:
        log_event(who, "link.removed", lname, id=lid)
    return ok


def phone_links(dev):
    """The folder links a paired phone made (normally one)."""
    return [lid for lid, l in (LINKS.links() if LINKS else {}).items() if l.get("phone") == dev]


def adopt_phone_links():
    """Links made by the Android app before the hub noted which
    phone made them. The activity log says which phone asked; failing that,
    a paired phone with exactly the link's name. Done once per start; a link
    neither matches stays a linked computer, as before."""
    links = {lid: l for lid, l in LINKS.links().items() if not l.get("phone") and not l.get("remote")}
    if not links:
        return
    devs = STATE.devices()
    found = {}
    try:
        for ev in activity_log().read(limit=100000):
            lid = ev.get("id")
            if ev.get("do") == "link.phone" and lid in links and lid not in found and ev.get("who") in devs:
                found[lid] = ev["who"]
    except OSError:
        pass
    for lid, l in links.items():
        if lid in found:
            continue
        same = [k for k, d in devs.items() if not d.get("host") and d.get("name") == l.get("name")]
        if len(same) == 1:
            found[lid] = same[0]
    LINKS.set_phones(found)


def log_event(who, action, target="", **extra):
    """One line in the hub's local activity log (.secrets/activity.jsonl)."""
    target = redact_encrypted(target)
    try:
        return activity_log().add(who, action, target, **extra)
    except OSError as e:
        print(f"  ! Couldn't write the activity log: {e}")


# ================================================================ the remote channel
#
# Some computers can't accept a connection at all: a cloud VM joins the
# tailnet as a client only. So it runs Stargate as a linked computer in the
# "vm-outbound" profile (stargate_remote) and dials out to the hub, and the
# hub sends its requests down those connections, the same way a linked
# laptop works. What the hub adds for it lives here:
#
#   * a second listener, the "channel", bound to the hub's own overlay
#     address only (never 0.0.0.0, never the home network), that speaks the
#     link protocol and nothing else, and only to computers linked over it,
#     each with its own certificate;
#   * remote link codes, and the owner's approval (PIN) before anything is
#     asked of a newly linked remote computer;
#   * deposit-only folders: the VM's Inbox takes files and never shows them;
#   * "Remove remote access": the certificate here, and the VM's node on the
#     tailnet, each done and checked, with a partial failure said plainly.
# Everything fails closed: if a check can't be made, the answer is no.

class DepositOnly(PermissionError):
    pass


class RemoteQuarantined(Exception):
    pass


CHANNEL_PORT = 8767
CHANNEL_PATHS = ("/link/hello", "/link/poll", "/link/reply/", "/link/data/", "/link/cert", "/link/leave")
CHANNEL = None                    # the channel listener (ChannelServer) once it's up
CHANNEL_OVERLAY = None            # stargate_overlay.Watch on the hub, while the channel is on
CHANNEL_STATE = {"listening": False, "problem": None}
CHANNEL_LIMITER = Limiter()       # its own, stricter limiter (3 free tries, 10 failures in 10 minutes)
CHANNEL_LIMITER.free, CHANNEL_LIMITER.cap = 3, 10
CHANNEL_LOG_RATE = Rate(1, 300)   # a refused address is logged at most every 5 minutes
REMOTE_RATE = Rate(30)            # Remote computers: approve, remove, new code, per device per minute
REMOTE_READ_RATE = Rate(120)      # ... and reading its state
CHANNEL_SEEN = {}                 # link id -> when its connect was last logged
_PEER_REFRESH = [0.0]
INTERRUPTED = "Interrupted"
QUARANTINED = "Quarantined on"


def channel_cfg(cfg=None):
    """The channel's settings when it's turned on, else None (the default:
    remote access is off until you turn it on)."""
    c = (cfg if cfg is not None else CFG or {}).get("remote_channel") or {}
    return c if c.get("enabled") else None


def channel_problems(cfg):
    """Why the channel can't start safely, as a list (empty: fine)."""
    c = channel_cfg(cfg) or {}
    bad = []
    addr = str(c.get("address") or "")
    if not stargate_remote.overlay_host(addr):
        bad.append(f"remote_channel.address must be this hub's overlay IPv4 address (100.x.y.z), not {addr!r}")
    try:
        port = int(c.get("port") or CHANNEL_PORT)
    except (TypeError, ValueError):
        port = 0
    if not 1024 <= port <= 65535 or port in (cfg.get("_port"), cfg.get("_drive_port")):
        bad.append("remote_channel.port must be a free port from 1024 to 65535, not the hub's own ports")
    if not cfg.get("https") or not HAVE_CRYPTO or not stargate_mtls:
        bad.append("the remote channel needs https and device certificates (the 'cryptography' package)")
    return bad


def channel_address():
    c = channel_cfg()
    return str(c["address"]) if c else None


def channel_port():
    c = channel_cfg() or {}
    return int(c.get("port") or CHANNEL_PORT)


def is_deposit(share):
    """A folder on a remote computer that takes files and never shows them."""
    if not (isinstance(share, str) and share.startswith("@link:")) or LINKS is None:
        return False
    ls = link_share(share)
    return bool(ls and ls[1] in LINKS.deposit.get(ls[0], ()))


def deposit_guard(share):
    if is_deposit(share):
        raise DepositOnly("This Inbox takes files but never shows them, not even ones you just sent.")


def is_remote_link(lid):
    return LINKS is not None and LINKS.is_remote(lid)


def overlay_state():
    return CHANNEL_OVERLAY.state if CHANNEL_OVERLAY else {"up": None}


def channel_admit(ip, local):
    """Before a TLS handshake on the channel: the connection must come over
    the overlay, to our overlay address, from a node the hub's own tailnet
    client knows. Returns None if fine, else why not."""
    if not overlay.in_overlay(ip):
        return "not-overlay"
    if (local or "").split("%")[0] != channel_address():
        return "wrong-address"
    st = overlay_state()
    if not st.get("up") or not overlay.peer_with_ip(st, ip):
        # The overlay may have just come back, or the node just joined: ask
        # the local client again (at most every 5 s; never the coordinator).
        if CHANNEL_OVERLAY and time.time() - _PEER_REFRESH[0] > 5:
            _PEER_REFRESH[0] = time.time()
            st = CHANNEL_OVERLAY.check()
        if not st.get("up"):
            return "overlay-down"
        if not overlay.peer_with_ip(st, ip):
            return "not-a-peer"
    return None


def channel_log(who, action, key=None, **extra):
    """Connects, refusals, approvals and removals: who and when, never
    file names or content. `key` limits repeats."""
    if key is None or CHANNEL_LOG_RATE.allow(key):
        log_event(who, action, **extra)


def channel_seen(lid, ip):
    """Remember which tailnet node a remote computer connects from (for
    removal and its check), and log a connect every 10 minutes at most."""
    now = time.time()
    if now - CHANNEL_SEEN.get(lid, 0) < 600:
        return
    CHANNEL_SEEN[lid] = now
    node = overlay.peer_with_ip(overlay_state(), ip) or {}
    l = LINKS.links().get(lid) or {}
    if (l.get("overlay_ip"), l.get("overlay_node")) != (ip, node.get("id") or l.get("overlay_node")):
        with STATE.lock:
            STATE.reload(force=True)
            rec = STATE.data.get("links", {}).get(lid)
            if rec is not None:
                rec.update(overlay_ip=ip, overlay_node=node.get("id") or rec.get("overlay_node"),
                           overlay_name=node.get("name") or rec.get("overlay_name"))
                STATE.save()
    channel_log(lid, "remote.connect", ip=ip, node=node.get("name") or "")


def overlay_half(rec, st=None):
    """The tailnet side of one remote computer: "present", "absent" or "unknown"."""
    st = st or overlay_state()
    if not st.get("up"):
        return "unknown"
    ip, node = rec.get("overlay_ip"), rec.get("overlay_node")
    for p in st.get("peers") or []:
        if (node and p.get("id") == node) or (ip and ip in p.get("ips", [])):
            return "present"
    return "absent"


def remote_remove(lid, by):
    """"Remove remote access", both halves, each checked:
    (1) the certificate here: the link and its certificate go, and every
        open channel connection that used it is closed at once;
    (2) the VM's node on the tailnet: removed by "revoke_cmd" if one is set
        (for example a script that calls the coordinator's API), else by
        the VM's owner (Disconnect on the VM platform) or in the admin
        console. Then the hub's own tailnet client is asked whether the node
        is still there."""
    l = dict(LINKS.links().get(lid) or {})
    if not l or not l.get("remote"):
        raise FileNotFoundError
    fps = STATE.cert_fps("link", lid)
    LINKS.unlink(lid)
    if SEARCH:
        SEARCH.forget(lid)
    if INDEX:
        INDEX.devs.pop(lid, None)
    close_cert_connections(fps)
    CHANNEL_SEEN.pop(lid, None)
    cert_ok = not any(cert_owner(fp) for fp in fps) and lid not in LINKS.links()
    rec = {"id": lid, "name": l.get("name", ""), "at": int(time.time()), "by": by,
           "overlay_ip": l.get("overlay_ip"), "overlay_node": l.get("overlay_node"),
           "overlay_name": l.get("overlay_name"), "cert": "revoked" if cert_ok else "failed"}
    cmd, ran = (channel_cfg() or {}).get("revoke_cmd"), None
    if cmd and (rec["overlay_node"] or rec["overlay_ip"]):
        argv = [str(a).replace("{node}", str(rec["overlay_node"] or "")).replace("{ip}", str(rec["overlay_ip"] or ""))
                .replace("{name}", str(rec["overlay_name"] or "")) for a in (cmd if isinstance(cmd, list) else [cmd])]
        try:
            r = stargate_proc.run(argv, capture_output=True, text=True, timeout=60)
            ran = r.returncode == 0
            rec["overlay_cmd"] = "ok" if ran else f"exit {r.returncode}"
        except (OSError, subprocess.SubprocessError) as e:
            ran = False
            rec["overlay_cmd"] = type(e).__name__
    elif not (rec["overlay_node"] or rec["overlay_ip"]):
        rec["overlay_cmd"] = "never-connected"
    else:
        rec["overlay_cmd"] = "manual"
    half = "absent"
    if rec["overlay_ip"] or rec["overlay_node"]:
        deadline = time.time() + (20 if ran else 2)
        while True:
            st = CHANNEL_OVERLAY.check() if CHANNEL_OVERLAY else overlay.status()
            half = overlay_half(rec, st)
            if half != "present" or time.time() > deadline:
                break
            time.sleep(1)
    rec["overlay"] = {"absent": "removed", "present": "still-present", "unknown": "unknown"}[half]
    with STATE.lock:
        STATE.reload(force=True)
        old = [r for r in STATE.data.get("remote_removed") or [] if r.get("id") != lid]
        STATE.data["remote_removed"] = old[-49:] + [rec]
        STATE.save()
    log_event(by, "remote.removed", lid, cert=rec["cert"], overlay=rec["overlay"])
    return rec


def remote_recheck():
    """Settings shows both halves; a tailnet half that wasn't confirmed is
    checked again each time the page is opened."""
    st = overlay_state()
    changed = False
    with STATE.lock:
        STATE.reload(force=True)
        for r in STATE.data.get("remote_removed") or []:
            if r.get("overlay") != "removed" and st.get("up"):
                now = "removed" if overlay_half(r, st) == "absent" else "still-present"
                if now != r.get("overlay"):
                    r["overlay"] = now
                    changed = True
        if changed:
            STATE.save()
        return list(STATE.data.get("remote_removed") or [])


def remote_report():
    """Settings > Devices > Remote computers."""
    c = channel_cfg()
    st = overlay_state()
    me = st.get("self") or {}
    links = []
    for l in LINKS.summary(include_cloud=False):
        if not l.get("remote"):
            continue
        rec = LINKS.links().get(l["id"]) or {}
        links.append({**l, "cert": "waiting-for-approval" if l.get("pending") else ("active" if rec.get("certs") else "none"),
                      "overlay": overlay_half(rec, st) if (rec.get("overlay_ip") or rec.get("overlay_node")) else "not-seen"})
    return {
        "enabled": bool(c), "address": channel_address(), "port": channel_port() if c else None,
        "listening": CHANNEL_STATE["listening"], "problem": CHANNEL_STATE["problem"],
        "revoke_cmd": bool((c or {}).get("revoke_cmd")),
        "overlay": {"installed": st.get("installed"), "up": st.get("up"), "backend": st.get("backend"),
                    "coordinator": st.get("coordinator") or {"kind": "unknown"}, "checked": st.get("checked"),
                    "key_expiry": me.get("key_expiry"), "key_days_left": me.get("key_days_left"),
                    "key_problem": overlay.key_problem(st), "tags": me.get("tags") or []},
        "computers": links, "removed": remote_recheck() if c else [],
    }


def remote_link_code():
    """A one-time code for a remote computer: it carries the channel's
    overlay address, not the home-network one, and works only there."""
    return make_link_code(LINKS.new_code(remote=True), channel_port(), host=channel_address())


def deposit_status(it):
    """How a deposit went, in one word: delivered, quarantined (on either
    side), interrupted (the remote computer went offline before it said),
    failed, or checking."""
    st, detail = it.get("status"), str(it.get("detail") or "")
    if st == "delivered":
        return "delivered"
    if st in ("blocked", "held") or QUARANTINED in detail:
        return "quarantined"
    if INTERRUPTED in detail:
        return "interrupted"
    return "failed" if st == "error" else "checking"


def remote_approve(lid, by):
    ok = LINKS.approve(lid) if is_remote_link(lid) else False
    if ok:
        log_event(by, "remote.approved", lid)
    return ok


def start_channel():
    """Bind the channel to the overlay address once the hub's tailnet
    client has it. Until then (or if it goes away) wait with backoff: never
    fall back to another address."""
    global CHANNEL_OVERLAY

    def changed(st):
        log_event("hub", "overlay.up" if st.get("up") else "overlay.down")
        if not st.get("up"):
            # Fail closed: the tailnet is down here, so every open channel
            # connection goes too (new ones are refused until it's back).
            close_cert_connections([fp for lid, l in LINKS.links().items() if l.get("remote")
                                    for fp in STATE.cert_fps("link", lid)])
    CHANNEL_OVERLAY = overlay.Watch(on_change=changed, every=int((channel_cfg() or {}).get("overlay_check_seconds") or 15))
    CHANNEL_OVERLAY.check()
    CHANNEL_OVERLAY.start()

    def run():
        global CHANNEL
        addr, delay = channel_address(), overlay.BACKOFF_MIN
        while True:
            if offline():
                CHANNEL = None
                CHANNEL_STATE.update(listening=False, problem="Stargate's connection is off on the hub")
                time.sleep(2)
                continue
            if overlay.address_is_mine(addr):
                try:
                    srv = ChannelServer((addr, channel_port()), Handler)
                    srv.contexts = MTLS_CTX
                    CHANNEL = srv
                    CHANNEL_STATE.update(listening=True, problem=None)
                    log_event("hub", "remote.listening", ip=addr)
                    srv.serve_forever()
                except OSError as e:
                    CHANNEL_STATE.update(listening=False, problem=f"Couldn't listen on {addr}:{channel_port()}: {e.strerror}")
            else:
                CHANNEL_STATE.update(listening=False, problem=f"Waiting for the overlay address {addr} on this PC")
            time.sleep(delay)
            delay = min(overlay.BACKOFF_MAX, delay * 2)
    threading.Thread(target=run, name="stargate-channel", daemon=True).start()


def cmd_remote(args):
    """Hub-side commands for remote computers."""
    global CHANNEL_OVERLAY
    if args.remote_link:
        if not channel_cfg():
            return print('Turn the remote channel on first ("remote_channel" in config.json, see deploy/vm-outbound/README.md).')
        print("  On the remote computer, run (once, within 10 minutes):")
        print(f"    python3 stargate.py --link {remote_link_code()}")
        return print("  Then approve it here with  --remote-approve ID  (or in the app: Devices).")
    if args.remote_approve:
        if remote_approve(args.remote_approve, "hub"):
            return print(f"Approved {LINKS.name_of(args.remote_approve)}. It is asked for nothing until now; from its next call it is.")
        return print("No remote computer waiting for approval with that id. See --remote-status.")
    if args.remote_remove:
        CHANNEL_OVERLAY = overlay.Watch()
        try:
            rec = remote_remove(args.remote_remove, "hub")
        except FileNotFoundError:
            return print("No remote computer with that id. See --remote-status.")
        print(f"Certificate: {rec['cert']}.  Tailnet node: {rec['overlay']} ({rec.get('overlay_cmd')}).")
        if rec["overlay"] != "removed":
            print("  The tailnet half isn't confirmed. Ask the VM's owner to disconnect the VM from the tailnet,")
            print("  or remove it at login.tailscale.com > Machines > the VM > Remove. Then run --remote-status.")
        return
    CHANNEL_OVERLAY = overlay.Watch()
    CHANNEL_OVERLAY.check()
    r = remote_report()
    o = r["overlay"]
    print(f"  Remote channel: {'on, ' + str(r['address']) + ':' + str(r['port']) if r['enabled'] else 'off'}")
    print(f"  Tailnet on this PC: {'up' if o.get('up') else 'DOWN'} ({o.get('backend') or 'client not found'}), "
          f"coordinator: {(o.get('coordinator') or {}).get('label', 'unknown')}")
    for l in r["computers"]:
        print(f"  {l['id']}  {l['name']:<24} {'WAITING FOR APPROVAL (--remote-approve ' + l['id'] + ')' if l.get('pending') else 'approved'}"
              f"  tailnet: {l['overlay']}")
    for x in r["removed"]:
        print(f"  removed {x['id']} {x.get('name', '')}: certificate {x['cert']}, tailnet node {x.get('overlay')}")


class Handler(stargate_guests.GuestRoutes, http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def send_response(self, code, message=None):
        # Same as the standard one, minus the "Server:" header that would
        # name the software to anyone on the network.
        self.log_request(code)
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())

    def log_message(self, fmt, *args):
        if os.environ.get("STARGATE_DEBUG"):
            super().log_message(fmt, *args)

    # helpers -----------------------------------------------------------
    def client_ip(self):
        return self.client_address[0]

    def client_cert(self):
        """(kind, id, fingerprint) for the valid certificate this connection
        presented, or None. Checked on every request, so a certificate
        revoked mid-connection stops working at once."""
        if not hasattr(self, "_cert_fp"):
            self._cert_fp = stargate_mtls.peer_fp(self.connection) if (stargate_mtls and CFG.get("https")) else None
        if not self._cert_fp:
            return None
        owner = cert_owner(self._cert_fp)
        if not owner:
            return None
        if owner[1] and not CFG.get("_away"):
            STATE.cert_used(owner[0], owner[1], self._cert_fp)
        return owner[0], owner[1], self._cert_fp

    def cert_status(self, dev=None):
        """What the app shows about certificates on this device."""
        st = {"required": mtls_on(), "present": bool(self.client_cert()), "local": cert_exempt(self.client_ip())}
        until = mtls_transition_until() if st["required"] else 0
        if until:
            st["transition_until"] = until
        if dev and not CFG.get("_away"):
            d = STATE.devices().get(dev) or {}
            certs = d.get("certs") or []
            st["have"] = bool(certs)
            if certs:
                st["expires"] = certs[-1].get("exp")
            st["can_get"] = d.get("enroll_until", 0) > time.time()
        return st

    def local_addr(self):
        """The address of this computer the request arrived on."""
        try:
            return self.connection.getsockname()[0]
        except (OSError, AttributeError, IndexError):
            return None

    def cookie(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k == name:
                    return v
        return None

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        # experimental: nothing on a Stargate page may use the camera, microphone,
        # location or other devices, even if a viewed file tried to.
        self.send_header("Permissions-Policy", PERMISSIONS_POLICY)
        if CFG.get("https"):
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def send_json(self, obj, status=200, extra_headers=None, squeeze=False):
        if squeeze:
            # Big folder listings, compact and (if the browser takes it)
            # gzipped: 10,000 files is ~1.2 MB of JSON, ~0.15 MB gzipped, so a
            # phone on Wi-Fi gets the folder several times sooner. Only for
            # answers to the page's own POSTs (they need the X-Stargate header,
            # so another site can't make a browser ask for them and watch sizes).
            body = json.dumps(obj, separators=(",", ":")).encode()
        else:
            body = json.dumps(obj).encode()
        gz = squeeze and len(body) > 16384 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            body = gzip.compress(body, 5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def error_json(self, status, msg):
        self.send_json({"error": msg}, status)

    def read_json(self, limit=64 * 1024):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise PathError("Request too large")
        raw = self.rfile.read(n) if n else b""
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            raise PathError("Bad request")
        if not isinstance(data, dict):
            raise PathError("Bad request")
        return data

    def drain(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64 * CHUNK:
            self.close_connection = True
            return
        while n > 0:
            chunk = self.rfile.read(min(CHUNK, n))
            if not chunk:
                break
            n -= len(chunk)

    def parsed(self):
        u = urllib.parse.urlsplit(self.path)
        return urllib.parse.unquote(u.path), urllib.parse.parse_qs(u.query)

    def session_cookie(self, value, max_age=31536000):
        secure = "; Secure" if CFG.get("https") else ""
        return {"Set-Cookie": f"{COOKIE}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Strict{secure}"}

    def same_origin_write(self):
        """CSRF guard for anything that changes state: the request must come
        from our own page (custom header + matching Origin)."""
        if self.headers.get("X-Stargate") != "1":
            return False
        origin = self.headers.get("Origin")
        if origin:
            return urllib.parse.urlsplit(origin).netloc.lower() == (self.headers.get("Host") or "").lower()
        return True

    # routing -----------------------------------------------------------
    def do_GET(self):
        self.route("GET")

    def do_HEAD(self):
        self.route("HEAD")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def route(self, method):
        _REQ.in_request, _REQ.pc_ok = True, False  # This PC only for its owner, on this computer
        _REQ.dev, _REQ.write_shares = None, set()  # whose folder rules apply
        self.alive = None  # guests: a check that the link still works, made during long downloads
        if self.path.startswith(("/f/", "/z/", "/api/up", "/g/f/", "/g/z/")):
            LAST_BUSY[0] = time.time()  # the integrity scrub keeps out of the way
        try:
            if offline() and not self.on_this_computer():
                self.close_connection = True
                return self.error_json(503, "Stargate's connection is off on the hub")
            if getattr(self.server, "channel", False):
                return self.channel_route(method)
            if CFG.get("lan_only", True) and not is_lan(self.client_ip()):
                self.close_connection = True
                return self.error_json(403, "Only devices on your local network can connect")
            if not host_allowed(self.headers.get("Host"), self.local_addr()):
                self.close_connection = True
                return self.error_json(421, "Unknown host name")
            path, q = self.parsed()
            if path == "/share-in" and method == "POST":
                # The share sheet, when the page's service worker isn't running
                # yet: nothing is read or kept; the page says to try again.
                self.drain()
                self.close_connection = True
                self.send_response(303)
                self.send_header("Location", "/#/share")
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return None
            if method in ("POST", "PUT") and not self.same_origin_write():
                self.drain()
                return self.error_json(403, "Blocked cross-site request")
            if method in ("GET", "HEAD"):
                if path == "/ca.crt":
                    return self.serve_ca(head=(method == "HEAD"))
                if not path.startswith(("/api/", "/f/", "/t/", "/p/", "/v/", "/link/", "/z/", "/g/")):
                    return self.serve_static(path, head=(method == "HEAD"))
            if (mtls_on() and path not in CERTLESS_PATHS and not path.startswith(("/api/cert/p12/", "/g/"))
                    and not cert_exempt(self.client_ip()) and not self.client_cert() and not mtls_transition_until()):
                # Let in for pairing, but without its certificate: pairing and
                # getting the certificate only.
                self.drain()
                self.close_connection = True
                return self.send_json({"error": "This device needs its Stargate certificate. See Set up this device.",
                                       "cert": True}, 403)
            if path.startswith("/link/") and LINKS:
                return self.link_route(path, method)
            if path.startswith("/g/"):
                return self.guest_route(path, method, q)
            if path == "/api/me":
                # Unpaired devices learn nothing here, not even the PC's name.
                dev = self.device()
                me = {"authed": True, "name": CFG["name"], "version": VERSION, "role": STATE.role(dev)} if dev else {"authed": False}
                if stargate_mtls and CFG.get("https"):
                    me["cert"] = self.cert_status(dev)
                return self.send_json(me)
            if path == "/api/login" and method == "POST":
                return self.api_login()
            if path == "/api/pair/redeem" and method == "POST":
                return self.api_redeem()
            if path == "/api/moved/redeem" and method == "POST":
                return self.api_moved_redeem()
            if path.startswith("/api/clip") and self.app_auth():
                self.dev_id = None
                return self.clip_route(path, method, "This computer's app", "app")
            if path == "/api/app/send" and method == "POST" and self.app_auth():
                # stargate.py --send (or Send to > Stargate) on the hub PC itself
                self.dev_id = None
                return self.receive_sent("hub", CFG.get("name") or HOSTNAME)
            if path == "/api/app/signin" and method == "POST" and self.app_auth():
                # The launcher opens this computer's browser signed in.
                page = str(self.read_json().get("page") or "")
                return self.send_json({"url": stargate_control.app_signin(sys.modules[__name__], page)})
            dev = self.device()
            if not dev:
                self.drain()
                return self.error_json(401, "Please log in")
            self.dev_id = dev
            self.role = STATE.role(dev)
            _REQ.pc_ok = self.local_owner()
            _REQ.dev = dev
            if path.startswith("/api/local/") or path.startswith("/api/text/") or path == "/api/dirsize":
                return self.local_route(path, method)
            if self.role != "full" and not view_allowed(method, path):
                self.drain()
                return self.send_json({"error": "This device can view and save files, but not change anything. "
                                                "Ask the owner to make it a Full device under Devices.", "role": "view"}, 403)
            if path.startswith("/api/clip"):
                d = STATE.devices().get(dev, {})
                if not d.get("clip", True) and self.local_owner():
                    # The owner's browser on the hub PC itself is let in
                    # (and marked so under Devices). Other devices still need it
                    # turned on for them with the PIN.
                    STATE.set_device(dev, clip=True)
                    d = STATE.devices().get(dev, {})
                if not d.get("clip", True):
                    self.drain()
                    return self.send_json({"error": "The shared clipboard is off for this device. Turn it on for it "
                                                    "under Devices (needs the PIN).", "clip_off": True}, 403)
                return self.clip_route(path, method, d.get("name", "A device"), dev)
            if path == "/api/logout" and method == "POST":
                self.drain()
                if STATE.devices().get(dev, {}).get("certs"):
                    STATE.sign_out(dev)  # keeps its certificate: the PIN signs it back in
                else:
                    STATE.revoke(dev)
                STEPUP.drop(dev)
                return self.send_json({"ok": True}, extra_headers=self.session_cookie("", 0))
            if path == "/api/stepup" and method == "POST":
                return self.api_stepup()
            if path == "/api/cert" and method == "GET":
                return self.send_json(self.cert_status(dev))
            if path == "/api/cert/new" and method == "POST":
                return self.api_cert_new()
            if path == "/api/cert/csr" and method == "POST":
                return self.api_cert_csr()
            if path.startswith("/api/cert/p12/") and method == "GET":
                return self.api_cert_p12(path.rsplit("/", 1)[1])
            if path == "/api/security" and method == "POST":
                return self.api_security()
            if path == "/api/links/device" and method == "POST":
                return self.api_link_device()
            if path == "/api/hub/info" and method == "GET":
                if str(self.headers.get("User-Agent", "")).startswith("Stargate-Android/") and \
                        (STATE.devices().get(dev) or {}).get("app") != "android":
                    STATE.set_device(dev, app="android")  # so pipelines can offer this phone
                return self.send_json({"name": CFG["name"], "macs": hub_macs(), "port": CFG["_port"],
                                       "upload_share": CFG.get("upload_share"), "version": VERSION, "role": self.role})
            if path == "/api/inbox" and method == "GET":
                return self.api_inbox()
            if path == "/api/inbox/file" and method == "GET":
                return self.api_inbox_file()
            if path == "/api/inbox/done" and method == "POST":
                return self.api_inbox_done()
            # Reading the activity log needs no PIN again for the owner
            # in a browser on the hub PC itself (the Starmap's flight log).
            if method == "POST" and path in STEPUP_PATHS and not STEPUP.ok(dev) \
                    and not (path == "/api/activity" and self.local_owner()):
                self.drain()
                return self.send_json({"error": "Type your PIN to confirm this.", "stepup": True}, 403)
            if path == "/api/shares" and method == "GET":
                return self.api_shares()
            if path == "/api/live" and method == "GET":
                return self.api_live(("dev", dev))
            if path == "/api/live/watch" and method == "POST":
                return self.api_live_watch()
            if path == "/api/list" and method == "POST":
                return self.api_list()
            if path == "/api/upload" and method == "PUT":
                return self.api_upload()
            if path == "/api/upload/check" and method == "POST":
                return self.api_upload_check()
            if path == "/api/up/start" and method == "POST":
                return self.api_up_start()
            if path == "/api/up/chunk" and method == "PUT":
                return self.api_up_chunk()
            if path == "/api/up/finish" and method == "POST":
                return self.api_up_finish()
            if path == "/api/up/cancel" and method == "POST":
                uid = str(self.read_json().get("uid", ""))
                UPLOADS.cancel(uid, self.dev_id)
                INCOMING.end("c:" + uid, ok=False)
                return self.send_json({"ok": True})
            if path == "/api/check" and method == "POST":
                return self.api_check()
            if path == "/api/check/hash" and method == "POST":
                return self.api_check_hash()
            if path == "/api/presence" and method == "POST":
                return self.api_presence()
            if path == "/api/jobs" and method == "GET":
                return self.api_jobs()
            if path == "/api/jobs" and method == "POST":
                return self.api_jobs_add()
            if path == "/api/jobs/action" and method == "POST":
                return self.api_jobs_action()
            if path == "/api/mkdir" and method == "POST":
                return self.api_mkdir()
            if path == "/api/delete" and method == "POST":
                return self.api_delete()
            if path == "/api/zip" and method == "POST":
                return self.api_zip()
            if path.startswith("/z/") and method == "GET":
                return self.serve_zip(path[3:].split("/", 1)[0], self.dev_id)
            if path == "/api/collections" and method == "GET":
                return self.send_json({"favs": resolve_refs(COLL.favs()), "albums": [
                    {**a, "cover": ref_handle(a.get("cover"))} for a in COLL.albums()]})
            if path == "/api/favs" and method == "POST":
                data = self.read_json(limit=512 * 1024)
                refs = make_refs(self, data.get("items"))
                COLL.set_fav(refs, bool(data.get("on", True)))
                if data.get("on", True):
                    fingerprint_refs(refs)
                return self.send_json({"ok": True})
            if path.startswith("/api/albums/") and method == "POST":
                return self.api_albums(path[len("/api/albums/"):])
            if path == "/api/trash" and method == "GET":
                return self.api_trash()
            if path in ("/api/trash/restore", "/api/trash/purge", "/api/trash/empty") and method == "POST":
                return self.api_trash_action(path.rsplit("/", 1)[1])
            if path == "/api/rename" and method == "POST":
                return self.api_rename()
            if path == "/api/versions" and method == "POST":
                return self.api_versions()
            if path == "/api/versions/restore" and method == "POST":
                return self.api_versions_restore()
            if path == "/api/versions/file" and method in ("GET", "HEAD"):
                return self.api_versions_file(q, head=method == "HEAD")
            if path == "/api/guard/resume" and method == "POST":
                return self.api_guard_resume()
            if path == "/api/rotate" and method == "POST":
                return self.api_rotate()
            if path == "/api/scrub" and method == "GET":
                return self.send_json({**SCRUB.public(), "on": CFG.get("scrub", True) is not False,
                                       "days": float(CFG.get("scrub_days") or 7), "busy": hub_busy()})
            if path in ("/api/scrub/dismiss", "/api/scrub/now") and method == "POST":
                data = self.read_json()
                if path.endswith("now"):
                    SCRUB.restart()
                    return self.send_json({"ok": True})
                ok = SCRUB.dismiss(str(data["key"]) if data.get("key") else None)
                if ok:
                    log_event(self.dev_id, "scrub.dismissed", str(data.get("key") or "all").split("|", 1)[-1])
                return self.send_json({"ok": ok})
            if path == "/api/move" and method == "POST":
                return self.api_move()
            if path == "/api/storage" and method == "GET":
                return self.api_storage()
            if path in ("/api/view/done", "/api/view/alive") and method == "POST":
                return self.api_view_done(alive=path.endswith("alive"))
            if path == "/api/cache/browser" and method == "POST":
                self.drain()  # this browser's own copies (thumbnails); the hub keeps nothing about it
                return self.send_json({"ok": True, "removed": 0}, extra_headers={"Clear-Site-Data": '"cache"'})
            if path in ("/api/cache/clear", "/api/cache/cap") and method == "POST":
                return self.api_cache(path.rsplit("/", 1)[1])
            if path == "/api/storage/folder" and method == "POST":
                return self.api_storage_folder()
            if path == "/api/storage/limit" and method == "POST":
                return self.api_storage_limit()
            if path == "/api/storage/copies" and method == "GET":
                return self.send_json(copies_report())
            if path == "/api/storage/refresh" and method == "POST":
                return self.api_storage_refresh()
            if path == "/api/handover/approve" and method == "POST":
                return self.api_handover(True)
            if path == "/api/handover/decline" and method == "POST":
                return self.api_handover(False)
            if path == "/api/cloud" and method == "GET":
                return self.send_json(self.cloud_state())
            if path == "/api/proton" and method == "GET":
                return self.send_json(self.proton_state())
            if path.startswith("/api/proton/") and method == "POST":
                return self.api_proton(path[len("/api/proton/"):])
            if path.startswith("/api/cloud/") and method == "POST":
                return self.api_cloud(path[len("/api/cloud/"):])
            if path == "/api/offload" and method == "GET":
                return self.send_json(self.offload_state())
            if path == "/api/drives" and method == "GET":
                return self.send_json(drives_state())
            if path == "/api/health" and method == "GET":
                fresh = "fresh" in q and HEALTH_RATE.allow(self.dev_id)
                return self.send_json({**health_report(fresh=fresh), "autobackup": autobackup_state()})
            if path == "/api/recovery" and method == "GET":
                return self.send_json(recovery_info(with_paths=self.local_owner()))
            if path == "/api/autobackup" and method == "GET":
                return self.send_json(autobackup_state())
            if path.startswith("/api/autobackup/") and method == "POST":
                return self.api_autobackup(path.rsplit("/", 1)[1])
            if path in ("/api/drives/save", "/api/drives/eject", "/api/drives/forget") and method == "POST":
                return self.api_drives(path.rsplit("/", 1)[1])
            if path == "/api/pipelines" and method == "GET":
                return self.send_json(pipelines_state(self.role))
            if path == "/api/pipelines/mine" and method == "GET":
                return self.send_json({"pipelines": phone_pipelines(self.dev_id)})
            if path == "/api/pipelines/phone" and method == "POST":
                return self.api_pipeline_phone()
            if path.startswith("/api/pipelines/") and method == "POST":
                return self.api_pipelines(path.rsplit("/", 1)[1])
            if path in ("/api/offload/save", "/api/offload/delete", "/api/offload/run", "/api/offload/preview",
                        "/api/offload/originals", "/api/offload/ack", "/api/offload/dry") and method == "POST":
                return self.api_offload(path.rsplit("/", 1)[1])
            if path == "/api/search" and method == "POST":
                return self.api_search()
            if path == "/api/memories" and method == "GET":
                return self.api_memories()
            if path == "/api/places" and method == "GET":
                return self.api_places()
            if path == "/api/timeline" and method == "POST":
                return self.api_timeline()
            if path == "/api/meta" and method == "POST":
                return self.api_meta()
            if path == "/api/meta/purge" and method == "POST":
                return self.api_purge()
            if path == "/api/send" and method == "POST":
                return self.api_send()
            if path == "/api/copyin" and method == "POST":
                return self.api_copyin()
            if path == "/api/links" and method == "GET":
                return self.send_json({"links": [{**l, "version": LINK_VERSIONS.get(l["id"]),
                                                  "version_warning": version_mismatch(LINK_VERSIONS.get(l["id"]))
                                                  if l["id"] in LINK_VERSIONS else None}
                                                 for l in LINKS.summary(include_cloud=False)], "version": VERSION})
            if path == "/api/links/new" and method == "POST":
                return self.api_link_new()
            if path in ("/api/remote/new", "/api/remote/approve", "/api/remote/remove") and method == "POST" \
                    or path == "/api/remote" and method == "GET":
                return self.api_remote(path, method)
            if path == "/api/links/remove" and method == "POST":
                lid = str(self.read_json().get("id", ""))
                if is_remote_link(lid):
                    return self.send_json(remote_remove(lid, self.dev_id))  # both halves, each checked
                return self.send_json({"ok": unlink_local(lid, self.dev_id)})
            if path == "/api/landing" and method == "GET":
                return self.api_landing()
            if path in ("/api/landing/release", "/api/landing/rescan", "/api/landing/delete") and method == "POST":
                return self.api_landing_action(path.rsplit("/", 1)[1])
            if path == "/api/drive" and method == "GET":
                return self.api_drive()
            if path == "/api/drive/password" and method == "POST":
                return self.api_drive_password()
            if path == "/api/pair/new" and method == "POST":
                return self.api_pair_new()
            if path == "/api/pair/state" and method == "GET":
                return self.api_pair_state(q)
            if path == "/api/devices" and method == "GET":
                return self.api_devices()
            if path == "/api/devices/revoke" and method == "POST":
                return self.api_revoke()
            if path in ("/api/devices/role", "/api/devices/rename", "/api/devices/clip") and method == "POST":
                return self.api_device_set(path.rsplit("/", 1)[1])
            if path == "/api/access" and method == "GET":
                return self.api_access()
            if path == "/api/access" and method == "POST":
                return self.api_access_set()
            if path == "/api/pins" and method == "POST":
                return self.api_pins()
            if path == "/api/activity" and method == "POST":
                return self.api_activity()
            if path == "/api/activity/clear" and method == "POST":
                self.drain()
                activity_log().clear(self.dev_id)
                return self.send_json({"ok": True})
            if path.startswith("/v/") and method == "GET":
                return self.api_view(*HANDLES.key(path[3:]), q)
            if path == "/api/opening" and method == "GET":
                return self.api_opening(q)
            if path == "/api/thumbs" and method == "POST":
                return self.api_thumbs()
            if path == "/api/thumbs/poster" and method == "PUT":
                return self.api_poster()
            if path == "/api/thumbs/progress" and method == "GET":
                return self.send_json({"thumbs": thumb_progress(self.share_of(q.get("share", [""])[0]),
                                                                str(q.get("path", [""])[0]).strip("/"))})
            if path.startswith(("/f/", "/t/", "/p/")) and method in ("GET", "HEAD"):
                share, rel = HANDLES.key(path[3:])
                return self.serve_handle(path[:3], share, rel, q, head=(method == "HEAD"))
            if path == "/api/guests" and method == "GET":
                return self.api_guests()
            if path == "/api/guests/new" and method == "POST":
                return self.api_guest_new()
            if path == "/api/guests/drop" and method == "POST":
                return self.api_guest_drop()
            if path == "/api/guests/revoke" and method == "POST":
                gid = str(self.read_json().get("id", ""))
                return self.send_json({"ok": revoke_guest(gid, self.dev_id)})
            self.drain()
            self.error_json(404, "Not found")
        except CloudConfirm as e:
            self.error_json(428, str(e))
        except HiddenPath:
            self.error_json(404, "Not found")
        except PathError as e:
            self.error_json(400, str(e))
        except Damaged as e:
            self.error_json(422, f"Arrived damaged ({e}), not saved")
        except LinkOffline as e:
            self.error_json(503, str(e) or "That computer is offline or Stargate isn't running on it")
        except LinkError as e:
            self.error_json(e.status if isinstance(e.status, int) and 400 <= e.status < 600 else 502, str(e))
        except FileNotFoundError:
            self.error_json(404, "Not found")
        except ReadOnlyFolder as e:
            self.error_json(403, str(e))
        except DepositOnly as e:
            self.send_json({"error": str(e), "deposit": True}, 403)
        except NoSpace as e:
            self.error_json(507, str(e))
        except PermissionError:
            self.error_json(403, "Permission denied by your computer")
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            self.close_connection = True
        finally:
            # A change made through the hub shows on open pages at once.
            if method in ("POST", "PUT") and self.path.split("?", 1)[0] in LIVE_NUDGE_PATHS:
                LIVE.nudge(links=True)

    def device(self):
        return STATE.check_session(self.cookie(COOKIE), self.client_ip())

    # static ------------------------------------------------------------
    def serve_static(self, path, head=False):
        if path in ("/", ""):
            path = "/index.html"
        rel = path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(os.path.realpath(STATIC_DIR) + os.sep) or not os.path.isfile(full):
            full = os.path.join(STATIC_DIR, "index.html")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        data, etag = static_file(full)
        # "no-cache" still makes the browser ask every time (so an
        # update shows at once), but an unchanged file now costs a 304 with
        # no body instead of the whole file again.
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        text = ctype.startswith("text/") or ctype.endswith(("javascript", "json"))
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if text else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", etag)
        self.send_header("Content-Security-Policy", APP_CSP)
        self.end_headers()
        if not head:
            self.wfile.write(data)

    def serve_ca(self, head=False):
        if not os.path.exists(CA_CERT):
            return self.error_json(404, "HTTPS is turned off")
        from cryptography import x509  # type: ignore
        from cryptography.hazmat.primitives import serialization  # type: ignore
        with open(CA_CERT, "rb") as f:
            der = x509.load_pem_x509_certificate(f.read()).public_bytes(serialization.Encoding.DER)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-x509-ca-cert")
        self.send_header("Content-Disposition", 'attachment; filename="Stargate.crt"')
        self.send_header("Content-Length", str(len(der)))
        self.end_headers()
        if not head:
            self.wfile.write(der)

    # auth api ----------------------------------------------------------
    def signed_in_device(self, ip, role="full", host=None, reuse=True):
        """Sign in. The hub decides, and says, which device this is:
          * "same": this browser was signed in before (its cookie, or its
            device certificate, says which device it is);
          * "reused": a browser of the same kind on the same computer (the
            hub itself, or a linked computer that opened the hub) already
            has a device here, so it's that device again, not a new one;
          * "new": a new device (a phone, or a browser nobody has seen).
        A plain "Pair a phone" code (reuse=False) always makes a new device
        with the role it was made for; only signing in with the PIN, the
        desktop launcher's code and a linked computer's code reuse one.
        Returns (cookie value, outcome). An existing device keeps its role."""
        old = STATE.match_cookie(self.cookie(COOKIE))
        outcome = "same" if old else None
        cert = self.client_cert()
        if not old and cert and cert[0] == "device":
            old, outcome = cert[1], "same"  # signed out, but its certificate says which device it is
        name = device_name(self.headers.get("User-Agent"))
        host = host or ("hub" if self.on_this_computer() and not CFG.get("_away") else None)
        if not old and host and reuse:
            old = STATE.find_device(host, name, role)
            outcome = "reused" if old else None
        cookie = STATE.renew_device(old, ip, keep_other=outcome == "reused") if old else None
        new = not cookie
        if new:
            outcome = "new"
            cookie = STATE.add_device(name, ip, role=role, clip=False,  # the shared clipboard is off until you allow it
                                      **({"host": host} if host else {}))
            log_event(cookie.split(".", 1)[0], "device.paired", name, role=role, ip=ip, host=host)
        elif host and not (STATE.devices().get(old) or {}).get("host"):
            STATE.set_device(old, host=host)
        if stargate_mtls and CFG.get("https") and not CFG.get("_away"):
            dev_id = cookie.split(".", 1)[0]
            if not (cert and cert[1] == dev_id):
                STATE.set_enroll(dev_id, ip)  # it can get its certificate now
        self._sign_in = {"outcome": outcome, "name": (STATE.devices().get(cookie.split(".", 1)[0]) or {}).get("name", name),
                         "on": host_label(host)}
        return cookie

    def api_login(self):
        ip = self.client_ip()
        if not LIMITER.allowed(ip):
            self.drain()
            return self.error_json(429, "Too many wrong tries. Wait a few minutes, or pair with the QR code instead.")
        data = self.read_json()
        if STATE.check_pin(str(data.get("pin", ""))):
            LIMITER.ok(ip)
            cookie = self.signed_in_device(ip)
            STEPUP.grant(cookie.split(".", 1)[0])  # they just typed it
            return self.send_json({"ok": True, "device": self._sign_in}, extra_headers=self.session_cookie(cookie))
        LIMITER.failed(ip)
        time.sleep(0.5)
        self.error_json(403, "Wrong PIN")

    def api_stepup(self):
        ip = self.client_ip()
        if not LIMITER.allowed(ip):
            self.drain()
            return self.error_json(429, "Too many wrong tries. Wait a few minutes.")
        if STATE.check_pin(str(self.read_json().get("pin", ""))):
            LIMITER.ok(ip)
            STEPUP.grant(self.dev_id)
            return self.send_json({"ok": True, "for": STEPUP.ttl})
        LIMITER.failed(ip)
        time.sleep(0.5)
        self.error_json(403, "Wrong PIN")

    def api_redeem(self):
        ip = self.client_ip()
        if not LIMITER.allowed(ip):
            self.drain()
            return self.error_json(429, "Too many wrong tries. Wait a few minutes.")
        data = self.read_json()
        tok = str(data.get("token", ""))
        if STATE.pairing_needs_pin(tok):
            # A code a linked computer asked for: it also takes the PIN.
            if "pin" not in data:
                return self.send_json({"error": "Type your PIN to finish pairing.", "pin": True}, 403)
            if not STATE.check_pin(str(data.get("pin", ""))):
                LIMITER.failed(ip)
                time.sleep(0.5)
                return self.send_json({"error": "Wrong PIN", "pin": True}, 403)
        rec = STATE.redeem_pairing(tok, full=True)
        if rec:
            role = rec["role"]
            LIMITER.ok(ip)
            cookie = self.signed_in_device(ip, role, host=rec.get("host"), reuse=bool(rec.get("host")))
            dock_note(sha(tok)[:16], self._sign_in.get("name", ""), role)
            return self.send_json({"ok": True, "version": VERSION, "role": role, "device": self._sign_in},
                                  extra_headers=self.session_cookie(cookie))
        LIMITER.failed(ip)
        self.error_json(403, "This pairing code has expired or was already used. Make a new one on your computer.")

    def api_moved_redeem(self):
        """A phone sent on from the old hub's address after a hub switch: it
        signs in here as the same device (once, within 7 days)."""
        ip = self.client_ip()
        if not LIMITER.allowed(ip):
            self.drain()
            return self.error_json(429, "Too many wrong tries. Wait a few minutes.")
        data = self.read_json()
        key = sha(str(data.get("token", "")))
        with STATE.lock:
            STATE.reload(force=True)
            m = (STATE.data.get("moved") or {}).pop(key, None)
            dev = STATE.data["devices"].get(m["dev"]) if m and m.get("exp", 0) > time.time() else None
            if dev:
                tok = secrets.token_urlsafe(32)
                dev.update(token_hash=sha(tok), last_seen=int(time.time()), ip=ip)
            STATE.save()
        if not dev:
            LIMITER.failed(ip)
            return self.error_json(403, "This link has expired. Sign in with your PIN.")
        self.send_json({"ok": True, "name": dev["name"]}, extra_headers=self.session_cookie(f"{m['dev']}.{tok}"))

    def api_pair_new(self):
        role = str(self.read_json().get("role") or "full")
        if role not in ROLES:
            raise PathError("Unknown role")
        tok = STATE.new_pairing(role=role, ttl=PHONE_PAIR_TTL)
        log_event(self.dev_id, "pairing.code", role=role)
        scheme = "https" if CFG.get("https") else "http"
        host = self.headers.get("Host") or ""
        if host.startswith(("127.", "localhost", "[::1]")):
            host = base_urls()[0].split("://", 1)[1]  # a phone can't reach "localhost"
        url = f"{scheme}://{host}/#/pair/{tok}"
        # The same code for the Stargate Android app: it checks the hub's
        # certificate against the fingerprint in the link before trusting it.
        app = "stargate://pair?" + urllib.parse.urlencode({"u": f"{scheme}://{host}", "t": tok,
                                                          "f": (CA_FP or ca_fingerprint())[:40]})
        self.send_json({"url": url, "svg": qr_svg(url, styled=True), "app_url": app, "app_svg": qr_svg(app, styled=True),
                        "expires_in": PHONE_PAIR_TTL, "id": sha(tok)[:16],
                        "role": role})

    def api_pair_state(self, q):
        """Has the code with this id been used yet (so the docking
        page can say which device docked)? The id is a prefix of the code's
        hash, not the code."""
        pid = str((q.get("id") or [""])[0])[:16]
        d = DOCKED.get(pid) if len(pid) == 16 else None
        self.send_json({"docked": bool(d), "name": (d or {}).get("name", ""), "role": (d or {}).get("role", "")})

    # Folder access per device ------------------------------------
    def api_access(self):
        """Every device, its role and its folder rules, and every folder they
        can be set on (the hub's and each linked computer's shared folders)."""
        devs = []
        for k, d in sorted(STATE.devices().items(), key=lambda kv: kv[1].get("name", "").lower()):
            devs.append({"id": k, "name": d.get("name", "Device"), "role": STATE.role(k), "me": k == self.dev_id,
                         "host": d.get("host"), "access": d.get("access") or {}})
        folders = [{"share": n, "name": n, "device": CFG["name"], "readonly": not is_writable(n)} for n in CFG["_shares"]]
        for l in LINKS.summary() if LINKS else []:
            for n in l.get("shares") or []:
                sh = f"@link:{l['id']}:{n}"
                folders.append({"share": sh, "name": n, "device": l.get("name", "Computer"), "readonly": not is_writable(sh)})
        self.send_json({"devices": devs, "folders": folders})

    def api_access_set(self):
        """Set (or clear) one rule: {dev, share, path, level}. level "none",
        "read", "write", or null/"default" to follow the folder and the
        device's role again. Needs the PIN (it can open folders up)."""
        data = self.read_json()
        dev, share = str(data.get("dev", "")), str(data.get("share", ""))
        rel = str(data.get("path", "") or "").replace("\\", "/").strip("/")
        level = data.get("level")
        if dev not in STATE.devices():
            return self.error_json(404, "That device isn't paired any more")
        if dev == self.dev_id and level == "none" and not rel:
            return self.error_json(400, "This device can't hide a whole shared folder from itself. Use another device, or the hub computer.")
        ls = link_share(share)
        if not ls and share not in CFG["_shares"]:
            return self.error_json(404, "Unknown folder")
        if ls and not any(l["id"] == ls[0] and ls[1] in (l.get("shares") or []) for l in LINKS.summary()):
            return self.error_json(404, "Unknown folder")
        parts = [p for p in rel.split("/") if p]
        if any(p in (".", "..") or p.startswith(".") for p in parts) or len(rel) > 1000:
            return self.error_json(400, "Bad path")
        if level in (None, "", "default"):
            level = None
        elif level not in ACCESS:
            return self.error_json(400, "Choose Hidden, View or Edit")
        key = access_key(share, rel)
        with STATE.lock:
            STATE.reload(force=True)
            d = STATE.data["devices"].get(dev)
            rules = dict(d.get("access") or {})
            if level is None:
                rules.pop(key, None)
            else:
                if len(rules) >= 500 and key not in rules:
                    return self.error_json(400, "That's the most rules one device can have (500).")
                rules[key] = level
            if rules:
                d["access"] = rules
            else:
                d.pop("access", None)
            STATE.save()
        words = {"none": "hidden", "read": "view only", "write": "can edit", None: "back to the default"}
        log_event(self.dev_id, "access.changed", share_label(share, rel), device=d.get("name"), level=words[level])
        self.send_json({"ok": True, "access": rules})

    def my_pins(self):
        """Folders pinned to the sidebar (one list for the owner's
        devices), minus what this device may not see."""
        out = []
        for p in STATE.data.get("pins") or []:
            sh, rel = p.get("share"), p.get("path", "")
            if sh == PC_SHARE:
                if not (self.local_owner() and pc_enabled()):
                    continue
            elif link_share(sh):
                if not any(l["id"] == link_share(sh)[0] for l in (LINKS.summary() if LINKS else [])):
                    continue
            elif sh not in CFG["_shares"]:
                continue
            if not can_see(sh, rel):
                continue
            out.append({"share": sh, "path": rel})
        return out

    def api_pins(self):
        """{op: add|remove|move, share, path, to}: pin a folder to the sidebar."""
        data = self.read_json()
        op, share = str(data.get("op", "")), str(data.get("share", ""))
        rel = str(data.get("path", "") or "").replace("\\", "/").strip("/")
        if op not in ("add", "remove", "move"):
            return self.error_json(400, "Unknown change")
        if op == "add":
            if share == PC_SHARE and not self.local_owner():
                return self.error_json(403, "This PC can be pinned only in a browser on the hub computer.")
            try:
                full = resolve(share, rel) if share != PC_SHARE else resolve_pc(rel)
            except PathError as e:
                return self.error_json(404, str(e))
            if share != PC_SHARE and not link_share(share) and full and not os.path.isdir(full):
                return self.error_json(404, "That folder isn't there any more")
        with STATE.lock:
            STATE.reload(force=True)
            pins = [p for p in STATE.data.get("pins") or [] if isinstance(p, dict)]
            same = [i for i, p in enumerate(pins) if p.get("share") == share and p.get("path", "") == rel]
            if op == "add" and not same:
                if len(pins) >= 50:
                    return self.error_json(400, "That's 50 pinned folders already. Unpin one first.")
                pins.append({"share": share, "path": rel})
            elif op == "remove":
                pins = [p for i, p in enumerate(pins) if i not in same]
            elif op == "move" and same:
                p = pins.pop(same[0])
                to = max(0, min(len(pins), int(data.get("to", 0) or 0)))
                pins.insert(to, p)
            STATE.data["pins"] = pins
            STATE.save()
        self.send_json({"ok": True, "pins": self.my_pins()})

    def api_autobackup(self, action):
        """experimental: automatic encrypted backup to a USB drive."""
        if not AUTOBACKUP_RATE.allow(self.dev_id):
            self.drain()
            return self.error_json(429, "Too many requests. Wait a minute.")
        data = self.read_json()
        ab = autobackup()
        try:
            if action == "setup":
                vid = autobackup_check_drive(str(data.get("drive") or ""))
                ab.setup(vid, str(data.get("passphrase") or ""), data.get("every_h") or 24, data.get("keep") or 5)
                log_event(self.dev_id, "backup.auto_on", (drive_conf().get(vid) or {}).get("name") or vid)
            elif action == "change":
                vid = autobackup_check_drive(str(data["drive"])) if data.get("drive") else None
                ab.change(data.get("every_h"), data.get("keep"), vid)
            elif action == "off":
                ab.turn_off()
                log_event(self.dev_id, "backup.auto_off", "")
            elif action == "now":
                s = ab.settings()
                if not s.get("key"):
                    raise PathError("Automatic backup isn't set up.")
                root = autobackup_drive_root(s.get("drive"))
                if not root:
                    raise PathError("Plug the backup drive into this hub PC first.")
                autobackup_start(root, self.dev_id)
            else:
                raise PathError("Unknown action")
        except stargate_autobackup.stargate_backup.BackupError as e:
            raise PathError(str(e)) from None
        except (TypeError, ValueError):
            raise PathError("Those settings aren't valid") from None
        _HEALTH["t"] = 0
        return self.send_json(autobackup_state())

    def api_devices(self):
        devs = [{"id": k, **{f: v[f] for f in ("name", "created", "last_seen", "ip")}, "current": k == self.dev_id,
                 "drive": bool(v.get("drive_hash")), "role": STATE.role(k), "clip": bool(v.get("clip", True)),
                 "cert": ({"expires": v["certs"][-1].get("exp"), "seen": v.get("cert_seen")} if v.get("certs") else None),
                 "signed_in_until": int(min(v.get("last_seen", 0) + SESSION_IDLE, v.get("tok_at", time.time()) + SESSION_MAX)),
                 "host": v.get("host"), "on": host_label(v.get("host")),
                 "rules": len(v.get("access") or {}),
                 "paused": (GUARD.all().get(k) if GUARD else None)}
                for k, v in STATE.devices().items()]
        devs.sort(key=lambda d: -d["last_seen"])
        self.send_json({"devices": devs, "summary": device_summary(devs)})

    def api_revoke(self):
        data = self.read_json()
        dev = str(data.get("id", ""))
        if dev == "all":
            raise PathError("Remove devices one at a time here (or use --revoke all on the hub PC)")
        fps = STATE.cert_fps("device", dev)
        name = (STATE.devices().get(dev) or {}).get("name", "")
        n = STATE.revoke(dev)
        if n:
            log_event(self.dev_id, "device.removed", name, id=dev)
        for lid in phone_links(dev):  # a removed phone stops sharing its folders too
            unlink_local(lid, self.dev_id)
        STEPUP.drop(dev)
        if GUARD:
            GUARD.forget(dev)
        if P12:
            P12.drop(dev)
        close_cert_connections(fps)  # its certificate stops working this second
        self.send_json({"ok": bool(n)})

    def api_device_set(self, what):
        """T1 role, rename, and N3 shared-clipboard access, per device (PIN)."""
        data = self.read_json()
        dev = str(data.get("id", ""))
        d = STATE.devices().get(dev)
        if not d:
            return self.error_json(404, "That device isn't paired any more")
        if what == "role":
            role = str(data.get("role", ""))
            if role not in ROLES:
                raise PathError("Unknown role")
            if dev == self.dev_id and role != "full":
                raise PathError("Make another device Full first: this one would lose the right to change it back.")
            STATE.set_device(dev, role=role)
            STEPUP.drop(dev)
            log_event(self.dev_id, "device.role", d.get("name"), role=role, id=dev)
        elif what == "rename":
            name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:60]
            if not name:
                raise PathError("Type a name")
            STATE.set_device(dev, name=name)
            log_event(self.dev_id, "device.renamed", name, was=d.get("name"), id=dev)
        else:
            on = bool(data.get("on"))
            STATE.set_device(dev, clip=on)
            log_event(self.dev_id, "settings.clipboard", d.get("name"), on=on, id=dev)
        return self.send_json({"ok": True})

    def api_activity(self):
        """The activity log, newest first (PIN)."""
        data = self.read_json()
        act = activity_log()
        evs = act.read(limit=min(int(data.get("limit") or 300), 2000), before=data.get("before"))
        names = {k: v.get("name") for k, v in STATE.devices().items()}
        links = {l["id"]: l.get("name") for l in (LINKS.summary(include_cloud=False) if LINKS else [])}
        guests = {g: v.get("label") for g, v in guests_all().items()}
        for e in evs:
            w = e.get("who", "")
            e["who_name"] = (names.get(w) or (links.get(w[5:]) if w.startswith("link:") else None)
                             or (f"Guest ({guests.get(w[6:]) or 'ended link'})" if w.startswith("guest:") else None)
                             or {"hub": "This PC", "app": "This computer page"}.get(w) or (w[:6] + "…" if w else ""))
        return self.send_json({"events": evs, "size": act.size(), "path": act.path})

    # the Android app ---------------------------------------------------
    def api_link_device(self):
        """The Android app lets the hub browse folders on the phone: it
        becomes a linked computer too, with its own link token and
        certificate. Owner action (PIN), like Link a computer."""
        data = self.read_json(limit=32 * 1024)
        name = (str(data.get("name") or "").strip() or STATE.devices().get(self.dev_id, {}).get("name") or "Phone")[:40]
        old = phone_links(self.dev_id)
        r = LINKS.join(LINKS.new_code(), name, phone=self.dev_id)
        log_event(self.dev_id, "link.phone", name, id=r[0])
        for lid in old:  # this phone linked before (reinstalled, or its link was lost): one link per phone
            unlink_local(lid, self.dev_id)
        out = {"id": r[0], "token": r[1], "name": CFG["name"]}
        if data.get("csr"):
            out["cert"] = self.link_cert(r[0], data["csr"], name)
        self.send_json(out)

    def inbox_dir(self):
        return resolve(f"@inbox:{self.dev_id}", "")

    def api_inbox(self):
        """Files sent to this device, for the Android app to save in Downloads."""
        out = []
        try:
            with os.scandir(self.inbox_dir()) as it:
                for e in it:
                    if e.is_file() and not e.name.startswith("."):
                        st = e.stat()
                        out.append({"name": e.name, "size": st.st_size, "mtime": int(st.st_mtime)})
        except OSError:
            pass
        self.send_json({"files": sorted(out, key=lambda f: f["mtime"])})

    def api_inbox_file(self):
        _, q = self.parsed()
        name = safe_filename((q.get("name") or [""])[0])
        full = os.path.join(self.inbox_dir(), name)
        if not os.path.isfile(full):
            return self.error_json(404, "Not in your inbox")
        self.send_file(full, mimetypes.guess_type(full)[0] or "application/octet-stream", download=True, name=name)

    def api_inbox_done(self):
        """Saved on the phone (checked by its SHA-256): take it out of the inbox."""
        data = self.read_json()
        full = os.path.join(self.inbox_dir(), safe_filename(data.get("name")))
        if not os.path.isfile(full):
            return self.send_json({"ok": True})
        if str(data.get("sha256", "")).lower() != get_hashes().get(full):
            raise PathError("The copy on the phone doesn't match. Keeping it here.")
        os.remove(full)
        self.send_json({"ok": True})

    # device certificates ---------------------------------------------
    def may_get_cert(self):
        """Right after pairing (15 minutes), or with the PIN typed again."""
        d = STATE.devices().get(self.dev_id) or {}
        return d.get("enroll_until", 0) > time.time() or STEPUP.ok(self.dev_id)

    def api_cert_new(self):
        """A certificate for this browser, as a password-protected .p12 file
        to download and install."""
        self.drain()
        if not (stargate_mtls and os.path.exists(CA_KEY)) or CFG.get("_away"):
            return self.error_json(400, "Certificates come from the hub. Get this one at home.")
        if not self.may_get_cert():
            return self.send_json({"error": "Type your PIN to get a new certificate.", "stepup": True}, 403)
        d = STATE.devices().get(self.dev_id) or {}
        key, cert, ca = stargate_mtls.issue_identity(CA_CERT, CA_KEY, "device", d.get("name"))
        STATE.add_cert("device", self.dev_id, stargate_mtls.record(cert))
        password = stargate_mtls.new_password()
        label = stargate_mtls.common_name("device", d.get("name"))
        data = stargate_mtls.to_p12(key, cert, ca, label, password)
        fname = re.sub(r"[^A-Za-z0-9-]+", "-", f"Stargate-{d.get('name') or 'device'}").strip("-")[:48] + ".p12"
        nonce = P12.put(self.dev_id, data, fname)
        self.send_json({"password": password, "url": f"/api/cert/p12/{nonce}", "name": label,
                        "file": fname, "expires_in": P12.ttl, "valid_days": stargate_mtls.DEVICE_DAYS})

    def api_cert_csr(self):
        """For the Android app: it makes its own key and sends a request."""
        if not (stargate_mtls and os.path.exists(CA_KEY)) or CFG.get("_away"):
            self.drain()
            return self.error_json(400, "Certificates come from the hub. Get this one at home.")
        data = self.read_json(limit=32 * 1024)
        if not self.may_get_cert():
            return self.send_json({"error": "Type your PIN to get a new certificate.", "stepup": True}, 403)
        d = STATE.devices().get(self.dev_id) or {}
        try:
            cert = stargate_mtls.sign_csr(CA_CERT, CA_KEY, str(data.get("csr", "")), "device", d.get("name"),
                                         stargate_mtls.DEVICE_DAYS)
        except ValueError as e:
            raise PathError(f"Bad certificate request: {e}")
        STATE.add_cert("device", self.dev_id, stargate_mtls.record(cert))
        with open(CA_CERT, encoding="ascii") as f:
            ca_pem = f.read()
        self.send_json({"cert": stargate_mtls.pem(cert), "ca": ca_pem, "valid_days": stargate_mtls.DEVICE_DAYS})

    def api_cert_p12(self, nonce):
        got = P12.get(nonce, self.dev_id) if P12 else None
        if not got:
            return self.error_json(404, "That download has expired. Get the certificate again.")
        data, fname = got
        self.send_response(200)
        self.send_header("Content-Type", "application/x-pkcs12")
        self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def api_security(self):
        """Owner switch: require device certificates (mutual TLS) or not."""
        data = self.read_json()
        if "client_certs" in data:
            on = bool(data["client_certs"])
            CFG["client_certs"] = on
            if on and not CFG.get("client_certs_since"):
                CFG["client_certs_since"] = int(time.time())
            save_cfg()
            log_event(self.dev_id, "settings.certificates", "on" if on else "off")
        self.send_json({"client_certs": CFG.get("client_certs", True) is not False, "cert": self.cert_status(self.dev_id)})

    # file api ----------------------------------------------------------
    # ------------------------------------------------------------ Folder sizes, text files, this computer
    def local_route(self, path, method):
        if self.role != "full" and path not in ("/api/dirsize", "/api/local/status"):
            self.drain()
            return self.send_json({"error": "This device can view and save files, but not change anything.", "role": "view"}, 403)
        if path == "/api/dirsize" and method == "POST":
            return self.api_dirsize()
        if path == "/api/text/open" and method == "POST":
            return self.api_text_open()
        if path == "/api/text/save" and method == "POST":
            return self.api_text_save()
        if path == "/api/text/new" and method == "POST":
            return self.api_text_new()
        if path.startswith("/api/local/"):
            return stargate_control.hub_route(self, path, method)
        self.drain()
        return self.error_json(404, "Not found")

    def api_dirsize(self):
        """{share, path, names}: what each named folder holds, everything inside
        added up. Answers at once with what's known; the rest is counted in
        the background (on the computer that holds the folder) and the page
        asks again."""
        data = self.read_json()
        share, rel = self.share_of(data.get("share")), str(data.get("path", "")).strip("/")
        names = [str(n) for n in (data.get("names") or [])][:400]
        ls = link_share(share)
        if ls:
            if LINKS.is_cloud(ls[0]) or is_deposit(share):
                return self.send_json({"sizes": {n: None for n in names}})
            try:
                r = LINKS.call_json(ls[0], "dirsize", {"share": ls[1], "path": rel, "names": names}, wait=10)
            except Exception:
                return self.send_json({"sizes": {n: None for n in names}})
            return self.send_json({"sizes": r.get("sizes") or {}, "busy": bool(r.get("busy"))})
        self.send_json(dir_sizes(share, rel, names))

    def text_target(self, data):
        """(share, rel, full) of a file to edit: by its id, on this hub or This PC."""
        share, rel = HANDLES.key(str(data.get("id", "")))
        if link_share(share):
            raise PathError("Editing works for files on this hub (and This PC) for now. Copy it here to edit it.")
        if share.startswith("@inbox:") and share != f"@inbox:{self.dev_id}":
            raise PathError("Unknown folder")
        full = resolve(share, rel)
        if not os.path.isfile(full):
            raise FileNotFoundError
        return share, rel, full

    def api_text_open(self):
        share, rel, full = self.text_target(self.read_json())
        name = os.path.basename(full)
        if not stargate_local.is_editable(name, os.path.getsize(full)):
            raise PathError("Only text files (up to 2 MB) can be edited here.")
        try:
            text, newline, bom = stargate_local.read_text(full)
        except ValueError as e:
            raise PathError(str(e)) from None
        self.send_json({"text": text, "newline": newline, "bom": bom, "stamp": stargate_local.stamp(full),
                        "writable": is_writable(share) and not share.startswith("@inbox:"), "name": name})

    def api_text_save(self):
        """Save text typed in the browser. It goes through the same virus
        check as anything else arriving (written under a hidden name, checked,
        then put in place). The first save of an editing session sends the
        version from before it to the Trash, so an edit can be undone."""
        data = self.read_json(limit=stargate_local.MAX_EDIT * 2 + 64 * 1024)
        share, rel, full = self.text_target(data)
        need_write(share)
        name = os.path.basename(full)
        if not stargate_local.is_editable(name):
            raise PathError("Only text files can be edited here.")
        if not data.get("force") and str(data.get("stamp", "")) != stargate_local.stamp(full):
            return self.send_json({"error": "Someone (or something) changed this file since you opened it.", "changed": True}, 409)
        try:
            raw = stargate_local.encode_text(data.get("text", ""), str(data.get("newline") or "\n"), bool(data.get("bom")))
        except ValueError as e:
            raise PathError(str(e)) from None
        folder = os.path.dirname(full)
        space_check(share, rel.rpartition("/")[0], max(0, len(raw) - os.path.getsize(full)))
        # Written into the landing zone first, like every other arrival, and
        # moved into its folder only once the virus check says it's clean.
        _slot_id, staged = LANDING.new_slot(name)
        try:
            with open(staged, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            verdict, detail = LANDING.verdict(staged)
            if verdict != "clean":
                msg = LANDING.hold(staged, name, {"share": share, "path": rel.rpartition("/")[0], "policy": "replace"},
                                   self.dev_id, verdict, detail, kind="edit")
                return self.send_json({"error": msg or "It couldn't be virus-checked.", "landing": True}, 409)
            tmp = temp_name(folder, name)
            shutil.move(staged, tmp)  # the landing zone can be on another disk
        finally:
            shutil.rmtree(os.path.dirname(staged), ignore_errors=True)
        # The version before the edit (the first save of an editing session):
        # kept with the file's other versions (Info › Versions), or else
        # copied to the Trash as before. Later saves keep no drafts.
        kept = bool(data.get("keep_original")) and share != PC_SHARE and keep_version(full, by=self.dev_id, why="edited")
        if data.get("keep_original") and not kept:
            try:
                st = os.stat(full)
                if share == PC_SHARE:
                    if HAVE_TRASH:
                        keep = os.path.join(folder, f"{os.path.splitext(name)[0]} (before edit {time.strftime('%Y-%m-%d %H.%M')}){os.path.splitext(name)[1]}")
                        shutil.copy2(full, keep)
                        send2trash(keep)
                else:
                    keep_rel = rel.rpartition("/")[0]
                    keep_name = f"{os.path.splitext(name)[0]} (before edit {time.strftime('%Y-%m-%d %H.%M')}){os.path.splitext(name)[1]}"
                    keep = os.path.join(folder, keep_name)
                    shutil.copy2(full, keep)
                    os.utime(keep, ns=(st.st_atime_ns, st.st_mtime_ns))
                    hub_trash(share, "/".join(p for p in (keep_rel, keep_name) if p), self.dev_id)
            except Exception as e:  # noqa: BLE001 - the edit is still saved; say the old copy wasn't kept
                print(f"  ! Couldn't keep the version before the edit of {name}: {e}")
        os.replace(tmp, full)
        storage.SIZES.wrote(folder, 0)
        DIRSIZE.invalidate(folder)
        if INDEX:
            INDEX.mark_dirty("hub")
        log_event(self.dev_id, "file.edited", "/".join(x for x in (share if share != PC_SHARE else "This PC", rel) if x))
        self.send_json({"ok": True, "stamp": stargate_local.stamp(full), "size": len(raw), "mtime": int(os.path.getmtime(full))})

    def api_text_new(self):
        """A new, empty text file (empty files carry nothing to check)."""
        data = self.read_json()
        share = self.share_of(data.get("share"))
        if link_share(share):
            raise PathError("New files can be made on this hub (and This PC) for now.")
        need_write(share)
        rel = str(data.get("path", "")).strip("/")
        folder = resolve(share, rel)
        name = safe_filename(data.get("name") or "New text file.txt")
        if "." not in name:
            name += ".txt"
        if not stargate_local.is_editable(name):
            raise PathError("Give it a text file ending like .txt, .md or .csv.")
        full = os.path.join(folder, name)
        if os.path.exists(full):
            return self.error_json(409, "Something with that name is already there")
        with open(full, "xb"):
            pass
        DIRSIZE.invalidate(folder)
        if INDEX:
            INDEX.mark_dirty("hub")
        log_event(self.dev_id, "file.created", "/".join(x for x in (share if share != PC_SHARE else "This PC", rel, name) if x))
        frel = "/".join(p for p in (rel, name) if p)
        self.send_json({"ok": True, "entry": {"name": name, "dir": False, "size": 0, "mtime": int(time.time()), "kind": "file",
                                              "id": HANDLES.get_id(share, frel)}})

    def on_this_computer(self):
        """The browser runs on the hub computer itself: it connected over
        loopback, or from this computer's own address to itself (a packet
        from another machine can't carry the destination's own address as
        its source and complete a TLS handshake)."""
        if os.environ.get("STARGATE_TEST_NOWHERE_LOCAL"):
            return False  # tests only: every browser counts as another device (can only take rights away)
        ip, here = self.client_ip(), self.local_addr()
        return is_loopback(ip) or (bool(here) and ip == here)

    def local_owner(self):
        """The hub's owner, in a browser on the hub computer: may use This
        PC and the "This computer" controls. Never in away mode."""
        return bool(getattr(self, "dev_id", None)) and getattr(self, "role", None) == "full" \
            and self.on_this_computer() and not CFG.get("_away")

    def share_of(self, share):
        """The browser calls its own inbox "@inbox"."""
        share = str(share or "")
        if share == PC_SHARE and not (_REQ.pc_ok and pc_enabled()):
            raise PathError("Unknown folder")
        if share.startswith("@inbox:"):
            raise PathError("Unknown folder")  # a device only reaches its own inbox
        return f"@inbox:{self.dev_id}" if share == "@inbox" else share

    def inbox_count(self):
        try:
            with os.scandir(resolve(f"@inbox:{self.dev_id}", "")) as it:
                return sum(1 for e in it if not e.name.startswith(".") and e.is_file())
        except OSError:
            return 0

    def api_shares(self):
        self.send_json({
            "inbox": self.inbox_count(),
            "landing": LANDING.held_count(),
            "links": self.my_links(),
            "pins": self.my_pins(),
            "scanner": LANDING.scanner.name if LANDING.scanner else None,
            "trash": HAVE_TRASH,
            "trash_days": trash_days(),
            "name": CFG["name"],
            "shares": [{"name": n, "readonly": access_level(self.dev_id, n) != "write" if req_dev() else not is_writable(n)}
                       for n in CFG["_shares"] if can_see(n)],
            "access": device_rules(self.dev_id),  # this device's own folder rules, if any
            "away": CFG.get("_away"),
            "remote_channel": bool(channel_cfg()),
            "search": SEARCH.status() if SEARCH else None,
            "upload_share": CFG.get("upload_share") if CFG.get("upload_share") in CFG["_shares"] else None,
            "peers": CFG.get("_peers", []),
            "thumbs": HAVE_PIL,
            "allow_delete": bool(CFG.get("allow_delete")),
            "handover": handover_public(),
            "cloud": {"enabled": CLOUD.enabled(), "accounts": len(CLOUD.accounts)} if CLOUD else None,
            "proton": {"enabled": PROTON.enabled()} if PROTON else None,
            "qr": qr_available(),
            "scrub_problems": len(SCRUB.data["problems"]) if SCRUB else 0,
            "role": self.role,
            "drive_shares": {n: True for n in (CFG.get("_drive_shares") or {})},
            "link_drives": self.link_drive_shares(),
            "events": self.recent_events(),
            # Shown only to the hub's owner in a browser on the hub computer
            "here": self.local_owner(),
            "pc": self.local_owner() and pc_enabled(),
            # Drives are remembered; "Check drives again" asks with ?pc_refresh=1
            "pc_places": stargate_local.pc_places(refresh="pc_refresh" in self.parsed()[1])
            if self.local_owner() and pc_enabled() else None,
            "connection": not offline(),
            "smart": bool(SMART and SMART.ready()),  # a folder's filter also asks for its band
            "health": health_badge() if self.role == "full" else None,
        })

    def my_links(self):
        """Linked computers and their folders, as far as this device may see them."""
        out = LINKS.summary()
        if not req_dev():
            return out
        res = []
        for l in out:
            l = dict(l)
            pre = f"@link:{l['id']}:"
            l["shares"] = [n for n in l.get("shares") or [] if can_see(pre + n)]
            if "writable" in l:
                l["writable"] = [n for n in l.get("writable") or [] if access_level(self.dev_id, pre + n) == "write"]
            res.append(l)
        return res

    @staticmethod
    def link_drive_shares():
        out = {}
        with DRIVE_LOCK:
            for (dev, _), v in DRIVE_LIVE.items():
                if dev != "hub" and v.get("share"):
                    out.setdefault(dev, []).append(v["share"])
        return out

    def recent_events(self):
        """Drive and pipeline events of the last 10 minutes, for the page's toasts."""
        cut = time.time() - 600
        with DRIVE_LOCK:
            out = [{"type": "drive", **e} for e in DRIVE_EVENTS if e["t"] > cut]
        with PIPE_LOCK:
            out += [{"type": "pipeline", **e} for e in PIPE_EVENTS if e["t"] > cut]
        if self.role != "full":
            out = [e for e in out if e["type"] == "drive" and e["kind"] != "new"]
        return sorted(out, key=lambda e: e["t"])

    # Live updates ------------------------------------------------------
    def api_live(self, owner, still_ok=None):
        """A Server-Sent Events stream for one open page. It says only that
        the watched folder (or the landing zone) changed; never a file name."""
        st = LIVE.open(owner)
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        dev = owner[1] if owner[0] == "dev" else None
        fp = getattr(self, "_cert_fp", None)

        def ok():
            if offline() and not self.on_this_computer():
                return False
            if still_ok is not None:
                return still_ok()
            if self.device() != dev:
                return False  # signed out or removed
            if fp and not cert_owner(fp):
                return False  # its certificate was revoked
            return True
        try:
            self.wfile.write(("retry: 3000\n" f"event: hello\ndata: {json.dumps({'id': st.id})}\n\n").encode())
            self.wfile.flush()
            last = time.monotonic()
            while not st.closed:
                ev = st.next(timeout=5)
                if ev is None:
                    if time.monotonic() - last < stargate_live.HEARTBEAT:
                        continue
                    if not ok():
                        break
                    self.wfile.write(b": ping\n\n")
                elif ev[0] == "bye":
                    break
                else:
                    if not ok():
                        break
                    self.wfile.write(f"event: {ev[0]}\ndata: {json.dumps(ev[1])}\n\n".encode())
                self.wfile.flush()
                last = time.monotonic()
        except (OSError, ValueError, ssl.SSLError):
            pass
        finally:
            LIVE.close(st)

    def api_live_watch(self):
        data = self.read_json()
        st = LIVE.get(data.get("id"), ("dev", self.dev_id))
        if not st:
            return self.error_json(404, "That live stream has ended")
        landing = bool(data.get("landing")) and self.role == "full"
        share = data.get("share")
        if not share:
            LIVE.watch(st, None, landing=landing)
            return self.send_json({"ok": True, "watching": False, "landing": landing})
        share, rel = self.share_of(share), str(data.get("path", "")).strip("/")
        t = live_target(share, rel)
        if t is None:
            LIVE.watch(st, None, landing=landing)
            return self.send_json({"ok": True, "watching": False, "landing": landing})
        dev = self.dev_id
        # Asked again before every event: the device's folder rules may change.
        LIVE.watch(st, t, allowed=lambda: dev in STATE.devices() and access_level(dev, share, rel) != "none",
                   landing=landing)
        return self.send_json({"ok": True, "watching": True, "landing": landing})

    def api_list(self):
        data = self.read_json()
        share, rel = self.share_of(data.get("share")), str(data.get("path", "")).strip("/")
        entries = list_entries(share, rel)
        if req_dev():  # folders this device may not see aren't listed
            entries = [e for e in entries if can_see(share, "/".join(p for p in (rel, e["name"]) if p))]
            here_ro = access_level(self.dev_id, share, rel) != "write"
        else:
            here_ro = not is_writable(share)
        if link_share(share):
            return self.send_json({"share": data.get("share"), "path": rel, "entries": entries,
                                   "readonly": here_ro}, squeeze=True)
        # Folder limits this folder falls under, so the page can warn before it's full.
        limits = []
        for lim in storage.covering(CFG, share, rel):
            try:
                root = resolve(lim["share"], lim["path"])
            except PathError:
                continue
            used = storage.SIZES.measure(root)[0] if os.path.isdir(root) else 0
            limits.append({**lim, "used": used, "pct": round(used / lim["bytes"], 4) if lim["bytes"] else 0})
        # Counting what thumbnails a folder still needs means a look at
        # every photo; that now happens after the answer has gone (it held up
        # the listing of a 10,000-photo folder). The page asks for progress.
        prev = thumb_progress(share, rel)
        will = (HAVE_PIL and CFG.get("warm_thumbs") is not False and not link_share(share) and share != PC_SHARE
                and any(e.get("kind") == "image" for e in entries))
        self.send_json({"share": data.get("share"), "path": rel, "entries": entries, "limits": limits,
                        "readonly": here_ro, "thumbs": prev, "thumbs_pending": bool(will)}, squeeze=True)

        def warm():
            try:
                warm_thumbs(share, rel, entries)
            except Exception:  # noqa: BLE001 - previews are a nicety
                pass
        if will:
            threading.Thread(target=warm, name="stargate-warm", daemon=True).start()

    def hdr(self, name):
        return urllib.parse.unquote(self.headers.get(name, ""))

    def api_upload(self):
        # Where the file goes travels in headers, not the address, so names
        # never end up in URLs, logs or browser history.
        share = self.share_of(self.hdr("X-Share") or CFG.get("upload_share"))
        rel = self.hdr("X-Path")
        to = self.hdr("X-To-Device")
        if to:
            if to not in STATE.devices():
                self.close_connection = True
                return self.error_json(404, "That device isn't paired any more")
            share, rel = f"@inbox:{to}", ""
        name = safe_filename(self.hdr("X-Name"))
        resolve(share, rel)  # refuse bad destinations before taking the upload
        if not share.startswith("@inbox:"):
            need_write(share)
        length = self.headers.get("Content-Length")
        if length is None:
            self.close_connection = True
            return self.error_json(411, "Missing Content-Length")
        remaining = int(length)
        try:
            if remaining + storage.min_free(CFG) > shutil.disk_usage(LANDING.dir).free:
                raise NoSpace(f"Not enough space on {CFG['name']} to receive this.")
            if not share.startswith("@inbox:"):
                space_check(share, rel, remaining, disk_check=False)
        except NoSpace:
            self.close_connection = True
            raise
        # Everything lands in the landing zone first. It only moves on to its
        # folder once the virus scanner says it's clean.
        item_id, tmp = LANDING.new_slot(name)
        digest = hashlib.sha256()
        # Shown on In transit and the Starmap while it arrives
        track = None if share.startswith("@inbox:") else "u:" + item_id
        if track:
            INCOMING.begin(track, self.dev_id, "app", share, rel, name, remaining,
                           batch_total=self.hdr("X-Batch-Count"), batch_index=self.hdr("X-Batch-Index"))
        try:
            with open(tmp, "wb") as f:
                # read1: whatever has come in so far, so progress moves smoothly
                read = getattr(self.rfile, "read1", self.rfile.read)
                while remaining > 0:
                    chunk = read(min(CHUNK, remaining))
                    if not chunk:
                        raise ConnectionResetError
                    f.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
                    if track:
                        INCOMING.add(track, len(chunk))
            want = self.headers.get("X-Content-SHA256")
            if want and want.lower() != digest.hexdigest():
                raise PathError("File arrived damaged, please try again")
        except BaseException:
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
            if track:
                INCOMING.end(track, ok=False)
            raise
        if track:
            INCOMING.checking(track)
        mt = self.hdr("X-Mtime")
        dest = {"share": share, "path": rel}
        if self.hdr("X-Policy") in ("skip", "keep_both", "replace"):
            dest["policy"] = self.hdr("X-Policy")  # the phone's pipelines skip photos already there
        LANDING.submit(item_id, name, dest,
                       mtime=int(mt) / 1000 if mt.isdigit() else None, from_dev=self.dev_id,
                       sha256=digest.hexdigest(), kind="send" if to else "upload")
        try:
            it = LANDING.wait(item_id, 25)
        finally:
            if track:
                INCOMING.end(track)
        self.send_json({"ok": True, "status": it["status"], "name": it.get("final_name") or name,
                        "outcome": it.get("outcome"), "detail": it.get("detail", ""), "sha256": digest.hexdigest()})

    def api_upload_check(self):
        """Before the phone sends a file: is it on the hub already?
        Asked first with only the name and size ("maybe"), so a new photo
        needn't be read twice on the phone; with its SHA-256 fingerprint, the
        answer is where a copy is, if anywhere in this hub's own folders the
        phone may see (moved or renamed since counts too)."""
        data = self.read_json()
        share = self.share_of(data.get("share") or CFG.get("upload_share"))
        rel = str(data.get("path", "")).strip("/")
        name = safe_filename(data.get("name"))
        try:
            size = int(data.get("size"))
        except (TypeError, ValueError):
            size = -1
        sha = str(data.get("sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            sha = ""
        if link_share(share) or share.startswith("@") or size <= 0:
            return self.send_json({"have": None, "maybe": False})
        need_write(share)
        check_access(share, rel, "write")
        return self.send_json(find_copy(share, rel, name, size, sha, anywhere=data.get("anywhere") is not False))

    def remote_write(self, share, op, args):
        ls = link_share(share)
        if not is_writable(share):
            raise PathError("That folder is read only")
        r = LINKS.call_json(ls[0], op, {"share": ls[1], **args})
        INDEX.mark_dirty(ls[0])
        return r

    def api_mkdir(self):
        data = self.read_json()
        share = self.share_of(data.get("share"))
        if link_share(share):
            self.remote_write(share, "mkdir", {"path": str(data.get("path", "")).strip("/"), "name": data.get("name")})
            return self.send_json({"ok": True})
        need_write(share)
        parent = resolve(share, data.get("path", ""))
        name = safe_filename(data.get("name"))
        os.makedirs(os.path.join(parent, name), exist_ok=True)
        DIRSIZE.invalidate(parent)
        self.send_json({"ok": True})

    def items(self, data):
        out = []
        for it in data.get("items", [])[:1000]:
            share = self.share_of(it.get("share"))
            rel = str(it.get("path", "")).strip("/")
            if not rel:
                raise PathError("Can't change a shared folder itself")
            need_write(share)
            out.append(resolve(share, rel))
        return out

    def api_delete(self):
        """Deleted files go to Stargate's Trash (a hidden folder in their
        shared folder, same disk), listed on the Trash page with Restore.
        After trash_days they move on to the computer's Recycle Bin."""
        data = self.read_json()
        items = data.get("items", [])[:1000]
        n = 0
        for it in items:
            share = self.share_of(it.get("share"))
            rel = str(it.get("path", "")).strip("/")
            if not rel:
                raise PathError("Can't change a shared folder itself")
            ls = link_share(share)
            if ls:
                r = self.remote_write(share, "trash", {"path": rel})
                cloud = bool(LINKS and LINKS.is_cloud(ls[0]))
                trash_record(ls[0], ls[1], rel, self.dev_id, r.get("id"), r.get("size"), r.get("dir"),
                             where="drive" if cloud else ("trash" if r.get("id") else "bin"))
            else:
                need_write(share)
                hub_trash(share, rel, self.dev_id)
            n += 1
        if any(not link_share(self.share_of(it.get("share"))) for it in items):
            INDEX.mark_dirty("hub")
        self.send_json({"ok": True, "count": n, "trash": True})

    # Favourites and albums ------------------------------------------
    def api_albums(self, what):
        data = self.read_json(limit=512 * 1024)
        aid = str(data.get("id", ""))
        name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()[:80]
        try:
            if what == "get":
                a = COLL.album(aid)
                if not a:
                    return self.error_json(404, "That album was deleted")
                return self.send_json({"album": {"id": a["id"], "name": a["name"], "created": a.get("created")},
                                       "items": resolve_refs(a["items"])})
            if what == "new":
                refs = make_refs(self, data.get("items"))
                aid = COLL.new_album(name or "New album", refs)
                fingerprint_refs(refs)
                log_event(self.dev_id, "album.created", name or "New album")
                return self.send_json({"ok": True, "id": aid})
            if what == "add":
                refs = make_refs(self, data.get("items"))
                n = COLL.add(aid, refs)
                fingerprint_refs(refs)
                return self.send_json({"ok": True, "count": n})
            if what == "remove":
                COLL.remove(aid, make_refs(self, data.get("items"), check=False))
                return self.send_json({"ok": True})
            if what == "rename":
                if not name:
                    raise PathError("Type a name")
                COLL.rename(aid, name)
                return self.send_json({"ok": True})
            if what == "delete":
                a = COLL.album(aid)
                COLL.delete(aid)
                for g in [g for g, v in (STATE.data.get("guests") or {}).items()
                          if (v.get("scope") or {}).get("album") == aid]:
                    revoke_guest(g)
                log_event(self.dev_id, "album.deleted", (a or {}).get("name"))
                return self.send_json({"ok": True})
        except KeyError:
            return self.error_json(404, "That album was deleted")
        return self.error_json(404, "Not found")

    # Save as ZIP ---------------------------------------------------
    def api_zip(self):
        """Plan a ZIP of the chosen files and folders: how many files, how
        big. The browser then downloads /z/<token> (once, within 10 minutes)."""
        data = self.read_json(limit=512 * 1024)
        plan = zip_plan([(self.share_of(it.get("share")), str(it.get("path", "")).strip("/"))
                         for it in (data.get("items") or [])[:5000]])
        name = safe_filename(str(data.get("name") or "") or default_zip_name(plan)) or "Stargate.zip"
        if not name.lower().endswith(".zip"):
            name += ".zip"
        tok = ZIPS.put(self.dev_id, plan, name)
        files = [p for p in plan if not p[4]]
        return self.send_json({"token": tok, "name": name, "files": len(files), "bytes": sum(p[3] for p in files)})

    def serve_zip(self, tok, owner, deadline=None, guest=None):
        z = ZIPS.take(tok, owner)
        if not z:
            return self.error_json(404, "This download has expired. Choose Save as ZIP again.")
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(z['name'])}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", FILE_CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        out = stargate_zip.Chunked(self.wfile, deadline)
        try:
            total = stargate_zip.write_zip(out, zip_entries(z["plan"]), deadline=deadline,
                                          should_stop=(lambda: not self.alive()) if self.alive else None)
            out.close()
        except Exception as e:  # noqa: BLE001 - any failure: an unfinished download, never a broken "finished" one
            self.close_connection = True
            print(f"  ZIP stopped: {type(e).__name__}: {e}")
            return
        if guest:
            log_event("guest:" + guest, "guest.zip", z["name"], bytes=total)
            guest_spent(guest, "zip")  # a one-time link ends with its ZIP

    # Trash -----------------------------------------------------------
    def api_trash(self):
        names = {k: v.get("name") for k, v in STATE.devices().items()}
        comps = {l["id"]: l for l in (LINKS.summary() if LINKS else [])}
        out = []
        for r in TRASH.all() if TRASH else []:
            c = r.get("computer", "hub")
            if not can_see(trash_share(r), "/".join(p for p in (r.get("path"), r.get("name")) if p)):
                continue
            out.append({**{k: r.get(k) for k in ("id", "share", "path", "name", "size", "dir", "at", "where")},
                        "by": names.get(r.get("by")) or r.get("by_name") or "a device",
                        "computer": CFG["name"] if c == "hub" else (comps.get(c) or {}).get("name", "another computer"),
                        "online": c == "hub" or bool((comps.get(c) or {}).get("online")),
                        "expires": r.get("at", 0) + trash_days() * 86400})
        out.sort(key=lambda r: -r["at"])
        self.send_json({"items": out, "days": trash_days()})

    def api_trash_action(self, what):
        data = self.read_json()
        if what == "empty":
            ids = [r["id"] for r in TRASH.all()]
        else:
            ids = [str(data.get("id", ""))]
        if req_dev():  # only what this device can see, and change only where it may write
            ids = [i for i in ids if TRASH.get(i) and can_see(trash_share(TRASH.get(i)), TRASH.get(i).get("path", ""))]
            for i in ids:
                check_access(trash_share(TRASH.get(i)), TRASH.get(i).get("path", ""), "write")
        done = []
        for rid in ids:
            r = TRASH.get(rid)
            if not r:
                if what == "empty":
                    continue
                return self.error_json(404, "It isn't in the Trash any more")
            if r.get("where") != "trash":
                TRASH.drop(rid)  # only a note: the file is in a Recycle Bin or Drive's trash
                continue
            c = r.get("computer", "hub")
            if what == "restore":
                policy = str(data.get("policy") or "ask")
                if c == "hub":
                    root = CFG["_shares"].get(r["share"])
                    if root is None:
                        return self.error_json(404, "That shared folder isn't shared any more")
                    need_write(r["share"])
                    root = os.path.realpath(root)
                    folder = resolve(r["share"], r.get("path", ""))
                    try:
                        name = stargate_trash.restore(root, r["tid"], folder, policy,
                                                     trash_old=lambda p: hub_trash(r["share"], os.path.relpath(p, root).replace(os.sep, "/"), self.dev_id))
                    except FileExistsError:
                        return self.send_json({"error": f"Something called {r['name']} is there now.", "exists": True}, 409)
                    INDEX.mark_dirty("hub")
                else:
                    try:
                        res = self.remote_write(f"@link:{c}:{r['share']}", "restore",
                                                {"id": r["tid"], "path": r.get("path", ""), "policy": policy})
                    except LinkError as e:
                        if getattr(e, "status", 0) == 409:
                            return self.send_json({"error": f"Something called {r['name']} is there now.", "exists": True}, 409)
                        raise
                    name = res.get("name")
                TRASH.drop(rid)
                log_event(self.dev_id, "trash.restored", "/".join(x for x in (r["share"], r.get("path"), r["name"]) if x),
                          computer=c, as_name=name)
                done.append({"id": rid, "name": name})
            else:  # purge or empty: gone for good
                if c == "hub":
                    root = CFG["_shares"].get(r["share"])
                    if root is not None:
                        try:
                            stargate_trash.purge(root, r["tid"])
                        except FileNotFoundError:
                            pass
                else:
                    self.remote_write(f"@link:{c}:{r['share']}", "purge", {"id": r["tid"]})
                TRASH.drop(rid)
                log_event(self.dev_id, "trash.deleted", "/".join(x for x in (r["share"], r.get("path"), r["name"]) if x),
                          computer=c)
                done.append({"id": rid})
        self.send_json({"ok": True, "done": done})

    def api_rename(self):
        data = self.read_json()
        share = self.share_of(data.get("share"))
        if link_share(share):
            rel = str(data.get("path", "")).strip("/")
            r = self.remote_write(share, "rename", {"path": rel, "name": data.get("name")})
            if r.get("name"):
                COLL.moved((share, rel), (share, "/".join(p for p in (rel.rpartition("/")[0], r["name"]) if p)))
            return self.send_json({"ok": True, "name": r.get("name")})
        INDEX.mark_dirty("hub")
        [full] = self.items({"items": [data]})
        name = safe_filename(data.get("name"))
        target = os.path.join(os.path.dirname(full), name)
        if os.path.exists(target):
            return self.error_json(409, "Something with that name is already there")
        os.rename(full, target)
        DIRSIZE.invalidate(os.path.dirname(full))
        rel = str(data.get("path", "")).strip("/")
        COLL.moved((share, rel), (share, "/".join(p for p in (rel.rpartition("/")[0], name) if p)))
        # A rename right after starring can beat the background fingerprint
        # (it looked for the old name): ask again at the new one.
        fingerprint_refs(COLL.unhashed(share, "/".join(p for p in (rel.rpartition("/")[0], name) if p)))
        if VERSIONS:
            VERSIONS.follow(share, rel, "/".join(p for p in (rel.rpartition("/")[0], name) if p))
        self.send_json({"ok": True, "name": name})

    # older versions of a file -------------------------------------------
    def _version_target(self, data):
        share, rel = self.share_of(data.get("share")), str(data.get("path", "")).strip("/")
        if not rel or link_share(share) or share == PC_SHARE or not VERSIONS:
            return share, rel, None
        if not can_see(share, rel):
            raise FileNotFoundError
        return share, rel, resolve(share, rel)

    def api_versions(self):
        """A file's older versions (on the hub), newest first."""
        data = self.read_json()
        share, rel, full = self._version_target(data)
        if full is None:
            return self.send_json({"versions": [], "on": versions_on()})
        names = {k: v.get("name") for k, v in STATE.devices().items()}
        out = [{"id": r["id"], "at": r.get("at"), "size": r.get("size"), "mtime": r.get("mtime"), "why": r.get("why"),
                "by": names.get(r.get("by")) or r.get("by_name")} for r in VERSIONS.of(share, rel)]
        self.send_json({"versions": out, "on": versions_on(),
                        "days": _cfg_int("versions_days", stargate_versions.DEFAULT_DAYS)})

    def api_versions_restore(self):
        """Put an older version back. What's there now becomes a version too."""
        data = self.read_json()
        need_write(self.share_of(data.get("share")))
        share, rel, full = self._version_target(data)
        rec = VERSIONS.get(str(data.get("version", ""))) if full is not None else None
        if not rec or rec.get("share") != share or rec.get("path") != rel:
            raise PathError("That version isn't there any more.")
        root = os.path.realpath(CFG["_shares"][share])
        try:
            VERSIONS.restore(root, rec, full, by=self.dev_id, by_name=(STATE.devices().get(self.dev_id) or {}).get("name"),
                             per_file=_cfg_int("versions_per_file", stargate_versions.DEFAULT_PER_FILE),
                             to_bin=send2trash if HAVE_TRASH else None)
        except FileNotFoundError:
            VERSIONS.records.drop(rec["id"])
            raise PathError("That version isn't there any more.") from None
        get_hashes().forget(full)
        drop_medium(full)
        DIRSIZE.invalidate(os.path.dirname(full))
        INDEX.mark_dirty("hub")
        log_event(self.dev_id, "file.version_restored", "/".join(x for x in (share, rel) if x))
        self.send_json({"ok": True, "id": HANDLES.get_id(share, rel)})

    def api_versions_file(self, q, head=False):
        """Download an older version, to compare it with the file as it is."""
        rec = VERSIONS.get(str((q.get("v") or [""])[0])) if VERSIONS else None
        if not rec or rec.get("share") not in CFG["_shares"]:
            raise FileNotFoundError
        share, rel = rec["share"], rec["path"]
        if not can_see(share, rel):
            raise FileNotFoundError
        resolve(share, rel.rpartition("/")[0])  # the folder's rules for this device
        _, src = VERSIONS.file_of(os.path.realpath(CFG["_shares"][share]), rec)
        base, ext = os.path.splitext(rel.rpartition("/")[2])
        name = f"{base} (version {time.strftime('%Y-%m-%d %H.%M', time.localtime(rec.get('at') or 0))}){ext}"
        self.send_file(src, mimetypes.guess_type(name)[0] or "application/octet-stream", download=True, head=head, name=name)

    def api_guard_resume(self):
        """Let a device paused for changing lots of files change files again (PIN)."""
        data = self.read_json()
        dev = str(data.get("dev", ""))
        ok = bool(GUARD) and GUARD.resume(dev)
        if ok:
            log_event(self.dev_id, "guard.resumed", (STATE.devices().get(dev) or {}).get("name", ""), id=dev)
            _HEALTH["t"] = 0
        self.send_json({"ok": ok})

    def api_rotate(self):
        """Rotate a photo left or right, written back to the file on the
        computer it's on. JPEG is lossless (only the rotation flag changes)."""
        data = self.read_json()
        share, rel = self.share_of(data.get("share")), str(data.get("path", "")).strip("/")
        direction = str(data.get("dir", ""))
        if not stargate_rotate.can_rotate(rel):
            raise PathError("This kind of file can't be rotated here")
        if link_share(share):
            r = self.remote_write(share, "rotate", {"path": rel, "dir": direction})
            return self.send_json({"ok": True, "lossless": r.get("lossless"), "id": HANDLES.get_id(share, rel)})
        need_write(share)
        full = resolve(share, rel)
        if not os.path.isfile(full):
            raise FileNotFoundError
        try:
            r = stargate_rotate.rotate_file(full, direction)
        except stargate_rotate.CantRotate as e:
            raise PathError(str(e))
        get_hashes().forget(full)
        get_hashes().get(full)  # its new fingerprint, so the integrity check doesn't mistake it for damage
        return self.send_json({"ok": True, "lossless": r["lossless"], "id": HANDLES.get_id(share, rel)})

    def api_move(self):
        data = self.read_json()
        paths = self.items(data)
        to = data.get("to") or {}
        need_write(self.share_of(to.get("share")))
        dest = resolve(self.share_of(to.get("share")), to.get("path", ""))
        if not os.path.isdir(dest):
            raise FileNotFoundError
        moved = 0
        to_share, to_rel = self.share_of(to.get("share")), str(to.get("path", "")).strip("/")
        for it, full in zip(data.get("items", []), paths):
            if os.path.isdir(full) and (dest == full or dest.startswith(full + os.sep)):
                raise PathError("Can't move a folder into itself")
            if os.path.dirname(full) == dest:
                continue
            with _name_lock:
                target = unique_path(dest, os.path.basename(full))
                shutil.move(full, target)
            COLL.moved((self.share_of(it.get("share")), str(it.get("path", "")).strip("/")),
                       (to_share, "/".join(p for p in (to_rel, os.path.basename(target)) if p)))
            moved += 1
        self.send_json({"ok": True, "count": moved})

    def api_send(self):
        """Copy files that are on the PC into another device's inbox.
        copy2 keeps the file's dates and all of its metadata."""
        data = self.read_json()
        to = str(data.get("to", ""))
        if to not in STATE.devices():
            return self.error_json(404, "That device isn't paired any more")
        ids = []
        for h in data.get("ids", [])[:1000]:
            if link_share(HANDLES.key(str(h))[0]):
                ids.append(self.fetch_remote(str(h), {"share": f"@inbox:{to}", "path": ""}, "send"))
                continue
            src = HANDLES.lookup(str(h))
            if os.path.isfile(src):
                # A copy goes through the landing zone like any other transfer.
                name = os.path.basename(src)
                item_id, slot = LANDING.new_slot(name)
                shutil.copy2(src, slot)
                LANDING.submit(item_id, name, {"share": f"@inbox:{to}", "path": ""},
                               mtime=os.path.getmtime(src), from_dev=self.dev_id, kind="send")
                ids.append(item_id)
        self.send_json({"ok": True, "count": len(ids), **self.landing_counts(ids)})

    def landing_counts(self, ids):
        counts = {"delivered": 0, "blocked": 0, "held": 0, "checking": 0}
        deadline = time.time() + 30
        for item_id in ids:
            st = LANDING.wait(item_id, max(0.1, deadline - time.time()))["status"]
            key = {"delivered": "delivered", "blocked": "blocked", "held": "held", "error": "held"}.get(st, "checking")
            counts[key] += 1
        return counts

    # resumable uploads ---------------------------------------------------
    def upload_dest(self, data):
        to = str(data.get("to") or "")
        if to:
            if to not in STATE.devices():
                raise PathError("That device isn't paired any more")
            share, rel = f"@inbox:{to}", ""
        else:
            share = self.share_of(data.get("share") or CFG.get("upload_share"))
            rel = str(data.get("path", "")).strip("/")
        if is_deposit(share):
            # Straight into the remote Inbox, never a folder inside it and
            # never replacing anything: a name already there gets a suffix on
            # the VM. Nothing is listed first (the Inbox never shows its contents).
            if not is_writable(share):
                raise PathError("That computer is offline")
            return {"share": share, "path": "", "policy": "keep_both", "new_name": None}
        if link_share(share):
            if not is_writable(share):
                raise PathError("That folder is read only")
            cloud_guard(share)
            LINKS.call_json(link_share(share)[0], "list", {"share": link_share(share)[1], "path": rel})
        else:
            resolve(share, rel)
            if not share.startswith("@inbox:"):
                need_write(share)
        pol = str(data.get("policy") or "keep_both")
        if pol not in POLICIES:
            raise PathError("Bad choice")
        return {"share": share, "path": rel, "policy": pol,
                "new_name": safe_filename(data["new_name"]) if data.get("new_name") else None}

    def api_up_start(self):
        data = self.read_json()
        size = int(data.get("size", -1))
        if size < 0:
            raise PathError("Bad size")
        if size + storage.min_free(CFG) > shutil.disk_usage(LANDING.dir).free:
            raise NoSpace(f"Not enough space on {CFG['name']} to receive this: {storage.fmt(shutil.disk_usage(LANDING.dir).free)} free, "
                          f"{storage.fmt(size)} needed, and Stargate always leaves {storage.fmt(storage.min_free(CFG))} free.")
        dest = self.upload_dest(data)
        warn = space_check(dest["share"], dest["path"], size, disk_check=False)
        mt = data.get("mtime")
        m = UPLOADS.start(self.dev_id, safe_filename(data.get("name")), size,
                          int(mt) / 1000 if isinstance(mt, (int, float)) and mt > 0 else None,
                          dest, str(data.get("key", ""))[:300])
        if not link_share(dest["share"]):
            storage.reserve_for(CFG, resolve, dest["share"], dest["path"], size - m["received"], m["uid"])
        if not dest["share"].startswith("@inbox:"):
            INCOMING.begin("c:" + m["uid"], self.dev_id, "browser", dest["share"], dest["path"], m["name"], size, got=m["received"])
        self.send_json({"uid": m["uid"], "received": m["received"], "piece": 8 * CHUNK, "warn": warn})

    def api_up_chunk(self):
        n = int(self.headers.get("Content-Length") or -1)
        if n < 0 or n > UP_PIECE_MAX:
            self.close_connection = True
            return self.error_json(413, "Piece too large")
        data, left = bytearray(), n
        while left > 0:
            chunk = self.rfile.read(min(CHUNK, left))
            if not chunk:
                raise ConnectionResetError
            data += chunk
            left -= len(chunk)
        try:
            got = UPLOADS.put(self.headers.get("X-Upload", ""), self.dev_id, int(self.headers.get("X-Offset", -1)),
                              self.headers.get("X-Chunk-SHA256", ""), bytes(data))
        except Damaged as e:
            return self.error_json(422, f"Damaged in transit ({e}). Sending it again.")
        INCOMING.progress("c:" + str(self.headers.get("X-Upload", "")), got)
        self.send_json({"received": got})

    def api_up_finish(self):
        data = self.read_json()
        item_id, sha, m = UPLOADS.finish(str(data.get("uid", "")), self.dev_id)
        storage.release(m["uid"])  # from here the landing zone guards it
        track = "c:" + m["uid"]
        if data.get("sha256") and str(data["sha256"]).lower() != sha:
            INCOMING.end(track, ok=False)
            shutil.rmtree(os.path.dirname(LANDING._file({"id": item_id, "name": m["name"]})), ignore_errors=True)
            return self.error_json(422, "The file arrived different from the one sent. Not saved.")
        INCOMING.checking(track)
        LANDING.submit(item_id, m["name"], m["dest"], mtime=m["mtime"], from_dev=self.dev_id, sha256=sha,
                       kind="send" if m["dest"]["share"].startswith("@inbox:") else "upload")
        try:
            it = LANDING.wait(item_id, 25)
        finally:
            INCOMING.end(track)
        if is_deposit(m["dest"]["share"]):
            # Say only how it went, never the name it got on the VM (that would
            # tell whether a file of that name was already in the Inbox).
            return self.send_json({"ok": True, "status": deposit_status(it), "deposit": True, "sha256": sha,
                                   "detail": it.get("detail", "") if it["status"] != "delivered" else ""})
        self.send_json({"ok": True, "status": it["status"], "outcome": it.get("outcome"),
                        "name": it.get("final_name") or m["name"], "detail": it.get("detail", ""), "sha256": sha})

    # duplicates and "also on" ------------------------------------------
    def api_check(self):
        """Before files go somewhere: which names are already taken there,
        and which files may already be there under any name (same size;
        confirmed by fingerprint)."""
        data = self.read_json(limit=2 << 20)
        dest = self.upload_dest(data.get("dest") or {})
        dev = dev_of(dest["share"])
        INDEX.fresh(dev)
        names = list_names(dest["share"], dest["path"])
        lower = {n.lower(): n for n in names}
        out, deadline = [], time.time() + 20
        for f in (data.get("files") or [])[:2000]:
            name = safe_filename(f.get("name"))
            size = int(f.get("size") or 0)
            r = {"name": name}
            hit = lower.get(name.lower())
            if hit:
                r["exists"] = {"name": hit, "size": names[hit][0], "dir": names[hit][1]}
            src = f.get("src")
            if size and not f.get("dir") and not dest["share"].startswith("@inbox:"):
                cands = [c for c in INDEX.candidates(dev, size)][:10]
                if hit and names[hit][0] == size and not names[hit][1]:
                    me = (link_share(dest["share"])[1] if link_share(dest["share"]) else dest["share"],
                          "/".join(p for p in (dest["path"], hit) if p))
                    if not any((c[0], c[1]) == me for c in cands):
                        cands.insert(0, (me[0], me[1], 0))
                if src and cands and time.time() < deadline:
                    s_share = self.share_of(src.get("share"))
                    s_ls = link_share(s_share)
                    try:
                        mine = INDEX.now(dev_of(s_share), s_ls[1] if s_ls else s_share, str(src.get("path", "")).strip("/"))
                        r["same"] = self.matches(dev, mine, size, cands, deadline, exclude=(s_share, src.get("path")))
                    except (PathError, OSError, LinkOffline, LinkError):
                        pass
                elif cands:
                    r["need_hash"] = True
            out.append(r)
        self.send_json({"files": out})

    def matches(self, dev, sha, size, cands, deadline, exclude=None):
        found = []
        for share, rel, mtime in cands:
            if time.time() > deadline:
                break
            full_share = share if dev == "hub" else f"@link:{dev}:{share}"
            if exclude and (full_share, str(exclude[1]).strip("/")) == (exclude[0], rel):
                continue
            try:
                if INDEX.now(dev, share, rel, size, mtime or None) == sha:
                    found.append({"share": full_share, "path": rel, "where": share_label(full_share, rel)})
            except (PathError, OSError, LinkOffline, LinkError):
                continue
        return found

    def api_check_hash(self):
        """The browser fingerprinted a file it's about to send: is that exact
        file already at the destination's computer?"""
        data = self.read_json(limit=1 << 20)
        dest = self.upload_dest(data.get("dest") or {})
        dev = dev_of(dest["share"])
        INDEX.fresh(dev)
        names = list_names(dest["share"], dest["path"])
        out, deadline = [], time.time() + 20
        for f in (data.get("files") or [])[:500]:
            size, sha = int(f.get("size") or 0), str(f.get("sha256") or "").lower()
            cands = INDEX.candidates(dev, size)[:10]
            name = safe_filename(f.get("name"))
            if name in names and names[name][0] == size:
                me = (link_share(dest["share"])[1] if link_share(dest["share"]) else dest["share"],
                      "/".join(p for p in (dest["path"], name) if p))
                if not any((c[0], c[1]) == me for c in cands):
                    cands.insert(0, (me[0], me[1], 0))
            out.append({"name": name, "same": self.matches(dev, sha, size, cands, deadline) if re.fullmatch(r"[0-9a-f]{64}", sha) else []})
        self.send_json({"files": out})

    def api_presence(self):
        data = self.read_json(limit=1 << 20)
        share = self.share_of(data.get("share"))
        rel = str(data.get("path", "")).strip("/")
        ls = link_share(share)
        dev = ls[0] if ls else "hub"
        entries = []
        for e in (data.get("files") or [])[:3000]:
            name = str(e.get("name", ""))
            if "/" in name or name in ("", ".", ".."):
                continue
            entries.append((str(e.get("id")), ls[1] if ls else share, "/".join(p for p in (rel, name) if p),
                            int(e.get("size") or 0), int(e.get("mtime") or 0)))
        if INDEX.devs.get(dev) is None:
            INDEX.mark_dirty(dev)
        found, pending = INDEX.presence(dev, entries)
        self.send_json({"found": found, "pending": pending,
                        "indexing": [d for d in INDEX.online() if d not in INDEX.devs]})

    # transfer queue ------------------------------------------------------
    def api_jobs_add(self):
        data = self.read_json(limit=4 << 20)
        kind = data.get("kind")
        if kind not in ("copy", "move"):
            raise PathError("Bad job")
        items = []
        for it in (data.get("items") or [])[:5000]:
            share = self.share_of(it.get("share"))
            rel = str(it.get("path", "")).strip("/")
            if not rel:
                raise PathError("Can't move or copy a whole shared folder")
            if kind == "move" and not is_writable(share):
                raise PathError("Those files are on a read-only folder, so they can only be copied")
            if not link_share(share):
                resolve(share, rel)
            items.append({"share": share, "path": rel, "dir": bool(it.get("dir")), "size": int(it.get("size") or 0)})
        if not items:
            raise PathError("Nothing to do")
        dest = self.upload_dest(data.get("dest") or {})
        if is_deposit(dest["share"]):
            # A drop-only Inbox: files only, and copied (the original stays until
            # you know it arrived). job_plan checks again when it runs.
            if kind == "move":
                raise PathError("Files can only be copied into this Inbox, not moved")
            if any(it["dir"] for it in items):
                raise PathError("This Inbox takes files, not folders")
        if not link_share(dest["share"]):
            dfull = resolve(dest["share"], dest["path"])
            for it in items:
                if not link_share(it["share"]):
                    sfull = resolve(it["share"], it["path"])
                    if dfull == sfull or dfull.startswith(sfull + os.sep):
                        raise PathError("Can't put a folder inside itself")
        policies = {}
        for k, v in (data.get("policies") or {}).items():
            if isinstance(v, dict) and v.get("policy") in POLICIES:
                policies[str(k)] = {"policy": v["policy"], "new_name": v.get("new_name")}
        run_at = data.get("run_at")
        run_at = float(run_at) if isinstance(run_at, (int, float)) and run_at > time.time() + 5 else None
        n = len(items)
        what = items[0]["path"].rsplit("/", 1)[-1] if n == 1 else f"{n} items"
        job = JOBS.add({"kind": kind, "items": items, "dest": {"share": dest["share"], "path": dest["path"]},
                        "policy": dest["policy"] if data.get("policy") else "keep_both", "policies": policies,
                        "run_at": run_at, "by": self.dev_id,
                        "label": f"{'Move' if kind == 'move' else 'Copy'} {what}",
                        "to_label": share_label(dest["share"], dest["path"]),
                        "bytes_total": sum(i["size"] for i in items)})
        self.send_json(self.public_job(job))

    @staticmethod
    def public_job(j):
        out = {k: v for k, v in j.items() if k not in ("items", "done", "policies", "cancel", "pause", "pkeys", "fp_ids")}
        out["verified"] = job_verified(j)
        return out

    def api_jobs(self):
        jobs = [self.public_job(j) for j in JOBS.list()]
        if req_dev():  # a device with folder rules sees only the transfers it started
            jobs = [j for j in jobs if j.get("by") == self.dev_id]
        self.send_json({"jobs": jobs, "incoming": self.incoming_list(), "now": time.time()})

    def incoming_list(self):
        """Uploads arriving from other devices (a phone's camera
        backup, another browser), for the owner's own pages. A device with
        folder rules sees none; this browser's own uploads it already shows."""
        if self.role != "full" or req_dev():
            return []
        devs = STATE.devices()
        out = []
        for a in INCOMING.snapshot():
            if a["via"] == "browser" and a["dev"] == self.dev_id:
                continue
            d = devs.get(a["dev"]) or {}
            a = dict(a, from_name=d.get("name") or "A device", mine=a["dev"] == self.dev_id,
                     to_label=share_label(a["share"], a["path"]))
            out.append(a)
        return out

    def api_jobs_action(self):
        data = self.read_json()
        if req_dev() and not any(j.get("id") == str(data.get("id", "")) and j.get("by") == self.dev_id for j in JOBS.list()):
            raise FileNotFoundError
        try:
            j = JOBS.action(str(data.get("id", "")), str(data.get("action", "")))
        except KeyError:
            raise FileNotFoundError
        except ValueError as e:
            raise PathError(str(e))
        self.send_json(self.public_job(j))

    # linked computers --------------------------------------------------
    def fetch_remote(self, h, dest, kind):
        """Copy one file from a linked computer into the landing zone. Like
        any other arrival it's scanned before it reaches `dest`."""
        share, rel = HANDLES.key(h)
        lid, name_share = link_share(share)
        p = LINKS.call(lid, "file", {"share": name_share, "path": rel})
        name = safe_filename(os.path.basename(rel))
        item_id, slot = LANDING.new_slot(name)
        try:
            if p.meta.get("status") != 200:
                raise PathError("The other computer couldn't send it")
            left = p.length
            with open(slot, "wb") as f:
                while left > 0:
                    chunk = p.rfile.read(min(CHUNK, left))
                    if not chunk:
                        raise ConnectionResetError
                    f.write(chunk)
                    left -= len(chunk)
            p.consumed = True
        except BaseException:
            shutil.rmtree(os.path.dirname(slot), ignore_errors=True)
            raise
        finally:
            p.done.set()
        LANDING.submit(item_id, name, dest, mtime=None, from_dev=self.dev_id, kind=kind)
        return item_id

    def api_copyin(self):
        """Copy files from a linked computer into a folder on this PC."""
        data = self.read_json()
        to = data.get("to") or {}
        share = self.share_of(to.get("share"))
        if link_share(share):
            raise PathError("Pick a folder on this PC")
        resolve(share, to.get("path", ""))
        ids = [self.fetch_remote(str(h), {"share": share, "path": str(to.get("path", "")).strip("/")}, "copy")
               for h in data.get("ids", [])[:1000] if link_share(HANDLES.key(str(h))[0])]
        self.send_json({"ok": True, "count": len(ids), **self.landing_counts(ids)})

    # In-browser viewing (stargate_view): the computer holding the file reads
    # it and answers with plain data (text, table cells, a list of blocks) the
    # page draws itself, or with a picture from inside a document.
    def api_view(self, share, rel, q):
        part = q.get("part", [None])[0]
        if part is not None and not part.isdigit():
            raise FileNotFoundError
        if link_share(share):
            lid, name = link_share(share)
            if part is not None:
                return self.serve_remote(share, rel, q, op="viewpart", extra={"part": int(part)})
            with Tracked((lid, name, rel)):
                return self.send_json(LINKS.call_json(lid, "view", {"share": name, "path": rel}, wait=60))
        full = resolve(share, rel)
        if part is not None:
            data, ctype = stargate_view.view_part(full, int(part))
            return self.send_bytes(data, ctype, os.path.basename(full), plain=True)  # B: never kept by the browser
        self.send_json(stargate_view.view(full))

    def api_opening(self, q):
        """How far opening a file on another computer or in Drive has got (stargate_opening)."""
        try:
            share, rel = HANDLES.key(str((q.get("id") or [""])[0]))
        except FileNotFoundError:
            return self.send_json({})
        ls = link_share(share)
        st = OPENING.get((ls[0], ls[1], rel)) if ls else None
        return self.send_json(st or {})

    def serve_remote(self, share, rel, q, head=False, thumb=False, op=None, extra=None, keep_as=None):
        lid, name = link_share(share)
        # What the viewer waits on is noted for /api/opening; a
        # thumbnail isn't something anyone waits on, and a HEAD moves nothing
        if thumb == "thumb" or head:
            return self._serve_remote(share, rel, q, head, thumb, op, extra, None, keep_as)
        key = (lid, name, rel)
        with Tracked(key):
            return self._serve_remote(share, rel, q, head, thumb, op, extra, key, keep_as)

    def _serve_remote(self, share, rel, q, head, thumb, op, extra, track, keep_as=None):
        lid, name = link_share(share)
        args = {"share": name, "path": rel, **(extra or {})}
        ranged = op in (None, "file") and not thumb
        if ranged:
            rng = self.headers.get("Range")
            m = re.fullmatch(r"bytes=(\d+)-(\d*)", rng or "")
            if m:
                # Video players ask for "everything from here on" and then stop
                # reading once they've buffered enough. Answer in 8 MB pieces so
                # the link to the other computer is never left hanging.
                a = int(m.group(1))
                b = int(m.group(2)) if m.group(2) else a + REMOTE_PIECE - 1
                rng = f"bytes={a}-{min(b, a + REMOTE_PIECE - 1)}"
            args.update(range=rng, clean="clean" in q, head=head)
        if not op:
            op = thumb if thumb in ("thumb", "preview") else ("thumb" if thumb else "file")
        thumb = op in ("thumb", "viewpart")
        if op == "preview":
            args.update(range=None, clean=False, head=head)
        p = LINKS.call(lid, op, args)
        try:
            m = p.meta
            st = int(m.get("status", 200))
            if st == 416:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{m.get('size', 0)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                p.rfile.read(p.length)
                p.consumed = True
                return
            if st >= 400:
                body = json.loads(p.rfile.read(p.length) or b"{}")
                p.consumed = True
                return self.error_json(st, body.get("error", "The other computer refused"))
            ctype = str(m.get("ctype") or "application/octet-stream")
            download = "dl" in q
            if not thumb and not download and not INLINE_TYPES.match(ctype):
                download = True
            size = int(m.get("size", p.length))
            length = (int(m["end"]) - int(m["start"]) + 1 if size else 0) if "start" in m else p.length
            self.send_response(st)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Security-Policy", FILE_CSP)
            # B: only a real small thumbnail may stay in the browser's cache
            keep = op == "thumb" and bool(m.get("thumbnail"))
            self.send_header("Cache-Control", "private, max-age=3600" if keep else "no-store")
            if "start" in m:
                self.send_header("Accept-Ranges", "bytes")
            if st == 206:
                self.send_header("Content-Range", f"bytes {m['start']}-{m['end']}/{size}")
            if m.get("cleaned"):
                self.send_header("X-Metadata", "removed")
            fname = str(m.get("name") or os.path.basename(rel))
            self.send_header("Content-Disposition",
                             f"{'attachment' if download else 'inline'}; filename*=UTF-8''{urllib.parse.quote(fname)}")
            self.end_headers()
            left = p.length
            if (op == "preview" and keep_as and st == 200 and length == p.length
                    and remote_medium_ok(share, rel, p.length, ctype)):
                # A screen-size copy from the other computer or Drive is
                # kept here (encrypted) so the photo opens at once next time
                data = p.rfile.read(p.length)
                p.consumed = len(data) == p.length
                if p.consumed:
                    try:
                        viewcache().put("medium", keep_as, data)
                    except OSError:
                        pass
                self.wfile.write(data)
                return
            if keep and keep_as and st == 200 and 0 < p.length <= REMOTE_THUMB_MAX:
                # A real thumbnail from the other computer or Drive is
                # kept here (encrypted, like the hub's own) for the next visit
                data = p.rfile.read(p.length)
                p.consumed = len(data) == p.length
                if p.consumed:
                    try:
                        viewcache().put("thumbs", keep_as, data)
                    except OSError:
                        pass
                self.wfile.write(data)
                return
            if track:
                OPENING.update(track, done=0, total=p.length, stage="receiving")
            while left > 0:
                if getattr(self, "alive", None) and not self.alive():
                    self.close_connection = True
                    break  # p.consumed stays False: the link drops this transfer
                chunk = p.rfile.read(min(CHUNK, left))
                if not chunk:
                    break
                left -= len(chunk)
                self.wfile.write(chunk)
                if track:
                    OPENING.add(track, len(chunk))
            p.consumed = left == 0
        finally:
            p.done.set()

    def app_auth(self):
        """The Stargate app on this same computer (it can read .secrets)."""
        h = self.headers.get("Authorization") or ""
        return bool(APP_TOKEN and is_loopback(self.client_ip()) and h.startswith("App ")
                    and hmac.compare_digest(h[4:].strip(), APP_TOKEN))

    def clip_route(self, path, method, source, source_id):
        """The shared clipboard. GET (or POST from a linked computer) lists
        what's newer than ?after=, waiting up to ?wait= seconds for something new."""
        if CLIP is None:
            self.drain()
            return self.error_json(404, "The shared clipboard is turned off on the hub")
        if path == "/api/clip" and method in ("GET", "POST"):
            if method == "POST":
                data = self.read_json()
                after, wait = data.get("after", 0), data.get("wait", 0)
            else:
                _, q = self.parsed()
                after, wait = (q.get("after") or ["0"])[0], (q.get("wait") or ["0"])[0]
            try:
                after, wait = int(after), min(float(wait), 55)
            except (TypeError, ValueError):
                raise PathError("Bad request")
            items, latest = CLIP.wait(after, wait) if wait > 0 else CLIP.list(after)
            return self.send_json({"items": items, "latest": latest, "hours": CLIP.ttl / 3600, "me": source_id,
                                   "cleared": CLIP.cleared})
        if path == "/api/clip/put" and method == "POST":
            data = self.read_json(limit=stargate_clip.MAX_TEXT * 2 + 1024)
            try:
                return self.send_json(CLIP.add("text", str(data.get("text") or ""), source, source_id))
            except ValueError as e:
                raise PathError(str(e))
        if path == "/api/clip/image" and method == "PUT":
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            n = int(self.headers.get("Content-Length") or 0)
            if n > stargate_clip.MAX_IMAGE or ctype not in stargate_clip.IMAGE_TYPES:
                self.drain()
                raise PathError("Images on the shared clipboard can be PNG or JPEG, up to 5 MB.")
            body = self.rfile.read(n)
            try:
                return self.send_json(CLIP.add(ctype, body, source, source_id))
            except ValueError as e:
                raise PathError(str(e))
        if path.startswith("/api/clip/img/") and method == "GET":
            got = CLIP.image(path.rsplit("/", 1)[1])
            if not got:
                return self.error_json(404, "Gone from the clipboard")
            ctype, body = got
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", FILE_CSP)
            self.end_headers()
            return self.wfile.write(body)
        if path == "/api/clip/delete" and method == "POST":
            return self.send_json({"ok": CLIP.delete(str(self.read_json().get("id", "")))})
        if path == "/api/clip/clear" and method == "POST":
            self.drain()
            CLIP.clear()
            return self.send_json({"ok": True})
        self.drain()
        return self.error_json(404, "Not found")

    def link_cert(self, lid, csr, name):
        if not (stargate_mtls and os.path.exists(CA_KEY)):
            return None
        try:
            cert = stargate_mtls.sign_csr(CA_CERT, CA_KEY, str(csr or ""), "link", name, stargate_mtls.LINK_DAYS)
        except ValueError as e:
            raise PathError(f"Bad certificate request: {e}")
        STATE.add_cert("link", lid, stargate_mtls.record(cert))
        return stargate_mtls.pem(cert)

    # Switching the hub (Connect › "Make this computer the hub"): see hub_switch_* below.
    def link_handover(self, lid, step):
        data = self.read_json(limit=64 * 1024)
        if step == "start":
            return self.send_json(handover_start(lid, str(data.get("url") or "")))
        h = HANDOVER.get("cur")
        if not h or h["lid"] != lid or h["exp"] < time.time():
            return self.error_json(410, "The hub switch expired or was declined. Start again.")
        if step == "status":
            return self.send_json({"approved": h["approved"], "declined": h.get("declined", False), "exp": h["exp"]})
        if step == "cancel":
            HANDOVER.pop("cur", None)
            return self.send_json({"ok": True})
        if step == "bundle" and h["approved"]:
            bundle = handover_bundle(h, data.get("link") or {})
            self.send_json(bundle)
            threading.Thread(target=handover_finish_old, args=(h, data.get("link") or {}), daemon=True).start()
            return
        return self.error_json(403, "Not approved on the hub yet")

    def channel_route(self, method):
        """Everything that arrives on the remote channel: the link
        protocol only, for computers linked over the channel only, each with
        its own certificate. Without one, a computer may fetch the hub's CA
        and join with a remote link code while one is open, and nothing else."""
        if not host_allowed(self.headers.get("Host"), self.local_addr()):
            self.drain()
            self.close_connection = True
            return self.error_json(421, "Unknown host name")
        path, _ = self.parsed()
        cert = self.client_cert()
        if not cert:
            if LINKS.codes_open(remote=True):
                if method in ("GET", "HEAD") and path == "/ca.crt":
                    return self.serve_ca(head=(method == "HEAD"))
                if method == "POST" and path == "/link/join":
                    return self.link_route(path, method, channel=True)
            self.drain()
            self.close_connection = True
            channel_log("hub", "remote.nocert", key=f"c:{self.client_ip()}", ip=self.client_ip())
            return self.error_json(403, "Not allowed")
        if cert[0] != "link" or not is_remote_link(cert[1]):
            self.drain()
            self.close_connection = True
            return self.error_json(403, "Not allowed")
        if not path.startswith(CHANNEL_PATHS):
            self.drain()
            return self.error_json(404, "Not found")
        return self.link_route(path, method, channel=True)

    def api_remote(self, path, method):
        """Devices > Remote computers: the channel's state, approving a
        remote computer, and removing its access (both halves)."""
        if not (REMOTE_READ_RATE if method == "GET" else REMOTE_RATE).allow(self.dev_id):
            self.drain()
            return self.error_json(429, "Too many requests. Wait a minute.")
        if self.role != "full":
            self.drain()
            return self.send_json({"error": "Only a Full device can do this.", "role": "view"}, 403)
        if method == "GET":
            return self.send_json(remote_report())
        data = self.read_json()
        if not channel_cfg():
            return self.error_json(409, "The remote channel is off. Turn it on in config.json first (see deploy/vm-outbound/README.md).")
        if path == "/api/remote/new":
            code = remote_link_code()
            log_event(self.dev_id, "remote.code")
            return self.send_json({"code": code, "command": f"python3 stargate.py --link {code}", "expires_in": 600})
        lid = str(data.get("id", ""))
        if path == "/api/remote/approve":
            if not remote_approve(lid, self.dev_id):
                return self.error_json(404, "Nothing waiting for approval with that id")
            return self.send_json({"ok": True})
        try:
            return self.send_json(remote_remove(lid, self.dev_id))
        except FileNotFoundError:
            return self.error_json(404, "No remote computer with that id")

    def link_route(self, path, method="POST", channel=False):
        ip = self.client_ip()
        lim = CHANNEL_LIMITER if channel else LIMITER
        if method != "POST" and not path.startswith("/link/data/"):
            self.drain()
            return self.error_json(405, "Not allowed")
        if path == "/link/join":
            if not lim.allowed(ip):
                self.drain()
                return self.error_json(429, "Too many tries. Wait a bit.")
            data = self.read_json()
            if channel and not data.get("csr"):
                return self.error_json(400, "A remote computer needs its own certificate")
            r = LINKS.join(str(data.get("code", "")), data.get("name"), remote=channel)
            if not r:
                lim.failed(ip)
                if channel:
                    channel_log("hub", "remote.badcode", key=f"a:{ip}", ip=ip)
                return self.error_json(403, "That link code is wrong or has expired. Make a new one on the hub.")
            lim.ok(ip)
            out = {"id": r[0], "token": r[1], "name": CFG["name"]}
            if data.get("csr"):
                out["cert"] = self.link_cert(r[0], data["csr"], data.get("name"))
            if channel:
                out["pending"] = True
                channel_seen(r[0], ip)
                log_event(r[0], "remote.linked", LINKS.name_of(r[0]), ip=ip, pending=True)
            return self.send_json(out)
        lid = LINKS.auth(self.headers.get("Authorization"))
        if not lid:
            lim.failed(ip)
            self.drain()
            return self.error_json(401, "Not linked")
        cert = self.client_cert()
        if cert and cert[:2] != ("link", lid):
            self.drain()  # another device's certificate with this computer's token
            return self.error_json(401, "Not linked")
        if is_remote_link(lid) != channel or (channel and not cert):
            # A computer linked over the channel is only ever served there, with
            # its certificate; a home-network link never is.
            self.drain()
            return self.error_json(401, "Not linked")
        if channel:
            channel_seen(lid, ip)
            if LINKS.is_pending(lid) and path != "/link/cert":
                self.drain()
                LINKS.waiting[lid] = time.time()
                return self.send_json({"error": "Waiting for the owner's approval on the hub (Devices).", "pending": True}, 403)
        if path == "/link/cert":
            # Older links get their certificate here; every link renews it here.
            data = self.read_json(limit=32 * 1024)
            return self.send_json({"cert": self.link_cert(lid, data.get("csr"), LINKS.name_of(lid))})
        if path in ("/link/clip", "/link/clip/put"):
            # The Stargate app on a linked computer syncing its clipboard.
            name = LINKS.name_of(lid)
            return self.clip_route("/api/clip" if path == "/link/clip" else "/api/clip/put", method, name, "link:" + lid)
        if path == "/link/send":
            # stargate.py --send (or Send to > Stargate) on a linked computer
            if channel:
                self.drain()
                return self.error_json(403, "A remote computer can't send files to the hub this way")
            return self.receive_sent(lid, LINKS.name_of(lid))
        if path == "/link/client-certs":
            # Away mode: which device certificates this laptop should accept.
            self.drain()
            STATE.reload()
            fps = [c["fp"] for d in STATE.data["devices"].values() for c in d.get("certs") or []
                   if c.get("exp", 0) > time.time()]
            return self.send_json({"required": mtls_on(), "fps": fps})
        if path.startswith("/link/data/") and method == "GET":
            # A read-write folder on that computer fetching a file the hub sends it.
            src = LINKS.take_offer(lid, urllib.parse.unquote(path[len("/link/data/"):]))
            if not src or not os.path.isfile(src):
                return self.error_json(404, "Not found")
            return self.send_file(src, "application/octet-stream", download=True, name=os.path.basename(src))
        if path == "/link/hello":
            self.drain()
            LINKS.seen[lid] = (time.time(), LINKS.seen.get(lid, (0, []))[1])
            LINK_VERSIONS[lid] = str(self.headers.get("X-Stargate-Version") or "")[:20]
            LINK_ARRIVED.put((lid, time.time()))  # "when this computer comes online" pipelines
            return self.send_json({"ok": True, "name": CFG["name"], "version": VERSION})
        if path == "/link/leave":
            self.drain()
            if SEARCH:
                SEARCH.forget(lid)
            return self.send_json({"ok": LINKS.unlink(lid)})
        if path == "/link/pair":
            # The Connect window on a linked computer can open the hub in that
            # computer's browser already paired, without a PIN or QR code.
            self.drain()
            # The browser it opens is that computer's, so it's filed under
            # it (and the same browser opening it again is the same device).
            tok = STATE.new_pairing(need_pin=True, host=f"link:{lid}")  # a link alone can't add a device
            return self.send_json({"url": f"https://{self.headers.get('Host')}/#/pair/{tok}"})
        if path == "/link/away-cert":
            data = self.read_json(limit=16 * 1024)
            # Any "ips" the laptop sends are ignored: only the
            # address this connection comes from, plus the hotspot addresses.
            return self.send_json({"cert": issue_away_cert(str(data.get("csr", "")), str(data.get("name", "")), ip)})
        if path.startswith("/link/handover/"):
            return self.link_handover(lid, path.rsplit("/", 1)[1])
        if path == "/link/poll":
            data = self.read_json()
            if data.get("away_share") and CFG.get("away_copy_back", True):
                away_copy_back_soon(lid, str(data["away_share"])[:80])
            if "volumes" in data:
                drives_report(lid, data.get("volumes"))
            shares, writable, deposit = data.get("shares") or [], data.get("writable") or [], ()
            if channel:
                # Only the two folders the vm-outbound profile names, and only
                # its Inbox takes files (deposits only).
                deposit = [str(x) for x in data.get("deposit") or []][:4]
                shares = [x for x in shares if x in set(deposit) | {str(y) for y in data.get("readonly") or []}]
                writable = [x for x in writable if x in deposit]
            p = LINKS.poll(lid, shares, writable, deposit=deposit, presence=channel and bool(data.get("presence")))
            return self.send_json({"rid": p.rid, "op": p.op, "args": p.args} if p else {})
        if path.startswith("/link/reply/"):
            p = LINKS.take_reply(lid, path[len("/link/reply/"):])
            if not p:
                self.drain()
                return self.error_json(410, "Nobody is waiting for that any more")
            try:
                p.meta = json.loads(urllib.parse.unquote(self.headers.get("X-Reply", "")) or "{}")
            except ValueError:
                p.meta = {"status": 502}
            p.length = int(self.headers.get("Content-Length") or 0)
            p.rfile = self.rfile
            p.consumed = p.length == 0
            p.got.set()
            p.done.wait(3600)
            if not p.consumed:
                self.close_connection = True  # the rest of the body wasn't read
                return
            return self.send_json({"ok": True})
        self.drain()
        return self.error_json(404, "Not found")

    def receive_sent(self, from_id, from_name):
        """One file from `stargate.py --send` (the body is the file). Like any
        arrival it goes through the landing zone's virus check, into
        <upload folder>/From <computer>/<the folders it was in>."""
        n = int(self.headers.get("Content-Length") or 0)
        name = safe_filename(urllib.parse.unquote(self.headers.get("X-Name") or ""))
        sub = [safe_filename(urllib.parse.unquote(x)) for x in (self.headers.get("X-Path") or "").split("/") if x][:20]
        want = (self.headers.get("X-Sha256") or "").lower()
        up = CFG.get("upload_share")
        if not up or up not in (CFG.get("_shares") or {}) or up in (CFG.get("_readonly") or ()) or LANDING is None:
            self.drain()
            return self.error_json(409, "The hub's upload folder isn't available")
        if n <= 0:
            self.drain()
            return self.error_json(400, "That file is empty")
        folder = "/".join(["From " + safe_filename(from_name or "a computer")] + sub)
        try:
            space_check(up, folder, n)
        except NoSpace as e:
            self.drain()
            self.close_connection = True
            return self.error_json(507, str(e))
        item_id, slot = LANDING.new_slot(name)
        h, left = hashlib.sha256(), n
        try:
            with open(slot, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(CHUNK, left))
                    if not chunk:
                        raise ConnectionResetError
                    f.write(chunk)
                    h.update(chunk)
                    left -= len(chunk)
            if want and h.hexdigest() != want:
                raise Damaged("it changed on the way")
        except Damaged as e:
            shutil.rmtree(os.path.dirname(slot), ignore_errors=True)
            return self.error_json(400, f"Not sent: {e}. Try again.")
        except BaseException:
            self.close_connection = True
            shutil.rmtree(os.path.dirname(slot), ignore_errors=True)
            raise
        LANDING.submit(item_id, name, {"share": up, "path": folder}, from_dev=from_id, sha256=h.hexdigest(), kind="send")
        log_event(from_id, "send.received", name, bytes=n)
        return self.send_json({"ok": True, "id": item_id, "name": name, "folder": f"{up}/{folder}"})

    def api_link_new(self):
        self.drain()
        link_code = make_link_code(LINKS.new_code(), CFG["_port"])
        log_event(self.dev_id, "link.code")
        self.send_json({"command": f"python stargate.py --link {link_code}", "code": link_code, "expires_in": 600})

    # landing zone ------------------------------------------------------
    def api_landing(self):
        devs = dict(STATE.devices())
        for gid, g in guests_all().items():  # files a visitor sent through a drop link
            if "drop" in g:
                devs["guest:" + gid] = {"name": f"Visitor ({g.get('label') or 'drop link'})"}
        if LINKS:
            for lid in LINKS.links():
                devs.setdefault(lid, {"name": LINKS.name_of(lid)})
        devs.setdefault("hub", {"name": CFG.get("name") or "This PC"})
        def where(d):
            if d["share"].startswith("@inbox:"):
                dev = devs.get(d["share"][7:])
                return "Inbox of " + (dev["name"] if dev else "a removed device")
            return "/".join(p for p in (d["share"], d["path"]) if p)
        out = []
        for it in LANDING.items():
            out.append({"id": it["id"], "name": it["name"], "size": it.get("size", 0), "status": it["status"],
                        "detail": it.get("detail", ""), "received": it["received"], "kind": it.get("kind"),
                        "where": where(it["dest"]),
                        "from": (devs.get(it.get("from") or "") or {}).get("name", "")})
        out.sort(key=lambda x: -x["received"])
        # What just went through, so a page left open on the Airlock
        # during a phone backup shows each file landing, then moving on.
        recent = [{"id": it["id"], "name": it.get("final_name") or it["name"], "size": it.get("size", 0),
                   "where": where(it["dest"]), "kind": it.get("kind"), "outcome": it.get("outcome"),
                   "from": (devs.get(it.get("from") or "") or {}).get("name", ""),
                   "delivered": int(it["delivered_at"])}
                  for it in LANDING.delivered_since(time.time() - 120)[:200]]
        self.send_json({"scanner": LANDING.scanner.name if LANDING.scanner else None,
                        "require_scan": LANDING.require_scan, "items": out, "recent": recent})

    def api_landing_action(self, action):
        data = self.read_json()
        item_id = str(data.get("id", ""))
        try:
            if action == "release":
                it = LANDING.release(item_id)
                log_event(self.dev_id, "landing.released", it.get("name") or item_id, status=it["status"])
                return self.send_json({"ok": it["status"] == "delivered", "status": it["status"], "detail": it.get("detail", "")})
            if action == "rescan":
                LANDING.rescan(item_id)
                it = LANDING.wait(item_id, 25)
                return self.send_json({"ok": True, "status": it["status"], "detail": it.get("detail", "")})
            LANDING.delete(item_id)
            log_event(self.dev_id, "landing.deleted", item_id)
            return self.send_json({"ok": True})
        except KeyError:
            return self.error_json(404, "It's no longer in the landing zone")
        except PermissionError as e:
            return self.error_json(409, str(e))

    def drive_info(self):
        host = (self.headers.get("Host") or "").strip()
        host = host[:host.rfind(":")] if host.count(":") == 1 or host.startswith("[") and "]:" in host else host
        return {"available": DRIVE is not None, "url": f"https://{host}:{CFG['_drive_port']}/",
                "username": f"device-{self.dev_id}",
                "has_password": bool(STATE.devices().get(self.dev_id, {}).get("drive_hash"))}

    def api_drive(self):
        self.send_json(self.drive_info())

    def api_drive_password(self):
        self.drain()
        if DRIVE is None:
            return self.error_json(409, "Network-drive mode isn't running on the PC. See docs/guide.md.")
        import stargate_drive
        pw = stargate_drive.new_password(self.dev_id)
        log_event(self.dev_id, "drive.password", (STATE.devices().get(self.dev_id) or {}).get("name", ""))
        self.send_json({**self.drive_info(), "password": pw})

    # storage ---------------------------------------------------------------
    # Drives and limits come from each computer itself (it measures its own
    # disks and limited folders); folder sizes, kinds and the biggest files
    # come from the hub's index of every device, so nothing has to be walked
    # again to draw the page.
    def _storage_entry(self, e, dev, names, online):
        share = e["share"] if dev == "hub" else f"@link:{dev}:{e['share']}"
        e = {**e, "share": share, "dev": dev, "device": names.get(dev, "Computer"), "online": dev in online}
        e["id"] = HANDLES.get_id(share, "/".join(p for p in (e["parent"], e["name"]) if p))
        return e

    def api_view_done(self, alive=False):
        """The page's viewer closed (or, every few minutes, is
        still open). {"ids": [file handles]}. Each computer holding the file
        removes what the viewer needed; nothing else is touched."""
        if not VIEW_RATE.allow(self.dev_id):
            self.drain()
            return self.error_json(429, "Too many requests")
        data = self.read_json()
        ids = [str(i) for i in (data.get("ids") or [])[:500] if isinstance(i, str)]
        removed = 0
        remote = []
        for h in ids:
            try:
                share, rel = HANDLES.key(h)
            except FileNotFoundError:
                continue
            ls = link_share(share)
            if ls:
                remote.append((ls[0], {"share": ls[1], "path": rel}))
                continue
            try:
                full = resolve(share, rel)
            except PathError:
                continue
            if alive:
                viewcache().touch(full)
            else:
                removed += view_done(full)

        def tell(lid, args):
            try:
                LINKS.call_json(lid, "viewalive" if alive else "viewdone", args, wait=20)
            except Exception:
                pass  # offline: it sweeps its own cache when it's idle or restarts
        for lid, args in remote[:200]:
            threading.Thread(target=tell, args=(lid, args), daemon=True).start()
        return self.send_json({"ok": True, "removed": removed, "elsewhere": len(remote)})

    def api_cache(self, what):
        """"Clear cache now" for a computer ({"device", "what":
        view|thumbs|all}), or its cap ({"device", "cap_mb"}). This browser's
        own cache of Stargate pages and thumbnails is cleared too."""
        if not CACHE_RATE.allow(self.dev_id):
            self.drain()
            return self.error_json(429, "Too many requests. Try again in a minute.")
        data = self.read_json()
        dev = str(data.get("device") or "hub")
        if what == "cap":
            args = {"cap_mb": data.get("cap_mb")}
        else:
            kind = str(data.get("what") or "all")
            if kind not in ("view", "thumbs", "all", "medium"):
                raise PathError("Choose what to clear")
            args = {"clear": kind}
        if dev == "hub":
            out = cache_op(args)
        else:
            if not LINKS or dev not in {l["id"] for l in LINKS.summary(include_cloud=False)}:
                raise PathError("Unknown computer")
            out = LINKS.call_json(dev, "cache", args, wait=30)
        name = CFG["name"] if dev == "hub" else next((l["name"] for l in LINKS.summary() if l["id"] == dev), "")
        if what == "cap":
            log_event(self.dev_id, "cache.cap", name, mb=out.get("cap_mb"))
        else:
            log_event(self.dev_id, "cache.cleared", name, what=args["clear"], bytes=int(out.get("removed") or 0))
        _WORKING["v"] = None
        extra = {"Clear-Site-Data": '"cache"'} if what == "clear" else None
        return self.send_json({"ok": True, **out}, extra_headers=extra)

    def api_storage(self):
        links = LINKS.summary()
        names = {"hub": CFG["name"], **{l["id"]: l["name"] for l in links}}
        online = {"hub"} | {l["id"] for l in links if l["online"]}
        mine = {n: p for n, p in CFG["_shares"].items() if can_see(n)}
        reports = {"hub": storage.report(CFG, mine, resolve)}

        def ask(l):
            try:
                reports[l["id"]] = LINKS.call_json(l["id"], "storage", {}, wait=30)
            except Exception:
                pass
        threads = [threading.Thread(target=ask, args=(l,), daemon=True) for l in links if l["online"]]
        for t in threads:
            t.start()
        for t in threads:
            t.join(35)
        out = []
        for dev in ["hub"] + [l["id"] for l in links]:
            rep = reports.get(dev) or {}
            use = SEARCH.usage(dev) if SEARCH and SEARCH.has(dev) else {}
            pre = (lambda n: n) if dev == "hub" else (lambda n, d=dev: f"@link:{d}:{n}")
            known = list(CFG["_shares"]) if dev == "hub" else next((l["shares"] for l in links if l["id"] == dev), [])
            for n in (use.get("shares") or {}):
                if n not in known:
                    known.append(n)
            known = [n for n in known if can_see(pre(n))]
            shares = [{"share": pre(n), "name": n, "size": (use.get("shares") or {}).get(n, {}).get("size"),
                       "files": (use.get("shares") or {}).get(n, {}).get("files"),
                       "disk": (rep.get("share_disk") or {}).get(n)} for n in known]
            out.append({
                "dev": dev, "name": names[dev], "online": dev in online, "me": dev == "hub",
                "disks": rep.get("disks") or [], "min_free": rep.get("min_free"),
                "shares": shares, "kinds": use.get("kinds") or {}, "dup_bytes": use.get("dup_bytes", 0),
                "largest": [self._storage_entry(e, dev, names, online) for e in use.get("largest") or []],
                "limits": [{**lim, "share": pre(lim["share"]), "editable": dev == "hub"} for lim in rep.get("limits") or []],
                "indexed": use.get("indexed"), "reachable": bool(rep),
                "resources": (RESOURCES.summary() if RESOURCES else None) if dev == "hub" else rep.get("resources"),
                # What viewing leaves behind there, and (hub) what's saved in Inboxes
                "cache": viewcache().sizes() if dev == "hub" else rep.get("cache"),
                "saved": inbox_bytes() if dev == "hub" else None,
                **({"smart": SMART.usage()} if dev == "hub" and SMART else {}),
                **({"ocr": OCR.usage()} if dev == "hub" and OCR else {}),
            })
        for d in out:
            d["history"] = HISTORY.get(d["dev"]) if HISTORY else {}
        if HISTORY:
            for d in out:  # a reading for today straight away, not only after the hourly round
                if d["disks"] and not HISTORY.has_today(d["dev"]):
                    HISTORY.add(d["dev"], d["disks"])
                    d["history"] = HISTORY.get(d["dev"])
        scrub = SCRUB.public() if SCRUB else {"computers": {}, "problems": []}
        self.send_json({"devices": out, "index": bool(SEARCH), "warn_at": storage.WARN_AT,
                        "working": working_folders(), "scrub": scrub,
                        "offload_reports": offload_reports(limit=20)})

    def api_storage_folder(self):
        data = self.read_json()
        share, rel = self.share_of(data.get("share")), str(data.get("path", "")).strip("/")
        ls = link_share(share)
        dev, name = (ls[0], ls[1]) if ls else ("hub", share)
        if not ls:
            resolve(share, rel)
        if not SEARCH:
            raise PathError("Folder sizes need the search index, which isn't available on this hub")
        links = LINKS.summary()
        names = {"hub": CFG["name"], **{l["id"]: l["name"] for l in links}}
        online = {"hub"} | {l["id"] for l in links if l["online"]}
        r = SEARCH.folder_usage(dev, name, rel)
        r["largest"] = [self._storage_entry(e, dev, names, online) for e in r["largest"]]
        lim = None
        if not ls:
            for x in storage.limits(CFG):
                if x["share"] == share and x["path"] == rel:
                    root = resolve(share, rel)
                    used = storage.SIZES.measure(root)[0] if os.path.isdir(root) else 0
                    lim = {**x, "used": used, "pct": round(used / x["bytes"], 4) if x["bytes"] else 0}
        r.update(share=share, path=rel, limit=lim, editable=not ls and not share.startswith("@inbox:"),
                 device=names[dev], dev=dev)
        self.send_json(r)

    def api_storage_limit(self):
        data = self.read_json()
        share, rel = self.share_of(data.get("share")), str(data.get("path", "")).strip("/")
        if link_share(share) or share.startswith("@inbox:"):
            raise PathError("Set limits for a linked computer's folders in Stargate Connect on that computer")
        root = resolve(share, rel)
        if not os.path.isdir(root):
            raise FileNotFoundError
        nbytes = data.get("bytes")
        nbytes = int(nbytes) if nbytes else 0
        if nbytes and nbytes < (1 << 20):
            raise PathError("A limit must be at least 1 MB")
        storage.set_limit(CFG, share, rel, nbytes)
        save_cfg()
        log_event(self.dev_id, "settings.limit", "/".join(x for x in (share, rel) if x), bytes=nbytes)
        used = storage.SIZES.measure(root)[0]
        self.send_json({"ok": True, "limits": storage.limits(CFG), "used": used})

    # Google Drive (stargate_cloud): Menu › Cloud accounts -------------------
    def cloud_state(self):
        st = CLOUD.status() if CLOUD else {"enabled": False, "unavailable": True}
        ip = self.client_ip()
        st["here"] = ip in ("127.0.0.1", "::1") or ip in set(lan_ips())  # this page is open on the hub PC itself
        st["hub"] = CFG["name"]
        if CLOUD:
            st["vault"] = CLOUD.vault.status()
        return st

    def api_cloud(self, step):
        if not CLOUD:
            raise PathError("Cloud accounts work on the hub only")
        data = self.read_json(limit=256 * 1024)
        acct = str(data.get("acct") or "")
        if step == "enable":
            on = bool(data.get("on"))
            if not on:
                for lid in list(CLOUD.accounts):
                    CLOUD.signout(lid)
            CLOUD.set_enabled(on)
        elif step == "client":
            CLOUD.set_client(data.get("id"), data.get("secret"))
        elif step == "signin":
            CLOUD.signin_start(data.get("label"), str(data.get("access") or "read"))
        elif step == "signin-open":
            CLOUD.signin_open()
        elif step == "signin-cancel":
            CLOUD.signin_cancel()
        elif step == "browse":
            return self.send_json(CLOUD.browse(acct, str(data.get("root") or "mydrive"), str(data.get("path") or "")))
        elif step == "folders":
            CLOUD.set_folders(acct, data.get("folders") or [])
            log_event(self.dev_id, "cloud.folders", acct, count=len(data.get("folders") or []))
            if INDEX:
                INDEX.mark_dirty(acct)
        elif step == "ack":
            ls = link_share(self.share_of(data.get("share")))
            if not ls or not LINKS.is_cloud(ls[0]):
                raise PathError("Not a Drive folder")
            CLOUD.ack(ls[0], ls[1])
        elif step == "rename":
            CLOUD.rename(acct, data.get("label"))
        elif step == "signout":
            CLOUD.signout(acct)
        elif step.startswith("vault-") or step == "encrypt":
            return self.api_vault(step, data, acct)
        else:
            raise FileNotFoundError
        if step in ("enable", "client", "signin", "signout"):
            log_event(self.dev_id, "cloud." + step, acct or str(data.get("label") or ""),
                      **({"on": bool(data.get("on"))} if step == "enable" else {}),
                      **({"access": str(data.get("access") or "read")} if step == "signin" else {}))
        self.send_json(self.cloud_state())

    # Proton Drive (stargate_proton): Stars page, and "Share via Proton Drive…"
    def proton_state(self):
        st = PROTON.status() if PROTON else {"enabled": False, "unavailable": True}
        st["hub"] = CFG["name"]
        return st

    def proton_target(self, data):
        """The hub path behind a share request. Folders on linked computers
        and Google Drive aren't offered: only the hub talks to Proton, and
        it would first have to copy them here."""
        share = self.share_of(data.get("share"))
        if link_share(share):
            raise PathError(f"Proton sharing works for files on {CFG['name']}. Copy it to {CFG['name']} first.")
        if str(share).startswith("@inbox"):
            raise PathError("Move it out of the Inbox first")
        rel = str(data.get("path", "")).strip("/")
        if not rel:
            raise PathError("Choose a file or a folder inside a shared folder")
        full = resolve(share, rel)
        if not os.path.exists(full):
            raise FileNotFoundError
        if any(hidden_name(p) for p in rel.split("/")):
            raise PathError("Hidden files can't be shared")
        return share, rel, full

    def api_proton(self, step):
        if not PROTON:
            raise PathError("Proton Drive sharing works on the hub only")
        data = self.read_json(limit=64 * 1024)
        P = stargate_proton
        try:
            if step == "enable":
                on = bool(data.get("on"))
                if not on:
                    PROTON.signout()
                PROTON.set_enabled(on)
                log_event(self.dev_id, "proton.enable", "", on=on)
            elif step == "signin":
                PROTON.signin_start()
            elif step == "signin-cancel":
                PROTON.signin_cancel()
            elif step == "signout":
                PROTON.signout()
            elif step == "check":
                share, rel, full = self.proton_target(data)
                return self.send_json({"ok": True, **P.survey(full)})
            elif step == "share":
                share, rel, full = self.proton_target(data)
                sid = PROTON.start_share(full, "This PC" if share == PC_SHARE else share_label(share), str(data.get("password") or ""),
                                         str(data.get("expires") or ""), data.get("remove_after", True) is not False)
                log_event(self.dev_id, "proton.share", f"{share}/{rel}", id=sid)
                return self.send_json({**self.proton_state(), "id": sid})
            elif step == "cancel":
                PROTON.cancel(str(data.get("id") or ""))
            elif step == "remove":
                PROTON.remove(str(data.get("id") or ""))
            else:
                raise FileNotFoundError
        except P.ProtonError as e:
            raise PathError(str(e)) from None
        self.send_json(self.proton_state())

    def api_vault(self, step, data, acct):
        """The key that encrypts Drive folders. Owner only, PIN
        typed again; the recovery key appears only in the answer to create
        and rotate (never logged)."""
        v = CLOUD.vault
        out = {}
        if step in ("vault-unlock", "vault-restore", "vault-confirm") and not VAULT_RATE.allow(self.dev_id):
            return self.error_json(429, "Too many tries. Wait a few minutes.")
        try:
            if step == "vault-create":
                out["recovery_key"] = v.create()
                log_event(self.dev_id, "vault.created")
            elif step == "vault-show":
                out["recovery_key"] = v.recovery_key()
            elif step == "vault-confirm":
                v.confirm(str(data.get("key") or ""))
                log_event(self.dev_id, "vault.confirmed")
            elif step == "vault-password":
                v.set_password(str(data.get("password") or "") or None)
                log_event(self.dev_id, "vault.password", "on" if data.get("password") else "off")
            elif step == "vault-unlock":
                if not v.unlock(str(data.get("password") or "")):
                    log_event(self.dev_id, "vault.unlock_failed")
                    raise PathError("That password doesn't unlock the key")
                log_event(self.dev_id, "vault.unlocked")
            elif step == "vault-lock":
                v.lock()
            elif step == "vault-rotate":
                n = CLOUD.rotate_key()
                out["recovery_key"] = v.recovery_key()  # a new one: to be confirmed again
                out["records"] = n
                log_event(self.dev_id, "vault.rotated", records=n)
            elif step == "vault-restore":
                CLOUD.restore_key(acct, str(data.get("folder") or ""), str(data.get("key") or ""))
                log_event(self.dev_id, "vault.restored", acct)
            elif step == "encrypt":
                out["encrypt"] = CLOUD.encrypt_folder(acct, str(data.get("folder") or ""))
                log_event(self.dev_id, "cloud.encrypt", f"{acct}:{data.get('folder')}", state=out["encrypt"]["state"])
                if INDEX:
                    INDEX.mark_dirty(acct)
            else:
                raise FileNotFoundError
        except (ValueError, stargate_vault.Locked) as e:
            raise PathError(str(e)) from None
        return self.send_json({**self.cloud_state(), **out})

    def api_handover(self, approve):
        data = self.read_json()
        h = HANDOVER.get("cur")
        if not h or h["exp"] < time.time():
            raise PathError("There's no hub switch waiting (it may have expired)")
        if not approve:
            h["declined"] = True
            h["exp"] = time.time() + 30
            log_event(self.dev_id, "handover.declined", h.get("name", ""))
            return self.send_json({"ok": True})
        code = re.sub(r"\D", "", str(data.get("code", "")))
        if not hmac.compare_digest(code, h["code"]):
            h["tries"] = h.get("tries", 0) + 1
            if h["tries"] >= 5:
                HANDOVER.pop("cur", None)
                raise PathError("Wrong code too many times. Start the switch again from the laptop.")
            raise PathError("That code doesn't match the one on the laptop")
        problem = handover_blocker()
        if problem:
            raise PathError(problem)
        h["approved"] = True
        h["by"] = self.dev_id
        log_event(self.dev_id, "handover.approved", h.get("name", ""), to=h.get("url"))
        self.send_json({"ok": True, "url": h["url"], "name": h["name"]})

    # external drives and pipelines ------------------------------------
    def api_drives(self, act):
        data = self.read_json()
        vid = str(data.get("id") or "")
        conf = drive_conf()
        if vid not in conf:
            raise FileNotFoundError
        c = conf[vid]
        if act == "eject":
            return self.send_json({**drive_eject(vid, pause=bool(data.get("pause"))), **drives_state()})
        if act == "forget":
            with DRIVE_LOCK:
                if any(d == vid for (_, d) in DRIVE_LIVE):
                    raise PathError("Unplug the drive first")
            conf.pop(vid, None)
            save_cfg()
            log_event(self.dev_id, "drive.forgotten", c.get("name") or vid)
            return self.send_json(drives_state())
        before = (c.get("approved"), c.get("readonly", True), c.get("name"))
        if "name" in data:
            name = safe_filename(str(data.get("name") or "").strip())[:60]
            if not name:
                raise PathError("Give the drive a name")
            clash = [n for n in (CFG.get("shares") or {}) if n.lower() == name.lower()]
            if clash:
                raise PathError(f"There's already a folder called {clash[0]}. Choose another name.")
            c["name"] = name
        for k in ("approved", "readonly", "ignored", "phone"):
            if k in data:
                c[k] = bool(data[k])
        if c.get("ignored"):
            c["approved"] = False
        save_cfg()
        refresh_drive_shares()
        with DRIVE_LOCK:
            for (dev, d), v in DRIVE_LIVE.items():
                if dev == "hub" and d == vid:
                    v["share"] = next((n for n, x in (CFG.get("_drive_shares") or {}).items() if x == vid), None)
        DRIVE_PUSHED.clear()  # linked computers get the new approvals at their next poll
        after = (c.get("approved"), c.get("readonly", True), c.get("name"))
        if after != before:
            log_event(self.dev_id, "drive.approved" if c.get("approved") else "drive.not_shared", c.get("name") or vid,
                      readonly=c.get("readonly", True))
        self.send_json(drives_state())

    def api_pipelines(self, act):
        if self.role != "full":
            raise PermissionError("View-only devices can see pipelines but not change them")
        data = self.read_json()
        pipe_init()
        if act in ("delete", "run", "dry", "ack", "enable", "reset"):
            p = pipe_get(str(data.get("id") or ""))
            if not p:
                raise FileNotFoundError
            if act == "delete":
                back = pipe_get(p.get("pair") or "")
                gone = [p] + ([back] if back and back.get("pair") == p["id"] else [])  # a two-way wormhole goes as one
                CFG["pipelines"] = [x for x in pipelines() if x["id"] not in {g["id"] for g in gone}]
                save_cfg()
                for g in gone:
                    pipe_forget(g["id"])
                    log_event(self.dev_id, "pipeline.deleted", g["name"])
            elif act == "dry":
                rep = pipe_dry(p, by=self.dev_id)
                return self.send_json({"report": rep, **pipelines_state(self.role)})
            elif act == "ack":
                if not p.get("dry"):
                    raise PathError("Do a dry run first, and check what it would do")
                pipe_set(p["id"], acked=True, acked_at=round(time.time(), 3), acked_by=self.dev_id, paused=None,
                         next=stargate_pipelines.next_run({**p, "enabled": True}))
                log_event(self.dev_id, "pipeline.approved", p["name"])
                pipe_watch_prime(p)
            elif act == "enable":
                on = bool(data.get("enabled"))
                pipe_set(p["id"], enabled=on, paused=None if on else p.get("paused"),
                         next=stargate_pipelines.next_run({**p, "enabled": on}))
                log_event(self.dev_id, "pipeline.enabled" if on else "pipeline.disabled", p["name"])
            elif act == "reset":
                PIPE_SEEN.forget(p["id"])  # "only new files" starts over: everything counts as new again
                pipe_set(p["id"], phone_reset=int(time.time()))
                log_event(self.dev_id, "pipeline.reset", p["name"])
            elif act == "run":
                if p["trigger"]["type"] == "phone":
                    raise PathError("This one runs on the phone: open the Stargate app there, or wait until it's home on Wi-Fi")
                try:
                    job = pipe_run(p, by=self.dev_id, reason="manual")
                except LinkOffline as e:
                    raise PathError(str(e) or "A computer or drive it needs isn't connected") from None
                return self.send_json({"job": self.public_job(job) if job else None, **pipelines_state(self.role)})
            return self.send_json(pipelines_state(self.role))
        if act == "map":
            CFG["wormhole_map"] = stargate_pipelines.clean_map(data.get("nodes"))
            save_cfg()
            return self.send_json({"map": CFG["wormhole_map"]})
        if act == "pair":
            return self.api_pipeline_pair(data)
        if act != "save":
            raise FileNotFoundError
        p = self.pipe_prepare(data.get("pipeline") or {})
        self.pipe_commit([p])
        self.send_json({"pipeline": p, **pipelines_state(self.role)})

    def pipe_prepare(self, raw):
        """A pipeline as it will be saved: checked, and keeping its approval
        only if what it does hasn't changed."""
        try:
            p = stargate_pipelines.clean(raw, pipe_known_share)
        except stargate_pipelines.Invalid as e:
            raise PathError(str(e)) from None
        if p["action"] == "move":
            for s in p["sources"]:
                share = resolve_place(s["share"])
                if share and not is_writable(share):
                    raise PathError("Files can only be moved from a read-write folder (they're removed once copied)")
        dest = resolve_place(p["dest"]["share"])
        if dest and not is_writable(dest):
            raise PathError("The destination folder is read only")
        if p["trigger"]["type"] == "phone" and p["trigger"]["dev"] not in STATE.devices():
            raise PathError("Choose a paired phone")
        if p["trigger"]["type"] == "device" and p["trigger"]["dev"] not in {l["id"] for l in LINKS.summary(include_cloud=False)}:
            raise PathError("Choose a linked computer or phone")
        old = pipe_get(p["id"])
        same = stargate_pipelines.same_setup(old, p)
        p["acked"] = bool(old) and bool(old.get("acked")) and same  # a new or changed pipeline is checked again
        for k in ("dry", "acked_at", "acked_by", "last", "fired", "created", "created_by", "phone_since", "phone_reset"):
            if old and old.get(k) is not None and (same or k in ("last", "fired", "created", "created_by")):
                p[k] = old[k]
        p.setdefault("created", int(time.time()))
        p.setdefault("created_by", self.dev_id)
        p["next"] = stargate_pipelines.next_run(p) if p["acked"] else None
        p["_new"] = not old
        return p

    def pipe_commit(self, saved, drop=()):
        """Save checked pipelines (and remove the ids in drop) in one go."""
        ps = [x for x in pipelines() if x["id"] not in drop]
        for p in saved:
            new = p.pop("_new", False)
            if any(x["id"] == p["id"] for x in ps):
                ps = [p if x["id"] == p["id"] else x for x in ps]
            else:
                if len(ps) >= stargate_pipelines.MAX_PIPELINES:
                    raise PathError(f"Up to {stargate_pipelines.MAX_PIPELINES} pipelines")
                ps.append(p)
            PIPE_WATCH.pop(p["id"], None)
            log_event(self.dev_id, "pipeline.saved", p["name"], new=new, needs_review=not p["acked"])
        CFG["pipelines"] = ps
        save_cfg()
        for pid in drop:
            pipe_forget(pid)

    def api_pipeline_pair(self, data):
        """Save a wormhole from the map, one way or both ways. Both
        ways is two pipelines that name each other ("pair"); the way back is
        built here from the way there, so the two always match."""
        raw = dict(data.get("pipeline") or {})
        old = pipe_get(str(raw.get("id") or ""))
        old_back = pipe_get((old or {}).get("pair") or "")
        if old_back and old_back.get("pair") != old["id"]:
            old_back = None
        raw["id"] = (old or {}).get("id") or secrets.token_hex(5)
        raw["name"] = re.sub(r"( \(back\))+$", "", str(raw.get("name") or "").strip())
        if data.get("both"):
            back_id = (old_back or {}).get("id") or secrets.token_hex(5)
            raw["pair"] = back_id
            fwd = self.pipe_prepare(raw)
            try:
                back_raw = stargate_pipelines.reverse_of(fwd, back_id)
            except stargate_pipelines.Invalid as e:
                raise PathError(str(e)) from None
            for s in fwd["sources"]:
                share = resolve_place(s["share"])
                if share and not is_writable(share):
                    raise PathError("Both ends of a two-way wormhole must be read-write folders")
            back = self.pipe_prepare(back_raw)
            self.pipe_commit([fwd, back])
            return self.send_json({"pipeline": fwd, "back": back, **pipelines_state(self.role)})
        raw.pop("pair", None)
        fwd = self.pipe_prepare(raw)
        self.pipe_commit([fwd], drop=[old_back["id"]] if old_back else [])
        if old_back:
            log_event(self.dev_id, "pipeline.deleted", old_back["name"])
        self.send_json({"pipeline": fwd, **pipelines_state(self.role)})

    def api_pipeline_phone(self):
        """The phone app reports a run (or a dry run) of a phone pipeline."""
        data = self.read_json(limit=256 * 1024)
        pipe_init()
        p = pipe_get(str(data.get("id") or ""))
        if not p or p["trigger"]["type"] != "phone" or p["trigger"].get("dev") != self.dev_id:
            raise FileNotFoundError
        files = [[str(n)[:200], int(sz or 0)] for n, sz in (data.get("list") or [])[:500]]
        n, nbytes = int(data.get("files") or 0), int(data.get("bytes") or 0)
        if data.get("dry"):
            rep = PIPE_REPORTS.add({"pipeline": p["id"], "name": p["name"], "dry": True, "by": self.dev_id, "final": True,
                                    "status": "dry", "files": n, "bytes": nbytes, "list": files,
                                    "from": "Phone camera", "to": place_label(p["dest"]["share"], p["dest"]["path"])})
            pipe_set(p["id"], dry=rep["id"], last={"t": rep["t"], "files": n, "bytes": nbytes, "dry": True})
            log_event(self.dev_id, "pipeline.dry", p["name"], files=n, bytes=nbytes)
            pipe_event(p, "review", "Dry run from the phone is ready: check it before this pipeline runs")
            return self.send_json({"ok": True})
        if not p.get("acked"):
            raise PathError("This pipeline hasn't been approved yet")
        if data.get("start"):
            pipe_set(p["id"], fired=int(time.time()))
            return self.send_json({"ok": True})
        copied, failed, skipped = int(data.get("copied") or 0), int(data.get("failed") or 0), int(data.get("skipped") or 0)
        rep = PIPE_REPORTS.add({"pipeline": p["id"], "name": p["name"], "by": self.dev_id, "final": True,
                                "status": "done" if not failed else ("failed" if not copied else "done"),
                                "reason": "phone", "files": n, "bytes": nbytes, "copied": copied, "skipped": skipped,
                                "held": int(data.get("held") or 0), "failed": failed,
                                "errors": [str(e)[:200] for e in (data.get("errors") or [])[:50]],
                                "from": "Phone camera", "to": place_label(p["dest"]["share"], p["dest"]["path"]),
                                "ended": int(time.time())})
        last = {"t": int(time.time()), "files": n, "bytes": nbytes, "copied": copied, "failed": failed,
                "status": rep["status"], "reason": "phone"}
        pipe_set(p["id"], last=last, phone_since=int(data.get("since") or p.get("phone_since") or 0))
        log_event(self.dev_id, "pipeline.finished", p["name"], copied=copied, skipped=skipped, failed=failed)
        if n and failed / max(1, n) > stargate_pipelines.PAUSE_AT:
            pipe_set(p["id"], enabled=False, paused={"t": int(time.time()), "why": f"{failed} of {n} files failed"})
            pipe_event(p, "paused", f"Paused itself: {failed} of {n} files failed")
        elif n and p.get("notify", True):
            pipe_event(p, "finished", f"{copied} copied from the phone" + (f", {failed} failed" if failed else ""))
        self.send_json({"ok": True})

    def offload_state(self):
        rules = offload_rules()
        jobs = {j["id"]: j for j in JOBS.list()}
        live = {j.get("offload"): j for j in jobs.values() if j.get("offload") and j["status"] in ("queued", "running", "paused")}
        out = []
        for r in rules:
            x = dict(r)
            last = dict(r.get("last") or {})
            j = jobs.get(last.get("job"))
            if j:
                last.update(status=j["status"], freed=sum((j.get("freed") or {}).values()), moved=j.get("files_done", 0),
                            errors=len(j.get("errors") or []), to_trash=bool(j.get("to_trash")))
            x["last"] = last or None
            x["from_label"] = share_label(r["src"], r["src_path"])
            x["to_label"] = share_label(r["dest"], r["dest_path"])
            x["needs_review"] = not r.get("acked", True)
            if r.get("dry"):
                x["dry_report"] = next((p for p in reversed(_reports_load()) if p["id"] == r["dry"]), None)
            if r["id"] in live:
                j = live[r["id"]]
                x["running"] = {"status": j["status"], "bytes_done": j["bytes_done"], "bytes_total": j["bytes_total"]}
            out.append(x)
        return {"rules": out, "originals": CFG.get("originals") or {}, "trash": HAVE_TRASH, "index": bool(SEARCH),
                "reports": offload_reports(limit=30), "pause_at": OFFLOAD_PAUSE_AT}

    def api_offload(self, act):
        data = self.read_json()
        if act == "originals":
            dev, mode = str(data.get("dev") or "hub"), data.get("mode")
            if mode not in ("trash", "delete"):
                raise PathError("Bad choice")
            if dev != "hub" and dev not in {l["id"] for l in LINKS.summary()}:
                raise PathError("Unknown computer")
            CFG.setdefault("originals", {})[dev] = mode
            save_cfg()
            log_event(self.dev_id, "settings.originals", dev, mode=mode)
            return self.send_json(self.offload_state())
        if act == "delete":
            gone = next((r for r in offload_rules() if r["id"] == data.get("id")), None)
            CFG["offload_rules"] = [r for r in offload_rules() if r["id"] != data.get("id")]
            save_cfg()
            if gone:
                log_event(self.dev_id, "offload.deleted", gone["name"])
            return self.send_json(self.offload_state())
        if act in ("ack", "dry"):
            r = next((r for r in offload_rules() if r["id"] == data.get("id")), None)
            if not r:
                raise FileNotFoundError
            if act == "dry":
                rep = offload_dry(r, by=self.dev_id)
                return self.send_json({"report": rep, **self.offload_state()})
            if not r.get("dry"):
                raise PathError("Do a dry run first, and check what it would move")
            offload_set(r["id"], acked=True, acked_at=int(time.time()), acked_by=self.dev_id, paused=None,
                        next=offload_next(r))
            log_event(self.dev_id, "offload.approved", r["name"])
            return self.send_json(self.offload_state())
        if act == "run":
            r = next((r for r in offload_rules() if r["id"] == data.get("id")), None)
            if not r:
                raise FileNotFoundError
            job = offload_run(r, by=self.dev_id)
            return self.send_json({"job": self.public_job(job) if job else None, **self.offload_state()})
        rule = offload_clean(data.get("rule") or {})
        if act == "preview":
            files = offload_match(rule)
            return self.send_json({"files": len(files), "bytes": sum(f["size"] for f in files),
                                   "sample": [f["path"] for f in files[:5]]})
        rules = offload_rules()
        old = next((r for r in rules if r["id"] == rule["id"]), None)
        same = bool(old) and all(old.get(k) == rule.get(k) for k in OFFLOAD_SETUP)
        rule["acked"] = bool(old) and old.get("acked", True) and same  # a new or changed rule is checked again
        if same:
            rule["dry"] = old.get("dry")
            for k in ("acked_at", "acked_by"):
                if old.get(k):
                    rule[k] = old[k]
        if old:
            rule["last"] = old.get("last")
            rules = [rule if r["id"] == rule["id"] else r for r in rules]
        else:
            rules.append(rule)
        CFG["offload_rules"] = rules[:50]
        save_cfg()
        log_event(self.dev_id, "offload.saved", rule["name"], new=not old, needs_review=not rule["acked"])
        self.send_json({"rule": rule, **self.offload_state()})

    def api_storage_refresh(self):
        data = self.read_json()
        dev = str(data.get("dev") or "hub")
        storage.SIZES.cache.clear()
        if INDEX:
            INDEX.mark_dirty(dev)
            INDEX.fresh(dev)
        self.send_json({"ok": True})

    def _index_out(self):
        devs = [("hub", CFG["name"])] + [(l["id"], l["name"]) for l in LINKS.summary()]
        names = dict(devs)
        online = {"hub"} | {l["id"] for l in LINKS.summary() if l["online"]}
        return (lambda e: index_entry_seen(e, e["dev"]),
                lambda e: index_entry_out({k: v for k, v in e.items() if k not in ("dev", "path")}, e["dev"], names, online))

    def api_memories(self):
        """On this day: photos and videos taken on today's date in earlier years."""
        if not SEARCH:
            return self.send_json({"years": []})
        seen, out = self._index_out()
        now = time.localtime()
        years = []
        for y, rows in SEARCH.on_this_day(now.tm_mon, now.tm_mday, now.tm_year).items():
            rows = [e for e in rows if seen(e)]
            if rows:
                years.append({"year": y, "ago": now.tm_year - y, "count": len(rows), "files": [out(e) for e in rows[:24]]})
        self.send_json({"years": years, "day": time.strftime("%Y-%m-%d", now)})

    def api_places(self):
        """Places photos were taken (Places on): each with how many photos and the newest one."""
        if not SEARCH or not places_on():
            return self.send_json({"on": places_on(), "places": []})
        seen, out = self._index_out()
        q = self.parsed()[1]
        want = str((q.get("place") or [""])[0])[:200]
        if want:
            rows = [e for e in SEARCH.place_photos(want) if seen(e)]
            return self.send_json({"on": True, "place": want, "files": [out(e) for e in rows]})
        places = [{"place": place, "count": n, "cover": out(cover)}
                  for place, n, cover in SEARCH.place_summary(seen)]
        self.send_json({"on": True, "places": places,
                        "reading": SEARCH.status()["reading"]})

    def api_timeline(self):
        """Every file on the hub and linked computers, newest first
        (date taken, else modified), from the index alone: no other computer
        is asked anything to draw it. Pages by (date, id); `summary` adds the
        per-day counts the date bar is drawn from."""
        if not (SEARCH and SEARCH.has("hub")):
            return self.error_json(503, "The index is still being built")
        data = self.read_json()
        kind = data.get("kind") or "media"
        if not isinstance(kind, str) or (kind != "all" and kind not in SEARCH.timeline_kinds):
            return self.error_json(400, "Unknown kind")
        kinds = None if kind == "all" else SEARCH.timeline_kinds[kind]
        devs = data.get("devs") or []
        if not isinstance(devs, list):
            return self.error_json(400, "devs is a list")
        devs = {str(d) for d in devs} or None
        try:
            limit = data.get("limit") or 300
            if isinstance(limit, bool) or not isinstance(limit, (int, float)):
                raise ValueError(limit)
            limit = max(1, min(int(limit), 500))
            before = data.get("before")
            before = (int(before[0]), int(before[1])) if isinstance(before, list) and len(before) == 2 else None
        except (TypeError, ValueError, OverflowError):
            return self.error_json(400, "Bad limit or before")
        if before is None and data.get("day"):
            # start at the end of that day (this computer's local days, like the summary)
            try:
                if not isinstance(data["day"], str):
                    raise ValueError(data["day"])
                d = datetime.date.fromisoformat(data["day"]) + datetime.timedelta(days=1)
                before = (int(time.mktime(d.timetuple())), 0)
            except (ValueError, OverflowError):
                return self.error_json(400, "Unknown day")
        names = {"hub": CFG["name"], **{l["id"]: l["name"] for l in LINKS.summary()}}
        online = {"hub"} | {l["id"] for l in LINKS.summary() if l["online"]}
        reply = {"index": SEARCH.status()}
        if req_dev():
            # Folder rules for this device: filter everything once, then page
            # and count over what it may see, so the bar matches the grid.
            every = timeline_visible_for(kind, kinds, devs)
            rows = [e for e in every if before is None or (e["date"], e["id"]) < before][:limit]
            more = len(rows) == limit and rows[-1] is not every[-1]
            rows = [dict(e) for e in rows]  # `every` is kept for the next page: the reply below changes its rows
            if data.get("summary"):
                days = {}
                for e in every:
                    d = time.strftime("%Y-%m-%d", time.localtime(e["date"] or 0))
                    days[d] = days.get(d, 0) + 1
                reply["days"] = sorted(days.items(), reverse=True)
                reply["total"] = len(every)
        else:
            rows = SEARCH.timeline(kinds, devs, before, limit)
            more = len(rows) == limit
            if data.get("summary"):
                reply["days"] = SEARCH.timeline_days(kinds, devs)
                reply["total"] = sum(n for _, n in reply["days"])
        last = [rows[-1]["date"], rows[-1]["id"]] if rows else None
        out, seen_remote = [], []
        for e in rows:
            if not index_entry_seen(e, e["dev"]):
                continue
            cursor = [e["date"], e.pop("id")]
            dev = e.pop("dev")
            e.pop("path", None)
            e["dir"] = False
            row = {**index_entry_out(e, dev, names, online), "cursor": cursor,
                   "day": time.strftime("%Y-%m-%d", time.localtime(cursor[0] or 0))}
            out.append(row)
            if dev != "hub" and row.get("kind") == "photo":
                seen_remote.append(row)
        # A linked computer's photos shown here get their thumbnails
        # (and medium copies) kept on the hub, as when its folder is listed
        with REMOTE_SEEN_LOCK:
            for row in seen_remote:
                REMOTE_SEEN.setdefault((row["share"], "/".join(p for p in (row.get("parent"), row["name"]) if p)), (row.get("size"), row.get("mtime")))
        reply["results"] = out
        reply["next"] = last if more else None
        return self.send_json(reply)

    def api_search(self):
        """Search every device at once. Uses the hub's index (names, folders,
        dates, photo dates and document text) when it's ready; until then,
        each computer searches its own folders by name."""
        data = self.read_json()
        q = str(data.get("q", "")).strip()[:300]
        view = str(data.get("view", ""))
        devs = [("hub", CFG["name"])] + [(l["id"], l["name"]) for l in LINKS.summary()]
        names = dict(devs)
        online = {"hub"} | {l["id"] for l in LINKS.summary() if l["online"]}

        def seen(e, dev):
            return index_entry_seen(e, dev)

        def out(e, dev):
            return index_entry_out(e, dev, names, online)

        if data.get("smart_only") and not (SEARCH and SEARCH.has("hub")):
            return self.send_json({})
        if SEARCH and view == "similar":
            return self.send_json(similar_photos(devs, seen, out))
        if SEARCH and view == "dups":
            groups = SEARCH.duplicates(names)
            for g in groups:
                g["files"] = [out(f, f["dev"]) for f in g["files"] if seen(f, f["dev"])]
            groups = [g for g in groups if len(g["files"]) > 1]
            return self.send_json({"groups": groups, "index": SEARCH.status()})
        if SEARCH and SEARCH.has("hub"):
            p = stargate_search.parse(q, devs)
            if data.get("smart_only"):  # a folder's filter: only the band, of that folder
                p["within"] = smart_within(data.get("within"))
                smart = smart_results(p, data, seen, out) if p["within"] else None
                return self.send_json({"smart": smart} if smart is not None else {})
            if not (p["terms"] or p["kinds"] or p["devs"] or p["ext"] or p["in"] or p["after"] or p["before"]
                    or p["size_min"] or p["size_max"] or p["year_or_text"] or p["dir"] is not None or p["sort"]
                    or data.get("sort") or view):
                return self.error_json(400, "Type something to search for")
            sort = data.get("sort") if data.get("sort") in stargate_search.SORTS else None
            limit = max(1, min(int(data.get("limit") or 200), 500))
            r = SEARCH.search(p, sort=sort, limit=limit, offset=max(0, int(data.get("offset") or 0)))
            shown = [e for e in r["results"] if seen(e, e["dev"])]
            if req_dev():
                r["total"] -= len(r["results"]) - len(shown)
                r["facets"] = {"kind": {}, "dev": {}}  # counts would include folders it may not see
            extra = {}
            smart = smart_results(p, data, seen, out)
            if smart is not None:
                extra["smart"] = smart
            return self.send_json({**extra,
                "results": [out(e, e.pop("dev")) for e in shown], "total": r["total"],
                "truncated": r["total"] > limit, "chips": p["chips"], "terms": p["terms"], "sort": r["sort"],
                "facets": {"kind": r["facets"].get("kind", {}),
                           "dev": [{"dev": d, "device": names.get(d, "Computer"), "n": n, "online": d in online}
                                   for d, n in sorted(r["facets"].get("dev", {}).items(), key=lambda x: -x[1])]},
                "index": SEARCH.status()})
        # No index yet (first start): ask every computer to look through its folders.
        if len(q) < 2:
            return self.error_json(400, "Type at least 2 letters")
        remote = {}

        def ask(link):
            try:
                remote[link["id"]] = LINKS.call_json(link["id"], "search", {"q": q.lower()})
            except Exception:
                pass
        threads = [threading.Thread(target=ask, args=(l,), daemon=True) for l in LINKS.summary() if l["online"]]
        for t in threads:
            t.start()
        found = search_local(q.lower())
        for t in threads:
            t.join(8)
        results, truncated = [], found["truncated"]
        for lid, r in [("hub", found)] + list(remote.items()):
            truncated = truncated or r.get("truncated", False)
            for e in r.get("results", [])[:300]:
                e = {k: e.get(k) for k in ("name", "share", "parent", "dir", "size", "mtime", "kind")}
                if not seen(e, lid):
                    continue
                e["kind"] = stargate_search.kind_for(e["name"], e["dir"])
                results.append(out(e, lid))
        self.send_json({"results": results, "total": len(results), "truncated": truncated, "chips": [],
                        "terms": q.split(), "facets": None, "index": SEARCH.status() if SEARCH else None, "live": True})

    def api_meta(self):
        data = self.read_json()
        share, rel = HANDLES.key(str(data.get("id", "")))
        ls = link_share(share)
        if ls:
            # Read on the linked computer; only the details travel, not the file.
            meta = LINKS.call_json(ls[0], "meta", {"share": ls[1], "path": rel})
            meta["purgeable"] = False
            meta["remote"] = True
            return self.send_json({**meta, **ocr_text_of(ls[0], ls[1], rel)})
        full = resolve(share, rel)
        if not os.path.isfile(full):
            raise FileNotFoundError
        self.send_json({**read_metadata(full), **ocr_text_of("hub", share, rel)})

    def api_purge(self):
        data = self.read_json()
        full = HANDLES.lookup(str(data.get("id", "")))
        need_write(HANDLES.key(str(data.get("id", "")))[0])
        if not os.path.isfile(full):
            raise FileNotFoundError
        removed = purge_metadata(full)
        self.send_json({"ok": True, "removed_bytes": removed, **read_metadata(full)})

    def serve_handle(self, kind, share, rel, q, head=False):
        """/f/ (the file), /t/ (thumbnail) or /p/, on any device."""
        if link_share(share):
            keep_as = None
            if kind == "/p/":
                keep_as = remote_medium_name(share, rel)
                data = viewcache().get("medium", keep_as) if keep_as else None
                if data is not None:
                    if LINKS.guard is not None:  # the same folder rules as asking the other computer
                        lid, name = link_share(share)
                        LINKS.guard(lid, "preview", {"share": name, "path": rel})
                    return self.send_bytes(data, "image/jpeg", os.path.basename(rel), cache=False, head=head)
            if kind == "/t/":
                keep_as = remote_thumb_name(share, rel)
                data = viewcache().get("thumbs", keep_as) if keep_as else None
                if data is not None:
                    if LINKS.guard is not None:  # the same folder rules as asking the other computer
                        lid, name = link_share(share)
                        LINKS.guard(lid, "thumb", {"share": name, "path": rel})
                    return self.send_bytes(data, "image/jpeg", os.path.basename(rel), cache=True, head=head)
            return self.serve_remote(share, rel, q, head=head, thumb={"/t/": "thumb", "/p/": "preview"}.get(kind),
                                     keep_as=keep_as)
        if kind == "/t/":
            return self.serve_thumb(resolve(share, rel))
        if kind == "/p/":
            full = resolve(share, rel)
            if not os.path.isfile(full):
                raise FileNotFoundError
            src, ctype = preview_of(full)
            if isinstance(src, bytes):
                return self.send_bytes(src, ctype, os.path.basename(full), head=head, plain=True)
            return self.send_file(src, ctype, head=head, name=os.path.basename(full))
        return self.serve_file(resolve(share, rel), q, head=head)

    def api_thumbs(self):
        """Many thumbnails in one answer, so a screenful of a big folder
        is one request instead of fifty (a browser asks one server only six
        at a time). The answer: 4 bytes (length of a JSON list), the list
        [{"id", "len", "kind"}], then the JPEGs one after another. kind "t" is
        the 400 px thumbnail; "e" (only when "fast" is asked) is the photo's
        own small built-in preview, sent at once while the 400 px one is made
        in the background. Ids that can't be done here ("other") the page
        fetches the usual way (/t/<id>): linked computers, Drive, non-photos."""
        data = self.read_json()
        ids = [str(x) for x in (data.get("ids") or [])][:96]
        fast = bool(data.get("fast"))
        jobs, other, nopic = [], [], []
        got = {}
        for h in ids:
            try:
                share, rel = HANDLES.key(h)
                if link_share(share):
                    raise PathError("elsewhere")
                full = resolve(share, rel)
                if not os.path.isfile(full):
                    raise FileNotFoundError
                if os.path.splitext(full)[1].lower() in VIDEO_EXT:
                    # A video's poster, if a browser has made one
                    d = cached_poster(full)
                    if d is not None:
                        got[h] = ("t", d)
                    else:
                        nopic.append(h)
                    continue
                if not HAVE_PIL or os.path.splitext(full)[1].lower() not in THUMBABLE:
                    raise PathError("not a photo")
                jobs.append((h, full))
            except (PathError, FileNotFoundError, OSError):
                other.append(h)
        rest = []
        for h, full in jobs:
            try:
                d = cached_thumb(full)
            except OSError:
                d = None
            if d is not None:
                got[h] = ("t", d)
            else:
                rest.append((h, full))
        if fast:
            slow = []
            for h, full in rest:
                e = exif_thumb(full)
                if e is not None:
                    got[h] = ("e", e)
                    # the sharp one next, ahead of the rest of the folder
                    stargate_queue.QUEUE.submit("thumbs", _warm_one, full, prio=stargate_queue.NORMAL,
                                                key=("thumb-now", full))
                else:
                    slow.append((h, full))
            rest = slow
        if rest:
            def make(full):
                try:
                    return thumbnail(full)
                except Exception:  # noqa: BLE001
                    return None
            for (h, full), d in zip(rest, thumb_pool().map(make, [f for _, f in rest])):
                if d is not None:
                    got[h] = ("t", d)
                else:
                    other.append(h)
        index, parts = [], []
        for h in ids:
            if h in got:
                kind, d = got[h]
                index.append({"id": h, "len": len(d), "kind": kind})
                parts.append(d)
        head = json.dumps({"items": index, "other": other, "nopic": nopic}).encode()
        body = len(head).to_bytes(4, "big") + head + b"".join(parts)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def api_poster(self):
        """A video's poster frame, made by the owner's browser (the hub
        has no video decoder since FFmpeg was removed) and kept here like a
        thumbnail, encrypted, so every device shows it next time. The picture
        is checked and saved again as a plain JPEG of at most 400 px."""
        h = self.headers.get("X-Id", "")
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 400_000:
            # Read what was sent first (drain closes the connection instead
            # past a few MB), so the browser gets the answer, not a reset.
            self.drain()
            self.close_connection = True
            return self.error_json(413, "Poster too large")
        raw = self.rfile.read(n)
        share, rel = HANDLES.key(h)
        if link_share(share):
            raise PathError("That video is on another computer")
        full = resolve(share, rel)
        if not os.path.isfile(full) or os.path.splitext(full)[1].lower() not in VIDEO_EXT:
            raise PathError("Not a video")
        if not HAVE_PIL:
            return self.send_json({"ok": False})
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.format != "JPEG" or im.width * im.height > 4096 * 4096:
                    raise PathError("Not a picture")
                im = im.convert("RGB")
                im.thumbnail((400, 400))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=80)
        except PathError:
            raise
        except Exception:  # noqa: BLE001
            raise PathError("Not a picture")
        st = os.stat(full)
        vc = viewcache()
        vc.put("thumbs", vc.name_of("v", 400, full, st.st_mtime_ns, st.st_size), buf.getvalue())
        self.send_json({"ok": True})

    def serve_thumb(self, full):
        if not os.path.isfile(full):
            raise FileNotFoundError
        ext = os.path.splitext(full)[1].lower()
        if HAVE_PIL and ext in THUMBABLE:
            try:
                data = thumbnail(full)
            except Exception:
                data = None
            if data is not None:
                return self.send_bytes(data, "image/jpeg", os.path.basename(full), cache=True)
        self.send_file(full, mimetypes.guess_type(full)[0] or "application/octet-stream")  # the original: never kept by the browser

    def serve_file(self, full, q, head=False):
        if not os.path.isfile(full):
            raise FileNotFoundError
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if "clean" in q and CFG.get("strip_metadata", True):
            data = clean_image(full, ctype)
            if data is not None:
                return self.send_bytes(data, ctype, os.path.basename(full), download="dl" in q, head=head)
        self.send_file(full, ctype, download="dl" in q, head=head)

    def send_bytes(self, data, ctype, fname, download=False, head=False, cache=False, plain=False):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", FILE_CSP)
        self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-store")
        if not cache and not plain:
            self.send_header("X-Metadata", "removed")
        self.send_header("Content-Disposition",
                         f"{'attachment' if download else 'inline'}; filename*=UTF-8''{urllib.parse.quote(fname)}")
        self.end_headers()
        if not head:
            self.wfile.write(data)

    def send_file(self, full, ctype, download=False, cache=False, head=False, name=None):
        st = os.stat(full)
        size = st.st_size
        etag = f'"{st.st_mtime_ns:x}-{size:x}"'
        inline = (not download) and bool(INLINE_TYPES.match(ctype))
        if not inline and not download:
            # e.g. .html or .svg: hand it over as a download instead of running it
            download = True
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes=") and size > 0:
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                if a == "":
                    start = max(0, size - int(b))
                else:
                    start = int(a)
                    end = min(int(b), size - 1) if b else size - 1
                if start > end or start >= size:
                    raise ValueError
                status = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        length = end - start + 1 if size else 0
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Content-Security-Policy", FILE_CSP)
        # Thumbnails may sit in the device's own browser cache for an hour;
        # full files are never stored there.
        self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        fname = name or os.path.basename(full)
        self.send_header("Content-Disposition",
                         f"{'attachment' if download else 'inline'}; filename*=UTF-8''{urllib.parse.quote(fname)}")
        self.end_headers()
        if head or length == 0:
            return
        with open(full, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                if self.alive and not self.alive():  # a guest link that ended mid-download
                    self.close_connection = True
                    return
                chunk = f.read(min(CHUNK, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


_name_lock = threading.Lock()


_STATIC = {}  # path -> (mtime_ns, size, data, etag)


def static_file(full):
    """The app's own file (static/), kept in memory with a tag of its
    content. Read again whenever its size or modification time changes, so
    an update or a hand edit is served at once."""
    st = os.stat(full)
    hit = _STATIC.get(full)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2], hit[3]
    with open(full, "rb") as f:
        data = f.read()
    etag = '"' + hashlib.sha256(data).hexdigest()[:32] + '"'
    _STATIC[full] = (st.st_mtime_ns, st.st_size, data, etag)
    return data, etag


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    address_family = socket.AF_INET
    # Room for the burst of connections a phone opens for a folder of
    # thumbnails (the default, 5, made some of them get refused and retried).
    request_queue_size = 64

    def handle_error(self, request, client_address):
        # A phone locking its screen or a laptop going to sleep mid-request
        # is normal; don't print a stack trace for it.
        if isinstance(sys.exc_info()[1], (ConnectionError, ssl.SSLError, TimeoutError, OSError)):
            return
        super().handle_error(request, client_address)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(60)
        return sock, addr

    def server_bind(self):
        # http.server.HTTPServer.server_bind looks up this computer's full
        # network name (socket.getfqdn), which can hang for half a minute or
        # more on a Mac or a network with slow reverse DNS. The hub never uses
        # that name, so bind the socket and skip the lookup.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


class TLSServer(Server):
    """Does the TLS handshake on the worker thread, so one slow or broken
    client can't stall the hub. With device certificates on, it picks how
    strict the handshake is for each connection and turns away any
    certificate that was revoked before the first byte of HTTP is read."""
    ssl_context = None
    contexts = None    # {"none"|"optional"|"required": SSLContext}, for mutual TLS

    channel = False

    def handshake(self, ip):
        return handshake_mode(ip)

    def cert_allowed(self, owner):
        return bool(owner)

    def refused(self, ip, why):
        """A connection turned away during the handshake (the channel logs it)."""

    def process_request_thread(self, request, client_address):
        fp = None
        if not self.channel and overlay.in_overlay(client_address[0]) and not CFG.get("allow_vpn"):
            # The home-network listener never answers over the overlay
            # (the remote channel has its own listener for that).
            self.shutdown_request(request)
            return
        try:
            if self.contexts:
                mode = self.handshake(client_address[0])
                request = self.contexts.get(mode, self.contexts["none"]).wrap_socket(request, server_side=True)
                if mode != "none":
                    fp = stargate_mtls.peer_fp(request)
                    if fp and not self.cert_allowed(cert_owner(fp)):
                        self.refused(client_address[0], "badcert")
                        self.shutdown_request(request)  # revoked, or not one of ours
                        return
            else:
                request = self.ssl_context.wrap_socket(request, server_side=True)
        except Exception:  # noqa: BLE001 - a bad handshake (or anything else here) ends this connection only
            self.refused(client_address[0], "handshake")
            self.shutdown_request(request)
            return
        if CERT_CONNS:
            CERT_CONNS.add(fp, request)
        try:
            super().process_request_thread(request, client_address)
        finally:
            if CERT_CONNS:
                CERT_CONNS.remove(fp, request)


class ChannelServer(TLSServer):
    """The channel listener: the hub's overlay address only. Checks the
    connection before TLS (overlay, our address, a known node), then TLS
    with a client certificate required, except while a remote link code is
    open (then a computer without one may fetch the CA and join, nothing
    else; see Handler.channel_route)."""
    channel = True

    def process_request_thread(self, request, client_address):
        try:
            local = request.getsockname()[0]
        except OSError:
            local = None
        why = channel_admit(client_address[0], local)
        if why:
            channel_log("hub", "remote.refused", key=f"r:{why}:{client_address[0]}", ip=client_address[0], why=why)
            self.shutdown_request(request)
            return
        if not CHANNEL_LIMITER.allowed(client_address[0]):
            self.shutdown_request(request)
            return
        super().process_request_thread(request, client_address)

    def handshake(self, ip):
        return "optional" if LINKS.codes_open(remote=True) else "required"

    def cert_allowed(self, owner):
        return bool(owner) and owner[0] == "link" and is_remote_link(owner[1])

    def refused(self, ip, why):
        # "badcert": a certificate that was revoked or isn't a remote computer's;
        # "handshake": no certificate (none is accepted unless a code is open), or TLS failed.
        channel_log("hub", "remote.badcert" if why == "badcert" else "remote.nocert", key=f"{why}:{ip}", ip=ip)



# ================================================================ QR helpers

def qr_available():
    try:
        import qrcode  # noqa: F401  # type: ignore
        return True
    except ImportError:
        return False


def _star_path(cx, cy, r):
    c = r * .16
    f = lambda v: f"{v:.2f}".rstrip("0").rstrip(".")  # noqa: E731
    return (f"M{f(cx)} {f(cy - r)}Q{f(cx + c)} {f(cy - c)} {f(cx + r)} {f(cy)}Q{f(cx + c)} {f(cy + c)} {f(cx)} {f(cy + r)}"
            f"Q{f(cx - c)} {f(cy + c)} {f(cx - r)} {f(cy)}Q{f(cx - c)} {f(cy - c)} {f(cx)} {f(cy - r)}Z")


def qr_svg_styled(m, border=4):
    """A Stargate-styled QR code: soft rounded modules, rounded corner eyes in the
    Gateway blue, and the Ring mark in the middle. Error correction H covers
    the modules the mark hides (well under the 30 % H can lose)."""
    n = len(m)
    core = n - 2 * border
    eyes = [(border, border), (border + core - 7, border), (border, border + core - 7)]

    def in_eye(x, y):
        return any(ex <= x < ex + 7 and ey <= y < ey + 7 for ex, ey in eyes)
    hole = max(5, int(core * .22)) | 1   # odd number of modules, centred
    h0 = (n - hole) // 2

    def in_hole(x, y):
        return h0 <= x < h0 + hole and h0 <= y < h0 + hole
    dots = "".join(f'<rect x="{x + .04}" y="{y + .04}" width=".92" height=".92" rx=".3"/>' for y, row in enumerate(m) for x, v in enumerate(row)
                   if v and not in_eye(x, y) and not in_hole(x, y))
    eye = "".join(f'<rect x="{ex + .5}" y="{ey + .5}" width="6" height="6" rx="1.9" fill="none" stroke="#155dfc" stroke-width="1"/>'
                  f'<rect x="{ex + 2}" y="{ey + 2}" width="3" height="3" rx=".9" fill="#0b3fb3"/>' for ex, ey in eyes)
    c = n / 2
    s = hole / 64  # the Ring mark is drawn on a 64-unit grid
    t = lambda v: c + (v - 32) * s  # noqa: E731
    mark = (f'<rect x="{h0 + .3}" y="{h0 + .3}" width="{hole - .6}" height="{hole - .6}" rx="{hole * .28:.2f}" fill="#fff"/>'
            f'<g transform="translate({t(0):.3f} {t(0):.3f}) scale({s:.4f})">'
            '<defs><mask id="qrk"><rect width="64" height="64" fill="#fff"/><circle cx="46.4" cy="17.6" r="8.2" fill="#000"/></mask></defs>'
            '<circle cx="32" cy="32" r="23" fill="none" stroke="#155dfc" stroke-width="6" mask="url(#qrk)"/>'
            f'<path d="{_star_path(32, 32, 11)}" fill="#0b3fb3"/><circle cx="48.3" cy="15.7" r="4.6" fill="#155dfc"/></g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" class="qr-styled">'
            f'<rect width="{n}" height="{n}" rx="2.2" fill="#fff"/><g fill="#0b1a3a">{dots}</g>{eye}{mark}</svg>')


def qr_svg(data, styled=False):
    try:
        import qrcode  # type: ignore
    except ImportError:
        return None
    qr = qrcode.QRCode(border=4 if styled else 2,
                       error_correction=qrcode.constants.ERROR_CORRECT_H if styled else qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    m = qr.get_matrix()
    if styled:
        return qr_svg_styled(m)
    n = len(m)
    rects = "".join(f'<rect x="{x}" y="{y}" width="1" height="1"/>' for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#fff"/><g fill="#000">{rects}</g></svg>')


def print_qr(url):
    try:
        import qrcode  # type: ignore
    except ImportError:
        print("  (pip install qrcode to show a scannable QR code here)")
        return
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


def ca_fingerprint():
    from cryptography import x509  # type: ignore
    from cryptography.hazmat.primitives import hashes  # type: ignore
    with open(CA_CERT, "rb") as f:
        return x509.load_pem_x509_certificate(f.read()).fingerprint(hashes.SHA256()).hex()


def make_link_code(code, port, host=None):
    """The one-paste link code: hub address, one-time code, and the start of
    the hub's certificate fingerprint (so a look-alike can't pose as it).
    host: the channel's overlay address, for a remote computer."""
    hub = f"https://{host or lan_ips()[0]}:{port}"
    blob = json.dumps({"h": hub, "c": code, "f": (CA_FP or ca_fingerprint())[:40]}, separators=(",", ":")).encode()
    return "FH1-" + base64.urlsafe_b64encode(blob).decode().rstrip("=")


def computer_role(cfg, link=None):
    """"hub", "member" (connects to a hub), or None (not chosen yet)."""
    link = link if link is not None else load_link()
    if link or cfg.get("mode") == "linked":
        return "member"
    if cfg.get("role") in ("hub", "member"):
        return cfg["role"]
    if cfg.get("mode") == "hub" and cfg.get("became_hub"):
        return "hub"
    if os.path.exists(CA_KEY) and os.path.exists(STATE_PATH):
        return "hub"  # a hub set up before the Stargate app existed
    return None


_CFG_LIVE = ("shares", "readonly_shares", "limits", "index_contents", "index_linked_contents", "upload_share",
             "allow_delete", "strip_metadata", "name", "client_certs", "client_certs_since")


def watch_config():
    """The Stargate app edits config.json (folders, limits, content search):
    pick those changes up without a restart. (The network drive and ports
    need a restart; the app does that itself.)"""
    def mtime():
        try:
            return os.stat(CONFIG_PATH).st_mtime_ns
        except OSError:
            return None
    with _CFG_LOCK:
        if not _CFG_SAVED:
            _CFG_SAVED.update(_read_config() or {})
    last = mtime()
    while True:
        time.sleep(3)
        m = mtime()
        if m == last:
            continue
        last = m
        reload_config()


def _read_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def reload_config():
    """Take the settings someone else changed in config.json. Only values
    that differ from what this hub last saved count: the hub's own save
    read back must not undo a change it has made since (a limit set a
    moment ago). Returns the keys taken."""
    with _CFG_LOCK:
        new = _read_config()
        if not isinstance(new, dict):
            return []
        missing = object()
        taken = [k for k in _CFG_LIVE if k in new and new[k] != _CFG_SAVED.get(k, missing)]
        if not taken:
            return []
        was_contents = CFG.get("index_contents")
        for k in taken:
            CFG[k] = _CFG_SAVED[k] = new[k]
        CFG["_shares"] = compute_shares(CFG)
        CFG["_readonly"] = readonly_of(CFG)
    if was_contents and not CFG.get("index_contents") and SEARCH:
        SEARCH.clear_text()
    return taken


def base_urls():
    scheme = "https" if CFG.get("https") else "http"
    port = CFG["_port"]
    return [f"{scheme}://{ip}:{port}" for ip in lan_ips()]


# ================================================================ CLI

def cmd_set_pin(pin=None):
    import getpass
    if pin is None:
        pin = getpass.getpass("New PIN (at least 6 characters, typing is hidden): ").strip()
        if pin != getpass.getpass("Type it again: ").strip():
            sys.exit("The two entries didn't match.")
    if len(pin) < 6:
        sys.exit("Use at least 6 characters.")
    STATE.set_pin(pin)
    print("PIN saved (stored as a hash). Devices already paired stay logged in.")


def cmd_pair():
    tok = STATE.new_pairing()
    url = f"{base_urls()[0]}/#/pair/{tok}"
    print("\n  Scan with your phone's camera (works once, for 10 minutes):")
    print_qr(url)
    print(f"  {url}\n")


def cmd_devices():
    devs = STATE.devices()
    if not devs:
        print("No paired devices.")
    for k, v in devs.items():
        seen = time.strftime("%Y-%m-%d %H:%M", time.localtime(v["last_seen"]))
        print(f"  {k}  {v['name']:<24} last seen {seen} from {v.get('ip', '?')}")


def trust_ca_command(cert):
    if sys.platform.startswith("win"):
        return ["certutil", "-user", "-addstore", "Root", cert]
    if sys.platform == "darwin":
        return ["security", "add-trusted-cert", "-r", "trustRoot", "-k",
                os.path.expanduser("~/Library/Keychains/login.keychain-db"), cert]
    return None


def cmd_trust_ca():
    cert = CA_CERT
    link = load_link()
    if not os.path.exists(cert) and link:
        cert = link["ca_file"]  # a linked computer trusts its hub's certificate
    if not os.path.exists(cert):
        sys.exit("Start the hub once with https on first, so the certificate exists.")
    cmd = trust_ca_command(cert)
    if not cmd:
        sys.exit(f"Add {cert} to your browser's trusted authorities (Settings > Privacy and security > Certificates).")
    print("Running:", " ".join(cmd))
    stargate_proc.run(cmd, check=False, window=True)  # run by hand from a terminal: show its output


# ================================================================ linked computer mode

LINK_PATH = os.path.join(SECRETS_DIR, "link.json")


def load_link():
    try:
        with open(LINK_PATH, encoding="utf-8") as f:
            link = json.load(f)
        link["ca_file"] = os.path.join(SECRETS_DIR, os.path.basename(link.get("ca_file", "hub-ca.pem")))
        return link
    except (OSError, ValueError):
        return None


def mark_link_remote():
    """Note in link.json that this link belongs to the
    vm-outbound profile, so a later start without that setting (config.json
    lost or replaced) refuses instead of listening. Older links
    get the note at their first start with the profile."""
    try:
        with open(LINK_PATH, encoding="utf-8") as f:
            rec = json.load(f)
        if rec.get("remote_profile") != stargate_remote.PROFILE:
            rec["remote_profile"] = stargate_remote.PROFILE
            write_json(LINK_PATH, rec, private=True)
    except (OSError, ValueError) as e:
        print(f"  ! couldn't note the remote profile in {LINK_PATH}: {e}")


def write_link_cert(cert_pem, key_pem):
    """A linked computer's own certificate and key (mutual TLS with the hub)."""
    ensure_secrets_dir()
    for name, data in (("link-key.pem", key_pem), ("link-cert.pem", cert_pem)):
        write_durable(os.path.join(SECRETS_DIR, name), data, 0o600)


def save_link_hub(url):
    """A linked computer learns the hub moved (a hub switch): remember the new address."""
    link = load_link()
    if link:
        link["hub"] = url.rstrip("/")
        link["ca_file"] = os.path.basename(link["ca_file"])
        write_json(LINK_PATH, link, private=True)


_CFG_LOCK = threading.RLock()
_CFG_SAVED = {}  # config.json as this hub last wrote it (see reload_config)


def save_cfg():
    with _CFG_LOCK:
        data = {k: v for k, v in CFG.items() if not k.startswith("_")}
        write_json(CONFIG_PATH, data)
        _CFG_SAVED.clear()
        _CFG_SAVED.update(json.loads(json.dumps(data)))


def cmd_link(args, fresh):
    import stargate_link
    ensure_secrets_dir()
    if args.link:
        try:
            hub, code, fp = stargate_link.parse_link_code(" ".join(["--link"] + args.link) if len(args.link) == 3 else args.link[0])
        except ValueError as e:
            sys.exit(f"  {e}")
        name = args.share_as if args.share_as and not args.share else (CFG.get("name") or HOSTNAME)
        remote = CFG.get("remote_profile") == stargate_remote.PROFILE
        try:
            proxy = stargate_remote.parse_proxy((CFG.get("remote") or {}).get("proxy")
                                                or os.environ.get("STARGATE_REMOTE_PROXY")) if remote else None
        except stargate_remote.ProfileError as e:
            sys.exit(f"  {e}")
        rec = stargate_link.redeem(hub.rstrip("/"), code, fp, name, SECRETS_DIR, proxy=proxy, remote=remote)
        if remote:
            rec["remote_profile"] = stargate_remote.PROFILE  # see mark_link_remote
        write_json(LINK_PATH, rec, private=True)
        if remote:
            print("  Linked over the outbound channel. The hub's owner now approves this computer on the hub")
            print("  (Devices > Remote computers > Approve, with their PIN); until then the hub asks it for nothing.")
        if fresh and not remote:
            # A linked computer shares nothing until you pick its folders.
            CFG["shares"] = {}
        CFG["mode"] = "linked"
        save_cfg()
        print(f"  Linked to the hub '{rec.get('hub_name') or rec['hub']}'.")
    if args.unlink:
        link = load_link()
        if link:
            try:
                LinkAgent(link_namespace(), link).leave()  # tell the hub, if it's reachable
            except Exception:
                pass
        try:
            os.remove(LINK_PATH)
        except FileNotFoundError:
            pass
        CFG["mode"] = "hub"
        save_cfg()
        print("  Unlinked. This computer's folders no longer show up on the hub.")
        print("  (Also remove it on the hub under Menu > Devices, if it's still listed.)")
    if args.share:
        path = os.path.abspath(os.path.expanduser(args.share))
        if not os.path.isdir(path):
            sys.exit(f"  Folder not found: {path}")
        name = (args.share_as or os.path.basename(path.rstrip("/\\")) or path)[:60]
        CFG.setdefault("shares", {})[name] = path
        w = [x for x in CFG.get("writable") or [] if x != name]
        if getattr(args, "writable", False):
            w.append(name)
        CFG["writable"] = w
        save_cfg()
        print(f"  Sharing '{name}': {path}")
    if CFG.get("mode") == "linked":
        print("  Shared folders on this computer:")
        for n, p in (CFG.get("shares") or {}).items():
            print(f"    - {n}: {p}")
        if not CFG.get("shares"):
            print('    (none yet: add one with  python stargate.py --share "C:\\path\\to\\folder")')
        print("  Start it with the start script (or  python stargate.py ) and leave it running.")


def make_cloud():
    """Google Drive accounts (stargate_cloud). Off unless "cloud_enabled"."""
    from stargate_link import LINK_OPS, WRITE_OPS

    def forget(lid):
        if SEARCH:
            SEARCH.forget(lid)
        if INDEX:
            INDEX.devs.pop(lid, None)
    c = stargate_cloud.Cloud(APP_DIR, SECRETS_DIR, os.path.join(viewcache().view, "cloud"), CFG, link_namespace(member=False),
                             LINKS, save_cfg, forget, LINK_OPS, WRITE_OPS, LinkOffline)
    # An encrypted file or record that fails its check is logged, without any name
    c.on_corrupt = lambda acct: log_event("hub", "vault.corrupt", acct)
    return c


def make_proton():
    """Sharing through Proton Drive (stargate_proton). Off unless "proton_enabled"."""
    return stargate_proton.Proton(APP_DIR, SECRETS_DIR, CFG, save_cfg, stargate_cloud.protect, stargate_cloud.unprotect,
                                  log=lambda action, target="", **kw: log_event("hub", action, target, **kw))


def link_namespace(member=True, drives=True):
    """What a linked computer's agent needs from this module. drives=False:
    the vm-outbound profile, which shares its two folders and nothing else."""
    import types
    global MEMBER_MODE
    scanner = None
    if member:
        MEMBER_MODE = True
        if drives:
            start_drive_monitor()
        import stargate_link
        start_resources(lambda: stargate_link.ACTIVE[0] > 0)

    def space(share, rel, size):
        vid = (CFG.get("_drive_shares") or {}).get(share)
        v = DRIVE_MON.get(vid) if (vid and DRIVE_MON) else None
        msg = stargate_volumes.too_big(v.get("fs"), size) if v else None
        if msg:
            raise PathError(msg)
        return storage.check(CFG, resolve, share, rel, size,
                             hint=f"Raise the limit in the Stargate app on {CFG.get('name') or 'that computer'} or make room first.")
    return types.SimpleNamespace(
        cfg=CFG, resolve=resolve, PathError=PathError, kind_of=kind_of, hidden=hidden_name,
        read_metadata=read_metadata, thumbnail=thumbnail, have_pil=HAVE_PIL, thumbable=THUMBABLE,
        viewcache=viewcache, view_done=view_done, cache_op=cache_op,
        image_bytes=image_bytes, Mem=stargate_view.Mem, small_copy=small_copy,
        mimetypes=mimetypes, clean_image=clean_image, search_local=search_local, preview_of=preview_of,
        hashes=get_hashes(), safe_filename=safe_filename, trash=trash_fn(), Damaged=Damaged,
        view=stargate_view, storage=storage, save_link_hub=save_link_hub,
        space_check=space, volumes=link_volumes, set_drives=link_set_drives, eject=link_eject,
        snapshot=lambda root: stargate_pipelines.snapshot_local(root, hidden_name),
        storage_report=lambda: {**storage.report(CFG, CFG["_shares"], resolve),
                                "resources": RESOURCES.summary() if RESOURCES else None,
                                "cache": viewcache().sizes()},
        extract=lambda full, text: _extract_for_link(full, text), dir_sizes=dir_sizes,
        maintain=link_maintain, version=os.environ.get("STARGATE_TEST_VERSION") or VERSION,
        version_mismatch=version_mismatch,
        scanner=_member_scanner() if member and not drives else scanner, log_event=log_event)


def _member_scanner():
    import stargate_scan
    return stargate_scan.find_scanner(CFG)


def _extract_for_link(full, text):
    r = stargate_search.extract(full, Image if HAVE_PIL else None)
    if not text:
        r["text"] = ""  # only the photo's date unless the hub may index document text
    return r


# ---------------------------------------------------------------- away mode (on a linked laptop)

AWAY_SHARE = "Away uploads"


AWAY_DIR = os.path.join(SECRETS_DIR, "away")


def away_dir():
    return AWAY_DIR


def away_prepare(cfg):
    """Turn on away mode in this computer's settings: a folder for what the
    phone sends (shared with the hub too, read only, so the hub can copy it
    home), and the switch the Connect window shows."""
    folder = cfg.get("away_folder") or os.path.join(os.path.expanduser("~"), "Stargate Away")
    os.makedirs(folder, exist_ok=True)
    share = cfg.get("away_share") or AWAY_SHARE
    cfg.setdefault("shares", {})[share] = folder
    cfg["away_folder"], cfg["away_share"], cfg["away_mode"] = folder, share, True
    cfg.setdefault("away_port", 8765)
    return share


def request_away_cert(agent, name):
    """Ask the hub (over the link, while at home) for a certificate the phone
    will already trust when it talks to this laptop directly."""
    from cryptography import x509  # type: ignore
    from cryptography.hazmat.primitives import hashes, serialization  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import ec  # type: ignore
    from cryptography.x509.oid import NameOID  # type: ignore
    d = away_dir()
    os.makedirs(d, exist_ok=True)
    key_path, cert_path = os.path.join(d, "hub-key.pem"), os.path.join(d, "hub-cert.pem")
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate away mode")]))
           .sign(key, hashes.SHA256()))
    r = agent.post_json("/link/away-cert", {"csr": csr.public_bytes(serialization.Encoding.PEM).decode(),
                                            "name": name})
    with open(key_path + ".tmp", "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    if os.name == "posix":
        os.chmod(key_path + ".tmp", 0o600)
    with open(cert_path + ".tmp", "w", encoding="ascii") as f:
        f.write(r["cert"])
    os.replace(key_path + ".tmp", key_path)
    os.replace(cert_path + ".tmp", cert_path)
    return cert_path


def away_hub_cert():
    """The hub-signed certificate, if it's still valid and covers the address
    the phone will use on this network. Otherwise None (the laptop then uses
    its own certificate authority, which the phone has to trust once)."""
    import datetime
    try:
        from cryptography import x509  # type: ignore
        cert_path, key_path = os.path.join(away_dir(), "hub-cert.pem"), os.path.join(away_dir(), "hub-key.pem")
        with open(cert_path, "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        if not os.path.exists(key_path):
            return None
        if cert.not_valid_after_utc - datetime.datetime.now(datetime.timezone.utc) < datetime.timedelta(days=3):
            return None
        ips = set(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress))
        if ipaddress.ip_address(lan_ips()[0]) not in ips:
            return None
        return cert_path, key_path
    except Exception:
        return None


def away_cert_days_left():
    import datetime
    try:
        from cryptography import x509  # type: ignore
        with open(os.path.join(away_dir(), "hub-cert.pem"), "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        return (cert.not_valid_after_utc - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 86400
    except Exception:
        return None


_away_renew = {"t": 0}


def away_cert_maintain(agent):
    """While linked and at home: keep away mode's hub-signed certificate
    fresh (they last 30 days). Called by the link agent once it's online."""
    if not CFG or not CFG.get("away_mode") or time.time() - _away_renew["t"] < 6 * 3600:
        return
    _away_renew["t"] = time.time()
    left = away_cert_days_left()
    if left is not None and left > AWAY_CERT_RENEW_DAYS:
        return
    try:
        request_away_cert(agent, CFG.get("name") or HOSTNAME)
    except Exception as e:
        print(f"  ! Couldn't renew away mode's certificate: {e}")


def away_sync_client_certs(agent):
    """Away mode accepts the same device certificates as the hub: copy the
    hub's list (fingerprints only) to this laptop while at home."""
    r = agent.post_json("/link/client-certs", {})
    os.makedirs(AWAY_DIR, exist_ok=True)
    write_durable(os.path.join(AWAY_DIR, "client-certs.json"),
                  json.dumps({"required": bool(r.get("required")), "fps": list(r.get("fps") or []), "t": int(time.time())}),
                  0o600)


def link_maintain(agent):
    """Run by the link agent when it comes online and every 6 hours: this
    computer's certificate, the device list away mode accepts, and away
    mode's own certificate."""
    if stargate_mtls:
        try:
            agent.ensure_cert()
        except Exception as e:
            print(f"  ! Couldn't get this computer's certificate from the hub: {e}")
        if CFG and CFG.get("away_mode"):
            try:
                away_sync_client_certs(agent)
            except Exception as e:
                print(f"  ! Couldn't update away mode's device list: {e}")
    away_cert_maintain(agent)


def away_status():
    """For the Connect window: will the phone trust this laptop right away here?"""
    have = os.path.exists(os.path.join(away_dir(), "hub-cert.pem"))
    return {"ip": lan_ips()[0], "hub_cert": have, "covered": bool(away_hub_cert())}


def away_pairing_url():
    """A one-time link that opens away mode in this laptop's own browser,
    already paired (the Connect window uses it)."""
    global STATE_PATH
    saved = STATE_PATH
    try:
        STATE_PATH = os.path.join(away_dir(), "state.json")
        os.makedirs(away_dir(), exist_ok=True)
        tok = State().new_pairing()
    finally:
        STATE_PATH = saved
    port = (CFG or {}).get("away_port", 8765)
    return f"https://127.0.0.1:{port}/#/pair/{tok}"


def start_away(link):
    """Become a small hub for the phone while the real hub is away: this
    laptop's shared folders (read-only ones stay read only), plus the "Away
    uploads" folder for what the phone sends. Its own PIN, paired devices and
    landing zone, kept apart from the link to the hub."""
    global SECRETS_DIR, STATE_PATH, CA_CERT, CA_KEY, SRV_CERT, SRV_KEY
    share = away_prepare(CFG)
    SECRETS_DIR = away_dir()
    STATE_PATH, CA_CERT, CA_KEY = (os.path.join(SECRETS_DIR, n) for n in ("state.json", "ca.pem", "ca-key.pem"))
    SRV_CERT, SRV_KEY = os.path.join(SECRETS_DIR, "server.pem"), os.path.join(SECRETS_DIR, "server-key.pem")
    CFG["_shares"] = compute_shares(CFG)
    CFG["_readonly"] = {n for n in CFG["_shares"] if n not in (CFG.get("writable") or []) and n != share}
    CFG["upload_share"] = share
    CFG["network_drive"] = False
    CFG["peers"] = []
    CFG["https"] = True
    CFG["_away"] = {"hub": (link or {}).get("hub_name") or "the hub", "share": share}
    CFG["_no_save"] = True
    os.environ.setdefault("STARGATE_PORT", str(CFG.get("away_port", 8765)))


def moved_info():
    try:
        with open(os.path.join(SECRETS_DIR, "moved.json"), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    if m.get("until", 0) < time.time():
        for p in (os.path.join(SECRETS_DIR, "moved.json"), SRV_KEY):
            try:
                os.remove(p)
            except OSError:
                pass
        return None
    return m


def run_linked(link):
    if CFG.get("remote_profile") == stargate_remote.PROFILE:
        return run_vm_outbound(link)
    hub = link_namespace()
    m = moved_info()
    if m:
        run_moved(m)
    print()
    print(f"  Stargate is sharing this computer's folders with the hub at {link['hub']}")
    print("  It opens no ports here: it connects out to the hub, and the hub can only")
    print("  list and read these folders (never change or delete anything):")
    for n, p in CFG["_shares"].items():
        print(f"    - {n}: {p}")
    if not CFG["_shares"]:
        print('    (none yet: stop this and run  python stargate.py --share "C:\\path\\to\\folder")')
    print("  Press Ctrl+C to stop sharing.\n")
    try:
        LinkAgent(hub, link).run()
    except KeyboardInterrupt:
        print("Stopped.")


def run_vm_outbound(link):
    """The vm-outbound profile: a linked computer that only
    dials out, over the overlay, through its CONNECT proxy. Two folders,
    no listening socket, and it stops loudly if any check fails."""
    hub = link_namespace(member=True, drives=False)
    try:
        profile = stargate_remote.Profile(hub, link)
    except stargate_remote.ProfileError as e:
        sys.exit(f"vm-outbound: {e}")
    if profile.problems:
        sys.exit("vm-outbound: these settings aren't safe to run with, so Stargate won't start:\n  - "
                 + "\n  - ".join(profile.problems))
    found = stargate_remote.listeners_now()
    if found:
        sys.exit(f"vm-outbound: this process has a listening socket ({found}); this profile may never listen. Stopping.")
    agent = LinkAgent(hub, link, profile=profile)

    def listening(found):
        print(f"\n  ! vm-outbound: a listening socket appeared ({found}). This profile may never listen. Stopping now.")
        log_event("hub", "remote.listener", why=str(found)[:80])
        os._exit(3)
    profile.watch_listeners(agent.stop, listening)
    print()
    print(f"  Stargate (vm-outbound) dials out to the hub at {link['hub']}"
          + (f" through the proxy {profile.proxy[0]}:{profile.proxy[1]}" if profile.proxy else ""))
    print("  It listens on nothing. The hub may:")
    print(f"    - browse and read {profile.published!r} (read-only)")
    print(f"    - put files in {profile.inbox!r} (it can't list, read, rename or replace anything there;")
    print(f"      each file is virus-checked here first, up to {profile.max_file >> 20} MB each, {profile.quota >> 30} GB in all)")
    print("  Press Ctrl+C to stop.\n")
    try:
        agent.run()
    except KeyboardInterrupt:
        print("Stopped.")


# ================================================================ integrity, transfer queue, duplicates

SEARCH = None    # every file on every device, for search (stargate_search.SearchIndex)
SMART = None     # smart search, when it's turned on (stargate_smart.Smart)


def idle_seconds():
    """Seconds since anyone used this PC's keyboard or mouse (Windows);
    elsewhere there's no one to disturb."""
    if os.name != "nt":
        return float("inf")
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return 0.0
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return ((now - li.dwTime) & 0xFFFFFFFF) / 1000.0  # both wrap every 49.7 days
    except Exception:  # noqa: BLE001 - not knowing means someone may be there
        return 0.0


def fullscreen_app():
    """A game, film or presentation fills the screen (Windows asks the
    shell). Someone playing with a controller touches no keyboard or mouse."""
    if os.name != "nt" or os.environ.get("STARGATE_TEST_IGNORE_FULLSCREEN"):
        return False  # test hubs: a game on the test machine mustn't stop them
    try:
        import ctypes
        state = ctypes.c_int(0)
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
        return state.value in (2, 3, 4)  # QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE
    except Exception:  # noqa: BLE001 - the keyboard and mouse check still applies
        return False


def _version_tuple(v):
    try:
        return tuple(int(x) for x in str(v).split(".")[:2])
    except ValueError:
        return (0, 0)


def smart_link_state(dev):
    links = {l["id"]: l for l in (LINKS.summary(include_cloud=False) if LINKS else [])}
    if dev not in links:
        return "gone"
    if not links[dev]["online"]:
        return "offline"
    if _version_tuple(LINK_VERSIONS.get(dev)) < (17, 29):
        return "old"
    return "ok"


def smart_link_name(dev):
    for l in (LINKS.summary(include_cloud=False) if LINKS else []):
        if l["id"] == dev:
            return l["name"]
    return "A linked computer"


def smart_hub_image(e):
    """The medium copy if the hub keeps one (decoded small, it's cheap), else the original."""
    root = (CFG.get("_shares") or {}).get(e["share"])
    if not root:
        return None
    full = os.path.join(root, *e["path"].split("/"))
    if os.path.splitext(full)[1].lower() not in PREVIEWABLE:
        raise ValueError("not a photo the hub can decode")  # not tried again until it changes
    if not os.path.isfile(full):
        return None  # gone, or its drive is unplugged: tried again on the next pass
    try:
        if has_medium(full):
            data = viewcache().get("medium", medium_name(full))
            if data:
                return data
    except OSError:
        pass
    if os.path.splitext(full)[1].lower() in RAW_EXT | HEIF_EXT:
        return image_bytes(full, 1024, 95)  # HEIC and RAW through the viewer's own decoding
    return full


def smart_remote_image(e):
    """A linked computer's photo: its medium copy if the hub keeps one,
    else a 512 px copy that computer makes."""
    lid, share = e["dev"], f"@link:{e['dev']}:{e['share']}"
    try:
        name = "r" + stargate_cache.ViewCache.name_of("rm", PREVIEW_PX, share, e["path"], e["size"], e["mtime"])
        data = viewcache().get("medium", name)
        if data:
            return data
    except Exception:  # noqa: BLE001 - none kept
        pass
    p = LINKS.call(lid, "smallcopy", {"share": e["share"], "path": e["path"]})
    try:
        data = p.rfile.read(p.length)
        p.consumed = len(data) == p.length
    finally:
        p.done.set()
    st = int(p.meta.get("status", 200))
    if st == 415:
        raise ValueError("not a photo there")
    if st != 200 or not p.consumed:
        raise OSError(f"the linked computer answered {st}")
    return data


def smart_hooks():
    import types
    return types.SimpleNamespace(
        timeline=lambda before, limit: SEARCH.timeline({"photo"}, None, before, limit) if SEARCH else [],
        hub_image=smart_hub_image, remote_image=smart_remote_image,
        link_state=smart_link_state, link_name=smart_link_name,
        busy=scrub_should_wait, idle_seconds=idle_seconds, fullscreen=fullscreen_app,
        submit=lambda fn: stargate_queue.QUEUE.submit("smart", fn, prio=MEDIUM_PRIO + 5).wait(),
        index_ready=lambda: bool(SEARCH and SEARCH.has("hub")))


def smart_within(w):
    """A folder as the page names it ({"share", "path"}) as the index's
    (computer, share, path); None for places the index doesn't hold (This PC, the Inbox)."""
    if not isinstance(w, dict):
        return None
    share, path = str(w.get("share") or ""), str(w.get("path") or "").strip("/")
    dev = "hub"
    if share.startswith("@link:"):
        parts = share.split(":", 2)
        if len(parts) < 3:
            return None
        dev, share = parts[1], parts[2]
    if not share or share.startswith("@"):
        return None
    return dev, share, path


def smart_results(p, data, seen, out):
    """The band above Search's results: photos that look like the
    query's words, among those the query's filters and this device's folder
    rules allow (checked before scoring). None when there's no band to show."""
    sm = SMART
    if not sm or not sm.ready() or not p["terms"] or not SEARCH:
        return None
    try:
        limit = max(1, min(int(data.get("smart_limit") or stargate_smart.SMART_BAND), stargate_smart.SMART_ALL))
    except (TypeError, ValueError):
        limit = stargate_smart.SMART_BAND
    text = " ".join(p["terms"])
    try:
        rows = [e for e in SEARCH.photo_candidates(p) if seen(e, e["dev"])]
        found = sm.search(text, rows, limit)
        if found is None:
            return None
        hits, total = found
        st = sm.status()
        return {"query": text, "total": total,
                "results": [{**out({k: v for k, v in e.items() if k not in ("dev", "path")}, e["dev"]), "score": round(s, 4)}
                            for e, s in hits],
                "progress": {"done": st["done"], "total": st["total"]} if st["done"] < st["total"] and not req_dev() else None}
    except Exception as e:  # noqa: BLE001 - turned off mid-search, a locked database: Search answers without it
        print(f"  ! Smart search: {e}")
        return None


def photo_sharpness(full):
    """How sharp a photo looks: the spread of its edges on a small copy
    (a blurred or shaken shot has soft edges, so a low number). None when
    the photo can't be read here."""
    if not HAVE_PIL:
        return None
    try:
        from PIL import ImageFilter, ImageStat
        with Image.open(full) as im:
            im.draft("L", (640, 640))
            im = ImageOps.exif_transpose(im).convert("L")
            im.thumbnail((640, 640))
            edges = im.filter(ImageFilter.FIND_EDGES)
            w, h = edges.size
            if w > 8 and h > 8:
                edges = edges.crop((2, 2, w - 2, h - 2))  # the filter draws a frame round the picture
            return round(ImageStat.Stat(edges).var[0], 2)
    except Exception:  # noqa: BLE001 - a broken or odd photo is simply not ranked by sharpness
        return None


SIMILAR_GROUPS = 200
SHARP_PER_SET = 12        # a burst of 40 measures its 12 biggest photos, not all 40
SIMILAR_MEASURE_S = 8     # then the page answers; what's left is measured on the next visit
_SHARP = {}               # (path, mtime, size) -> sharpness: each photo is decoded once
_SHARP_MAX = 20000


def photo_sharpness_cached(full):
    """photo_sharpness, remembered until the file changes."""
    st = os.stat(full)
    key = (full, st.st_mtime_ns, st.st_size)
    if key in _SHARP:
        return _SHARP[key]
    sharp = photo_sharpness(full)
    if len(_SHARP) >= _SHARP_MAX:
        _SHARP.clear()
    _SHARP[key] = sharp
    return sharp


def rank_similar(files, measure):
    """A similar set's photos, the one to keep first: the sharpest, then the
    biggest. Only hub photos are measured, and only the SHARP_PER_SET
    biggest of them; measure(e) gives a sharpness or None."""
    hub = sorted((e for e in files if e["dev"] == "hub"), key=lambda e: e.get("size") or 0, reverse=True)
    sharp = {id(e): measure(e) for e in hub[:SHARP_PER_SET]}
    ranked = [(e, sharp.get(id(e))) for e in files]
    ranked.sort(key=lambda x: (x[1] is not None, x[1] or 0, x[0].get("size") or 0), reverse=True)
    return ranked


def similar_photos(devs, seen, out):
    """Search's "Similar photos": groups of photos that look nearly the same
    and were taken close together, with the one to keep suggested: the
    sharpest (hub photos are measured), then the biggest file."""
    sm = SMART
    if not sm or not sm.ready():
        st = sm.status() if sm else None
        return {"groups": [], "smart": "off" if not sm else "busy", "message": st["message"] if st else ""}
    rows = [e for e in SEARCH.photo_candidates(stargate_search.parse("", devs)) if seen(e, e["dev"])]
    try:
        found = sm.similar(rows)
    except Exception as e:  # noqa: BLE001 - the worker is busy or stopped: say so, don't fail the page
        return {"groups": [], "smart": "busy", "message": str(e)}
    if found is None:
        return {"groups": [], "smart": "busy", "message": sm.status()["message"]}
    groups = []
    until = time.monotonic() + SIMILAR_MEASURE_S

    def measure(e):
        try:
            full = resolve(e["share"], e["path"])
            st = os.stat(full)
            known = (full, st.st_mtime_ns, st.st_size)
            if known in _SHARP or time.monotonic() < until:
                return photo_sharpness_cached(full)
        except (PathError, OSError):
            pass
        return None
    for files, score in found[:SIMILAR_GROUPS]:
        ranked = rank_similar(files, measure)
        items = []
        for n, (e, sharp) in enumerate(ranked):
            item = out({k: v for k, v in e.items() if k not in ("dev", "path")}, e["dev"])
            item["keep"] = n == 0
            item["sharpness"] = sharp
            items.append(item)
        size = sum(x.get("size") or 0 for x in items)
        groups.append({"files": items, "score": score, "count": len(items),
                       "freeable": size - (items[0].get("size") or 0)})
    st = sm.status()
    return {"groups": groups, "total": len(found), "smart": "ready",
            "progress": {"done": st["done"], "total": st["total"]} if st["done"] < st["total"] and not req_dev() else None}


SMART_SWITCH = threading.Lock()
SMART_LAST = None  # the thread removing the Smart last turned off: a new one waits for it


def start_smart():
    """On the hub, when it's turned on (again, after an error). Off,
    anything a turn-off couldn't delete then (a file Windows still held) goes now."""
    global SMART, SMART_LAST
    if IS_HUB and not CFG.get("smart") and SMART is None and os.path.isdir(os.path.join(DATA_DIR, ".cache", "smart")):
        threading.Thread(target=stargate_smart.remove_files, args=(DATA_DIR, SECRETS_DIR), daemon=True).start()
    with SMART_SWITCH:
        if SMART is not None and SMART.state == "error":
            SMART.stop()
            SMART_LAST, SMART = SMART.thread, None
        if IS_HUB and CFG.get("smart") and not CFG.get("_away") and SMART is None:
            SMART = stargate_smart.Smart(DATA_DIR, SECRETS_DIR, CFG, smart_hooks(), after=SMART_LAST)
            SMART.start()
        return SMART


def stop_smart():
    """Turned off: the worker stops; the models, packages and vectors go."""
    global SMART, SMART_LAST
    with SMART_SWITCH:
        sm, SMART = SMART, None
        if sm is not None:  # the worker can take a while to stop: the page doesn't wait for it
            SMART_LAST = threading.Thread(target=sm.remove_all, name="stargate-smart-off", daemon=True)
            SMART_LAST.start()
        else:
            stargate_smart.remove_files(DATA_DIR, SECRETS_DIR)


# ================================================================ text in photos and scans

OCR = None       # Text in photos, when it's turned on (stargate_ocr.Ocr)
OCR_SWITCH = threading.Lock()
OCR_LAST = None  # the thread removing the Ocr last turned off: a new one waits for it


def ocr_devices():
    """(computers whose photos are read, computers whose PDFs are read).
    Photos: the hub and linked computers (not phones, whose photos reach the
    hub by backup, nor Drive). Scanned PDFs: the hub's own, and only while
    Search inside documents is on, since they're documents."""
    links = [l["id"] for l in (LINKS.summary(include_cloud=False) if LINKS else []) if not l.get("phone")]
    return ["hub"] + links, (["hub"] if CFG.get("index_contents") else [])


def ocr_link_state(dev):
    links = {l["id"]: l for l in (LINKS.summary(include_cloud=False) if LINKS else [])}
    if dev not in links or links[dev].get("phone"):
        return "gone"
    if not links[dev]["online"]:
        return "offline"
    return "ok"


def ocr_hub_image(e):
    """One of the hub's photos at reading size: the screen-size copy (2048 px)
    if the hub keeps one, else the original (HEIC through the viewer's decoding)."""
    root = (CFG.get("_shares") or {}).get(e["share"])
    if not root:
        return None
    full = os.path.join(root, *e["path"].split("/"))
    if os.path.splitext(full)[1].lower() not in PREVIEWABLE:
        raise ValueError("not a photo the hub can decode")
    if not os.path.isfile(full):
        return None
    try:
        if has_medium(full):
            data = viewcache().get("medium", medium_name(full))
            if data:
                return data
    except OSError:
        pass
    if os.path.splitext(full)[1].lower() in RAW_EXT | HEIF_EXT:
        return image_bytes(full, stargate_ocr.SIDE, 92)
    return full


def ocr_hub_pdf(e):
    root = (CFG.get("_shares") or {}).get(e["share"])
    if not root or e["dev"] != "hub":
        return None
    full = os.path.join(root, *e["path"].split("/"))
    return full if os.path.isfile(full) else None


def ocr_remote_image(e):
    """A linked computer's photo at reading size: the hub's screen-size copy
    of it if it keeps one, else a 2048 px copy that computer makes. A computer
    whose Stargate only makes small copies (512 px, too small to read) says
    nothing of the size: ValueError("old"), and its photos wait."""
    lid, share = e["dev"], f"@link:{e['dev']}:{e['share']}"
    try:
        name = "r" + stargate_cache.ViewCache.name_of("rm", PREVIEW_PX, share, e["path"], e["size"], e["mtime"])
        data = viewcache().get("medium", name)
        if data:
            return data
    except Exception:  # noqa: BLE001 - none kept
        pass
    p = LINKS.call(lid, "smallcopy", {"share": e["share"], "path": e["path"], "px": stargate_ocr.SIDE})
    try:
        data = p.rfile.read(p.length)
        p.consumed = len(data) == p.length
    finally:
        p.done.set()
    st = int(p.meta.get("status", 200))
    if st == 415:
        raise ValueError("not a photo there")
    if st != 200 or not p.consumed:
        raise OSError(f"the linked computer answered {st}")
    if int(p.meta.get("px") or 0) < stargate_ocr.SIDE:
        raise ValueError("old")
    return data


def ocr_text_of(dev, share, path):
    """{"text_in_photo": the words Text in photos read in it} for Info, or {}."""
    try:
        t = SEARCH.ocr_text(dev, share, path) if SEARCH else None
    except Exception:  # noqa: BLE001 - Info shows the rest
        t = None
    return {"text_in_photo": t} if t else {}


def ocr_hooks():
    import types

    def todo(limit, skip):
        devs, pdfs = ocr_devices()
        return SEARCH.ocr_todo(devs, stargate_ocr.PHOTO_EXT, pdfs, limit, skip) if SEARCH else []

    def counts():
        devs, pdfs = ocr_devices()
        return SEARCH.ocr_counts(devs, stargate_ocr.PHOTO_EXT, pdfs) if SEARCH else (0, 0)
    return types.SimpleNamespace(
        todo=todo, counts=counts,
        # turned off while a batch finishes: its words aren't kept
        save=lambda r, text: SEARCH.set_ocr(r["id"], r["size"], r["mtime"], text) if SEARCH and OCR else None,
        hub_image=ocr_hub_image, hub_pdf=ocr_hub_pdf, remote_image=ocr_remote_image,
        link_state=ocr_link_state, link_name=smart_link_name,
        busy=scrub_should_wait, idle_seconds=idle_seconds, fullscreen=fullscreen_app,
        submit=lambda fn: stargate_queue.QUEUE.submit("ocr", fn, prio=MEDIUM_PRIO + 6).wait())


def start_ocr():
    """On the hub, when it's turned on (again, after an error). Off,
    anything a turn-off couldn't delete then (a file Windows still held) goes now."""
    global OCR, OCR_LAST
    if IS_HUB and not CFG.get("ocr") and OCR is None and os.path.isdir(stargate_ocr.ocr_dir(DATA_DIR)):
        threading.Thread(target=stargate_ocr.remove_files, args=(DATA_DIR,), daemon=True).start()
    with OCR_SWITCH:
        if OCR is not None and OCR.state == "error":
            OCR.stop()
            OCR_LAST, OCR = OCR.thread, None
        if IS_HUB and CFG.get("ocr") and not CFG.get("_away") and OCR is None:
            OCR = stargate_ocr.Ocr(DATA_DIR, CFG, ocr_hooks(), after=OCR_LAST)
            OCR.start()
        return OCR


def stop_ocr():
    """Turned off: the worker stops; the models and packages go, and every
    word it found leaves the search index."""
    global OCR, OCR_LAST
    with OCR_SWITCH:
        oc, OCR = OCR, None
        if oc is not None:
            # the words go once the reader has stopped, so a batch that was
            # finishing can't put any back
            def off():
                oc.remove_all()
                if SEARCH:
                    SEARCH.clear_ocr()
            OCR_LAST = threading.Thread(target=off, name="stargate-ocr-off", daemon=True)
            OCR_LAST.start()
            return
        stargate_ocr.remove_files(DATA_DIR)
    if SEARCH:
        SEARCH.clear_ocr()
HASHES = None    # file fingerprints (stargate_jobs.HashCache), set up on first use
JOBS = None      # the transfer queue
UPLOADS = None   # resumable uploads in progress
INDEX = None     # which files exist on which device, for duplicates and "also on" badges
UP_PIECE_MAX = 16 * CHUNK


def get_hashes():
    global HASHES
    if HASHES is None:
        ensure_secrets_dir()
        HASHES = HashCache(os.path.join(SECRETS_DIR, "hashes.db"))
    return HASHES


def trash_fn():
    return send2trash if HAVE_TRASH else None


def space_check(share, rel, size, src=None, disk_check=True):
    """Will `size` more bytes fit in share/rel? Raises NoSpace if not (on a
    linked computer, that computer checks its own drive and limits).
    Returns warnings for folders that will be 90 % full or more."""
    ls = link_share(share)
    if ls:
        try:
            r = LINKS.call_json(ls[0], "space", {"share": ls[1], "path": rel, "size": size})
        except LinkError as e:
            if e.status == 507:
                raise NoSpace(str(e)) from None
            if e.status == 403 and "Not allowed" in str(e):
                return []  # an older Stargate on that computer
            raise
        return [{**w, "share": f"@link:{ls[0]}:{w['share']}"} for w in r.get("warn") or []]
    return storage.check(CFG, resolve, share, rel, size, src=src, disk_check=disk_check)


def landing_deliver(it, src):
    """Move a file that passed the landing zone to where it was going: a
    folder on this PC, or a read-write folder on a linked computer. It's
    checked against the fingerprint it arrived with, written under a hidden
    temporary name and renamed into place in one step."""
    dest = it["dest"]
    share, rel = dest["share"], dest.get("path", "")
    policy, new_name = dest.get("policy") or "keep_both", dest.get("new_name")
    if share.startswith("@inbox:") and share[7:] not in STATE.devices():
        raise PathError("that device isn't paired any more")
    sha = sha256_file(src)
    if it.get("sha256") and sha != it["sha256"]:
        raise Damaged("it changed while it waited in the landing zone")
    ls = link_share(share)
    if ls:
        remote = is_remote_link(ls[0])
        try:
            space_check(share, rel, os.path.getsize(src))
            did = LINKS.offer(ls[0], src)
            r = LINKS.call_json(ls[0], "put", {"share": ls[1], "path": rel, "name": it["name"], "size": os.path.getsize(src),
                                               "sha256": sha, "policy": policy, "new_name": new_name,
                                               "mtime": it.get("mtime"), "data": did}, wait=3600)
        except LinkOffline:
            if not remote:
                raise
            # An interrupted deposit is reported, never replayed by itself.
            raise LinkOffline(f"{INTERRUPTED}: {LINKS.name_of(ls[0])} went offline before it confirmed this file. "
                              "It isn't sent again by itself; send it again when that computer is back "
                              "(if a copy did arrive, the new one gets its own name, nothing is replaced).") from None
        if r.get("deposit") == "quarantined":
            raise RemoteQuarantined(f"{QUARANTINED} {LINKS.name_of(ls[0])}: its virus check flagged it or couldn't check it. "
                                    "It stays there unopened and is never put in the Inbox.")
        if r.get("deposit"):
            it["_outcome"] = "deposited"
            return it["name"]
        it["_outcome"] = r.get("outcome")
        if INDEX:
            INDEX.mark_dirty(ls[0])
        return r.get("name") or it["name"]
    folder = resolve(share, rel)
    size = os.path.getsize(src)
    # Same drive as the landing zone: the file already takes its space there.
    same = os.stat(src).st_dev == os.stat(storage.existing(folder)).st_dev
    space_check(share, rel, size, disk_check=not same)
    os.makedirs(folder, exist_ok=True)
    tmp = temp_name(folder, it["name"])
    moved = False
    try:
        os.rename(src, tmp)  # same drive: instant
        moved = True
    except OSError:
        with open(src, "rb") as f:
            copy_stream(f.read, tmp, os.path.getsize(src), sha)
    try:
        final, outcome = place_file(tmp, folder, it["name"], policy, new_name and safe_filename(new_name), sha=sha,
                                    mtime=it.get("mtime"), trash=replace_fn(it.get("from")), hashes=get_hashes())
    except BaseException:
        if os.path.exists(tmp):
            if moved:
                os.rename(tmp, src)
            else:
                os.remove(tmp)
        raise
    it["_outcome"] = outcome
    storage.SIZES.wrote(folder, size)
    if INDEX:
        INDEX.mark_dirty("hub")
    return final


class Uploads:
    """Resumable uploads. The browser sends a file in 8 MB pieces, each with
    its own SHA-256. A damaged piece is refused and sent again, and if the
    Wi-Fi drops the upload carries on from the last good piece."""

    def __init__(self, landing_dir):
        self.dir = os.path.join(landing_dir, "_uploads")
        os.makedirs(self.dir, exist_ok=True)
        self.lock = threading.Lock()
        self.hashers = {}  # uid -> (running sha256, bytes hashed)
        now = time.time()
        for n in os.listdir(self.dir):  # forget uploads abandoned for 2 days
            p = os.path.join(self.dir, n)
            try:
                if now - os.path.getmtime(p) > 2 * 86400:
                    os.remove(p)
            except OSError:
                pass

    def _paths(self, uid):
        if not re.fullmatch(r"[0-9a-f]{16}", str(uid)):
            raise PathError("Unknown upload")
        return os.path.join(self.dir, uid + ".json"), os.path.join(self.dir, uid + ".part")

    def load(self, uid, dev):
        mp, _ = self._paths(uid)
        try:
            with open(mp, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            raise PathError("That upload has expired. It will start again.")
        if m.get("dev") != dev:
            raise PathError("Unknown upload")
        return m

    def save(self, m):
        mp, _ = self._paths(m["uid"])
        with open(mp + ".tmp", "w", encoding="utf-8") as f:
            json.dump(m, f)
        os.replace(mp + ".tmp", mp)

    def start(self, dev, name, size, mtime, dest, key):
        with self.lock:
            for n in os.listdir(self.dir):
                if n.endswith(".json"):
                    try:
                        m = self.load(n[:-5], dev)
                    except PathError:
                        continue
                    if m.get("key") == key and m["size"] == size and m["dest"]["share"] == dest["share"]:
                        _, pp = self._paths(m["uid"])
                        with open(pp, "r+b") as f:  # drop anything after the last checked piece
                            f.truncate(m["received"])
                        m["dest"] = dest
                        self.save(m)
                        return m
            uid = secrets.token_hex(8)
            m = {"uid": uid, "dev": dev, "name": name, "size": size, "mtime": mtime, "dest": dest, "key": key,
                 "received": 0, "created": int(time.time())}
            open(self._paths(uid)[1], "wb").close()
            self.save(m)
            return m

    def put(self, uid, dev, offset, want_sha, data):
        with self.lock:
            m = self.load(uid, dev)
            if offset != m["received"]:
                return m["received"]
            if offset + len(data) > m["size"]:
                raise PathError("More data than the file's size")
            if hashlib.sha256(data).hexdigest() != want_sha.lower():
                raise Damaged("a piece arrived damaged")
            _, pp = self._paths(uid)
            with open(pp, "r+b") as f:
                f.seek(offset)
                f.write(data)
            h = self.hashers.get(uid)
            if offset == 0:
                h = (hashlib.sha256(), 0)
            if h and h[1] == offset:
                h[0].update(data)
                self.hashers[uid] = (h[0], offset + len(data))
            else:
                self.hashers.pop(uid, None)
            m["received"] = offset + len(data)
            self.save(m)
            return m["received"]

    def finish(self, uid, dev):
        with self.lock:
            m = self.load(uid, dev)
            mp, pp = self._paths(uid)
            if m["received"] != m["size"] or os.path.getsize(pp) != m["size"]:
                raise PathError("The upload isn't complete yet")
            with open(pp, "rb+") as f:
                os.fsync(f.fileno())
            h = self.hashers.pop(uid, None)
            sha = h[0].hexdigest() if h and h[1] == m["size"] else sha256_file(pp)
            item_id, slot = LANDING.new_slot(m["name"])
            os.replace(pp, slot)
            os.remove(mp)
            return item_id, sha, m

    def cancel(self, uid, dev):
        with self.lock:
            self.load(uid, dev)
            storage.release(uid)
            for p in self._paths(uid):
                try:
                    os.remove(p)
                except OSError:
                    pass
            self.hashers.pop(uid, None)


class HubIndex:
    """Which files exist on which device (path, size, date), refreshed in the
    background. Files with the same size are then compared by fingerprint
    (SHA-256), so a badge or a duplicate warning means *the same content*,
    not just the same name."""

    def __init__(self):
        self.lock = threading.Lock()
        self.devs = {}        # "hub" or link id -> {"t": time, "by_size": {size: [(share, rel, mtime)]}}
        self.dirty = {"hub"}
        self.remote_sha = {}  # (link id, share, rel, size, mtime) -> sha256
        self.work = queue.Queue()
        self.queued = set()
        threading.Thread(target=self._refresher, name="stargate-index", daemon=True).start()
        for i in range(2):
            threading.Thread(target=self._hasher, name=f"stargate-hash-{i}", daemon=True).start()

    def mark_dirty(self, dev):
        self.dirty.add(dev)

    def _walk_hub(self):
        by_size, entries, n = {}, [], 0
        for share, root in CFG["_shares"].items():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not hidden_name(d)]
                rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
                rel_dir = "" if rel_dir == "." else rel_dir
                for d in dirnames:
                    try:
                        mt = int(os.stat(os.path.join(dirpath, d)).st_mtime)
                    except OSError:
                        mt = 0
                    entries.append((share, f"{rel_dir}/{d}" if rel_dir else d, True, 0, mt))
                for f in filenames:
                    if hidden_name(f):
                        continue
                    try:
                        st = os.stat(os.path.join(dirpath, f))
                    except OSError:
                        continue
                    rel = f"{rel_dir}/{f}" if rel_dir else f
                    entries.append((share, rel, False, st.st_size, int(st.st_mtime)))
                    if st.st_size:
                        by_size.setdefault(st.st_size, []).append((share, rel, int(st.st_mtime)))
                    n += 1
                if n > 300_000:
                    return by_size, entries
        return by_size, entries

    def refresh(self, dev):
        if dev == "hub":
            by_size, entries = self._walk_hub()
        else:
            r = LINKS.call_json(dev, "index", {}, wait=180)
            by_size, entries, folders = {}, [], set()
            for share, rel, size, mtime in r.get("files", []):
                if size:
                    by_size.setdefault(size, []).append((share, rel, mtime))
                entries.append((share, rel, False, size, mtime))
                parts = rel.split("/")[:-1]
                for k in range(1, len(parts) + 1):
                    folders.add((share, "/".join(parts[:k])))
            entries += [(sh, f, True, 0, 0) for sh, f in folders]
        with self.lock:
            self.devs[dev] = {"t": time.time(), "by_size": by_size}
        self.dirty.discard(dev)
        if SEARCH:
            try:
                SEARCH.sync(dev, self.dev_name(dev), entries)
            except Exception as e:  # the index is a convenience; never let it stop the hub
                print(f"  ! Search index: {e}")

    def _refresher(self):
        while True:
            for dev in ["hub"] + [l["id"] for l in LINKS.summary() if l["online"]]:
                d = self.devs.get(dev)
                if d is None or dev in self.dirty or time.time() - d["t"] > 600:
                    try:
                        self.refresh(dev)
                    except Exception:
                        pass
            time.sleep(4)

    def online(self):
        return ["hub"] + [l["id"] for l in LINKS.summary() if l["online"]]

    def fresh(self, dev):
        """Bring a device's list up to date now if files there just changed."""
        if dev in self.dirty or dev not in self.devs:
            try:
                self.refresh(dev)
            except Exception:
                pass

    def candidates(self, dev, size):
        d = self.devs.get(dev)
        return list(d["by_size"].get(size, [])) if d else []

    def known(self, dev, share, rel, size, mtime):
        if dev == "hub":
            try:
                return get_hashes().known(resolve(share, rel))
            except (PathError, OSError):
                return None
        return self.remote_sha.get((dev, share, rel, size, mtime))

    def now(self, dev, share, rel, size=None, mtime=None):
        """The fingerprint, computing it if needed (can take a while for big files)."""
        if dev == "hub":
            return get_hashes().get(resolve(share, rel))
        k = (dev, share, rel, size, mtime)
        if k in self.remote_sha:
            return self.remote_sha[k]
        sha = LINKS.call_json(dev, "hash", {"share": share, "path": rel}, wait=900)["sha256"]
        if size is not None:
            self.remote_sha[k] = sha
        return sha

    def want(self, dev, share, rel, size, mtime):
        k = (dev, share, rel, size, mtime)
        with self.lock:
            if k in self.queued:
                return
            self.queued.add(k)
        self.work.put(k)

    def _hasher(self):
        while True:
            k = self.work.get()
            try:
                self.now(*k)
            except Exception:
                pass
            finally:
                with self.lock:
                    self.queued.discard(k)

    def dev_name(self, dev):
        if dev == "hub":
            return CFG["name"]
        return LINKS.name_of(dev)

    def presence(self, dev, entries):
        """entries: [(id, share, rel, size, mtime)] in one folder on `dev`.
        Returns ({id: [where else it is]}, number still being checked)."""
        if LINKS.is_cloud(dev):
            return {}, 0  # Drive files would have to be downloaded to compare them
        others = [d for d in self.online() if d != dev and not LINKS.is_cloud(d)]
        out, pending = {}, 0
        for eid, share, rel, size, mtime in entries:
            if not size:
                continue
            mine = None
            for odev in others:
                for cs, cr, cm in self.candidates(odev, size)[:6]:
                    if mine is None:
                        mine = self.known(dev, share, rel, size, mtime) or False
                        if not mine:
                            self.want(dev, share, rel, size, mtime)
                    theirs = self.known(odev, cs, cr, size, cm)
                    if not theirs:
                        self.want(odev, cs, cr, size, cm)
                    if not mine or not theirs:
                        pending += 1
                        continue
                    if mine == theirs:
                        out.setdefault(eid, []).append({"dev": odev, "device": self.dev_name(odev),
                                                        "share": cs if odev == "hub" else f"@link:{odev}:{cs}",
                                                        "path": cr})
                        break
        return out, pending


COPIES_HASH = 3000  # fingerprints asked for per look at the copies card, so it settles over a few looks


def copies_report():
    """Storage's "Only one copy": for each shared folder, how much of it has
    no copy anywhere else. A copy counts when an identical file (same size,
    then the same SHA-256) is on another computer, or on another disk of the
    same one; a copy in the same folder, or on the same disk, doesn't. Files
    with a same-size file elsewhere whose fingerprints aren't known yet are
    "still checking", and their fingerprints are asked for in the background."""
    disk = {}
    for share, root in CFG["_shares"].items():
        try:
            disk[share] = os.stat(root).st_dev
        except OSError:
            disk[share] = None
    online = INDEX.online()
    for d in online:
        if not LINKS.is_cloud(d):
            INDEX.fresh(d)
    # A computer that's off still counts with its last known list of files.
    devs = [d for d in dict.fromkeys(online + list(INDEX.devs)) if not LINKS.is_cloud(d)]

    def place(dev, share):
        return (dev, disk.get(share)) if dev == "hub" else (dev, None)
    by_size = {}
    for d in devs:
        info = INDEX.devs.get(d)
        if not info:
            continue
        for size, items in info["by_size"].items():
            by_size.setdefault(size, []).extend((d, sh, rel, mt) for sh, rel, mt in items)
    folders, asked = {}, 0
    for size, items in by_size.items():
        for d, sh, rel, mt in items:
            full_share = sh if d == "hub" else f"@link:{d}:{sh}"
            if full_share == PC_SHARE or not can_see(full_share, rel):
                continue
            f = folders.setdefault((d, sh), {"files": 0, "bytes": 0, "single_files": 0, "single_bytes": 0,
                                             "copied_bytes": 0, "checking_bytes": 0})
            f["files"] += 1
            f["bytes"] += size
            here = place(d, sh)
            others = [o for o in items if place(o[0], o[1]) != here]
            if not others:
                f["single_files"] += 1
                f["single_bytes"] += size
                continue
            mine = INDEX.known(d, sh, rel, size, mt)
            theirs = [INDEX.known(od, osh, orel, size, omt) for od, osh, orel, omt in others[:6]]
            if mine and mine in theirs:
                f["copied_bytes"] += size
            elif mine and all(theirs) and len(others) <= 6:
                f["single_files"] += 1
                f["single_bytes"] += size
            else:
                f["checking_bytes"] += size
                if asked < COPIES_HASH:
                    if not mine:
                        INDEX.want(d, sh, rel, size, mt)
                        asked += 1
                    for (od, osh, orel, omt), t in zip(others[:6], theirs):
                        if not t and asked < COPIES_HASH:
                            INDEX.want(od, osh, orel, size, omt)
                            asked += 1
    out = []
    for (d, sh), f in folders.items():
        full_share = sh if d == "hub" else f"@link:{d}:{sh}"
        out.append({"dev": d, "device": INDEX.dev_name(d), "share": full_share, "name": sh, **f})
    out.sort(key=lambda x: (-x["single_bytes"], x["device"], x["name"]))
    offline = [l["name"] for l in LINKS.summary(include_cloud=False) if not l["online"] and l["id"] not in INDEX.devs]
    return {"folders": out, "checking": sum(x["checking_bytes"] for x in out) > 0, "offline": offline,
            "indexing": [INDEX.dev_name(d) for d in devs if d not in INDEX.devs]}


def dev_of(share):
    ls = link_share(share)
    return ls[0] if ls else "hub"


def search_reader():
    """In the background, read the words inside documents and the date each
    photo was taken, so searches can find them. Linked computers send a
    photo's date always, and a document's text only when the hub's
    "index_linked_contents" setting is on."""
    while True:
        try:
            devs = ["hub"] + [l["id"] for l in LINKS.summary() if l["online"]]
            rows = SEARCH.todo(devs, 40)
            if not rows:
                time.sleep(20)
                continue
            for fid, dev, share, path, size, mtime in rows:
                try:
                    if dev == "hub":
                        r = stargate_search.extract(resolve(share, path), Image if HAVE_PIL else None)
                        if not CFG.get("index_contents"):
                            r["text"] = ""  # content search is off: only names and photo dates
                    else:
                        r = LINKS.call_json(dev, "extract", {"share": share, "path": path,
                                                             "text": bool(CFG.get("index_contents") and CFG.get("index_linked_contents")),
                                                             "gps": places_on()}, wait=60)
                except (PathError, OSError, LinkError, ValueError):
                    r = {"text": "", "taken": None}
                gps, place = None, None
                if places_on() and isinstance(r.get("gps"), (list, tuple)) and len(r["gps"]) == 2:
                    try:
                        gps = (float(r["gps"][0]), float(r["gps"][1]))
                        place = stargate_places.PLACES.name_of(*gps)
                    except (TypeError, ValueError):
                        gps = None
                SEARCH.set_extracted(fid, (r.get("text") or "")[:stargate_search.MAX_TEXT_CHARS], r.get("taken"), gps, place)
                time.sleep(0.01)
        except Exception as e:
            print(f"  ! Search reader: {e}")
            time.sleep(30)


def list_names(share, rel):
    """{name: (size, is_dir)} in a folder on any device. A drop-only Inbox
    never says what's in it, so as far as the hub knows it's empty."""
    if is_deposit(share):
        return {}
    if share == PC_SHARE and resolve_pc(rel) is None:
        return {d: (0, True) for d in stargate_local.windows_drives()}
    ls = link_share(share)
    if ls:
        r = LINKS.call_json(ls[0], "list", {"share": ls[1], "path": rel})
        return {e["name"]: (e.get("size", 0), bool(e.get("dir"))) for e in r.get("entries", [])}
    out = {}
    full = resolve(share, rel)
    if os.path.isdir(full):
        with os.scandir(full) as it:
            for e in it:
                if not hidden_name(e.name):
                    try:
                        out[e.name] = (0 if e.is_dir() else e.stat().st_size, e.is_dir())
                    except OSError:
                        pass
    return out


def is_writable(share):
    ls = link_share(share)
    if not ls:
        return share not in (CFG.get("_readonly") or ())
    return ls[1] in LINKS.writable.get(ls[0], set())


class ReadOnlyFolder(PermissionError):
    pass


class CloudConfirm(PathError):
    """Files are about to go to Google for the first time in this folder:
    the page asks first (once per folder), then says so with /api/cloud/ack."""


def cloud_guard(share):
    ls = link_share(share)
    if ls and CLOUD and LINKS.is_cloud(ls[0]) and not CLOUD.acked(ls[0], ls[1]):
        raise CloudConfirm(f"This sends files to Google ({LINKS.name_of(ls[0])} › {ls[1]}). Confirm it once for this folder.")


def need_write(share):
    """Refuse changes to a read-only folder (only away mode has those on
    this computer: the laptop's folders the hub may only read)."""
    if not is_writable(share):
        raise ReadOnlyFolder("That folder is read only. You can view and copy files from it.")
    if getattr(_REQ, "in_request", False):
        ws = getattr(_REQ, "write_shares", None)
        if ws is None:
            ws = _REQ.write_shares = set()
        ws.add(share)  # resolve() then asks for this device's write access, folder by folder


def share_label(share, rel=""):
    ls = link_share(share)
    if ls:
        base = f"{INDEX.dev_name(ls[0]) if INDEX else 'Computer'} › {ls[1]}"
    elif share.startswith("@inbox:"):
        d = STATE.devices().get(share[7:])
        base = "Inbox of " + (d["name"] if d else "a device")
    else:
        base = share
    return base + (" › " + rel.replace("/", " › ") if rel else "")


# --------------------------------------------------------------- the transfer queue

def job_plan(job):
    """Expand a job's items (files and folders) into single files."""
    files, dirs = [], []
    policies = job.get("policies") or {}
    default = job.get("policy") or "keep_both"
    dshare, dpath = job["dest"]["share"], job["dest"].get("path", "")
    if is_deposit(dshare):
        # A drop-only Inbox: single files, copied (the original stays until you
        # know it arrived), never compared with what's there (it never says).
        if job.get("kind") == "move":
            raise PathError("Files can only be copied into this Inbox, not moved")
        out = []
        for item in job["items"]:
            ls = link_share(item["share"])
            if (item.get("dir") if ls else os.path.isdir(resolve(item["share"], item["path"]))):
                raise PathError("This Inbox takes files, not folders")
            out.append({"src": item["share"], "rel": item["path"], "dshare": dshare, "dpath": "",
                        "size": item.get("size") if ls else os.path.getsize(resolve(item["share"], item["path"])),
                        "name": item["path"].rsplit("/", 1)[-1], "policy": "keep_both", "new_name": None})
        return out, []
    existing = list_names(dshare, dpath)
    for item in job["items"]:
        share, rel = item["share"], item["path"]
        name = rel.rsplit("/", 1)[-1]
        pol = policies.get(name) or {}
        policy, new_name = pol.get("policy") or default, pol.get("new_name")
        ls = link_share(share)
        is_dir = item.get("dir") if ls else os.path.isdir(resolve(share, rel))
        if not is_dir:
            size = item.get("size") if ls else os.path.getsize(resolve(share, rel))
            sub = str(item.get("sub") or "").strip("/")
            fdest = "/".join(p for p in (dpath, sub) if p)
            if sub:  # offload keeps the folders the files were in
                acc = dpath
                for part in sub.split("/"):
                    if not any(d["dpath"] == acc and d["name"] == part for d in dirs):
                        dirs.append({"dshare": dshare, "dpath": acc, "name": part})
                    acc = "/".join(p for p in (acc, part) if p)
            files.append({"src": share, "rel": rel, "size": size, "dshare": dshare, "dpath": fdest,
                          "name": name, "policy": policy, "new_name": new_name})
            continue
        top = name
        if name in existing:
            if policy == "skip":
                job["results"]["skipped"] = job["results"].get("skipped", 0) + 1
                continue
            if policy == "keep_both":
                top = os.path.basename(resolve_name_unique(existing, name))
            elif policy == "rename" and new_name:
                top = safe_filename(new_name)
        elif policy == "rename" and new_name:
            top = safe_filename(new_name)
        inner = "replace" if policy == "replace" else "keep_both"
        base_dest = "/".join(p for p in (dpath, top) if p)
        dirs.append({"dshare": dshare, "dpath": dpath, "name": top, "src": share, "rel": rel})
        for sub_rel, size, is_sub_dir in walk_any(share, rel):
            parent = sub_rel.rsplit("/", 1)[0] if "/" in sub_rel else ""
            d_parent = "/".join(p for p in (base_dest, parent) if p)
            leaf = sub_rel.rsplit("/", 1)[-1]
            if is_sub_dir:
                dirs.append({"dshare": dshare, "dpath": d_parent, "name": leaf})
            else:
                files.append({"src": share, "rel": f"{rel}/{sub_rel}", "size": size, "dshare": dshare,
                              "dpath": d_parent, "name": leaf, "policy": inner, "new_name": None})
    return files, dirs


def resolve_name_unique(existing, name):
    base, ext = os.path.splitext(name)
    i = 2
    while f"{base} ({i}){ext}" in existing:
        i += 1
    return f"{base} ({i}){ext}"


def walk_any(share, rel):
    """(path below rel, size, is_dir) for everything inside a folder on any device."""
    ls = link_share(share)
    if not ls:
        root = resolve(share, rel)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not hidden_name(d)]
            sub = os.path.relpath(dirpath, root).replace(os.sep, "/")
            sub = "" if sub == "." else sub
            for d in dirnames:
                yield (f"{sub}/{d}" if sub else d), 0, True
            for f in filenames:
                if not hidden_name(f):
                    try:
                        size = os.path.getsize(os.path.join(dirpath, f))
                    except OSError:
                        continue
                    yield (f"{sub}/{f}" if sub else f), size, False
        return
    stack = [""]
    while stack:
        sub = stack.pop()
        r = LINKS.call_json(ls[0], "list", {"share": ls[1], "path": "/".join(p for p in (rel, sub) if p)})
        for e in r.get("entries", []):
            p = f"{sub}/{e['name']}" if sub else e["name"]
            yield p, e.get("size", 0), bool(e.get("dir"))
            if e.get("dir"):
                stack.append(p)


def make_dir(share, path, name):
    ls = link_share(share)
    if ls:
        LINKS.call_json(ls[0], "mkdir", {"share": ls[1], "path": path, "name": name})
    else:
        os.makedirs(os.path.join(resolve(share, path), safe_filename(name)), exist_ok=True)


def run_job(job, ctl):
    files, dirs = job_plan(job)
    done = set(job.get("done") or [])
    job["files_total"] = len(files)
    job["bytes_total"] = sum(f["size"] or 0 for f in files)
    job["bytes_done"] = sum(f["size"] or 0 for f in files if f["src"] + "|" + f["rel"] in done)
    job["files_done"] = len([f for f in files if f["src"] + "|" + f["rel"] in done])
    # Refuse the whole job up front if it can't fit (a move on the same
    # computer frees as much as it takes, so only its folder limits count).
    left = job["bytes_total"] - job["bytes_done"]
    local_move = job["kind"] == "move" and all(dev_of(i["share"]) == dev_of(job["dest"]["share"]) for i in job["items"])
    if left and not local_move:
        space_check(job["dest"]["share"], job["dest"].get("path", ""), left)
    for d in dirs:
        ctl.check()
        make_dir(d["dshare"], d["dpath"], d["name"])
    listing = {}
    for f in files:
        key = f["src"] + "|" + f["rel"]
        if key in done:
            continue
        ctl.check()
        job["current"] = f["name"]
        try:
            folder_key = (f["dshare"], f["dpath"])
            if folder_key not in listing:
                listing[folder_key] = list_names(*folder_key)
            outcome = job_file(job, ctl, f, listing[folder_key])
            listing[folder_key][f["name"]] = (f["size"], False)
        except Cancelled:
            raise
        except Exception as e:
            ctl.error(f["name"], getattr(e, "strerror", None) or str(e) or type(e).__name__)
            continue
        job.setdefault("done", []).append(key)
        ctl.file_done(outcome)
    if job["kind"] == "move" and not job["errors"]:
        for item in job["items"]:  # remove the folders that are now empty
            ls = link_share(item["share"])
            try:
                if ls and item.get("dir"):
                    LINKS.call_json(ls[0], "trash", {"share": ls[1], "path": item["path"]})
                elif not ls:
                    root = resolve(item["share"], item["path"])
                    if os.path.isdir(root):
                        for dirpath, _, _ in sorted(os.walk(root), key=lambda w: -len(w[0])):
                            try:
                                os.rmdir(dirpath)
                            except OSError:
                                pass
            except Exception:
                pass
    for dev in {dev_of(job["dest"]["share"])} | {dev_of(i["share"]) for i in job["items"]}:
        INDEX.mark_dirty(dev)


def fingerprinted(job, f):
    """File `f` of this job had its copy checked against the original's
    SHA-256 (or never left its drive). Kept by file, so a file copied again
    on a retry or resume counts once. The Transfers page shows the job's
    green check only when every file it placed counts."""
    ids = job.setdefault("fp_ids", [])
    key = f["src"] + "|" + f["rel"]
    if key not in ids:
        ids.append(key)
    job["fp"] = len(ids)


def job_verified(j):
    """All or nothing: done, no problems, nothing held back, and every file
    that was placed matched its original's fingerprint."""
    r = j.get("results") or {}
    placed = (j.get("files_done") or 0) - (r.get("skipped") or 0)
    return bool(j.get("status") == "done" and not j.get("errors") and placed > 0 and not r.get("blocked")
                and not r.get("held") and (j.get("fp") or 0) >= placed)


def job_file(job, ctl, f, existing):
    """Copy or move one file. Returns what happened: placed, replaced,
    kept_both, renamed, identical (already there), skipped, blocked or held."""
    src_link, dst_link = link_share(f["src"]), link_share(f["dshare"])
    move = job["kind"] == "move"
    size = f["size"] or 0
    have = existing.get(f["name"])
    src_dev, dst_dev = dev_of(f["src"]), dev_of(f["dshare"])
    if have and f["policy"] == "skip" and f["policy"] != "rename":
        ctl.add_bytes(size)
        return "skipped"
    # Same content already at the destination? Then there's nothing to send.
    if have and not have[1] and have[0] == size and size:
        src_sha = INDEX.now(src_dev, src_link[1] if src_link else f["src"], f["rel"])
        dst_rel = "/".join(p for p in (f["dpath"], f["name"]) if p)
        if src_sha and src_sha == INDEX.now(dst_dev, dst_link[1] if dst_link else f["dshare"], dst_rel):
            ctl.add_bytes(size)
            if move:
                remove_source(f, job)
            fingerprinted(job, f)  # the same fingerprint is already there
            return "identical"
    dest = {"share": f["dshare"], "path": f["dpath"], "policy": f["policy"], "new_name": f["new_name"]}
    fs_check(f["dshare"], size)  # e.g. a FAT32 drive can't hold a 5 GB video
    # A file coming off an external drive into the hub's folders is a
    # transfer to a computer, so it takes the landing zone path below.
    from_drive = bool(drive_of_share(f["src"])) and not drive_of_share(f["dshare"])
    if not src_link and not dst_link and not from_drive:
        src = resolve(f["src"], f["rel"])
        folder = resolve(f["dshare"], f["dpath"])
        os.makedirs(folder, exist_ok=True)
        st = os.stat(src)
        same_drive = st.st_dev == os.stat(folder).st_dev
        space_check(f["dshare"], f["dpath"], size, src=(f["src"], f["rel"]) if move else None,
                    disk_check=not (move and same_drive))
        tmp = temp_name(folder, f["name"])
        if move and same_drive:
            os.rename(src, tmp)  # same drive: a move is just a rename
            try:
                _, outcome = place_file(tmp, folder, f["name"], f["policy"], f["new_name"] and safe_filename(f["new_name"]),
                                        trash=replace_fn(job.get("by")))
            except BaseException:
                os.rename(tmp, src)
                raise
            ctl.add_bytes(size)
            storage.SIZES.wrote(folder, size)
            storage.SIZES.wrote(os.path.dirname(src), -size)
            freed(job, f, size)
            fingerprinted(job, f)  # renamed in place: not a byte was copied
            return outcome
        try:
            with open(src, "rb") as fh:
                sha = copy_stream(fh.read, tmp, st.st_size, progress=ctl.add_bytes, cancel=ctl.stopped)
            checked = CFG.get("verify_copies", True)
            if checked and sha256_file(tmp) != sha:  # read the copy back from disk
                raise Damaged("the copy on disk doesn't match the original")
            _, outcome = place_file(tmp, folder, f["name"], f["policy"], f["new_name"] and safe_filename(f["new_name"]),
                                    sha=sha, mtime=st.st_mtime, trash=replace_fn(job.get("by")), hashes=get_hashes())
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        storage.SIZES.wrote(folder, size)
        if move:
            remove_source(f, job)
        if checked:
            fingerprinted(job, f)
        return outcome
    # Between computers: through the landing zone (virus check), with the
    # fingerprint checked on arrival and again at the destination.
    if size + storage.min_free(CFG) > shutil.disk_usage(LANDING.dir).free:
        raise NoSpace(f"Not enough space in the landing zone on {CFG['name']} for {f['name']} ({storage.fmt(size)}).")
    space_check(f["dshare"], f["dpath"], size)
    name = safe_filename(f["name"])
    item_id, slot = LANDING.new_slot(name)
    mtime = None
    try:
        if src_link:
            want = INDEX.now(src_dev, src_link[1], f["rel"], size)
            p = LINKS.call(src_link[0], "file", {"share": src_link[1], "path": f["rel"]}, wait=120)
            try:
                if p.meta.get("status") != 200:
                    raise PathError("The other computer couldn't send it")
                sha = copy_stream(p.rfile.read, slot, p.length, expect_sha=want, progress=ctl.add_bytes, cancel=ctl.stopped)
                p.consumed = True
            finally:
                p.done.set()
        else:
            src = resolve(f["src"], f["rel"])
            mtime = os.path.getmtime(src)
            with open(src, "rb") as fh:
                sha = copy_stream(fh.read, slot, os.path.getsize(src), progress=ctl.add_bytes, cancel=ctl.stopped)
    except BaseException:
        shutil.rmtree(os.path.dirname(slot), ignore_errors=True)
        raise
    job["current"] = f"Virus check: {f['name']}"
    LANDING.submit(item_id, name, dest, mtime=mtime, from_dev=job.get("by"), sha256=sha, kind="move" if move else "copy")
    r = LANDING.wait(item_id, 6 * 3600)
    st = r.get("status")
    if st != "delivered":
        return "blocked" if st == "blocked" else "held"
    if not (dst_link and LINKS.is_cloud(dst_link[0])):
        # Checked against `sha` on the way out of the landing zone, and by the
        # linked computer as it saved it. (Google Drive gives nothing to check.)
        fingerprinted(job, f)
    if move:
        remove_source(f, job)
    return r.get("outcome") or "placed"


def originals_mode(job, src_share):
    """What happens to the original after a verified move: "trash" (the
    computer's Recycle Bin, the default) or "delete" (straight away). Set per
    device in Storage, and per offload rule."""
    mode = (job or {}).get("originals") or "default"
    if mode not in ("trash", "delete"):
        mode = (CFG.get("originals") or {}).get(dev_of(src_share), "trash")
    return mode if mode in ("trash", "delete") else "trash"


def freed(job, f, size):
    if job is not None and size:
        fr = job.setdefault("freed", {})
        dev = dev_of(f["src"])
        fr[dev] = fr.get(dev, 0) + size


def remove_source(f, job=None):
    """Remove the original of a file that was moved and checked at its new place."""
    mode = originals_mode(job, f["src"])
    ls = link_share(f["src"])
    size = f.get("size") or 0
    if ls:
        try:
            LINKS.call_json(ls[0], "delete" if mode == "delete" else "trash", {"share": ls[1], "path": f["rel"]})
        except LinkError as e:
            if mode != "delete" or "Not allowed" not in str(e):
                raise
            LINKS.call_json(ls[0], "trash", {"share": ls[1], "path": f["rel"]})  # an older Stargate there
            mode = "trash"
        if mode == "trash" and job is not None:
            job["to_trash"] = True
    else:
        full = resolve(f["src"], f["rel"])
        size = size or os.path.getsize(full)
        t = trash_fn()
        if mode == "trash" and t:
            t(full)
            if job is not None:
                job["to_trash"] = True  # the Recycle Bin still holds it: space comes back when it's emptied
        else:
            os.remove(full)
        storage.SIZES.wrote(os.path.dirname(full), -size)
    freed(job, f, size)


# --------------------------------------------------------------- switching the hub

# "Make this computer the hub" (in Stargate Connect on a linked computer):
#  1. The laptop asks the hub; the hub makes a 6-digit code (5 minutes).
#  2. The laptop shows the code; on the hub's page you type it in and approve.
#  3. The laptop fetches everything over the encrypted link it already has
#     (pinned to the hub's certificate): the certificate authority, PIN and
#     paired devices, linked computers, rules, queued transfers, settings.
#  4. The old hub becomes a linked computer of the new one, deletes its copy
#     of the CA key and its devices, and for 7 days its old address points
#     phones (signed in already) and other linked computers to the new hub.
HANDOVER = {}
HANDOVER_TTL = 300
MOVED_DAYS = 7
HUB_PREFS = ("allow_delete", "strip_metadata", "require_scan", "verify_copies", "index_linked_contents",
             "away_copy_back", "min_free_mb", "peers", "lan_only", "network_drive", "allow_vpn",
             "client_certs", "client_certs_since", "drive_client_cert", "index_contents")


def handover_public():
    h = HANDOVER.get("cur")
    if not h or h["exp"] < time.time() or h.get("declined") or h.get("approved"):
        return None
    return {"name": h["name"], "url": h["url"], "exp": int(h["exp"]),
            "cloud": len(CLOUD.accounts) if CLOUD else 0}


def handover_blocker():
    if CFG.get("_away"):
        return "Away mode can't hand over the hub"
    if any(j["status"] == "running" for j in JOBS.list()):
        return "A transfer is running. Let it finish (or pause it), then try again."
    busy = [it for it in LANDING.items() if it["status"] in ("waiting", "scanning")]
    if busy:
        return "Files are being virus-checked in the landing zone. Try again in a minute."
    return None


def handover_start(lid, url):
    link = LINKS.links().get(lid)
    if not link:
        raise PathError("Unknown computer")
    if not url.startswith("https://") or not stargate_link_private(url):
        raise PathError("The new hub's address must be https:// on your home network")
    problem = handover_blocker()
    if problem:
        raise PathError(problem)
    if not HAVE_CRYPTO or not os.path.exists(CA_KEY):
        raise PathError("This hub has no certificate authority to hand over")
    code = "".join(secrets.choice("0123456789") for _ in range(6))
    HANDOVER["cur"] = {"lid": lid, "name": link["name"], "url": url.rstrip("/"), "code": code,
                       "exp": time.time() + HANDOVER_TTL, "approved": False}
    print(f"\n  {link['name']} wants to become the hub. Code: {code[:3]} {code[3:]}")
    print("  Approve it on the hub's page (Overview), typing the code shown on that computer.\n")
    return {"code": code, "exp": int(HANDOVER["cur"]["exp"]), "hub": CFG["name"]}


def stargate_link_private(url):
    import stargate_link
    return stargate_link._is_private_host(url)


def _translate_share(share, new_lid, old_lid):
    """A folder name as the new hub sees it: this hub's folders become the
    old hub's (now linked) folders; the new hub's own linked folders become local."""
    ls = link_share(share)
    if ls:
        return ls[1] if ls[0] == new_lid else share
    if share.startswith("@inbox:"):
        return share
    return f"@link:{old_lid}:{share}"


def handover_bundle(h, link):
    """Everything the new hub needs, sent once over the encrypted link."""
    new_lid, old_lid = h["lid"], str(link.get("id") or "")
    if not re.fullmatch(r"[0-9a-f]{8}", old_lid) or len(str(link.get("token") or "")) < 30:
        raise PathError("Bad link for the old hub")
    with open(CA_CERT, encoding="utf-8") as f:
        ca_pem = f.read()
    with open(CA_KEY, encoding="utf-8") as f:
        ca_key = f.read()
    STATE.reload(force=True)
    st = json.loads(json.dumps(STATE.data))
    st["links"] = {k: v for k, v in (st.get("links") or {}).items() if k != new_lid}
    st["pairing"] = {}
    # One-time "moved" tokens: a phone that opens the old address is sent on
    # to the new hub and signed in there as the same device.
    moved = {}
    for dev_id in st.get("devices", {}):
        tok = secrets.token_urlsafe(24)
        moved[dev_id] = tok
        st.setdefault("moved", {})[sha(tok)] = {"dev": dev_id, "exp": time.time() + MOVED_DAYS * 86400}
    h["moved_tokens"] = moved
    tr = lambda sh: _translate_share(sh, new_lid, old_lid)  # noqa: E731
    # Google Drive sign-ins stay behind (and are removed): jobs and rules that use them don't move
    on_cloud = lambda sh: bool(link_share(sh)) and LINKS.is_cloud(link_share(sh)[0])  # noqa: E731
    jobs = []
    for j in JOBS.list():
        if any(on_cloud(it["share"]) for it in j.get("items") or []) or on_cloud(j["dest"]["share"]):
            continue
        if j["status"] in ("queued", "scheduled", "paused"):
            j = json.loads(json.dumps(j))
            for it in j.get("items") or []:
                it["share"] = tr(it["share"])
            j["dest"]["share"] = tr(j["dest"]["share"])
            j["note"] = f"Moved over from {CFG['name']} when the hub switched"
            jobs.append(j)
    rules = []
    for r in offload_rules():
        if on_cloud(r["src"]) or on_cloud(r["dest"]):
            continue
        r = dict(r)
        r["src"], r["dest"] = tr(r["src"]), tr(r["dest"])
        rules.append(r)
    originals = {}
    for dev, mode in (CFG.get("originals") or {}).items():
        originals["hub" if dev == new_lid else old_lid if dev == "hub" else dev] = mode
    prefs = {k: CFG[k] for k in HUB_PREFS if k in CFG}
    old_hub = {"id": old_lid, "name": CFG["name"], "token_hash": sha(str(link["token"]))}
    if stargate_mtls:
        # This computer becomes a linked computer: it makes its own link
        # certificate now, while it still holds the CA key.
        key_pem, csr = stargate_mtls.make_csr()
        cert = stargate_mtls.sign_csr(CA_CERT, CA_KEY, csr, "link", CFG["name"], stargate_mtls.LINK_DAYS)
        old_hub["certs"] = [stargate_mtls.record(cert)]
        h["link_cert"] = (stargate_mtls.pem(cert), key_pem)
    return {"ca_pem": ca_pem, "ca_key": ca_key, "state": st, "jobs": jobs, "offload_rules": rules,
            "originals": originals, "prefs": prefs, "old_hub": old_hub, "hub_name": CFG["name"]}


def handover_finish_old(h, link):
    """After the bundle has gone: this computer becomes a linked computer."""
    time.sleep(1.5)
    new_url = h["url"]
    if CLOUD:
        CLOUD.forget_everything()  # Google Drive sign-ins don't move with the hub
    # tell the other linked computers where the hub is now
    for l in LINKS.summary(include_cloud=False):
        if l["id"] != h["lid"] and l["online"]:
            try:
                LINKS.call_json(l["id"], "rehome", {"url": new_url}, wait=10)
            except Exception:
                pass
    ca_copy = os.path.join(SECRETS_DIR, "hub-ca.pem")
    shutil.copyfile(CA_CERT, ca_copy)
    if h.get("link_cert"):
        write_link_cert(*h["link_cert"])
    write_json(LINK_PATH, {"hub": new_url, "id": str(link["id"]), "token": str(link["token"]), "ca_file": "hub-ca.pem",
                           "hub_name": h["name"]}, private=True)
    # what the old address keeps doing for a week (see run_moved)
    devices = {d: {"token_hash": rec["token_hash"], "move": h.get("moved_tokens", {}).get(d)}
               for d, rec in (STATE.data.get("devices") or {}).items()}
    write_json(os.path.join(SECRETS_DIR, "moved.json"), {"url": new_url, "name": h["name"], "until": time.time() + MOVED_DAYS * 86400,
                                                          "devices": devices, "port": CFG["_port"]}, private=True)
    for p in (CA_KEY, STATE_PATH, os.path.join(SECRETS_DIR, "jobs.json")):
        try:
            os.remove(p)
        except OSError:
            pass
    CFG["mode"], CFG["role"] = "linked", "member"
    CFG["writable"] = sorted(set(CFG.get("writable") or []) | set(CFG["_shares"]))  # as before: read-write
    CFG["offload_rules"] = []
    save_cfg()
    print(f"\n  {h['name']} is now the hub ({new_url}). This computer is now one of its linked computers.")
    if os.environ.get("STARGATE_APP_MANAGED"):
        # The Stargate app started this hub: it notices the new role and
        # shares this computer's folders itself.
        print("  The Stargate app takes over from here.", flush=True)
        os._exit(0)
    print("  Restarting as a linked computer...\n", flush=True)
    time.sleep(1)
    os.execv(sys.executable, [sys.executable] + sys.argv)


def become_hub(agent, link, on_code, wait_ok, url=None):
    """On a linked computer (Stargate Connect): take over as the hub.
    on_code(code, expiry) shows the code; wait_ok() returns False to cancel.
    Raises OSError with a message to show if it doesn't happen."""
    if not HAVE_CRYPTO:
        raise OSError(0, "This computer needs the 'cryptography' package to be the hub (pip install -r requirements.txt)")
    port = int(CFG.get("port", 8765))
    ips = lan_ips()
    if not ips:
        raise OSError(0, "This computer isn't on a home network right now")
    url = url or f"https://{ips[0]}:{port}"
    r = agent.post_json("/link/handover/start", {"url": url})
    on_code(r["code"], r["exp"])
    while True:
        if not wait_ok():
            try:
                agent.post_json("/link/handover/cancel", {})
            except OSError:
                pass
            raise OSError(0, "Cancelled")
        st = agent.post_json("/link/handover/status", {})
        if st.get("declined"):
            raise OSError(0, "The switch was declined on the hub")
        if st.get("approved"):
            break
        if st.get("exp", 0) < time.time():
            raise OSError(0, "The code expired. Start again.")
        time.sleep(1.5)
    old = {"id": secrets.token_hex(4), "token": secrets.token_urlsafe(32)}
    bundle = agent.post_json("/link/handover/bundle", {"link": old}, timeout=120)
    agent.shutdown()
    handover_install(bundle, link["id"], port)
    return {"url": url, "old": bundle.get("hub_name", "the old hub")}


def handover_install(bundle, my_lid, port):
    """On the new hub: put everything in place. The caller then starts the hub."""
    ensure_secrets_dir()
    with open(CA_CERT, "w", encoding="utf-8") as f:
        f.write(bundle["ca_pem"])
    with open(CA_KEY, "w", encoding="utf-8") as f:
        f.write(bundle["ca_key"])
    if os.name == "posix":
        os.chmod(CA_KEY, 0o600)
    for p in (SRV_CERT, SRV_KEY):  # issued again for this computer's own address
        try:
            os.remove(p)
        except OSError:
            pass
    st = bundle["state"]
    old = bundle["old_hub"]
    st.setdefault("links", {})[old["id"]] = {"name": old["name"], "token_hash": old["token_hash"], "created": int(time.time()),
                                            "certs": old.get("certs") or []}
    for n in ("link-cert.pem", "link-key.pem"):  # a hub doesn't link to anything
        try:
            os.remove(os.path.join(SECRETS_DIR, n))
        except OSError:
            pass
    write_json(STATE_PATH, st, private=True)
    write_json(os.path.join(SECRETS_DIR, "jobs.json"), bundle.get("jobs") or [], private=True)
    for k, v in (bundle.get("prefs") or {}).items():
        CFG[k] = v
    CFG["offload_rules"] = bundle.get("offload_rules") or []
    CFG["originals"] = bundle.get("originals") or {}
    CFG["mode"], CFG["role"] = "hub", "hub"
    CFG["became_hub"] = int(time.time())
    CFG["port"] = port
    if CFG.get("upload_share") not in (CFG.get("shares") or {}):
        # phone uploads get a folder of their own here, not someone's camera roll
        name = CFG.get("upload_share") or "Phone uploads"
        CFG.setdefault("shares", {})[name] = os.path.join(os.path.expanduser("~"), "Stargate Uploads")
        CFG["upload_share"] = name
    CFG["landing_dir"] = CFG.get("landing_dir") or os.path.join(os.path.expanduser("~"), "Stargate Landing")
    CFG.pop("away_mode", None)
    save_cfg()
    for p in (LINK_PATH, os.path.join(SECRETS_DIR, "hub-ca.pem"), os.path.join(SECRETS_DIR, "search.db")):
        try:
            os.remove(p)
        except OSError:
            pass


def run_moved(moved):
    """On the old hub, for a week: answer at the old address. Phones that were
    signed in are sent on to the new hub and signed in there; linked
    computers are told the new address; everyone else sees a short note."""
    import html as _html

    class Moved(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if 0 < n < 1 << 20:
                self.rfile.read(n)
            if self.path.startswith("/link/"):
                return self._send(410, json.dumps({"moved": moved["url"], "error": "The hub moved"}), "application/json")
            self._send(410, json.dumps({"error": f"Stargate moved to {moved['url']}"}), "application/json")

        def do_GET(self):
            if not is_lan(self.client_address[0]):
                return self._send(403, "")
            cookie = ""
            for part in self.headers.get("Cookie", "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    cookie = v
            dev_id, _, tok = cookie.partition(".")
            rec = (moved.get("devices") or {}).get(dev_id)
            if rec and rec.get("move") and hmac.compare_digest(rec["token_hash"], sha(tok)):
                return self._send(302, "", extra={"Location": f"{moved['url']}/#/moved/{rec['move']}"})
            u = _html.escape(moved["url"])
            self._send(200, f"<!doctype html><meta name=viewport content='width=device-width'><title>Stargate moved</title>"
                            f"<body style='font:16px system-ui;max-width:520px;margin:15vh auto;padding:0 20px'>"
                            f"<h1>Stargate moved</h1><p>The hub is now <b>{_html.escape(moved['name'])}</b>.</p>"
                            f"<p><a href='{u}/'>{u}</a></p></body>")

    try:
        srv = TLSServer((CFG.get("bind", "0.0.0.0"), int(moved.get("port") or 8765)), Moved)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(SRV_CERT, SRV_KEY)
        srv.ssl_context = ctx
    except (OSError, ssl.SSLError) as e:
        print(f"  (The old address can't point to the new hub: {e})")
        return
    print(f"  Until {time.strftime('%b %d', time.localtime(moved['until']))}, this computer's old address points to the new hub.")
    threading.Thread(target=srv.serve_forever, name="stargate-moved", daemon=True).start()


# --------------------------------------------------------------- offloading

# An offload rule moves files that match (kind, age, size) from one folder to
# another, by hand or on a schedule: e.g. photos older than 3 months from the
# laptop's Camera roll to the hub's Pictures, every night at 1 AM. It runs as
# an ordinary move job, so every file is copied through the landing zone,
# checked at its new place, and only then removed from where it was (to the
# Recycle Bin unless you chose otherwise). Folders inside are kept.
OFFLOAD_KINDS = {"photos": ("photo",), "videos": ("video",), "audio": ("audio",),
                 "docs": ("doc", "pdf", "sheet", "slides"), "archives": ("archive",)}
OFFLOAD_LOCK = threading.Lock()


def offload_rules():
    return [r for r in CFG.get("offload_rules") or [] if isinstance(r, dict) and r.get("id")]


def offload_clean(r):
    """A rule as saved: only known fields, checked."""
    out = {"id": str(r.get("id") or secrets.token_hex(5))[:20], "name": str(r.get("name") or "Offload")[:80].strip() or "Offload",
           "src": str(r.get("src") or ""), "src_path": str(r.get("src_path") or "").strip("/"),
           "dest": str(r.get("dest") or ""), "dest_path": str(r.get("dest_path") or "").strip("/"),
           "kinds": [k for k in (r.get("kinds") or []) if k in OFFLOAD_KINDS],
           "older_days": max(0, min(36500, int(r.get("older_days") or 0))),
           "min_mb": max(0, min(10_000_000, int(r.get("min_mb") or 0))),
           "when": r.get("when") if r.get("when") in ("manual", "daily", "weekly") else "manual",
           "at": r.get("at") if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(r.get("at") or "")) else "01:00",
           "day": max(0, min(6, int(r.get("day") or 0))),
           "originals": r.get("originals") if r.get("originals") in ("default", "trash", "delete") else "default",
           "enabled": bool(r.get("enabled", True))}
    for key in ("src", "dest"):
        sh = out[key]
        ls = link_share(sh)
        if not sh or sh.startswith("@inbox:") or (not ls and sh not in CFG["_shares"]):
            raise PathError("Choose a folder to move files from and one to move them to")
    if out["src"] == out["dest"] and (out["dest_path"] + "/").startswith(out["src_path"] + "/" if out["src_path"] else ""):
        raise PathError("The destination can't be inside the folder being offloaded")
    if not is_writable(out["src"]):
        raise PathError("Files can only be offloaded from a read-write folder (they're removed once moved)")
    if not is_writable(out["dest"]):
        raise PathError("The destination folder is read only")
    out["next"] = offload_next(out)
    return out


def offload_next(r, after=None):
    """When a scheduled rule runs next (local time), or None."""
    if r.get("when") not in ("daily", "weekly") or not r.get("enabled", True):
        return None
    import datetime
    now = datetime.datetime.fromtimestamp(after or time.time())
    hh, mm = (int(x) for x in r.get("at", "01:00").split(":"))
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if r["when"] == "daily":
        if t <= now:
            t += datetime.timedelta(days=1)
    else:
        t += datetime.timedelta(days=(int(r.get("day", 0)) - t.weekday()) % 7)
        if t <= now:
            t += datetime.timedelta(days=7)
    return int(t.timestamp())


def offload_match(r, limit=100_000):
    """The files a rule would move now: from the hub's index of that device
    (brought up to date first)."""
    if not SEARCH:
        raise PathError("Offloading needs the search index, which this hub's Python doesn't have")
    ls = link_share(r["src"])
    dev, share = (ls[0], ls[1]) if ls else ("hub", r["src"])
    if ls and dev not in INDEX.online():
        raise LinkOffline()
    INDEX.mark_dirty(dev)
    INDEX.fresh(dev)
    kinds = [k for g in r["kinds"] for k in OFFLOAD_KINDS[g]]
    cutoff = time.time() - r["older_days"] * 86400
    pre = (r["src_path"] + "/") if r["src_path"] else ""
    sql = "SELECT path, size, mtime, taken FROM files WHERE dev=? AND share=? AND dir=0"
    args = [dev, share]
    if pre:
        sql += " AND path LIKE ? ESCAPE '\\'"
        args.append(stargate_search._like(pre) + "%")
    if kinds:
        sql += f" AND kind IN ({','.join('?' * len(kinds))})"
        args += kinds
    if r["min_mb"]:
        sql += " AND size >= ?"
        args.append(r["min_mb"] << 20)
    out = []
    with SEARCH.lock:
        rows = SEARCH.db.execute(sql + " ORDER BY path", args).fetchall()
    for path, size, mtime, taken in rows:
        when = taken or mtime or 0  # a photo's age is when it was taken
        if r["older_days"] and when > cutoff:
            continue
        name = path.rsplit("/", 1)[-1]
        if hidden_name(name) or name.startswith("~$"):
            continue
        out.append({"path": path, "size": size or 0})
        if len(out) >= limit:
            break
    return out


OFFLOAD_SETUP = ("src", "src_path", "dest", "dest_path", "kinds", "older_days", "min_mb", "originals")


def offload_dry(r, by=None):
    """What a rule would move, without moving anything. A new (or
    changed) rule's first run is this, and someone has to read it and press
    "Looks right" before the rule may run on its own."""
    files = offload_match(r)
    rep = offload_report_add({"rule": r["id"], "rule_name": r["name"], "dry": True, "by": by, "final": True,
                              "status": "dry", "files": len(files), "bytes": sum(f["size"] for f in files),
                              "list": [[f["path"], f["size"]] for f in files[:500]],
                              "from": share_label(r["src"], r["src_path"]), "to": share_label(r["dest"], r["dest_path"])})
    offload_set(r["id"], dry=rep["id"], last={"t": rep["t"], "files": rep["files"], "bytes": rep["bytes"], "dry": True})
    log_event(by, "offload.dry", r["name"], files=rep["files"], bytes=rep["bytes"])
    return rep


def offload_run(r, by=None):
    """Start a rule now: one move job for everything it matches. A rule
    nobody has approved yet does a dry run instead."""
    if not r.get("acked", True):
        offload_dry(r, by)
        return None
    with OFFLOAD_LOCK:
        for j in JOBS.list():
            if j.get("offload") == r["id"] and j["status"] in ("queued", "running", "scheduled", "paused"):
                return j  # already on its way
        files = offload_match(r)
        pre = (r["src_path"] + "/") if r["src_path"] else ""
        items = []
        for f in files:
            inner = f["path"][len(pre):]
            sub = inner.rsplit("/", 1)[0] if "/" in inner else ""
            items.append({"share": r["src"], "path": f["path"], "dir": False, "size": f["size"], "sub": sub})
        total = sum(f["size"] for f in files)
        if not items:
            note = {"t": int(time.time()), "files": 0, "bytes": 0, "note": "Nothing matched"}
            offload_note(r["id"], note)
            offload_report_add({"rule": r["id"], "rule_name": r["name"], "by": by, "final": True, "status": "done",
                                "files": 0, "bytes": 0, "moved": 0, "skipped": 0, "failed": 0, "note": "Nothing matched"})
            return None
        job = JOBS.add({"kind": "move", "items": items, "dest": {"share": r["dest"], "path": r["dest_path"]},
                        "policy": "keep_both", "policies": {}, "run_at": None, "by": by, "offload": r["id"],
                        "originals": r.get("originals") or "default",
                        "label": f"Offload: {r['name']} ({len(items)} file{'' if len(items) == 1 else 's'})",
                        "to_label": share_label(r["dest"], r["dest_path"]), "bytes_total": total})
        offload_note(r["id"], {"t": int(time.time()), "files": len(items), "bytes": total, "job": job["id"]})
        offload_report_add({"rule": r["id"], "rule_name": r["name"], "by": by, "job": job["id"], "final": False,
                            "status": "running", "files": len(items), "bytes": total,
                            "from": share_label(r["src"], r["src_path"]), "to": share_label(r["dest"], r["dest_path"])})
        log_event(by, "offload.started", r["name"], files=len(items), bytes=total)
        return job


OFFLOAD_REPORTS_LOCK = threading.Lock()
OFFLOAD_PAUSE_AT = 0.10  # a rule stops itself when more than this share of its files fail


def _reports_path():
    return os.path.join(SECRETS_DIR, "offload-reports.json")


def _reports_load():
    try:
        with open(_reports_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def offload_report_add(rep):
    rep = {"id": secrets.token_hex(5), "t": int(time.time()), **rep}
    with OFFLOAD_REPORTS_LOCK:
        reps = _reports_load()
        reps.append(rep)
        write_json(_reports_path(), reps[-200:], private=True)
    return rep


def offload_set(rid, **fields):
    rules = offload_rules()
    for r in rules:
        if r["id"] == rid:
            r.update(fields)
    CFG["offload_rules"] = rules
    save_cfg()


def offload_finalize():
    """Fill in each finished run's report from its job: moved, skipped,
    failed. A rule pauses itself if more than 10% of its files failed."""
    if JOBS is None:
        return
    jobs = {j["id"]: j for j in JOBS.list()}
    paused, finished = [], []
    with OFFLOAD_REPORTS_LOCK:
        reps = _reports_load()
        changed = False
        for rep in reps:
            if rep.get("final"):
                continue
            j = jobs.get(rep.get("job"))
            if j and j["status"] not in ("done", "failed", "cancelled"):
                continue
            changed = True
            rep["final"] = True
            if not j:
                rep["status"] = "unknown"
                continue
            res = j.get("results") or {}
            skipped = res.get("skipped", 0) + res.get("identical", 0)
            held = res.get("held", 0) + res.get("blocked", 0)
            failed = max(0, j.get("files_total", rep["files"]) - j.get("files_done", 0))
            rep.update(status=j["status"], moved=max(0, j.get("files_done", 0) - skipped - held), skipped=skipped,
                       held=held, failed=failed, errors=(j.get("errors") or [])[-50:], ended=int(time.time()),
                       freed=sum((j.get("freed") or {}).values()))
            finished.append(rep)
            total = rep.get("files") or 0
            if total and failed / total > OFFLOAD_PAUSE_AT:
                rep["paused_rule"] = True
                paused.append(rep)
        if changed:
            write_json(_reports_path(), reps, private=True)
    for rep in finished:
        log_event("hub", "offload.finished", rep.get("rule_name", ""), moved=rep.get("moved"),
                  skipped=rep.get("skipped"), failed=rep.get("failed"))
    for rep in paused:
        offload_set(rep["rule"], enabled=False, next=None,
                    paused={"t": int(time.time()), "why": f"{rep['failed']} of {rep['files']} files failed"})
        log_event("hub", "offload.paused", rep.get("rule_name", ""), failed=rep["failed"], files=rep["files"])
        print(f"  ! Offload rule \"{rep.get('rule_name')}\" paused itself: {rep['failed']} of {rep['files']} files failed")


def offload_reports(limit=None, rule=None):
    offload_finalize()
    reps = [r for r in _reports_load() if not rule or r.get("rule") == rule]
    reps.reverse()
    return reps[:limit] if limit else reps


def offload_note(rid, last):
    rules = offload_rules()
    for r in rules:
        if r["id"] == rid:
            r["last"] = last
            r["next"] = offload_next(r)
    CFG["offload_rules"] = rules
    save_cfg()


def offload_scheduler():
    """Runs scheduled rules when they're due (checked every 30 s)."""
    while True:
        time.sleep(30)
        try:
            now = time.time()
            offload_finalize()
            for r in offload_rules():
                if r.get("enabled", True) and r.get("next") and r["next"] <= now:
                    try:
                        if not r.get("acked", True) and r.get("dry"):
                            # its dry run is waiting to be read: nothing moves until then
                            offload_set(r["id"], next=offload_next(r, after=now + 60))
                            continue
                        offload_run(r, by="schedule")
                    except LinkOffline:
                        # the computer is off: try again in 30 minutes instead of skipping a whole day
                        offload_note(r["id"], {**(r.get("last") or {}), "skipped": int(now), "note": "That computer was off"})
                        for x in offload_rules():
                            if x["id"] == r["id"]:
                                x["next"] = int(now + 1800)
                        save_cfg()
                    except Exception as e:
                        offload_note(r["id"], {"t": int(now), "files": 0, "bytes": 0, "note": str(e)[:200]})
        except Exception as e:
            print(f"  ! Offload: {e}")



# --------------------------------------------------------------- external drives

# SSDs, USB sticks and SD cards. Each computer (hub or linked) watches its own
# drives (stargate_volumes). A drive is known by its serial number, so it's the
# same drive whatever letter or mount path it gets. A new drive is listed but
# not shared until you approve it (read only unless you choose read-write).
# Approved drives plugged into the hub are folders of the hub; plugged into a
# linked computer, folders of that computer (the hub tells it which drives you
# approved). Files from a drive into a computer's folders go through the
# landing zone like any transfer to a computer.
RESOURCES = None          # stargate_resources.Sampler: this process's memory and CPU
DRIVE_MON = None          # stargate_volumes.Monitor for this computer's own drives
MEMBER_MODE = False       # this process is a linked computer's agent, not the hub
DRIVE_LIVE = {}           # (dev, drive id) -> volume (without its path for linked computers)
DRIVE_LOCK = threading.Lock()
DRIVE_EVENTS = []         # recent plug/unplug events for the page's toasts
DRIVE_PUSHED = {}         # link id -> approvals last sent to it (json)
DRIVE_QUEUE = queue.Queue()  # (kind, dev, drive id) for pipelines


def drive_conf():
    d = CFG.get("drives")
    if not isinstance(d, dict):
        d = CFG["drives"] = {}
    return d


def drive_approvals(cfg):
    """{drive id: {"name", "readonly"}} that this computer may share: on the
    hub its own list, on a linked computer what the hub sent it."""
    if cfg.get("drive_approvals") is not None and not cfg.get("drives"):
        src = cfg.get("drive_approvals") or {}
    else:
        src = {k: v for k, v in (cfg.get("drives") or {}).items() if isinstance(v, dict) and v.get("approved")}
    return {k: {"name": str(v.get("name") or v.get("label") or k)[:60], "readonly": bool(v.get("readonly", True))}
            for k, v in src.items() if isinstance(v, dict)}


def local_drive_shares(cfg, taken):
    """[(share name, path, drive id, read only)] for approved drives plugged in here."""
    out = []
    if not DRIVE_MON:
        return out
    ok = drive_approvals(cfg)
    for v in DRIVE_MON.volumes():
        a = ok.get(v["id"])
        if not a:
            continue
        name = safe_filename(a["name"]) or v["id"]
        if name in taken:
            name = f"{name} (drive)"
        taken.add(name)
        out.append((name, v["path"], v["id"], a["readonly"]))
    return out


def readonly_of(cfg):
    return {n for n in (cfg.get("readonly_shares") or []) if n in cfg["_shares"]} | set(cfg.get("_drive_ro") or ())


def drive_of_share(share):
    """(dev, drive id) if this share is an external drive, else None."""
    ls = link_share(share)
    if ls:
        with DRIVE_LOCK:
            for (dev, vid), v in DRIVE_LIVE.items():
                if dev == ls[0] and v.get("share") == ls[1]:
                    return dev, vid
        return None
    vid = (CFG.get("_drive_shares") or {}).get(share)
    return ("hub", vid) if vid else None


def drive_share(vid):
    """Where an approved drive is right now, as a share id, or None if it
    isn't plugged in (or its computer is off)."""
    if (drive_conf().get(vid) or {}).get("approved") is not True:
        return None
    for name, d in (CFG.get("_drive_shares") or {}).items():
        if d == vid:
            return name
    online = {l["id"] for l in LINKS.summary(include_cloud=False) if l["online"]} if LINKS else set()
    with DRIVE_LOCK:
        for (dev, d), v in DRIVE_LIVE.items():
            if d == vid and dev != "hub" and dev in online and v.get("share"):
                if v["share"] in (LINKS.seen.get(dev) or (0, []))[1]:
                    return f"@link:{dev}:{v['share']}"
    return None


def resolve_place(share):
    """A pipeline's folder: '@drive:<id>' -> wherever that drive is now."""
    vid = stargate_pipelines.drive_token(share)
    return drive_share(vid) if vid else share


def fs_check(share, size):
    """Refuse a file the destination drive's filesystem can't hold (FAT32: 4 GB)."""
    d = drive_of_share(share)
    if not d:
        return
    with DRIVE_LOCK:
        v = DRIVE_LIVE.get(d) or {}
    msg = stargate_volumes.too_big(v.get("fs"), size or 0)
    if msg:
        raise PathError(msg)


def drive_event(kind, dev, vid, name):
    ev = {"t": time.time(), "kind": kind, "dev": dev, "id": vid, "name": name,
          "dev_name": CFG.get("name") if dev == "hub" else (LINKS.name_of(dev) if LINKS else dev)}
    with DRIVE_LOCK:
        DRIVE_EVENTS.append(ev)
        del DRIVE_EVENTS[:-50]
    DRIVE_QUEUE.put((kind, dev, vid))


def drive_seen(dev, v):
    """A drive appeared on a computer: remember it, say so, start pipelines."""
    conf = drive_conf()
    first = v["id"] not in conf
    c = conf.setdefault(v["id"], {"label": v.get("label"), "name": v.get("label") or v["id"], "approved": False,
                                  "readonly": True, "first_seen": int(time.time())})
    c.update(label=v.get("label"), fs=v.get("fs"), total=v.get("total"), last_seen=int(time.time()), last_dev=dev)
    save_cfg()
    if c.get("ignored"):
        return
    if first or not c.get("approved"):
        drive_event("new", dev, v["id"], c.get("name"))
        log_event("hub", "drive.new", c.get("name") or v["id"], dev=dev, fs=v.get("fs"))
    else:
        drive_event("connected", dev, v["id"], c.get("name"))
        log_event("hub", "drive.connected", c.get("name"), dev=dev)


def drive_gone(dev, vid):
    c = drive_conf().get(vid)
    if c:
        c["last_seen"] = int(time.time())
        save_cfg()
        if c.get("approved") and not c.get("ignored"):
            drive_event("disconnected", dev, vid, c.get("name"))
            log_event("hub", "drive.disconnected", c.get("name"), dev=dev)


def refresh_drive_shares():
    CFG["_shares"] = compute_shares(CFG)
    CFG["_readonly"] = readonly_of(CFG)
    if INDEX:
        INDEX.mark_dirty("hub")


def hub_drive_change(plugged, unplugged):
    """This computer's own drives changed (hub, or a linked computer's agent)."""
    refresh_drive_shares()
    if MEMBER_MODE:  # a linked computer: the hub hears about it in the next poll
        return
    with DRIVE_LOCK:
        for v in unplugged:
            DRIVE_LIVE.pop(("hub", v["id"]), None)
        for v in plugged:
            share = next((n for n, d in (CFG.get("_drive_shares") or {}).items() if d == v["id"]), None)
            DRIVE_LIVE[("hub", v["id"])] = {**v, "share": share}
    for v in unplugged:
        drive_gone("hub", v["id"])
    for v in plugged:
        drive_seen("hub", v)
        refresh_drive_shares()  # it may have just been approved before
        with DRIVE_LOCK:
            share = next((n for n, d in (CFG.get("_drive_shares") or {}).items() if d == v["id"]), None)
            DRIVE_LIVE[("hub", v["id"])]["share"] = share


# ================================================================ health and automatic backup (experimental)
#
# The Health page gathers plain facts here and stargate_health turns them
# into checks. Automatic backup (stargate_autobackup) writes the same
# encrypted .sgb as Back up... to an approved read-write drive whenever it is
# plugged into the hub PC and the last one is old enough.

AUTOBACKUP = None
_HEALTH = {"t": 0, "v": None}
HEALTH_TTL = 30
CERT_RENEW = {"t": 0}


def autobackup():
    global AUTOBACKUP
    if AUTOBACKUP is None or AUTOBACKUP.secrets_dir != SECRETS_DIR:
        ensure_secrets_dir()
        AUTOBACKUP = stargate_autobackup.AutoBackup(SECRETS_DIR)
    return AUTOBACKUP


def autobackup_check_drive(vid):
    c = drive_conf().get(vid)
    if not c or c.get("approved") is not True or c.get("ignored"):
        raise PathError("Choose a drive you've approved under Cargo pods.")
    if c.get("readonly", True):
        raise PathError("That drive is shared read-only. Make it read-write under Cargo pods first, "
                        "so Stargate may write backups to it.")
    return vid


def autobackup_drive_root(vid):
    """The backup drive's folder when it's plugged into the hub PC itself
    (backups are never sent over the network to another computer's drive)."""
    c = drive_conf().get(vid or "") or {}
    if c.get("approved") is not True or c.get("readonly", True) or c.get("ignored"):
        return None
    with DRIVE_LOCK:
        v = DRIVE_LIVE.get(("hub", vid)) or {}
    root = (CFG.get("_shares") or {}).get(v.get("share") or "")
    return root if root and os.path.isdir(root) else None


def autobackup_start(root, who="hub"):
    def go():
        try:
            with keep_awake().hold("backup"):
                name = autobackup().run(DATA_DIR, root, VERSION)
            log_event(who, "backup.auto", name)
        except stargate_autobackup.stargate_backup.BackupError as e:
            log_event(who, "backup.auto_failed", "", error=str(e))
            print(f"  ! Automatic backup: {e}")
        _HEALTH["t"] = 0
    autobackup().running = True  # so a second tick or click can't start another
    t = threading.Thread(target=lambda: (setattr(autobackup(), "running", False), go()), name="stargate-autobackup",
                         daemon=True)
    t.start()
    return t


def autobackup_tick(now=None):
    """From the wormhole loop (every 5 s): back up when it's due and the
    drive is here."""
    if MEMBER_MODE or CFG.get("_away"):
        return
    ab = autobackup()
    if not ab.due(now):
        return
    root = autobackup_drive_root(ab.settings().get("drive"))
    if root:
        autobackup_start(root)


def autobackup_state():
    ab = autobackup().public()
    conf = drive_conf()
    with DRIVE_LOCK:
        here = {vid for (dev, vid) in DRIVE_LIVE if dev == "hub"}
    ab["drives"] = [{"id": vid, "name": c.get("name") or c.get("label") or vid, "readonly": bool(c.get("readonly", True)),
                     "connected": vid in here, "last_seen": c.get("last_seen")}
                    for vid, c in conf.items() if c.get("approved") is True and not c.get("ignored")]
    d = conf.get(ab.get("drive") or "") or {}
    ab["drive_name"] = d.get("name") or d.get("label") if d else None
    ab["drive_here"] = bool(ab.get("drive") and autobackup_drive_root(ab["drive"]))
    ab["folder"] = stargate_autobackup.FOLDER
    return ab


def recovery_info(with_paths=False):
    """What the printable recovery sheet shows. Nothing secret: no PIN,
    passphrase, key or token. Folder paths only for the owner on the hub PC."""
    ab = autobackup_state()
    try:
        fp = ca_fingerprint()
    except (OSError, ValueError):
        fp = None
    v = CLOUD.vault.status() if CLOUD and CLOUD.vault.exists() else None
    return {"name": CFG.get("name"), "version": VERSION, "made": int(time.time()), "urls": base_urls(),
            "ca_fingerprint": fp, "ca_expires": cert_expiry(CA_CERT),
            "last_backup": ab.get("last"),
            "autobackup": {k: ab.get(k) for k in ("on", "drive_name", "folder", "keep", "every_h")},
            "vault": bool(v), "vault_confirmed": bool(v and v.get("confirmed")),
            "shares": [{"name": n, "path": p if with_paths else ""} for n, p in (CFG.get("shares") or {}).items()],
            "devices": len(STATE.devices()),
            "computers": [l["name"] for l in (LINKS.summary(include_cloud=False) if LINKS else [])]}


def cert_expiry(path):
    from cryptography import x509  # type: ignore
    try:
        with open(path, "rb") as f:
            return x509.load_pem_x509_certificate(f.read()).not_valid_after_utc.timestamp()
    except (OSError, ValueError):
        return None


def health_facts():
    now = time.time()
    devs = STATE.devices()
    certs = {"devices": [{"name": d.get("name") or "A device", "exp": (d["certs"][-1] or {}).get("exp")}
                         for d in devs.values() if d.get("certs")]}
    if CFG.get("https") and not CFG.get("_away"):
        certs["server"], certs["ca"] = cert_expiry(SRV_CERT), cert_expiry(CA_CERT)
    try:
        rep = storage.report(CFG, CFG["_shares"], resolve)
        disks, min_free = rep["disks"], rep.get("min_free") or 0
    except Exception:  # noqa: BLE001
        disks, min_free = [], 0
    ab = autobackup_state()
    drives = drives_state()["drives"]
    for d in drives:
        d["backup_target"] = d["id"] == ab.get("drive") and ab.get("on")
    conf = drive_conf().get(ab.get("drive") or "") or {}
    return {
        "now": now,
        "security": {"https": bool(CFG.get("https")), "lan_only": CFG.get("lan_only", True), "remote": bool(channel_cfg()),
                     "allow_vpn": bool(CFG.get("allow_vpn")), "mtls": mtls_on() if CFG.get("https") else None,
                     "devices": len(devs), "pin": LIMITER.stats()},
        "vault": CLOUD.vault.status() if CLOUD and CLOUD.vault.exists() else None,
        "certs": certs,
        "backup": {"last": ab.get("last"), "auto": {
            "on": ab.get("on"), "error": ab.get("error"), "drive_name": ab.get("drive_name"),
            "drive_known": bool(conf.get("approved") is True and not conf.get("readonly", True))}},
        "disks": disks, "min_free": min_free,
        "drives": drives,
        "pipelines": pipelines_state()["pipelines"],
        "jobs": JOBS.list() if JOBS else [],
        "landing": {"scanner": bool(LANDING.scanner), "require_scan": LANDING.require_scan,
                    "held": LANDING.held_count()} if LANDING else {},
        "scrub_problems": len(SCRUB.data["problems"]) if SCRUB else 0,
        "scrub_off": CFG.get("scrub", True) is False,
        "computers": LINKS.summary(include_cloud=False) if LINKS else [],
        "guard": [{"name": (devs.get(k) or {}).get("name") or "A device", **v} for k, v in (GUARD.all() if GUARD else {}).items()],
        "versions": {"on": versions_on(), **(VERSIONS.usage() if VERSIONS else {})},
    }


def health_report(fresh=False):
    if fresh or not _HEALTH["v"] or time.time() - _HEALTH["t"] > HEALTH_TTL:
        _HEALTH["v"], _HEALTH["t"] = stargate_health.evaluate(health_facts()), time.time()
    return _HEALTH["v"]


def health_badge():
    try:
        return stargate_health.badge(health_report())
    except Exception as e:  # noqa: BLE001 - the sidebar must never fail over this
        print(f"  ! health: {e}")
        return None


def renew_server_cert():
    """Every hour (cheap): the hub runs for months without a restart, so its own
    certificate is renewed (30 days before it expires, or when the PC's
    address changed) and new connections get it straight away."""
    if not CFG.get("https") or CFG.get("_away") or not MTLS_CTX:
        return False
    before = cert_expiry(SRV_CERT)
    ensure_certs()
    if cert_expiry(SRV_CERT) == before:
        return False
    for ctx in {id(c): c for c in MTLS_CTX.values()}.values():
        ctx.load_cert_chain(SRV_CERT, SRV_KEY)
    log_event("hub", "cert.renewed", "")
    print("  Renewed the hub's certificate.")
    return True


def start_resources(busy):
    global RESOURCES
    if RESOURCES is None:
        RESOURCES = stargate_resources.Sampler(busy)
        RESOURCES.extra = lambda: {"queue": stargate_queue.QUEUE.depth()}
        RESOURCES.read()
        RESOURCES.start()
    return RESOURCES


def hub_busy():
    """Doing real work right now: a transfer, a virus check or indexing."""
    if JOBS and any(j["status"] == "running" for j in JOBS.list()):
        return True
    if LANDING and any(it.get("status") in ("scanning", "waiting") for it in LANDING.items()):
        return True
    return bool(INDEX and INDEX.dirty)


def start_drive_monitor():
    global DRIVE_MON
    if DRIVE_MON is None and CFG.get("external_drives", True):
        DRIVE_MON = stargate_volumes.Monitor(hub_drive_change, every=int(CFG.get("drive_check_seconds") or 5))
        DRIVE_MON.check()
        DRIVE_MON.start()
    return DRIVE_MON


def link_volumes():
    """What a linked computer tells the hub in each poll: its drives (no paths)."""
    if not DRIVE_MON:
        return []
    names = {d: n for n, d in (CFG.get("_drive_shares") or {}).items()}
    return [{"id": v["id"], "label": v.get("label"), "fs": v.get("fs"), "total": v.get("total"),
             "free": v.get("free"), "share": names.get(v["id"])} for v in DRIVE_MON.volumes()]


def link_set_drives(approvals):
    """The hub says which drives this computer may share (and how)."""
    clean = {}
    for k, v in (approvals or {}).items():
        if isinstance(v, dict) and re.fullmatch(r"vol-[0-9a-z-]{1,40}", str(k)):
            clean[k] = {"name": str(v.get("name") or k)[:60], "readonly": bool(v.get("readonly", True))}
    if clean != CFG.get("drive_approvals"):
        CFG["drive_approvals"] = clean
        if not CFG.get("_no_save"):
            save_cfg()
        refresh_drive_shares()
    return link_volumes()


def link_eject(vid):
    v = DRIVE_MON.get(vid) if DRIVE_MON else None
    if not v:
        raise FileNotFoundError
    ok, msg = stargate_volumes.eject(v)
    if ok:
        DRIVE_MON.check()
    return ok, msg


def drives_report(lid, volumes):
    """A linked computer's poll says which drives it has plugged in."""
    vols = {}
    for v in (volumes or [])[:30]:
        if isinstance(v, dict) and re.fullmatch(r"vol-[0-9a-z-]{1,40}", str(v.get("id") or "")):
            vols[v["id"]] = {"id": v["id"], "label": str(v.get("label") or "")[:60], "fs": str(v.get("fs") or "")[:20],
                             "total": int(v.get("total") or 0), "free": int(v.get("free") or 0),
                             "share": str(v["share"])[:80] if v.get("share") else None}
    with DRIVE_LOCK:
        before = {vid for (dev, vid) in DRIVE_LIVE if dev == lid}
        for vid in before - set(vols):
            DRIVE_LIVE.pop((lid, vid), None)
        for vid, v in vols.items():
            DRIVE_LIVE[(lid, vid)] = v
    for vid in before - set(vols):
        drive_gone(lid, vid)
    for vid in set(vols) - before:
        drive_seen(lid, vols[vid])
    ok = drive_approvals(CFG)
    want = {k: ok[k] for k in vols if k in ok}
    sig = json.dumps(want, sort_keys=True)
    if DRIVE_PUSHED.get(lid) != sig:
        DRIVE_PUSHED[lid] = sig

        def push():
            try:
                LINKS.call_json(lid, "drives", {"approvals": want}, wait=30)
            except (LinkError, LinkOffline, OSError, ValueError):
                DRIVE_PUSHED.pop(lid, None)  # try again next poll
        threading.Thread(target=push, name="stargate-drive-push", daemon=True).start()


def drives_offline_links():
    """Forget the drives of computers that went offline (they may come back
    with other drives)."""
    online = {l["id"] for l in LINKS.summary(include_cloud=False) if l["online"]}
    with DRIVE_LOCK:
        for key in [k for k in DRIVE_LIVE if k[0] != "hub" and k[0] not in online]:
            DRIVE_LIVE.pop(key, None)
    for lid in [l for l in DRIVE_PUSHED if l not in online]:
        DRIVE_PUSHED.pop(lid, None)


def drives_state():
    conf = drive_conf()
    with DRIVE_LOCK:
        live = {vid: (dev, dict(v)) for (dev, vid), v in DRIVE_LIVE.items()}
        events = [dict(e) for e in DRIVE_EVENTS]
    out = []
    for vid, c in conf.items():
        dev, v = live.get(vid, (None, {}))
        share = drive_share(vid) if dev else None
        out.append({"id": vid, "name": c.get("name") or c.get("label") or vid, "label": c.get("label"),
                    "fs": v.get("fs") or c.get("fs"), "fs_note": stargate_volumes.fs_note(v.get("fs") or c.get("fs")),
                    "approved": bool(c.get("approved")), "ignored": bool(c.get("ignored")),
                    "readonly": bool(c.get("readonly", True)), "connected": bool(dev), "dev": dev,
                    "dev_name": (CFG.get("name") if dev == "hub" else LINKS.name_of(dev)) if dev else None,
                    "last_dev_name": (CFG.get("name") if c.get("last_dev") == "hub" else
                                      (LINKS.name_of(c["last_dev"]) if c.get("last_dev") else None)),
                    "total": v.get("total") or c.get("total") or 0, "free": v.get("free") if dev else None,
                    "last_seen": c.get("last_seen"), "first_seen": c.get("first_seen"), "share": share,
                    "busy": drive_busy(share) if share else 0})
    out.sort(key=lambda d: (not d["connected"], d["ignored"], d["name"].lower()))
    return {"drives": out, "events": events, "enabled": bool(CFG.get("external_drives", True))}


def drive_busy(share):
    """Transfers that use this drive and haven't finished."""
    n = 0
    for j in JOBS.list() if JOBS else []:
        if j["status"] in ("queued", "running", "scheduled") and (
                j["dest"]["share"] == share or any(i["share"] == share for i in j["items"])):
            n += 1
    return n


def drive_eject(vid, pause=False):
    """Safely remove: running transfers on it are paused first (or the
    request is refused while there are any), then the OS ejects it."""
    share = drive_share(vid)
    with DRIVE_LOCK:
        where = next((dev for (dev, d) in DRIVE_LIVE if d == vid), None)
    if not where:
        raise PathError("That drive isn't plugged in")
    if share:
        busy = [j for j in JOBS.list() if j["status"] in ("queued", "running", "scheduled")
                and (j["dest"]["share"] == share or any(i["share"] == share for i in j["items"]))]
        if busy and not pause:
            return {"ok": False, "busy": len(busy),
                    "message": f"{len(busy)} transfer{'s are' if len(busy) > 1 else ' is'} using this drive. Pause {'them' if len(busy) > 1 else 'it'} first, or wait."}
        for j in busy:
            try:
                JOBS.action(j["id"], "pause")
            except (KeyError, ValueError):
                pass
        deadline = time.time() + 30
        while time.time() < deadline and any(JOBS.get(j["id"])["status"] == "running" for j in busy):
            time.sleep(0.3)
    if where == "hub":
        v = DRIVE_MON.get(vid) if DRIVE_MON else None
        if not v:
            raise PathError("That drive isn't plugged in")
        ok, msg = stargate_volumes.eject(v)
        if ok:
            DRIVE_MON.check()
    else:
        r = LINKS.call_json(where, "eject", {"id": vid}, wait=90)
        ok, msg = bool(r.get("ok")), r.get("message") or ""
        if ok:
            with DRIVE_LOCK:
                DRIVE_LIVE.pop((where, vid), None)
            drive_gone(where, vid)
    name = (drive_conf().get(vid) or {}).get("name") or vid
    log_event("hub", "drive.ejected" if ok else "drive.eject_failed", name, message=msg)
    return {"ok": ok, "message": msg}


# --------------------------------------------------------------- pipelines

# See stargate_pipelines for what a pipeline is. Here they're wired to the
# hub: triggers (devices coming online, drives plugged in, schedules, folders
# getting new files, the phone asking), the dry run and approval, and runs as
# ordinary copy or move jobs on the transfer queue.
PIPE_SEEN = None       # stargate_pipelines.Seen
PIPE_REPORTS = None    # stargate_pipelines.Reports
PIPE_WATCH = {}        # pipeline id -> {"watch", "where", "next"}
PIPE_PENDING = {}      # pipeline id -> {"reason", "only", "until", "next"}: waiting for a computer or drive
PIPE_EVENTS = []       # recent run events for the page's toasts
PIPE_LOCK = threading.Lock()
PIPE_MAX_FILES = 20_000  # per run; the rest go in the next run
LINK_ARRIVED = queue.Queue()  # link ids that just connected (said hello)


def pipe_init():
    global PIPE_SEEN, PIPE_REPORTS
    if PIPE_SEEN is None:
        PIPE_SEEN = stargate_pipelines.Seen(os.path.join(SECRETS_DIR, "pipelines.db"))
        PIPE_REPORTS = stargate_pipelines.Reports(os.path.join(SECRETS_DIR, "pipeline-reports.json"), write_json)


def pipelines():
    return [p for p in CFG.get("pipelines") or [] if isinstance(p, dict) and p.get("id")]


def pipe_get(pid):
    return next((p for p in pipelines() if p["id"] == pid), None)


def pipe_set(pid, **fields):
    ps = pipelines()
    for p in ps:
        if p["id"] == pid:
            p.update(fields)
    CFG["pipelines"] = ps
    save_cfg()


def pipe_forget(pid):
    """What the hub keeps about a deleted pipeline: files it handled, its
    folder watch, a wait for a computer or drive."""
    PIPE_SEEN.forget(pid)
    PIPE_PENDING.pop(pid, None)
    PIPE_WATCH.pop(pid, None)
    try:
        os.remove(os.path.join(SECRETS_DIR, "watch", f"{pid}.json"))
    except OSError:
        pass


def pipe_event(p, kind, text):
    with PIPE_LOCK:
        PIPE_EVENTS.append({"t": time.time(), "id": p["id"], "name": p["name"], "kind": kind, "text": text})
        del PIPE_EVENTS[:-50]


def place_label(share, path=""):
    vid = stargate_pipelines.drive_token(share)
    if vid:
        name = (drive_conf().get(vid) or {}).get("name") or "drive"
        return f"{name} (drive)" + (" › " + path.replace("/", " › ") if path else "")
    if share.startswith("@phone"):
        return "Phone camera"
    return share_label(share, path)


def pipe_known_share(s):
    return s in CFG["_shares"] or bool(link_share(s))


def walk_files(share, rel):
    """[(path below rel, size, mtime)] for every file in a folder on any device."""
    ls = link_share(share)
    if not ls:
        root = resolve(share, rel)
        if not os.path.isdir(root):
            raise FileNotFoundError(rel)
        snap = stargate_pipelines.snapshot_local(root, hidden_name)
        return [(p, s, m) for p, (s, m) in snap.items()]
    try:
        r = LINKS.call_json(ls[0], "snap", {"share": ls[1], "path": rel}, wait=120)
        return [(p, s, m) for p, s, m in r.get("files", [])]
    except LinkError as e:
        if e.status != 403:  # 403: an agent without "snap" (older, or the phone)
            raise
    out, stack = [], [""]  # an older agent (or the phone): walk it folder by folder
    while stack:
        sub = stack.pop()
        r = LINKS.call_json(ls[0], "list", {"share": ls[1], "path": "/".join(p for p in (rel, sub) if p)})
        for e in r.get("entries", []):
            p = f"{sub}/{e['name']}" if sub else e["name"]
            if e.get("dir"):
                stack.append(p)
            else:
                out.append((p, e.get("size", 0), e.get("mtime", 0)))
    return out


def taken_dates(share, paths):
    """When each photo was taken (from the search index), else nothing."""
    if not SEARCH or not paths:
        return {}
    ls = link_share(share)
    dev, sh = (ls[0], ls[1]) if ls else ("hub", share)
    out = {}
    try:
        with SEARCH.lock:
            for i in range(0, len(paths), 500):
                chunk = paths[i:i + 500]
                q = f"SELECT path, taken FROM files WHERE dev=? AND share=? AND path IN ({','.join('?' * len(chunk))})"
                for path, taken in SEARCH.db.execute(q, [dev, sh] + chunk):
                    if taken:
                        out[path] = taken
    except Exception:
        pass
    return out


def pipe_match(p, only=None):
    """The files a pipeline would take now, from every source. Each is
    {"token", "share", "path", "size", "mtime", "when", "key", "sub"}.
    `only` (a folder trigger) limits it to those paths of the first source."""
    kinds = {k for g in p.get("kinds") or [] for k in stargate_pipelines.KINDS[g]}
    cutoff = time.time() - p.get("older_days", 0) * 86400
    out, offline = [], []
    multi = len(p["sources"]) > 1
    for n, src in enumerate(p["sources"]):
        share = resolve_place(src["share"])
        if not share:
            offline.append(place_label(src["share"]))
            continue
        if only is not None and n > 0:
            break
        pre = (src["path"] + "/") if src["path"] else ""
        try:
            if only is not None:
                files = []
                for rel in only:
                    full_rel = pre + rel
                    try:
                        if link_share(share):
                            m = LINKS.call_json(link_share(share)[0], "meta", {"share": link_share(share)[1], "path": full_rel})
                            files.append((rel, m.get("size", 0), m.get("mtime", 0)))
                        else:
                            st = os.stat(resolve(share, full_rel))
                            files.append((rel, st.st_size, int(st.st_mtime)))
                    except (OSError, PathError, LinkError):
                        continue
            else:
                files = walk_files(share, src["path"])
        except LinkOffline:
            offline.append(place_label(src["share"], src["path"]))
            continue
        except FileNotFoundError:
            continue
        taken = taken_dates(share, [pre + f[0] for f in files]) if (p.get("layout") == "date" or p.get("older_days")) else {}
        top = (src["path"].rsplit("/", 1)[-1] if src["path"] else (link_share(share) or (None, share))[1]) if multi else ""
        for rel, size, mtime in files:
            name = rel.rsplit("/", 1)[-1]
            if hidden_name(name) or name.startswith("~$"):
                continue
            if kinds and stargate_search.kind_for(name) not in kinds:
                continue
            if p.get("min_mb") and (size or 0) < p["min_mb"] << 20:
                continue
            when = taken.get(pre + rel) or mtime or 0
            if p.get("older_days") and when > cutoff:
                continue
            sub = stargate_pipelines.sub_for(p, rel, when)
            sub = "/".join(x for x in (top, sub) if x)
            out.append({"token": src["share"], "share": share, "path": pre + rel, "size": size or 0,
                        "mtime": int(mtime or 0), "when": when, "key": f"{src['share']}|{pre + rel}", "sub": sub})
    if p.get("only_new", True) and p.get("action") == "copy":
        out = PIPE_SEEN.filter_new(p["id"], out)
    return out, offline


def pipe_dry(p, by=None, only=None):
    """What a pipeline would do now, without doing it. A new or changed
    pipeline's first run is this; someone has to check it before it runs."""
    pipe_init()
    files, offline = pipe_match(p, only)
    dest = resolve_place(p["dest"]["share"])
    rep = PIPE_REPORTS.add({"pipeline": p["id"], "name": p["name"], "dry": True, "by": by, "final": True,
                            "status": "dry", "files": len(files), "bytes": sum(f["size"] for f in files),
                            "list": [["/".join(x for x in (f["sub"], f["path"].rsplit("/", 1)[-1]) if x), f["size"]]
                                     for f in files[:500]],
                            "offline": offline + ([] if dest else [place_label(p["dest"]["share"])]),
                            "from": ", ".join(place_label(s["share"], s["path"]) for s in p["sources"]),
                            "to": place_label(p["dest"]["share"], p["dest"]["path"])})
    pipe_set(p["id"], dry=rep["id"], last={"t": rep["t"], "files": rep["files"], "bytes": rep["bytes"], "dry": True})
    log_event(by or "hub", "pipeline.dry", p["name"], files=rep["files"], bytes=rep["bytes"])
    return rep


def pipe_run(p, by=None, reason="manual", only=None):
    """Start a pipeline now: one copy or move job. Returns the job, or None
    (nothing to do, or a dry run instead). Raises LinkOffline when a computer
    or drive it needs isn't there (the caller retries for a while)."""
    pipe_init()
    if not p.get("acked"):
        pipe_dry(p, by, only)
        pipe_event(p, "review", "Dry run ready: check it before this pipeline runs on its own")
        return None
    if p["trigger"]["type"] == "phone":
        return None  # the phone runs it when it next checks in
    for j in JOBS.list():
        if j.get("pipeline") == p["id"] and j["status"] in ("queued", "running", "scheduled", "paused"):
            return j  # already on its way
    dest = resolve_place(p["dest"]["share"])
    if not dest:
        raise LinkOffline(f"{place_label(p['dest']['share'])} isn't connected")
    if p["action"] == "move" and not all(is_writable(resolve_place(s["share"]) or "") for s in p["sources"]):
        raise PathError("A pipeline that moves files needs read-write folders to take them from")
    if not is_writable(dest):
        raise PathError(f"{place_label(p['dest']['share'], p['dest']['path'])} is read only")
    files, offline = pipe_match(p, only)
    if offline and not files:
        raise LinkOffline(", ".join(offline) + (" isn't" if len(offline) == 1 else " aren't") + " connected")
    files = files[:PIPE_MAX_FILES]
    if not files:
        pipe_set(p["id"], last={"t": int(time.time()), "files": 0, "bytes": 0, "note": "Nothing new", "reason": reason})
        PIPE_REPORTS.add({"pipeline": p["id"], "name": p["name"], "by": by, "final": True, "status": "done",
                          "reason": reason, "files": 0, "bytes": 0, "copied": 0, "skipped": 0, "failed": 0,
                          "note": "Nothing new"})
        return None
    items = [{"share": f["share"], "path": f["path"], "dir": False, "size": f["size"], "sub": f["sub"]} for f in files]
    total = sum(f["size"] for f in files)
    job = JOBS.add({"kind": p["action"], "items": items, "dest": {"share": dest, "path": p["dest"]["path"]},
                    "policy": p.get("conflict") or "keep_both", "policies": {}, "run_at": None, "by": by or "pipeline",
                    "pipeline": p["id"], "originals": p.get("originals") or "default",
                    "pkeys": {f"{f['share']}|{f['path']}": [f["key"], f["size"], f["mtime"]] for f in files},
                    "label": f"Pipeline: {p['name']} ({len(items)} file{'' if len(items) == 1 else 's'})",
                    "to_label": place_label(p["dest"]["share"], p["dest"]["path"]), "bytes_total": total})
    pipe_set(p["id"], last={"t": int(time.time()), "files": len(items), "bytes": total, "job": job["id"], "reason": reason})
    PIPE_REPORTS.add({"pipeline": p["id"], "name": p["name"], "by": by, "job": job["id"], "final": False,
                      "status": "running", "reason": reason, "files": len(items), "bytes": total,
                      "offline": offline, "from": ", ".join(place_label(s["share"], s["path"]) for s in p["sources"]),
                      "to": place_label(p["dest"]["share"], p["dest"]["path"])})
    log_event(by or "hub", "pipeline.started", p["name"], files=len(items), bytes=total, reason=reason)
    if p.get("notify", True):
        pipe_event(p, "started", f"{len(items)} file{'' if len(items) == 1 else 's'} ({storage.fmt(total)})")
    return job


def pipe_finalize():
    if JOBS is None or PIPE_REPORTS is None:
        return
    jobs = {j["id"]: j for j in JOBS.list()}
    for rep, j in PIPE_REPORTS.finalize(jobs):
        p = pipe_get(rep.get("pipeline"))
        done = set(j.get("done") or [])
        keys = j.get("pkeys") or {}
        PIPE_SEEN.mark(rep["pipeline"], [{"key": v[0], "size": v[1], "mtime": v[2]} for k, v in keys.items() if k in done])
        log_event("hub", "pipeline.finished", rep.get("name", ""), copied=rep.get("copied"), skipped=rep.get("skipped"),
                  failed=rep.get("failed"))
        if not p:
            continue
        last = dict(p.get("last") or {})
        last.update(status=rep["status"], copied=rep.get("copied"), failed=rep.get("failed"), ended=rep.get("ended"))
        pipe_set(p["id"], last=last)
        if rep.get("pause"):
            pipe_set(p["id"], enabled=False, paused={"t": int(time.time()), "why": f"{rep['failed']} of {rep['files']} files failed"})
            log_event("hub", "pipeline.paused", p["name"], failed=rep["failed"], files=rep["files"])
            pipe_event(p, "paused", f"Paused itself: {rep['failed']} of {rep['files']} files failed")
            continue
        if p.get("notify", True):
            pipe_event(p, "finished", f"{rep.get('copied', 0)} copied" + (f", {rep['skipped']} already there" if rep.get("skipped") else "")
                       + (f", {rep['held']} held by the virus check" if rep.get("held") else "")
                       + (f", {rep['failed']} failed" if rep.get("failed") else ""))
        if p.get("eject_after") and rep["status"] == "done" and not rep.get("failed"):
            vid = stargate_pipelines.drive_token(p["dest"]["share"]) or next(
                (stargate_pipelines.drive_token(s["share"]) for s in p["sources"] if stargate_pipelines.drive_token(s["share"])), None)
            if vid:
                try:
                    r = drive_eject(vid)
                    pipe_event(p, "ejected" if r.get("ok") else "eject_failed",
                               "Safe to unplug the drive" if r.get("ok") else (r.get("message") or "Couldn't eject the drive"))
                except Exception as e:
                    pipe_event(p, "eject_failed", str(e))


def pipe_fire(p, reason, only=None):
    """A trigger went off. Starts the run, or waits (up to 10 minutes) for a
    computer or drive it needs."""
    if not p.get("enabled", True) or p.get("paused"):
        return
    pipe_set(p["id"], fired=int(time.time()))
    try:
        pipe_run(p, by="pipeline", reason=reason, only=only)
        PIPE_PENDING.pop(p["id"], None)
    except LinkOffline as e:
        old = PIPE_PENDING.get(p["id"])
        if old and only is not None and old.get("only") is not None:
            only = sorted(set(old["only"]) | set(only))
        PIPE_PENDING[p["id"]] = {"reason": reason, "only": only, "until": old["until"] if old else time.time() + 600,
                                 "next": time.time() + 15, "why": str(e) or "Waiting for a computer or drive"}
    except Exception as e:
        PIPE_PENDING.pop(p["id"], None)
        pipe_set(p["id"], last={"t": int(time.time()), "files": 0, "bytes": 0, "note": str(e)[:200], "reason": reason})
        pipe_event(p, "failed", str(e)[:200])


PIPE_BUSY = set()  # pipelines with a start or a folder check in progress

# Keeping the hub PC awake while there's work (stargate_power). Optional:
# the "keep_awake" setting, off by default.
KEEP_AWAKE = None


def keep_awake():
    global KEEP_AWAKE
    if KEEP_AWAKE is None:
        KEEP_AWAKE = stargate_power.KeepAwake(enabled=bool((CFG or {}).get("keep_awake")))
    return KEEP_AWAKE


def keep_awake_tick():
    """From the wormhole loop (every 5 s): follows the setting (also when
    config.json is edited by hand) and what the hub has to do."""
    ka = keep_awake()
    ka.set_enabled(bool(CFG.get("keep_awake")))
    ka.want("transfers", bool(JOBS and JOBS.busy()))
    ka.want("wormholes", bool(PIPE_PENDING or PIPE_BUSY))
    ka.tick()


def pipe_async(pid, fn, *args):
    """Run fn in the background, one at a time per pipeline, so a slow or
    vanished computer never holds up the other pipelines' triggers."""
    with PIPE_LOCK:
        if pid in PIPE_BUSY:
            return False
        PIPE_BUSY.add(pid)

    def go():
        try:
            fn(*args)
        except Exception as e:
            print(f"  ! Pipeline: {e}")
        finally:
            with PIPE_LOCK:
                PIPE_BUSY.discard(pid)
    threading.Thread(target=go, name="stargate-pipeline", daemon=True).start()
    return True


def pipe_fire_async(p, reason, only=None):
    if not pipe_async(p["id"], pipe_fire, p, reason, only):
        # already starting or checking: queue this trigger as a retry instead of dropping it
        PIPE_PENDING.setdefault(p["id"], {"reason": reason, "only": only, "until": time.time() + 600,
                                          "next": time.time() + 15, "why": "Waiting for the previous check"})


def pipe_watch_tick(p, now, force=False):
    """Folder trigger: look at the folder and fire for files that arrived
    and have stopped changing."""
    t = p["trigger"]
    share = resolve_place(t["share"])
    w = PIPE_WATCH.get(p["id"])
    where = (share, t["path"], t.get("settle"))
    state_file = os.path.join(SECRETS_DIR, "watch", f"{p['id']}.json")
    if not w or w["where"] != where:
        w = PIPE_WATCH[p["id"]] = {"watch": stargate_pipelines.Watch(t.get("settle", 30)), "where": where, "next": 0}
        try:
            with open(state_file, encoding="utf-8") as f:
                saved = json.load(f)
            if saved.get("where") == [t["share"], t["path"]]:
                w["watch"].load(saved)
        except (OSError, ValueError):
            pass
    if not share or (now < w["next"] and not force):
        return
    w["next"] = now + (int(CFG.get("watch_seconds") or 10) if not link_share(share) else int(CFG.get("watch_link_seconds") or 30))
    try:
        files = walk_files(share, t["path"])
    except (LinkOffline, LinkError, FileNotFoundError, PathError, OSError):
        return
    first = w["watch"].known is None
    ready = w["watch"].feed({rel: (size, mtime) for rel, size, mtime in files}, now)
    if first or ready:
        try:
            os.makedirs(os.path.dirname(state_file), exist_ok=True)
            write_json(state_file, {"where": [t["share"], t["path"]], **w["watch"].dump()}, private=True)
        except OSError:
            pass
    if ready:
        # Watching the folder the files come from: send only those files.
        src = p["sources"][0] if p["sources"] else {"share": t["share"], "path": t["path"]}
        if src["share"] == t["share"] and (not src["path"] or (t["path"] + "/").startswith(src["path"] + "/")):
            inner = t["path"][len(src["path"]):].strip("/")
            only = ["/".join(x for x in (inner, r) if x) for r in ready]
        else:
            only = None
        log_event("hub", "pipeline.folder", p["name"], files=len(ready))
        pipe_fire(p, "folder", only=only)


def pipe_watch_prime(p):
    """Take the watched folder's first look now (in the background), so the
    files there when it was approved are the starting point."""
    if p["trigger"]["type"] == "folder":
        PIPE_WATCH.pop(p["id"], None)
        try:
            os.remove(os.path.join(SECRETS_DIR, "watch", f"{p['id']}.json"))
        except OSError:
            pass
        threading.Thread(target=lambda: pipe_watch_tick(pipe_get(p["id"]) or p, time.time(), force=True),
                         daemon=True).start()


def pipeline_loop():
    """Watches every trigger (every 5 s): devices coming online, drives
    plugged in, schedules, watched folders, and runs waiting for a computer."""
    online_before, before = None, time.time()
    while True:
        time.sleep(5)
        try:
            now = time.time()
            pipe_init()
            pipe_finalize()
            drives_offline_links()
            online = {l["id"] for l in LINKS.summary(include_cloud=False) if l["online"]}
            came = online - online_before if online_before is not None else set()
            # It came online somewhere since the last look: count it from then,
            # so a computer that was already back when a pipeline was approved
            # doesn't set it off a few seconds later.
            arrived = {lid: before for lid in came}
            online_before, before = online, now
            while True:  # a computer that said hello again came back, however short its absence
                try:
                    lid, t_arr = LINK_ARRIVED.get_nowait()
                    arrived[lid] = t_arr
                except queue.Empty:
                    break
            drive_kinds = []
            while True:
                try:
                    drive_kinds.append(DRIVE_QUEUE.get_nowait())
                except queue.Empty:
                    break
            plugged = {vid for kind, dev, vid in drive_kinds if kind == "connected"}
            try:
                autobackup_tick(now)
            except Exception as e:  # noqa: BLE001 - never stops the wormholes
                print(f"  ! automatic backup: {e}")
            try:
                keep_awake_tick()
            except Exception as e:  # noqa: BLE001 - never stops the wormholes
                print(f"  ! keep awake: {e}")
            for p in pipelines():
                if not p.get("enabled", True) or p.get("paused"):
                    continue
                t = p["trigger"]
                if t["type"] == "device" and t.get("dev") in arrived and stargate_pipelines.cooled(p, now) \
                        and arrived[t["dev"]] > (p.get("acked_at") or 0):
                    pipe_fire_async(p, "device")
                elif t["type"] == "drive" and t.get("drive") in plugged and stargate_pipelines.cooled(p, now):
                    pipe_fire_async(p, "drive")
                elif t["type"] == "schedule" and p.get("next") and p["next"] <= now:
                    if not p.get("acked") and p.get("dry"):
                        pipe_set(p["id"], next=stargate_pipelines.next_run(p, after=now + 60))
                        continue
                    pipe_set(p["id"], next=stargate_pipelines.next_run(p, after=now + 60))
                    pipe_fire_async(p, "schedule")
                elif t["type"] == "folder" and p.get("acked") and p["id"] not in PIPE_BUSY:
                    pipe_async(p["id"], pipe_watch_tick, p, now)
            for pid in list(PIPE_PENDING):
                w = PIPE_PENDING[pid]
                p = pipe_get(pid)
                if not p or now > w["until"]:
                    PIPE_PENDING.pop(pid, None)
                    if p:
                        pipe_set(pid, last={"t": int(now), "files": 0, "bytes": 0, "note": w.get("why") or "Couldn't start",
                                            "reason": w["reason"]})
                        pipe_event(p, "failed", (w.get("why") or "Couldn't start") + ". It will try again next time.")
                    continue
                if now >= w["next"] and pid not in PIPE_BUSY:
                    w["next"] = now + 15

                    def retry(p=p, w=w, pid=pid):
                        try:
                            pipe_run(p, by="pipeline", reason=w["reason"], only=w.get("only"))
                            PIPE_PENDING.pop(pid, None)
                        except LinkOffline as e:
                            w["why"] = str(e) or w.get("why")
                        except Exception as e:
                            PIPE_PENDING.pop(pid, None)
                            pipe_event(p, "failed", str(e)[:200])
                    pipe_async(pid, retry)
            for pid in [k for k in PIPE_WATCH if not pipe_get(k)]:
                PIPE_WATCH.pop(pid, None)
        except Exception as e:
            print(f"  ! Pipelines: {e}")


def pipelines_state(role="full"):
    pipe_init()
    pipe_finalize()
    jobs = {j["id"]: j for j in JOBS.list()}
    out = []
    for p in pipelines():
        x = dict(p)
        last = dict(p.get("last") or {})
        j = jobs.get(last.get("job"))
        if j:
            last.update(status=j["status"], done=j.get("files_done", 0), errors=len(j.get("errors") or []))
        x["last"] = last or None
        x["from_label"] = ", ".join(place_label(s["share"], s["path"]) for s in p["sources"]) or (
            "Phone camera" if p["trigger"]["type"] == "phone" else "")
        x["to_label"] = place_label(p["dest"]["share"], p["dest"]["path"])
        x["needs_review"] = not p.get("acked")
        x["waiting"] = (PIPE_PENDING.get(p["id"]) or {}).get("why")
        if p.get("dry"):
            x["dry_report"] = PIPE_REPORTS.get(p["dry"])
        live = next((j for j in jobs.values() if j.get("pipeline") == p["id"] and j["status"] in ("queued", "running", "paused")), None)
        if live:
            x["running"] = {"status": live["status"], "bytes_done": live["bytes_done"], "bytes_total": live["bytes_total"],
                            "files_done": live.get("files_done", 0), "files_total": live.get("files_total", 0)}
        x["seen"] = PIPE_SEEN.count(p["id"])
        x.pop("phone_ids", None)
        out.append(x)
    devs = STATE.devices()
    phones = [{"id": k, "name": d.get("name")} for k, d in devs.items() if d.get("app") == "android"]
    links = [{"id": l["id"], "name": l["name"], "online": l["online"]} for l in LINKS.summary(include_cloud=False)]
    approved = [{"id": d["id"], "name": d["name"], "readonly": d["readonly"], "connected": d["connected"],
                 "dev_name": d["dev_name"] or d["last_dev_name"]} for d in drives_state()["drives"] if d["approved"]]
    with PIPE_LOCK:
        events = [dict(e) for e in PIPE_EVENTS]
    return {"pipelines": out, "reports": PIPE_REPORTS.list(limit=40), "events": events,
            "phones": phones, "computers": links, "drives": approved, "pause_at": stargate_pipelines.PAUSE_AT,
            "templates": stargate_pipelines.templates(phones, approved, CFG.get("upload_share")),
            "map": CFG.get("wormhole_map") or [], "can_edit": role == "full"}


def phone_pipelines(dev_id):
    """What the phone app should run now (it asks on home Wi-Fi)."""
    pipe_init()
    out = []
    for p in pipelines():
        t = p["trigger"]
        if t["type"] != "phone" or t.get("dev") != dev_id or not p.get("enabled", True) or p.get("paused"):
            continue
        dest = resolve_place(p["dest"]["share"])
        out.append({"id": p["id"], "name": p["name"], "dry": not p.get("acked"), "due": stargate_pipelines.cooled(p),
                    "share": dest, "path": p["dest"]["path"], "layout": p.get("layout", "date"),
                    "photos": p["phone"]["photos"], "videos": p["phone"]["videos"], "from": p["phone"]["from"],
                    "when": p["phone"]["when"], "conflict": p.get("conflict", "skip"),
                    "since": p.get("phone_since") or 0, "reset": p.get("phone_reset") or 0})
    return out


def utf8_output():
    """Print UTF-8 whatever the system's code page. On Windows, output that
    goes to a file (the Stargate window starts the hub with its output in
    .secrets/hub.log) uses the ANSI code page, which can't encode the pairing
    QR code's block characters: the hub then crashed at start, silently.

    And a line at a time. Output to a file was kept in 8 KB pieces, so
    hub.log was hours behind and lost its last lines when the hub was stopped."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
        try:
            if stream is not None:
                stream.reconfigure(line_buffering=True)
        except (AttributeError, ValueError, OSError):
            pass


# ================================================================ The connection switch

def offline():
    """The hub's "connection" is off: only a browser on this computer can
    reach it (the home-network listener is closed, the network drive and the
    remote channel are stopped, linked computers and phones can't connect)."""
    return CFG.get("connection") is False and not CFG.get("_away")


class Listener:
    """The hub's web listener. Turning the connection off closes the
    home-network socket and listens on 127.0.0.1 only; turning it on again
    opens it on the configured address."""

    def __init__(self):
        self.lock = threading.Lock()
        self.srv = None
        self.addr = None
        self.stopped = threading.Event()

    def setup(self, https, cert, key):
        self.https, self.cert, self.key = https, cert, key

    def want_addr(self):
        bind = CFG.get("bind", "0.0.0.0")
        return "127.0.0.1" if offline() else bind

    def _make(self, addr):
        if self.https:
            srv = TLSServer((addr, CFG["_port"]), Handler)
            srv.contexts = MTLS_CTX
        else:
            srv = Server((addr, CFG["_port"]), Handler)
        return srv

    def start(self):
        with self.lock:
            self.addr = self.want_addr()
            self.srv = self._make(self.addr)
            threading.Thread(target=self.srv.serve_forever, name="stargate-web", daemon=True).start()

    def apply(self):
        """Rebind if the connection switch changed. The request that flipped
        it came over loopback, so this browser keeps working."""
        with self.lock:
            want = self.want_addr()
            if want == self.addr:
                return
            old = self.srv
            old.shutdown()
            old.server_close()
            for i in range(50):
                try:
                    self.srv = self._make(want)
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise OSError("Couldn't listen again on port %d" % CFG["_port"])
            self.addr = want
            threading.Thread(target=self.srv.serve_forever, name="stargate-web", daemon=True).start()

    def stop(self):
        self.stopped.set()


LISTEN = Listener()
_DRIVE_ARGS = {}


def start_network_drive():
    global DRIVE
    if DRIVE is not None or offline():
        return None
    try:
        import types
        import stargate_drive
        DRIVE = stargate_drive.start(types.SimpleNamespace(
            cfg=CFG, state=STATE, limiter=LIMITER, is_lan=is_lan, host_allowed=host_allowed,
            send2trash=send2trash if HAVE_TRASH else None, app_dir=APP_DIR,
            drive_port=CFG["_drive_port"], cert=LISTEN.cert, key=LISTEN.key, landing=LANDING,
            contexts=MTLS_CTX, handshake_mode=handshake_mode, cert_owner=cert_owner,
            transition=mtls_transition_until, trash=drive_trash, access=access_level, guard=guard_blocked,
            guard_note=lambda user, what: guard_note(drive_user_dev(user), what)))
        return f"Network drive (for laptops): https://{lan_ips()[0]}:{CFG['_drive_port']}/"
    except ImportError:
        return "Network drive is off: install it with  python -m pip install -r requirements.txt"
    except OSError as e:
        return f"Network drive couldn't start on port {CFG['_drive_port']}: {e.strerror}"


def stop_network_drive():
    global DRIVE
    d, DRIVE = DRIVE, None
    if d is not None:
        try:
            d.stop()
        except Exception:
            pass


def set_connection(on):
    """The browser's Start/Stop connection button (and the setting at start)."""
    CFG["connection"] = bool(on)
    save_cfg()
    if on:
        LISTEN.apply()
        if CFG.get("network_drive") and CFG.get("https"):
            start_network_drive()
    else:
        stop_network_drive()
        ch = CHANNEL
        if ch:
            try:
                ch.shutdown()
                ch.server_close()
            except Exception:
                pass
        LISTEN.apply()
    log_event(None, "connection.on" if on else "connection.off")


def _running_here():
    """Is Stargate (the hub, or this computer's page) running on this computer?"""
    for port in {int(os.environ.get("STARGATE_PORT") or CFG.get("port", 8765)),
                 int(os.environ.get("STARGATE_CONTROL_PORT") or CFG.get("control_port") or stargate_control.CONTROL_PORT)}:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            pass
    return False


def _ask_passphrase(prompt, twice=False):
    import getpass
    p = os.environ.get("STARGATE_BACKUP_PASSPHRASE") or getpass.getpass(prompt)
    if twice and not os.environ.get("STARGATE_BACKUP_PASSPHRASE") and getpass.getpass("Type it again: ") != p:
        sys.exit("The two didn't match. Nothing was saved.")
    return p


def cmd_backup(args):
    import stargate_backup
    print("A backup holds the hub's settings and keys (paired devices, linked computers, guest links, the vault's")
    print("keys, albums, wormholes). It never holds what's in your folders" +
          (", and here it includes the search index." if args.include_index else ", or the search index (add --include-index)."))
    print("Lose this PC, the file AND the passphrase together and you start over. Keep a copy off this PC:")
    print("the file is encrypted, so a cloud drive or a USB stick is fine.\n")
    p = _ask_passphrase(f"Passphrase for the backup (at least {stargate_backup.MIN_PASSPHRASE} characters): ", twice=True)
    dst = args.backup
    if os.path.isdir(dst):
        dst = os.path.join(dst, stargate_backup.file_name())
    try:
        c = stargate_backup.export(DATA_DIR, SECRETS_DIR, dst, p, args.include_index, VERSION)
    except stargate_backup.BackupError as e:
        sys.exit(str(e))
    print(f"Saved {dst} ({c['size'] // 1024 + 1} KB, {c['files']} files).")


def cmd_restore(args):
    import stargate_backup
    if _running_here():
        sys.exit("Stop Stargate on this computer first (Menu > This computer > Stop), then restore.")
    p = _ask_passphrase("Passphrase of the backup: ")
    try:
        plan = stargate_backup.inspect(DATA_DIR, SECRETS_DIR, args.restore, p)
    except stargate_backup.BackupError as e:
        sys.exit(f"{e} Nothing was changed.")
    confirm = ""
    if plan["identity"] == "other":
        if not args.replace:
            sys.exit("This computer already has a different hub or link. Nothing was changed.\n"
                     "To replace it, run this again with --replace (what's here is saved first).")
        confirm = os.environ.get("STARGATE_RESTORE_CONFIRM") or input(f'Type "{stargate_backup.CONFIRM}" to go ahead: ')
    try:
        r = stargate_control.restore_here(sys.modules[__name__], args.restore, p, confirm)
    except stargate_backup.BackupError as e:
        sys.exit(f"{e}")
    print(f"Restored the hub from the backup made {r['made']} ({r['shares']} shared folders).")
    if r.get("saved"):
        print(f"What was here before is saved in {r['saved']} (same passphrase).")
    for n in r["missing"]:
        print(f"  ! Folder \"{n}\" isn't on this computer. It's kept and shown as missing; plug in its drive,")
        print("    or change it in Menu > This computer.")
    print("Google Drive (if you used it) needs signing in again. Start Stargate as usual; devices reconnect by themselves.")


def main():
    global CFG, STATE, DRIVE, LANDING, LINKS
    utf8_output()
    ap = argparse.ArgumentParser(description="Stargate")
    ap.add_argument("--pair", action="store_true", help="print a one-time pairing QR code")
    ap.add_argument("--set-pin", action="store_true", help="change the PIN")
    ap.add_argument("--devices", action="store_true", help="list paired devices")
    ap.add_argument("--revoke", metavar="ID", help="log out a device (or 'all')")
    ap.add_argument("--trust-ca", action="store_true", help="trust the hub certificate on this computer")
    ap.add_argument("--link", nargs="+", metavar="CODE",
                    help="link this computer to a hub so its shared folders show up there")
    ap.add_argument("--unlink", action="store_true", help="stop sharing this computer's folders with the hub")
    ap.add_argument("--share", metavar="FOLDER", help="add a folder to this computer's shared folders")
    ap.add_argument("--as", dest="share_as", metavar="NAME", help="name to show for --share")
    ap.add_argument("--away", action="store_true",
                    help="on a linked laptop: let your phone connect straight to it while the hub is away")
    ap.add_argument("--writable", action="store_true",
                    help="with --share on a linked computer: let the hub add files to that folder (read-write)")
    ap.add_argument("--remote-link", action="store_true",
                    help="hub: a one-time link code for a remote computer that can only dial out (a cloud VM)")
    ap.add_argument("--remote-approve", metavar="ID", help="hub: approve a remote computer that linked over the channel")
    ap.add_argument("--remote-remove", metavar="ID",
                    help="hub: remove a remote computer's access (its certificate and its tailnet node), and check both")
    ap.add_argument("--remote-status", action="store_true", help="hub: the remote channel, its computers and removals")
    ap.add_argument("--backup", metavar="FILE",
                    help="hub: save an encrypted backup of the hub's settings and keys (not your files) to FILE")
    ap.add_argument("--include-index", action="store_true", help="with --backup: include the search index too")
    ap.add_argument("--restore", metavar="FILE",
                    help="put a hub back from a backup file (with Stargate stopped); devices reconnect by themselves")
    ap.add_argument("--replace", action="store_true",
                    help="with --restore: allow replacing a different hub or linked computer (asks you to type it)")
    ap.add_argument("--send", nargs="+", metavar="FILE",
                    help="send files (and folders) to the hub, through its virus check: from a linked computer, "
                         "or on the hub itself into its upload folder. Stargate must be running.")
    ap.add_argument("--service", action="store_true",
                    help="run in the background as started by the Stargate shortcut: the hub, or on any other "
                         "computer the link to the hub plus its page at http://127.0.0.1:8764")
    args = ap.parse_args()

    fresh = not os.path.exists(CONFIG_PATH)
    if (fresh and os.path.exists(LINK_PATH) and not args.service
            and not (args.link or args.share or args.unlink or args.restore or args.backup or args.send)):
        # A linked computer whose config.json is gone (a VM
        # rebuilt from a backup of .secrets only) used to start as a brand-new
        # hub, listening on the network: the opposite of what it was. Stop
        # before anything is written. A linked computer fails closed.
        sys.exit(f"This computer is linked to a hub ({LINK_PATH} exists) but {CONFIG_PATH} is missing,\n"
                 "so Stargate won't start (it would start as a new hub). Put config.json back\n"
                 "(on the vm-outbound VM: from your backup, or setup-vm.sh writes a new one), or\n"
                 "run  stargate.py --unlink  if this computer should stop being linked.")
    CFG, created = load_config()
    if CFG.get("mode") == "outpost":
        sys.exit('"mode": "outpost" was replaced: the VM can only dial out, so it now runs as a\n'
                 'linked computer with "remote_profile": "vm-outbound". See deploy/vm-outbound/README.md.')
    if CFG.get("remote_profile") not in (None, "", stargate_remote.PROFILE):
        sys.exit(f'Unknown "remote_profile": {CFG.get("remote_profile")!r}. The only one is "{stargate_remote.PROFILE}".')
    if CFG.get("remote_profile") and (args.away or args.writable or CFG.get("away_mode")):
        sys.exit("The vm-outbound profile has no away mode and no read-write folders (only its Inbox takes files).")
    if args.restore:
        return cmd_restore(args)
    if args.backup:
        return cmd_backup(args)
    if args.send:
        import stargate_send
        sys.exit(stargate_send.cmd_send(sys.modules[__name__], args.send))
    if args.link or args.share or args.unlink:
        return cmd_link(args, fresh)
    link = load_link()
    if link and link.get("remote_profile") and CFG.get("remote_profile") != stargate_remote.PROFILE:
        # This link was made by the vm-outbound profile, but the
        # settings no longer say so. Any other way of starting would listen
        # (a hub, or a member's own page), so don't start at all.
        sys.exit(f'This computer was linked as a remote computer ("remote_profile": "{link["remote_profile"]}"),\n'
                 f'but {CONFIG_PATH} doesn\'t have that setting, so Stargate won\'t start: it would listen.\n'
                 'Put back the vm-outbound config.json (from your backup, or run setup-vm.sh again).')
    if CFG.get("remote_profile"):
        # vm-outbound never runs as a hub (that would listen): linked, or nothing.
        if not link:
            sys.exit("vm-outbound: not linked to a hub yet. Run  stargate.py --link FH1-...  with the code from the hub first.")
        mark_link_remote()
        ensure_secrets_dir()
        start_viewcache()
        return run_linked(link)
    if args.service and not args.away and computer_role(CFG, link) != "hub":
        # A member (or a computer that hasn't chosen yet), with its page.
        ensure_secrets_dir()
        if link:
            start_viewcache()
        return stargate_control.MemberService(sys.modules[__name__]).run()
    if args.away:
        start_away(link)
    elif CFG.get("mode") == "linked" and link:
        ensure_secrets_dir()
        start_viewcache()
        return run_linked(link)
    if link and not args.away and not (args.set_pin or args.devices or args.revoke or args.trust_ca or args.pair
                                       or args.remote_link or args.remote_approve or args.remote_remove
                                       or args.remote_status):
        # A computer that's linked to a hub is never itself a
        # hub. (Becoming the hub, or --unlink, removes the link first.) If its
        # settings say otherwise, they were lost or replaced: fail closed.
        sys.exit(f"This computer is linked to a hub ({LINK_PATH} exists), but its settings don't say so\n"
                 f'({CONFIG_PATH} has no "mode": "linked"), so Stargate won\'t start as a hub.\n'
                 "Put your config.json back, or run  stargate.py --unlink  if it should stop being linked.")
    if not CFG.get("https") and not CFG.get("allow_insecure_http"):
        sys.exit('Refusing to run without encryption. Set "https": true in config.json '
                 '(or, if you really mean it, "allow_insecure_http": true).')
    if CFG.get("https") and not HAVE_CRYPTO:
        sys.exit("Encryption needs the 'cryptography' package:  python -m pip install -r requirements.txt\n"
                 "Stargate won't run unencrypted, so other people on your network can't read your files.")
    peers = []
    for p in CFG.get("peers", []):
        if str(p.get("url", "")).startswith("https://"):
            peers.append(p)
        else:
            print(f"  ! Ignoring peer {p.get('name') or p.get('url')}: its address must start with https://")
    CFG["_peers"] = peers
    CFG["_port"] = int(os.environ.get("STARGATE_PORT") or CFG.get("port", 8765))
    CFG["_drive_port"] = int(os.environ.get("STARGATE_DRIVE_PORT") or CFG.get("drive_port", 8766))
    ensure_secrets_dir()
    check_secrets_private()
    stargate_control.clear_backups(sys.modules[__name__])
    STATE = State()
    remote_cmd = args.remote_link or args.remote_approve or args.remote_remove or args.remote_status
    if channel_cfg():
        bad = channel_problems(CFG)
        if bad:
            sys.exit("The remote channel's settings aren't safe to run with, so Stargate won't start:\n  - "
                     + "\n  - ".join(bad))
    if not (args.set_pin or args.devices or args.revoke or args.trust_ca or args.pair or remote_cmd):
        start_viewcache()

    if args.set_pin:
        return cmd_set_pin()
    if args.devices:
        return cmd_devices()
    if args.revoke:
        n = STATE.revoke(args.revoke)
        return print(f"Logged out {n} device(s).")
    if args.trust_ca:
        return cmd_trust_ca()
    if args.pair:
        return cmd_pair()
    if remote_cmd:
        LINKS = LinkBroker(STATE)
        return cmd_remote(args)

    first_pin = None
    if not STATE.data.get("pin_hash"):
        legacy = CFG.pop("pin", None)
        first_pin = str(legacy) if legacy else "".join(secrets.choice("0123456789") for _ in range(6))
        STATE.set_pin(first_pin)
        if not CFG.get("_no_save"):
            write_json(CONFIG_PATH, {k: v for k, v in CFG.items() if not k.startswith("_")})
    elif "pin" in CFG:
        # A PIN typed into config.json replaces the stored one, then is removed.
        STATE.set_pin(str(CFG.pop("pin")))
        if not CFG.get("_no_save"):
            write_json(CONFIG_PATH, {k: v for k, v in CFG.items() if not k.startswith("_")})
        print("  PIN updated from config.json (now stored as a hash).")

    import stargate_scan
    scanner = stargate_scan.find_scanner(CFG)
    LINKS = LinkBroker(STATE)
    LINKS.guard = link_guard
    try:
        adopt_phone_links()
    except Exception as e:  # never stops the hub starting
        print(f"  ! Couldn't match phones to their folder links: {e}")
    global CLIP, APP_TOKEN, TRASH, COLL, SCRUB
    TRASH = stargate_trash.Records(os.path.join(SECRETS_DIR, "trash.json"), write_json)
    global VERSIONS, GUARD
    VERSIONS = stargate_versions.Versions(os.path.join(SECRETS_DIR, "versions.json"), write_json)
    GUARD = stargate_versions.Guard(os.path.join(SECRETS_DIR, "guard.json"), write_json)
    SCRUB = stargate_scrub.Report(os.path.join(SECRETS_DIR, "scrub.json"), write_json)
    global HISTORY
    HISTORY = storage.History(os.path.join(SECRETS_DIR, "storage-history.json"), write_json)
    COLL = stargate_collections.Collections(os.path.join(SECRETS_DIR, "collections.json"), write_json)
    if CFG.get("clipboard", True):
        CLIP = stargate_clip.Clipboard(hours=float(CFG.get("clipboard_hours") or 24))
    if not CFG.get("_away"):
        APP_TOKEN = secrets.token_urlsafe(32)
        write_durable(os.path.join(SECRETS_DIR, "app-token"), APP_TOKEN, 0o600)
    LANDING = stargate_scan.Landing(CFG["landing_dir"], scanner, bool(CFG.get("require_scan", True)), landing_deliver)
    LANDING.on_change = lambda: (LIVE.publish_landing(), LIVE.nudge())  # Airlock and folders update live
    LANDING.before_replace = drive_before_replace  # a save over the drive keeps the file it replaces
    global UPLOADS, JOBS, INDEX, IS_HUB
    get_hashes()
    UPLOADS = Uploads(CFG["landing_dir"])
    global SEARCH
    try:
        SEARCH = stargate_search.SearchIndex(os.path.join(SECRETS_DIR, "search.db"))
        if not CFG.get("index_contents") and SEARCH.has_text():
            SEARCH.clear_text()  # content search was turned off: the words go too
            print("  Search: removed document text from the index (content search is off).")
        if not CFG.get("ocr") and SEARCH.has_ocr():
            SEARCH.clear_ocr()  # Text in photos was turned off: its words go too
            print("  Search: removed the words read from photos (Text in photos is off).")
        threading.Thread(target=search_reader, name="stargate-search", daemon=True).start()
    except Exception as e:
        print(f"  ! Search index unavailable ({e}); searching folders directly instead.")
    INDEX = HubIndex()
    IS_HUB = True
    JOBS = Jobs(os.path.join(SECRETS_DIR, "jobs.json"), run_job)
    if not CFG.get("_away"):
        threading.Thread(target=offload_scheduler, name="stargate-offload", daemon=True).start()
        start_drive_monitor()
        start_resources(hub_busy)
        threading.Thread(target=pipeline_loop, name="stargate-pipelines", daemon=True).start()
        threading.Thread(target=maintenance, name="stargate-maintenance", daemon=True).start()
        threading.Thread(target=scrub_loop, name="stargate-scrub", daemon=True).start()
        threading.Thread(target=medium_backfill, name="stargate-medium", daemon=True).start()
        start_smart()
        start_ocr()
        threading.Thread(target=watch_config, name="stargate-config", daemon=True).start()
        global CLOUD, PROTON
        CLOUD = make_cloud()
        CLOUD.start()
        PROTON = make_proton()
    if scanner:
        scan_msg = f"Incoming files are virus-scanned by {scanner.name} before they reach a folder."
    elif CFG.get("require_scan", True):
        scan_msg = ("! No virus scanner found. Incoming files wait in the landing zone until you release them\n"
                    "    (install ClamAV, or set \"scanner\" in config.json).")
    else:
        scan_msg = "! No virus scanner found. Incoming files are delivered unscanned."

    if CFG.get("https"):
        hub_cert = away_hub_cert() if CFG.get("_away") else None
        if hub_cert:
            cert, key = hub_cert  # signed by the hub, so the phone already trusts it
            fp = None
            if link and os.path.exists(link.get("ca_file", "")):
                global CA_CERT
                CA_CERT = link["ca_file"]  # "Set up this device" then offers the hub's own certificate
        else:
            cert, key, fp = ensure_certs()
        if CFG.get("_away"):
            CFG["_away"]["own_ca"] = not hub_cert
        # Device certificates are signed by the hub's CA. In away mode that's
        # the real hub's CA (copied here when linking), not this laptop's.
        global MTLS_CTX
        client_ca = (link or {}).get("ca_file") if CFG.get("_away") else CA_CERT
        if stargate_mtls and client_ca and os.path.exists(client_ca):
            MTLS_CTX = stargate_mtls.contexts(cert, key, client_ca)
        else:
            MTLS_CTX = stargate_mtls.contexts(cert, key) if stargate_mtls else {}
        setup_client_certs()
        if channel_cfg():
            start_channel()
    else:
        fp = None
        cert = key = None
    LISTEN.setup(bool(CFG.get("https")), cert, key)
    # The network drive starts before the web listener answers, so a request
    # that arrives the moment the hub is up never finds it missing.
    drive_msg = None
    if CFG.get("network_drive") and CFG.get("https"):
        drive_msg = start_network_drive()
    LISTEN.start()
    if args.service and not CFG.get("role"):
        CFG["role"] = "hub"  # the launcher started it as the hub: remember the choice
        save_cfg()
    if not CFG.get("_away"):
        threading.Timer(2, lambda: stargate_control.hub_clip_apply(sys.modules[__name__])).start()

    urls = base_urls()
    print()
    if CFG.get("_away"):
        print(f"  Away mode: your phone can connect straight to '{CFG['name']}' while {CFG['_away']['hub']} is away.")
    print(f"  Stargate '{CFG['name']}' is running")
    if created:
        print(f"  Settings: {CONFIG_PATH}")
    print("  Shared folders (the only folders paired devices can see):")
    for n, p in CFG["_shares"].items():
        print(f"    - {n}: {p}")
    if set(CFG["_shares"]) <= {CFG.get("upload_share")}:
        print("    Only the upload folder is shared. Add others in the browser: Menu > This computer")
        print(f"    or under \"shares\" in {CONFIG_PATH}.")
    print("  Address on your Wi-Fi:")
    for u in urls:
        print(f"    {u}")
    if drive_msg:
        print(f"  {drive_msg}")
    if channel_cfg():
        print(f"  Remote channel (for a computer that can only dial out): {channel_address()}:{channel_port()},")
        print("    on the overlay only, linked computers with their certificate only. See --remote-status.")
    print(f"  {scan_msg}")
    if first_pin:
        print(f"\n  Your PIN is {first_pin}  (shown once; change it with:  python stargate.py --set-pin)")
    if fp:
        print(f"  Certificate fingerprint starts with {fp}")
        print("  First time on a phone? After logging in, open the menu > 'Set up this device'.")
    if mtls_on():
        until = mtls_transition_until()
        print("  Device certificates: required on every connection" + (
            f" (devices paired earlier can connect without one until {time.strftime('%b %d', time.localtime(until))})"
            if until else "") + ".")
    if not STATE.devices():
        cmd_pair()  # a pairing QR opens the door to new devices, so only when there are none yet
    else:
        print("  To pair a phone: Menu > Pair a shuttle (Pair a phone) in the browser, or  python stargate.py --pair")
    if offline():
        print("  ! Connection is OFF: only this computer's own browser can open Stargate (https://localhost:"
              f"{CFG['_port']}). Turn it on in Stargate > This computer.")
    print("  Press Ctrl+C to stop.\n")
    try:
        while not LISTEN.stopped.wait(1):
            pass
        print("Stopped from the browser (This computer > Stop Stargate).")
    except KeyboardInterrupt:
        print("Stopped.")


stargate_guests.bind(sys.modules[__name__])  # the guest routes reach this module's state as sg


if __name__ == "__main__":
    main()
