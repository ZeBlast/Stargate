"""Google Drive for Stargate, through rclone (https://rclone.org, MIT licence).

Off until you turn it on (Menu > Cloud accounts). Only the hub runs it:
phones and laptops never talk to Google, the hub fetches what they ask for.

Each Google account shows up as one more device whose folders can be
browsed, viewed, searched and copied like a linked laptop's. The hub's
LinkBroker hands requests for it to a CloudAccount here instead of sending
them to a laptop, so everything that works with a laptop's folders works
with Drive folders too, through the same code.

What reaches Google: the sign-in, one request for the account's email
right after it (the only call made without rclone, which can't say
which account it signed in to; the email names the account when no name
was typed), requests to list the Drive folders you picked, downloads of Drive files you open or copy, and the files you choose
to copy to Drive. Nothing else: no names or files from your computers, no
search words (search runs on the hub's own index).

Permissions: Read only asks Google for drive.readonly; Read and write
asks for the full "drive" scope, because no narrower Google scope can reach
folders you already have. The sign-in screen says so before Google's page
opens. Experimental: "Stargate folder only" asks for drive.file, Google's
narrowest permission: Stargate makes one folder, "Stargate", and Google lets
it see only what it put there. Your other Drive files stay out of its reach.

Sign-in tokens live in .secrets/cloud.json, encrypted with Windows' own
per-user protection (DPAPI) on Windows. On macOS and Linux they're a plain
(base64, not encrypted) file that only the hub's user account can read. rclone receives them through environment
variables for each run and never writes a config file (--config "").
"""
import base64
import datetime
import errno
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import stargate_proc  # every child program starts without a console window
from stargate_opening import OPENING
import threading
import time

PROVIDER = "Google Drive"
SCOPES = {"read": "drive.readonly", "write": "drive", "app": "drive.file"}
WRITE_ACCESS = ("write", "app")
APP_FOLDER = "Stargate"   # "Stargate folder only": the one folder such an account works in
# What each choice asks Google for, in Google's own words, shown before
# the sign-in page opens. There's no narrower scope that works: drive.file
# only reaches files this app created or was handed one by one, so it can't
# browse the folders you already have. Stargate only touches the folders you
# pick, but Google's permission itself covers the whole Drive.
SCOPE_WORDS = {
    "read": ("drive.readonly", "See and download all your Google Drive files",
             "Google's narrowest permission that can browse existing folders. Stargate can't change anything."),
    "write": ("drive", "See, edit, create and delete all of your Google Drive files",
              "Needed for copying to Drive and deleting there; no narrower Google permission can do this for folders "
              "you already have. Stargate only uses the folders you pick, but the permission covers your whole Drive. "
              "Choose Read only if viewing and copying from Drive is enough."),
    "app": ("drive.file", "See, edit, create and delete only the specific Google Drive files you use with this app",
            "Google's narrowest permission. Stargate makes a folder called “Stargate” in your Drive and can only see "
            "and change what it put there; everything else in your Drive stays invisible to it. Files you add to that "
            "folder from Drive's own website aren't visible to Stargate either."),
}
TOKEN_STORAGE = ("encrypted with Windows' protection for your user account (DPAPI)" if os.name == "nt" else
                 "in a plain file (.secrets/cloud.json) that only the hub's user account can read: not encrypted, so "
                 "anyone who can read that account's files can use them")
LIST_TTL = 30            # seconds a folder listing is reused
ABOUT_TTL = 120          # seconds Drive's quota answer is reused
CHECK_EVERY = 300        # seconds between "still signed in and online?" checks
SMALL = 64 << 20         # files up to this size are fetched whole for details/fingerprints
THUMB_MAX = 40 << 20     # biggest photo fetched just to make a thumbnail
SIGNIN_TTL = 300
NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # no console window flashing up on Windows
TEST_ROOT = os.environ.get("STARGATE_CLOUD_TEST_ROOT") or None  # tests: a local folder plays Google Drive


ABOUT_USER_URL = "https://www.googleapis.com/drive/v3/about?fields=user(emailAddress)"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def email_label(email):
    """The name an account gets when none was typed: its email
    without the last part of the domain (alex@gmail.com -> alex@gmail)."""
    email = str(email or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s.]+", email):
        return None
    return email.rsplit(".", 1)[0][:40]


def google_email(token_json, client):
    """The Google account a sign-in belongs to, asked of Google's Drive
    service (the only call Stargate makes to Google without rclone; rclone
    can't say which account it's signed in to). Works with every scope
    Stargate asks for. Uses the token's access key, or gets a fresh one
    with its refresh key when that has expired. Returns None on any
    failure: the account then keeps its default name."""
    import urllib.error
    import urllib.parse
    import urllib.request
    if TEST_ROOT:
        return None
    try:
        tok = json.loads(token_json)
    except (TypeError, ValueError):
        return None

    def ask(access):
        req = urllib.request.Request(ABOUT_USER_URL, headers={"Authorization": "Bearer " + access})
        with urllib.request.urlopen(req, timeout=20) as r:
            return (json.loads(r.read(1 << 16)).get("user") or {}).get("emailAddress")

    try:
        if tok.get("access_token"):
            try:
                return ask(tok["access_token"])
            except urllib.error.HTTPError as e:
                if e.code != 401 or not tok.get("refresh_token"):
                    return None
        if not tok.get("refresh_token") or not client or not client[0]:
            return None
        body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                       "client_id": client[0], "client_secret": client[1]}).encode()
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=20) as r:
            access = json.loads(r.read(1 << 16)).get("access_token")
        return ask(access) if access else None
    except Exception:
        return None


class CloudOffline(Exception):
    """Google can't be reached (no internet) right now."""


class SignedOut(PermissionError):
    """Google no longer accepts this account's sign-in."""


def find_rclone(app_dir):
    exe = "rclone.exe" if os.name == "nt" else "rclone"
    for p in (os.path.join(app_dir, "tools", exe), os.path.join(app_dir, exe)):
        if os.path.isfile(p):
            return p
    return shutil.which("rclone")


# ---------------------------------------------------------------- keeping tokens safe

def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    src = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    # flag 1 = CRYPTPROTECT_UI_FORBIDDEN: never show a prompt
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError(0, "Windows couldn't unlock the saved Google sign-in")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(text):
    raw = text.encode()
    if os.name == "nt":
        return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode()
    return "plain:" + base64.b64encode(raw).decode()


def unprotect(value):
    kind, _, b = str(value or "").partition(":")
    raw = base64.b64decode(b) if b else b""
    if kind == "dpapi":
        raw = _dpapi(raw, False)
    return raw.decode()


# ---------------------------------------------------------------- small helpers

def parse_time(s):
    """rclone's ModTime ("2026-11-29T06:03:34.382165145Z") -> unix seconds."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)?", str(s or ""))
    if not m:
        return 0
    tz = m.group(3) or "Z"
    tz = "+00:00" if tz == "Z" else tz
    frac = (m.group(2) or "")[:7]
    try:
        return int(datetime.datetime.fromisoformat(m.group(1) + frac + tz).timestamp())
    except ValueError:
        return 0


def clean_rel(rel):
    rel = str(rel or "").replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise PermissionError("Not allowed")
    return "/".join(parts)


def join(*parts):
    return "/".join(p.strip("/") for p in parts if p and p.strip("/"))


def parse_range(rng, size):
    """'bytes=a-b' -> (status, start, end); raises ValueError for a range
    that can't be served (the caller answers 416)."""
    start, end, status = 0, size - 1, 200
    if rng and str(rng).startswith("bytes=") and size > 0:
        a, _, b = str(rng)[6:].split(",")[0].partition("-")
        if a == "":
            start = max(0, size - int(b))
        else:
            start = int(a)
            end = min(int(b), size - 1) if b else size - 1
        if start > end or start >= size:
            raise ValueError
        status = 206
    return status, start, end


class _Done(threading.Event):
    """An Event that tidies up (closes the download) once the hub is done."""

    def __init__(self, cleanup):
        super().__init__()
        self.cleanup = cleanup

    def set(self):
        if not self.is_set():
            super().set()
            try:
                self.cleanup()
            except Exception:
                pass


class Stream:
    """A download from Google that's still arriving."""

    def __init__(self, reader, length):
        self.reader, self.length = reader, length


class LocalReply:
    """Looks like stargate_link.Pending to the hub: meta, rfile, length,
    read_all() and done.set(), but answered here, not by a laptop."""

    def __init__(self, meta, body, close=None):
        self.meta = meta
        self.consumed = False
        self.got = threading.Event()
        self.got.set()
        closers = [close] if close else []
        if isinstance(body, Stream):
            self.rfile, self.length = body.reader, body.length
        elif isinstance(body, tuple):
            path, start, length = body
            f = open(path, "rb")
            f.seek(start)
            self.rfile, self.length = f, length
            closers.append(f.close)
        else:
            self.rfile, self.length = io.BytesIO(body), len(body)
        self.done = _Done(lambda: [c() for c in closers])

    def read_all(self, limit=16 << 20):
        try:
            if self.length > limit:
                raise ValueError("reply too large")
            return self.rfile.read(self.length)
        finally:
            self.done.set()


class Checked:
    """Reads a download from Google and checks it against Drive's own MD5
    fingerprint at the end. A mismatch fails the read, so a damaged copy is
    never saved."""

    def __init__(self, raw, length, md5):
        self.raw, self.left, self.want = raw, length, (md5 or "").lower()
        self.h = hashlib.md5() if self.want else None

    def read(self, n=-1):
        data = self.raw.read(n if n >= 0 else self.left)
        self.left -= len(data)
        if self.h:
            self.h.update(data)
            if self.left <= 0 and self.h.hexdigest() != self.want:
                raise OSError(errno.EIO, "The download from Google Drive arrived damaged")
        return data


# ---------------------------------------------------------------- rclone

class Rclone:
    COMMON = ["--config", "", "--retries", "2", "--low-level-retries", "5", "--contimeout", "20s",
              "--timeout", "120s", "--log-level", "ERROR"]

    def __init__(self, exe):
        self.exe = exe
        self.version = None

    def get_version(self):
        if self.version is None:
            try:
                out = stargate_proc.run([self.exe, "version"], capture_output=True, text=True, timeout=20,
                                     creationflags=NO_WINDOW).stdout
                self.version = (out.splitlines() or [""])[0].replace("rclone ", "").strip() or "?"
            except (OSError, subprocess.SubprocessError):
                self.version = ""
        return self.version

    @staticmethod
    def fail(text):
        t = (text or "").strip()
        low = t.lower()
        last = (t.splitlines() or ["rclone failed"])[-1]
        last = re.sub(r"^.*?(ERROR|NOTICE|Failed to \w+)\s*:\s*", "", last).strip()[:300]
        if any(k in low for k in ("directory not found", "object not found", "file not found", "not found")):
            return FileNotFoundError(errno.ENOENT, "Not found in Google Drive")
        if any(k in low for k in ("invalid_grant", "token has been expired", "token expired", "unauthorized_client",
                                  "couldn't fetch token", "invalid_client", "empty token")):
            return SignedOut("Google signed this account out. Sign in again in Cloud accounts.")
        if any(k in low for k in ("no such host", "dial tcp", "i/o timeout", "network is unreachable",
                                  "connection refused", "tls handshake", "connection reset", "temporary failure in name")):
            return CloudOffline(last)
        if "storagequotaexceeded" in low or "quota" in low and "exceeded" in low:
            return OSError(errno.ENOSPC, "Google Drive is full")
        if "insufficientpermissions" in low or "insufficient permission" in low or "403" in low:
            return PermissionError("Google Drive refused: this account or folder is read only")
        return OSError(errno.EIO, f"Google Drive: {last}")

    def run(self, env, args, timeout=180):
        try:
            r = stargate_proc.run([self.exe, *args, *self.COMMON], env=env, capture_output=True, timeout=timeout,
                               creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise CloudOffline("Google Drive took too long to answer") from None
        except OSError as e:
            raise OSError(errno.EIO, f"Couldn't start rclone: {e}") from None
        if r.returncode != 0:
            raise self.fail(r.stderr.decode(errors="replace"))
        return r.stdout

    def json(self, env, args, timeout=180):
        return json.loads(self.run(env, args, timeout) or b"null")

    def stream(self, env, args):
        return stargate_proc.Popen([self.exe, *args, *self.COMMON], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


# ---------------------------------------------------------------- local copies of Drive files

class Cache:
    """Drive files the hub had to fetch whole (to make a thumbnail or preview,
    or read a document). They live in the
    viewing cache (stargate_cache.ViewCache, `vc`), are removed when the
    viewer closes, after it's idle, and at every start, and count toward
    its cap. Without `vc` (older callers) the oldest go past `limit`."""

    def __init__(self, root, limit=2 << 30, vc=None):
        self.root, self.limit, self.vc = root, limit, vc
        self.lock = threading.Lock()
        self.busy = {}
        self.slots = threading.BoundedSemaphore(3)
        self.local_of = {}  # "cloud|<spec>" -> the local copy last handed out for it

    def path(self, acct, spec, ent):
        key = hashlib.sha256(f"{acct.lid}|{spec}|{ent.get('Size')}|{ent.get('ModTime')}".encode()).hexdigest()[:32]
        return os.path.join(self.root, acct.lid, key + os.path.splitext(ent.get("Name") or "")[1].lower()[:12])

    @staticmethod
    def fid(acct, spec):
        return f"cloud|{acct.lid}|{spec}"

    def _mine(self, acct, spec, p):
        if self.vc:
            fid = self.fid(acct, spec)
            self.vc.tag(fid, p)
            with self.lock:
                self.local_of[fid] = p
        return p

    def has(self, acct, spec, ent):
        p = self.path(acct, spec, ent)
        return self._mine(acct, spec, p) if os.path.isfile(p) else None

    def get(self, acct, spec, ent, key=None):
        """key: (link id, folder, path) when someone is waiting on this file
        in the viewer; its download progress is noted for them (stargate_opening)."""
        p = self.path(acct, spec, ent)
        size = int(ent.get("Size") or 0)
        if self.vc and not os.path.isfile(p) and not self.vc.room_for(size):
            cap = self.vc.cap >> 20
            raise PermissionError(f"Too big to open in the viewer: viewing keeps at most {cap} MB on the hub. "
                                  "Raise the limit under Storage, or Save the file instead.")
        with self.lock:
            ev = self.busy.get(p)
            mine = ev is None and not os.path.isfile(p)
            if mine:
                ev = self.busy[p] = threading.Event()
        if not mine:
            if ev:
                ev.wait(3600)
            if os.path.isfile(p):
                try:
                    os.utime(p)  # recently used: keep it
                except OSError:
                    pass
                return self._mine(acct, spec, p)
            return self.get(acct, spec, ent, key)
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".part"
            if key:
                OPENING.watch_file(key, tmp, size if size > 0 else None)  # a Google Doc's size isn't known
            with self.slots:
                # rclone copyto checks Drive's MD5 fingerprint after downloading.
                # --inplace: written straight to tmp (not a hidden name of its
                # own), so its size is how far the download has got.
                acct.rc.run(acct.env(), ["copyto", spec, tmp, "--inplace"], timeout=6 * 3600)
            os.replace(tmp, p)
        finally:
            with self.lock:
                self.busy.pop(p, None)
            ev.set()
        self._mine(acct, spec, p)
        self.trim()
        return p

    def done(self, acct, spec):
        """The viewer showing this Drive file closed: its local copy goes,
        with any preview made from it."""
        if not self.vc:
            return 0
        fid = self.fid(acct, spec)
        with self.lock:
            p = self.local_of.pop(fid, None)
        removed = acct.h.view_done(p) if (p and getattr(acct.h, "view_done", None)) else 0
        return removed + self.vc.done(fid)

    def drop_unless_viewed(self, acct, spec, p):
        """A file fetched only to make a thumbnail: removed straight away
        unless a viewer has it open too."""
        if self.vc:
            fid = self.fid(acct, spec)
            with self.lock:
                self.local_of.pop(fid, None)
            self.vc.done(fid)

    def trim(self):
        if self.vc:
            self.vc.trim()
            return
        files = []
        for dirpath, _, names in os.walk(self.root):
            for n in names:
                fp = os.path.join(dirpath, n)
                try:
                    st = os.stat(fp)
                    files.append((st.st_atime if st.st_atime > st.st_mtime else st.st_mtime, st.st_size, fp))
                except OSError:
                    pass
        total = sum(f[1] for f in files)
        for _, size, fp in sorted(files):
            if total <= self.limit:
                break
            if fp.endswith(".part"):
                continue
            try:
                os.remove(fp)
                total -= size
            except OSError:
                pass

    def forget(self, lid):
        shutil.rmtree(os.path.join(self.root, lid), ignore_errors=True)
        with self.lock:
            for k in [k for k in self.local_of if k.startswith(f"cloud|{lid}|")]:
                self.local_of.pop(k, None)


# ---------------------------------------------------------------- one Google account

class CloudAccount:
    """Answers the same requests a linked laptop does (see stargate_link
    LINK_OPS), for the Drive folders picked for this account."""

    def __init__(self, mgr, lid, rec):
        self.mgr, self.lid, self.rec = mgr, lid, rec
        self.h = mgr.h
        self.rc = mgr.rc
        self.lists = {}
        self.lock = threading.Lock()
        self.state, self.problem, self.checked = "unknown", "", 0
        self.about_cache = (0, None)
        self.remote = "DH" + lid.upper()
        self._enc = None

    @property
    def enc(self):
        """The encrypted-folder side of this account."""
        if self._enc is None:
            import stargate_cloudenc
            self._enc = stargate_cloudenc.Encrypted(self)
        return self._enc

    def encrypted(self, share):
        try:
            f = self.folder(str(share))
        except Exception:
            return False
        return bool(f.get("encrypted"))

    # -- identity and status
    @property
    def name(self):
        return self.rec.get("label") or PROVIDER

    def folders(self):
        return self.rec.get("folders") or []

    def folder(self, name):
        for f in self.folders():
            if f["name"] == name:
                return f
        raise self.h.PathError("Unknown folder")

    def writable(self):
        if self.rec.get("access") not in WRITE_ACCESS:
            return set()
        return {f["name"] for f in self.folders() if f.get("writable") and f.get("root") != "shared"}

    def online(self):
        return self.state == "ok"

    def summary(self):
        return {"id": self.lid, "name": self.name, "online": self.online(), "shares": [f["name"] for f in self.folders()],
                "writable": sorted(self.writable()), "created": self.rec.get("added", 0), "last_seen": int(self.checked) or None,
                "cloud": {"provider": PROVIDER, "access": self.rec.get("access", "read"), "state": self.state,
                          "problem": self.problem, "acked": [f["name"] for f in self.folders() if f.get("acked")]}}

    def env(self):
        e = {k: v for k, v in os.environ.items() if not k.startswith("RCLONE_")}
        r = "RCLONE_CONFIG_" + self.remote + "_"
        if TEST_ROOT:
            # tests only: a local folder stands in for Google Drive (rclone's alias backend),
            # so what the "provider" stores can be inspected byte for byte
            e.update({r + "TYPE": "alias", r + "REMOTE": os.path.join(TEST_ROOT, self.lid)})
            return e
        client = self.mgr.client()
        e.update({r + "TYPE": "drive", r + "SCOPE": SCOPES.get(self.rec.get("access"), "drive.readonly"),
                  r + "TOKEN": unprotect(self.rec["token"]), r + "CLIENT_ID": client[0], r + "CLIENT_SECRET": client[1],
                  r + "EXPORT_FORMATS": "docx,xlsx,pptx,svg"})
        return e

    def base(self, f):
        root = f.get("root") or "mydrive"
        if root == "shared":
            return f"{self.remote},shared_with_me:"
        if root.startswith("td:"):
            return f"{self.remote},team_drive={re.sub(r'[^A-Za-z0-9_-]', '', root[3:])}:"
        return f"{self.remote}:"

    def spec(self, share, rel=""):
        f = self.folder(str(share))
        return self.base(f) + join(f.get("path", ""), clean_rel(rel))

    def _run(self, fn, *a, **kw):
        """Run an rclone call and keep track of whether Google can be reached."""
        try:
            out = fn(*a, **kw)
        except CloudOffline as e:
            self.state, self.problem, self.checked = "offline", "Google Drive can't be reached", time.time()
            raise
        except SignedOut as e:
            self.state, self.problem = "signed_out", str(e)
            self.mgr.changed()
            raise
        if self.state != "ok":
            self.state, self.problem = "ok", ""
            self.mgr.changed()
        self.checked = time.time()
        return out

    def check(self):
        """Still signed in, and can Google be reached? (Also refreshes the
        storage numbers the Cloud accounts page shows.)"""
        try:
            self.about_cache = (0, None)
            self.about()
        except (CloudOffline, SignedOut, OSError):
            pass

    # -- listings
    def ls(self, spec, fresh=False):
        with self.lock:
            hit = self.lists.get(spec)
        if hit and not fresh and time.time() - hit[0] < LIST_TTL:
            return hit[1]
        rows = self._run(self.rc.json, self.env(), ["lsjson", spec, "--hash", "--hash-type", "md5", "--no-mimetype"]) or []
        with self.lock:
            if len(self.lists) > 400:
                self.lists.clear()
            self.lists[spec] = (time.time(), rows)
        return rows

    def forget_list(self, spec):
        with self.lock:
            self.lists.pop(spec, None)

    def entry(self, share, rel):
        rel = clean_rel(rel)
        if not rel:
            raise FileNotFoundError
        parent, _, name = rel.rpartition("/")
        for e in self.ls(self.spec(share, parent)):
            if e.get("Name") == name:
                return e
        raise FileNotFoundError

    def file_entry(self, args):
        e = self.entry(args.get("share"), args.get("path"))
        if e.get("IsDir"):
            raise FileNotFoundError
        return e

    def local(self, args, e=None, max_size=None):
        e = e or self.file_entry(args)
        spec = self.spec(args.get("share"), args.get("path"))
        have = self.mgr.cache.has(self, spec, e)
        if have:
            return have, e
        if max_size is not None and int(e.get("Size") or 0) > max_size:
            raise FileNotFoundError
        key = (self.lid, str(args.get("share", "")), str(args.get("path", "")).strip("/"))
        return self._run(self.mgr.cache.get, self, spec, e, key), e

    # -- the requests
    def call(self, op, args):
        if op not in self.mgr.ops:
            raise PermissionError("Not allowed")
        if op in self.mgr.write_ops and str(args.get("share", "")) not in self.writable():
            raise PermissionError("That Drive folder is read only in Stargate")
        fn = getattr(self, "op_" + op, None)
        if self.encrypted(args.get("share")) and op not in ("space", "storage", "index", "search", "extract",
                                                             "viewdone", "viewalive", "cache"):
            # Encrypted folders are answered by stargate_cloudenc; an op it
            # doesn't know is refused rather than run on ciphertext as if it were plain
            fn = getattr(self.enc, "op_" + op, None)
        if not fn:
            raise PermissionError("Not allowed")
        try:
            meta, body, *close = fn(args)
        except CloudOffline:
            raise self.mgr.offline_error("Google Drive can't be reached right now (no internet?)") from None
        except SignedOut as e:
            meta, body, close = {"status": 401}, json.dumps({"error": str(e)}).encode(), []
        except (self.h.PathError, PermissionError) as e:
            meta, body, close = {"status": 403}, json.dumps({"error": str(e) or "Not allowed"}).encode(), []
        except FileNotFoundError:
            meta, body, close = {"status": 404}, json.dumps({"error": "Not found in Google Drive"}).encode(), []
        except FileExistsError:
            meta, body, close = {"status": 409}, json.dumps({"error": "Something with that name is already there"}).encode(), []
        except OSError as e:
            st = 507 if e.errno == errno.ENOSPC else 500
            meta, body, close = {"status": st}, json.dumps({"error": e.strerror or str(e) or "Google Drive failed"}).encode(), []
        return LocalReply(meta, body, close[0] if close else None)

    @staticmethod
    def ok(obj):
        return {"status": 200}, json.dumps(obj).encode()

    def op_list(self, args):
        rows = self.ls(self.spec(args.get("share"), args.get("path")))
        out = []
        for e in rows:
            n = e.get("Name") or ""
            if self.h.hidden(n):
                continue
            d = bool(e.get("IsDir"))
            out.append({"name": n, "dir": d, "size": 0 if d else max(0, int(e.get("Size") or 0)),
                        "mtime": parse_time(e.get("ModTime")), "kind": "dir" if d else self.h.kind_of(n)})
        return self.ok({"entries": out})

    def _serve_local(self, full, args, ctype, name):
        size = os.path.getsize(full)
        try:
            status, start, end = parse_range(args.get("range"), size)
        except ValueError:
            return {"status": 416, "size": size}, b""
        length = 0 if args.get("head") else (end - start + 1 if size else 0)
        return {"status": status, "ctype": ctype, "size": size, "start": start, "end": end, "name": name}, (full, start, length)

    def op_file(self, args):
        e = self.file_entry(args)
        name = e.get("Name")
        ctype = self.h.mimetypes.guess_type(name)[0] or "application/octet-stream"
        size = int(e.get("Size") if e.get("Size") is not None else -1)
        if args.get("clean") and self.h.cfg.get("strip_metadata", True):
            full, _ = self.local(args, e)
            data = self.h.clean_image(full, ctype)
            if data is not None:
                return {"status": 200, "ctype": ctype, "size": len(data), "name": name, "cleaned": True}, data
            return self._serve_local(full, args, ctype, name)
        if size < 0:  # a Google Doc, Sheet or Slides: saved as Office first, so its size is known
            full, _ = self.local(args, e)
            return self._serve_local(full, args, ctype, name)
        have = self.mgr.cache.has(self, self.spec(args.get("share"), args.get("path")), e)
        if have:
            return self._serve_local(have, args, ctype, name)
        try:
            status, start, end = parse_range(args.get("range"), size)
        except ValueError:
            return {"status": 416, "size": size}, b""
        meta = {"status": status, "ctype": ctype, "size": size, "start": start, "end": end, "name": name}
        length = 0 if args.get("head") else (end - start + 1 if size else 0)
        if not length:
            return meta, b""
        cmd = ["cat", self.spec(args.get("share"), args.get("path"))]
        if status == 206:
            cmd += ["--offset", str(start), "--count", str(length)]
        proc = self.rc.stream(self.env(), cmd)
        reader = Checked(proc.stdout, length, (e.get("Hashes") or {}).get("md5") if status == 200 else None)

        def close():
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.stdout.close()
                proc.wait(5)
            except (OSError, subprocess.SubprocessError):
                pass
        return meta, Stream(reader, length), close

    def op_thumb(self, args):
        e = self.file_entry(args)
        ext = os.path.splitext(e.get("Name") or "")[1].lower()
        if not (self.h.have_pil and ext in self.h.thumbable):
            raise FileNotFoundError
        spec = self.spec(args.get("share"), args.get("path"))
        had = self.mgr.cache.has(self, spec, e)
        full, _ = self.local(args, e, max_size=THUMB_MAX)
        try:
            t = self.h.thumbnail(full)
        finally:
            if not had:  # fetched only for the thumbnail, so it goes now
                self.mgr.cache.drop_unless_viewed(self, spec, full)
        return {"status": 200, "ctype": "image/jpeg", "size": len(t), "thumbnail": True}, t

    def op_preview(self, args):
        full, e = self.local(args)
        src, ctype = self.h.preview_of(full)
        if isinstance(src, bytes):
            return {"status": 200, "ctype": ctype, "size": len(src), "name": e.get("Name")}, src
        size = os.path.getsize(src)
        return {"status": 200, "ctype": ctype, "size": size, "name": e.get("Name")}, (src, 0, size)

    def op_viewdone(self, args):
        """The viewer closed: remove the local copy and anything made from it."""
        spec = self.spec(args.get("share"), args.get("path"))
        return self.ok({"removed": self.mgr.cache.done(self, spec)})

    def op_viewalive(self, args):
        spec = self.spec(args.get("share"), args.get("path"))
        if self.mgr.cache.vc:
            self.mgr.cache.vc.touch(self.mgr.cache.fid(self, spec))
        return self.ok({})

    def op_view(self, args):
        full, _ = self.local(args)
        return self.ok(self.h.view.view(full))

    def op_viewpart(self, args):
        full, e = self.local(args)
        data, ctype = self.h.view.view_part(full, int(args.get("part", 0)))
        return {"status": 200, "ctype": ctype, "size": len(data), "name": e.get("Name")}, data

    def op_meta(self, args):
        e = self.file_entry(args)
        f = self.folder(str(args.get("share")))
        size = int(e.get("Size") or 0)
        drive_rows = [("Account", self.name), ("Folder in Stargate", f["name"]),
                      ("Modified in Drive", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(parse_time(e.get("ModTime")))))]
        if size < 0:
            drive_rows.append(("Type", "Google document, saved as " + os.path.splitext(e.get("Name"))[1][1:].upper() + " when copied"))
        try:
            full, _ = self.local(args, e, max_size=SMALL)
            m = self.h.read_metadata(full)
            for g in m.get("groups", []):
                if g.get("title") == "File":
                    g["rows"] = [r for r in g["rows"] if not str(r[0]).startswith("Created on")]
                    g["rows"] = [("Name", e.get("Name")) if r[0] == "Name" else r for r in g["rows"]]
            m["groups"].insert(1, {"title": PROVIDER, "rows": drive_rows})
            return self.ok(m)
        except FileNotFoundError:
            rows = [("Name", e.get("Name")), ("Size", f"{max(size, 0):,} bytes")]
            return self.ok({"groups": [{"title": "File", "rows": rows}, {"title": PROVIDER, "rows": drive_rows + [
                ("Note", "Open the file to read its photo details: it's only fetched from Google when you open it.")]}],
                "has_private": None, "purgeable": False})

    def op_hash(self, args):
        e = self.file_entry(args)
        size = int(e.get("Size") or 0)
        hs = e.get("Hashes") or {}
        if hs.get("sha256"):
            return self.ok({"sha256": hs["sha256"], "size": size})
        try:
            full, _ = self.local(args, e, max_size=SMALL)
        except FileNotFoundError:
            return self.ok({"sha256": None, "size": size})  # too big to fetch just to compare
        h = hashlib.sha256()
        with open(full, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return self.ok({"sha256": h.hexdigest(), "size": size})

    def op_index(self, args):
        """Every file in the picked folders, for the hub's search index. Only
        names, sizes and dates: nothing is downloaded for this."""
        out, limit = [], 200_000
        for f in self.folders():
            if f.get("encrypted"):
                try:
                    out += self.enc.op_index(f["name"])[:limit - len(out)]
                except (PermissionError, FileNotFoundError, OSError):
                    pass  # locked or no key yet: its names stay out of search
                continue
            rows = self._run(self.rc.json, self.env(), ["lsjson", self.base(f) + join(f.get("path", "")), "-R", "--files-only",
                                                       "--fast-list", "--no-mimetype"], 900) or []
            for e in rows:
                p = e.get("Path") or ""
                if any(self.h.hidden(part) for part in p.split("/")):
                    continue
                out.append([f["name"], p, max(0, int(e.get("Size") or 0)), parse_time(e.get("ModTime"))])
                if len(out) >= limit:
                    break
        return self.ok({"files": out, "truncated": len(out) >= limit})

    def op_extract(self, args):
        # Words inside Drive documents aren't read: that would mean downloading them all.
        return self.ok({"text": "", "taken": None})

    def op_search(self, args):
        return self.ok({"results": [], "truncated": False})

    def about(self):
        t, a = self.about_cache
        if a is None or time.time() - t > ABOUT_TTL:
            a = self._run(self.rc.json, self.env(), ["about", f"{self.remote}:", "--json"], 60) or {}
            self.about_cache = (time.time(), a)
        return a

    def op_space(self, args):
        f = self.folder(str(args.get("share")))
        size = int(args.get("size") or 0)
        if (f.get("root") or "mydrive") == "mydrive":
            free = self.about().get("free")
            if free is not None and size > int(free):
                fmt = self.h.storage.fmt
                raise OSError(errno.ENOSPC, f"Not enough space in Google Drive ({self.name}): {fmt(free)} free, {fmt(size)} needed.")
        return self.ok({"ok": True, "warn": []})

    def op_storage(self, args):
        a = self.about()
        total = a.get("total")
        used = a.get("used", 0) + a.get("trashed", 0) + a.get("other", 0) if total else a.get("used", 0)
        disk = {"id": "drive", "label": f"{PROVIDER} storage", "total": total or 0, "used": used or 0,
                "free": a.get("free") or 0, "shares": [f["name"] for f in self.folders()], "cloud": True,
                "trashed": a.get("trashed", 0), "other": a.get("other", 0)}
        return self.ok({"disks": [disk] if total else [], "share_disk": {f["name"]: "drive" for f in self.folders()},
                        "limits": [], "min_free": 0})

    # -- changing things in Drive (read-write folders only)
    def _names(self, spec):
        return {e.get("Name"): e for e in self.ls(spec, fresh=True)}

    def op_put(self, args):
        share, rel = str(args.get("share")), clean_rel(args.get("path"))
        folder = self.spec(share, rel)
        src = self.mgr.take_offer(self.lid, str(args.get("data", "")))
        if not src or not os.path.isfile(src):
            raise OSError(errno.EIO, "The file to send wasn't there any more")
        names = self._names(folder) if rel else self._names(self.spec(share))
        name = self.h.safe_filename(args.get("name"))
        policy, new = args.get("policy") or "keep_both", args.get("new_name") and self.h.safe_filename(args.get("new_name"))
        size = os.path.getsize(src)
        target, outcome = name, "placed"

        def unique(n):
            base, ext = os.path.splitext(n)
            i = 2
            while f"{base} ({i}){ext}" in names:
                i += 1
            return f"{base} ({i}){ext}"
        if policy == "rename" and new:
            target, outcome = (unique(new) if new in names else new), "renamed"
        elif name in names:
            have = names[name]
            md5 = (have.get("Hashes") or {}).get("md5")
            if md5 and int(have.get("Size") or -1) == size:
                h = hashlib.md5()
                with open(src, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                if h.hexdigest() == md5:
                    return self.ok({"name": name, "outcome": "identical"})
            if policy == "skip":
                return self.ok({"name": name, "outcome": "skipped"})
            if policy == "replace":
                outcome = "replaced"  # Drive keeps the old version in its version history
            else:
                target, outcome = unique(name), "kept_both"
        if args.get("mtime"):
            try:
                os.utime(src, (float(args["mtime"]), float(args["mtime"])))
            except (OSError, ValueError):
                pass
        # copyto checks the upload against Drive's MD5 fingerprint when it's done
        self._run(self.rc.run, self.env(), ["copyto", src, join(folder, target) if not folder.endswith(":") else folder + target],
                  6 * 3600)
        self.forget_list(folder)
        self.about_cache = (0, None)
        return self.ok({"name": target, "outcome": outcome})

    def op_mkdir(self, args):
        parent = self.spec(args.get("share"), args.get("path"))
        name = self.h.safe_filename(args.get("name"))
        self._run(self.rc.run, self.env(), ["mkdir", parent + name if parent.endswith(":") else join(parent, name)])
        self.forget_list(parent)
        return self.ok({"ok": True})

    def op_rename(self, args):
        rel = clean_rel(args.get("path"))
        if not rel:
            raise PermissionError("Can't rename a shared folder itself")
        e = self.entry(args.get("share"), rel)
        parent_rel = rel.rpartition("/")[0]
        parent = self.spec(args.get("share"), parent_rel)
        name = self.h.safe_filename(args.get("name"))
        if name in self._names(parent):
            raise FileExistsError
        src = self.spec(args.get("share"), rel)
        dst = parent + name if parent.endswith(":") else join(parent, name)
        self._run(self.rc.run, self.env(), ["moveto", src, dst] if not e.get("IsDir") else ["move", src, dst])
        self.forget_list(parent)
        return self.ok({"name": name})

    def _remove(self, args, trash):
        rel = clean_rel(args.get("path"))
        if not rel:
            raise PermissionError("Can't delete a shared folder itself")
        e = self.entry(args.get("share"), rel)
        if e.get("IsDir") and not trash:
            raise PermissionError("Folders are never deleted straight away")
        env = self.env()
        env["RCLONE_CONFIG_" + self.remote + "_USE_TRASH"] = "true" if trash else "false"
        spec = self.spec(args.get("share"), rel)
        self._run(self.rc.run, env, ["purge", spec] if e.get("IsDir") else ["deletefile", spec])
        self.forget_list(self.spec(args.get("share"), rel.rpartition("/")[0]))
        self.about_cache = (0, None)
        return self.ok({"ok": True})

    def op_trash(self, args):
        return self._remove(args, True)   # Drive's own trash: recoverable for 30 days

    def op_delete(self, args):
        return self._remove(args, False)  # only for the original of a checked move, if you chose that


# ---------------------------------------------------------------- the whole feature

class Cloud:
    def __init__(self, app_dir, secrets_dir, cache_dir, cfg, h, broker, save_cfg, forget_index, ops, write_ops, offline_error):
        self.app_dir, self.cfg, self.h, self.broker = app_dir, cfg, h, broker
        self.save_cfg, self.forget_index = save_cfg, forget_index
        self.ops, self.write_ops, self.offline_error = ops, write_ops, offline_error
        self.path = os.path.join(secrets_dir, "cloud.json")
        self.lock = threading.RLock()
        self.data = self._load()
        self.accounts = {}
        exe = find_rclone(app_dir)
        self.rc = Rclone(exe) if exe else None
        vc = getattr(h, "viewcache", None)
        self.cache = Cache(cache_dir, int(cfg.get("cloud_cache_mb", 2048)) << 20, vc=vc() if vc else None)
        self.signin = None
        self.on_change = None
        self.fetching = set()
        import stargate_vault
        self.vault = stargate_vault.Vault(os.path.join(secrets_dir, "vault.json"))
        self.on_corrupt = None   # the hub logs "an encrypted file failed its check" (no names)
        self.migrations = {}     # (lid, folder) -> {"done", "total", "failed", "running"}

    # -- storage of settings and sign-ins
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def enabled(self):
        return bool(self.cfg.get("cloud_enabled"))

    def client(self):
        c = self.data.get("client") or {}
        return c.get("id", ""), unprotect(c["secret"]) if c.get("secret") else ""

    def changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    def take_offer(self, lid, did):
        return self.broker.take_offer(lid, did)

    def start(self):
        if self.rc is None:
            exe = find_rclone(self.app_dir)
            self.rc = Rclone(exe) if exe else None
        with self.lock:
            for lid, rec in (self.data.get("accounts") or {}).items():
                if lid not in self.accounts:
                    self.accounts[lid] = CloudAccount(self, lid, rec)
            if self.enabled() and self.rc:
                for lid, a in self.accounts.items():
                    self.broker.attach(lid, a)
            unnamed = [a for a in self.accounts.values() if self._default_named(a.rec)] if self.enabled() else []
        if unnamed:
            self.naming = threading.Thread(target=self._name_from_email, args=(unnamed,), name="stargate-cloud-names",
                                           daemon=True)
            self.naming.start()
        threading.Thread(target=self._checker, name="stargate-cloud", daemon=True).start()

    @staticmethod
    def _default_named(rec):
        """Still called "Google Drive" or "Google Drive 2" (no name was typed)
        and not yet named after its email: older accounts."""
        return not rec.get("email") and bool(re.fullmatch(re.escape(PROVIDER) + r"( \d+)?", rec.get("label") or ""))

    def _name_from_email(self, accounts):
        client = self.client()
        for a in accounts:
            try:
                email = google_email(unprotect(a.rec["token"]), client)
            except Exception:
                email = None
            label = email_label(email)
            if not label:
                continue  # offline or refused: tried again at the next start
            with self.lock:
                if a.lid not in self.accounts or not self._default_named(a.rec):
                    continue  # signed out or renamed meanwhile: the owner's choice stands
                a.rec["email"], a.rec["label"] = email, label
                self._save()
            self.changed()

    def _checker(self):
        while True:
            if self.enabled() and self.rc:
                for a in list(self.accounts.values()):
                    due = CHECK_EVERY if a.state == "ok" else 60
                    if a.state != "signed_out" and time.time() - a.checked > due:
                        a.check()
            time.sleep(10)

    # -- what the Cloud accounts page shows
    def status(self):
        cid = self.client()[0]
        sig = self.signin
        return {
            "enabled": self.enabled(), "provider": PROVIDER,
            "rclone": {"found": bool(self.rc), "version": self.rc.get_version() if self.rc else None},
            "client": {"set": bool(cid), "hint": (cid[:12] + "…" + cid[-28:]) if len(cid) > 44 else cid},
            "accounts": [self.account_info(a) for a in self.accounts.values()],
            "signin": {k: sig.get(k) for k in ("step", "url", "error", "label", "access", "lid")} if sig else None,
            "scopes": {k: {"scope": v[0], "google_says": v[1], "why": v[2]} for k, v in SCOPE_WORDS.items()},
            "tokens": {"encrypted": os.name == "nt", "how": TOKEN_STORAGE},
        }

    def account_info(self, a):
        about = a.about_cache[1] if a.about_cache[1] else None
        folders = []
        for f in a.folders():
            m = self.migrations.get((a.lid, f["name"]))
            folders.append({**{k: v for k, v in f.items() if k != "enc_id"},
                            "encryption": "encrypted" if f.get("encrypted") and not m else
                                          "encrypting" if m and m.get("running") else
                                          "partly" if m and m.get("failed") else
                                          "encrypted" if f.get("encrypted") else "plain",
                            "migration": m})
        return {"id": a.lid, "label": a.name, "access": a.rec.get("access", "read"), "added": a.rec.get("added", 0),
                "state": a.state, "problem": a.problem, "folders": folders,
                "quota": {k: about.get(k) for k in ("total", "used", "free", "trashed")} if about else None}

    # -- turning it on and off
    def set_enabled(self, on):
        if on and not self.rc:
            raise self.h.PathError("Install rclone on this PC first (see the steps on this page)")
        self.cfg["cloud_enabled"] = bool(on)
        self.save_cfg()
        with self.lock:
            for lid, a in self.accounts.items():
                if on:
                    self.broker.attach(lid, a)
                else:
                    self.broker.detach(lid)
        if not on:
            self.signin_cancel()
        self.changed()

    def set_client(self, cid, secret):
        cid, secret = str(cid or "").strip(), str(secret or "").strip()
        if not re.fullmatch(r"[0-9]+-[0-9a-z]+\.apps\.googleusercontent\.com", cid):
            raise self.h.PathError("That doesn't look like a Google client ID (it ends in .apps.googleusercontent.com)")
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,80}", secret):
            raise self.h.PathError("That doesn't look like a client secret")
        with self.lock:
            self.data["client"] = {"id": cid, "secret": protect(secret)}
            self._save()

    # -- signing in (the Google page opens in a browser on this PC)
    def signin_start(self, label, access):
        if not self.enabled():
            raise self.h.PathError("Turn on Google Drive first")
        if not self.rc:
            raise self.h.PathError("rclone isn't installed on this PC")
        cid, secret = self.client()
        if not cid:
            raise self.h.PathError("Add your Google client ID first")
        if access not in SCOPES:
            raise self.h.PathError("Choose Read only, Read and write, or Stargate folder only")
        self.signin_cancel()
        blob = base64.urlsafe_b64encode(json.dumps({"client_id": cid, "client_secret": secret,
                                                    "scope": SCOPES[access]}).encode()).decode().rstrip("=")
        env = {k: v for k, v in os.environ.items() if not k.startswith("RCLONE_")}
        proc = stargate_proc.Popen([self.rc.exe, "authorize", "drive", blob, "--auth-no-open-browser", "--config", ""],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=NO_WINDOW)
        typed = str(label or "").strip()
        sig = {"step": "starting", "url": None, "error": None, "label": (typed or self._next_label())[:40],
               "auto": not typed,  # no name typed, so it's named after the account's email once signed in
               "access": access, "proc": proc, "started": time.time(), "lid": None, "out": []}
        self.signin = sig
        threading.Thread(target=self._signin_read, args=(sig,), daemon=True).start()
        threading.Thread(target=self._signin_timeout, args=(sig,), daemon=True).start()
        for _ in range(50):
            if sig["url"] or sig["step"] != "starting":
                break
            time.sleep(0.1)
        return self.status()["signin"]

    def _next_label(self):
        n = len(self.accounts) + 1
        return PROVIDER if n == 1 else f"{PROVIDER} {n}"

    def _signin_read(self, sig):
        proc = sig["proc"]
        for line in proc.stdout:
            sig["out"].append(line.rstrip("\n"))
            m = re.search(r"https?://(?:127\.0\.0\.1|localhost):\d+/auth\S*", line)
            if m and not sig["url"]:
                sig["url"], sig["step"] = m.group(0), "waiting"
        proc.wait()
        if sig["step"] == "cancelled":
            return
        text = "\n".join(sig["out"])
        m = re.search(r"--->\s*(.+?)\s*<---", text, re.S)
        token = None
        if m:
            token = self._token_from(m.group(1).strip())
        if not token:
            sig["step"] = "failed"
            sig["error"] = "Google didn't finish the sign-in" + (": " + sig["out"][-1][:200] if sig["out"] else "")
            return
        email = None
        if sig.get("auto"):
            email = google_email(token, self.client())
            sig["label"] = email_label(email) or sig["label"]
        try:
            sig["lid"] = self._add_account(sig["label"], sig["access"], token, email=email)
            sig["step"] = "done"
        except Exception as e:
            sig["step"], sig["error"] = "failed", str(e)

    @staticmethod
    def _token_from(blob):
        """rclone prints the token as JSON, or as base64 of {"token": "<json>"}."""
        cands = [blob]
        try:
            pad = blob + "=" * (-len(blob) % 4)
            cands.append(base64.urlsafe_b64decode(pad).decode())
        except (ValueError, UnicodeDecodeError):
            pass
        for c in cands:
            try:
                d = json.loads(c)
            except ValueError:
                continue
            if isinstance(d, dict) and "token" in d:
                d = json.loads(d["token"]) if isinstance(d["token"], str) else d["token"]
            if isinstance(d, dict) and (d.get("refresh_token") or d.get("access_token")):
                return json.dumps(d)
        return None

    def _signin_timeout(self, sig):
        while self.signin is sig and sig["step"] in ("starting", "waiting"):
            if time.time() - sig["started"] > SIGNIN_TTL:
                sig["step"], sig["error"] = "failed", "The sign-in wasn't finished within 5 minutes"
                try:
                    sig["proc"].kill()
                except OSError:
                    pass
                return
            time.sleep(1)

    def signin_cancel(self):
        sig, self.signin = self.signin, None
        if sig and sig["step"] in ("starting", "waiting"):
            sig["step"] = "cancelled"
            try:
                sig["proc"].kill()
            except OSError:
                pass

    def signin_open(self):
        sig = self.signin
        if not sig or not sig.get("url"):
            raise self.h.PathError("There's no sign-in waiting")
        import webbrowser
        if not webbrowser.open(sig["url"]):
            raise self.h.PathError("Couldn't open a browser on this PC")

    def _add_account(self, label, access, token, email=None):
        with self.lock:
            accts = self.data.setdefault("accounts", {})
            taken = set(accts) | set(self.broker.links())
            lid = secrets.token_hex(4)
            while lid in taken:
                lid = secrets.token_hex(4)
            accts[lid] = {"label": label, "access": access, "token": protect(token), "added": int(time.time()), "folders": []}
            if email:
                accts[lid]["email"] = email
            if access == "app":  # its one folder, ready to use
                accts[lid]["folders"] = [{"name": APP_FOLDER, "root": "mydrive", "path": APP_FOLDER, "writable": True,
                                          "acked": False}]
            self._save()
            a = CloudAccount(self, lid, accts[lid])
            a.state = "ok"
            threading.Thread(target=a.check, daemon=True).start()
            if access == "app":
                threading.Thread(target=self._make_app_folder, args=(a,), daemon=True).start()
            self.accounts[lid] = a
            if self.enabled():
                self.broker.attach(lid, a)
        self.changed()
        return lid

    def _make_app_folder(self, a):
        """drive.file: the folder must be made by Stargate itself, or Google
        won't show it to Stargate."""
        try:
            a._run(self.rc.run, a.env(), ["mkdir", a.base({"root": "mydrive", "path": ""}) + APP_FOLDER], 120)
        except Exception as e:  # noqa: BLE001 - retried by "Choose folders" and the first copy
            print(f"  ! Couldn't make the Stargate folder in Drive: {e}")

    @staticmethod
    def _in_app_folder(path):
        return path == APP_FOLDER or path.startswith(APP_FOLDER + "/")

    def account(self, lid):
        a = self.accounts.get(str(lid or ""))
        if not a:
            raise FileNotFoundError
        return a

    # -- choosing folders
    def browse(self, lid, root, path):
        a = self.account(lid)
        f = {"root": root or "mydrive", "path": clean_rel(path)}
        if a.rec.get("access") == "app":
            # only the Stargate folder exists for this permission
            if f["root"] != "mydrive":
                raise self.h.PathError("With “Stargate folder only”, only the Stargate folder can be used")
            if not f["path"]:
                return {"dirs": [APP_FOLDER], "drives": [], "app_only": True}
            if not self._in_app_folder(f["path"]):
                raise self.h.PathError("With “Stargate folder only”, only the Stargate folder can be used")
        rows = a._run(self.rc.json, a.env(), ["lsjson", a.base(f) + f["path"], "--dirs-only", "--no-mimetype"], 120) or []
        dirs = sorted((e["Name"] for e in rows if e.get("IsDir") and not self.h.hidden(e.get("Name") or "")), key=str.lower)
        drives = []
        if not path and (root or "mydrive") == "mydrive":
            try:
                drives = a._run(self.rc.json, a.env(), ["backend", "drives", f"{a.remote}:"], 60) or []
            except (OSError, PermissionError):
                drives = []
        return {"dirs": dirs, "drives": [{"id": d.get("id"), "name": d.get("name")} for d in drives if d.get("id")]}

    def set_folders(self, lid, folders):
        a = self.account(lid)
        out, names = [], set()
        old = {(f.get("root"), f.get("path")): f for f in a.folders()}
        for f in folders[:40]:
            root = str(f.get("root") or "mydrive")
            if not (root in ("mydrive", "shared") or re.fullmatch(r"td:[A-Za-z0-9_-]{5,100}", root)):
                raise self.h.PathError("Unknown Drive")
            path = clean_rel(f.get("path"))
            if a.rec.get("access") == "app" and (root != "mydrive" or not self._in_app_folder(path)):
                raise self.h.PathError("With “Stargate folder only”, pick the Stargate folder or a folder inside it")
            name = self.h.safe_filename(str(f.get("name") or "").strip() or (path.rsplit("/", 1)[-1] if path else "My Drive"))
            base, i = name, 2
            while name in names:
                name, i = f"{base} ({i})", i + 1
            names.add(name)
            prev = old.get((root, path), {})
            out.append({"name": name, "root": root, "path": path,
                        "writable": bool(f.get("writable")) and a.rec.get("access") in WRITE_ACCESS and root != "shared",
                        "acked": bool(prev.get("acked")),
                        **{k: prev[k] for k in ("encrypted", "enc_id") if k in prev}})
            if "encrypted" not in prev:
                found = self._detect_encrypted(a, out[-1])
                if found:
                    out[-1].update(encrypted=True, enc_id=found)
        with self.lock:
            a.rec["folders"] = out
            self.data["accounts"][a.lid] = a.rec
            self._save()
        self.broker.writable[a.lid] = a.writable()
        self.changed()
        return out

    # -- Encrypted folders
    def _detect_encrypted(self, a, f):
        """A Drive folder that already holds a Stargate record (made by this
        hub before, or by another one): it's encrypted. Returns its id."""
        import stargate_vault
        try:
            blob = a._run(self.rc.run, a.env(), ["cat", a.base(f) + join(f.get("path", ""), stargate_vault.RECORD)], 60)
        except Exception:
            return None
        return blob[8:24].hex() if blob[:4] == b"SGM1" and len(blob) > 24 else None

    def _save_folder(self, a, name, **changes):
        with self.lock:
            for f in a.folders():
                if f["name"] == name:
                    f.update(changes)
                    for k, v in list(f.items()):
                        if v is None:
                            f.pop(k)
            self.data["accounts"][a.lid] = a.rec
            self._save()
        self.changed()

    def encrypt_folder(self, lid, name):
        """Turn on encryption for one Drive folder: straight away if it's
        empty, otherwise by encrypting what's there (a one-time migration
        that the page shows, folder by folder)."""
        a = self.account(lid)
        f = a.folder(name)
        if f.get("encrypted"):
            raise self.h.PathError("That folder is already encrypted")
        if name not in a.writable():
            raise self.h.PathError("Make the folder read-write first: encrypting it means rewriting what's in it")
        if not self.vault.exists():
            raise self.h.PathError("Make an encryption key first")
        if not self.vault.confirmed():
            raise self.h.PathError("Confirm that you saved the recovery key first")
        if (lid, name) in self.migrations and self.migrations[(lid, name)].get("running"):
            raise self.h.PathError("Already encrypting that folder")
        spec = a.spec(name, "")
        rows = a._run(self.rc.json, a.env(), ["lsjson", spec, "--no-mimetype"], 120) or []
        fid = a.enc.init_root(name)
        self._save_folder(a, name, encrypted=True, enc_id=fid)
        a.forget_list(spec)
        if not rows:
            return {"state": "encrypted", "files": 0}
        m = self.migrations[(lid, name)] = {"done": 0, "total": None, "failed": [], "running": True, "started": int(time.time())}

        def progress(done, total, failed):
            m.update(done=done, total=total, failed=list(failed)[:50])
            self.changed()

        def run():
            try:
                a.enc.migrate(name, progress)
            except Exception as e:  # noqa: BLE001
                m["error"] = type(e).__name__
            finally:
                m["running"] = False
                if not m["failed"] and not m.get("error"):
                    self.migrations.pop((lid, name), None)
                self.changed()
        threading.Thread(target=run, name="stargate-encrypt", daemon=True).start()
        return {"state": "encrypting", "files": len(rows)}

    def encrypted_folders(self):
        return [(a, f["name"]) for a in self.accounts.values() for f in a.folders() if f.get("encrypted")]

    def rotate_key(self):
        """A new master key. Every encrypted folder's records are
        re-sealed and file keys re-wrapped; file data isn't touched."""
        old, new = self.vault.begin_rotation()
        n = 0
        for a, name in self.encrypted_folders():
            n += a.enc.rewrap(name, old, new)
        self.vault.finish_rotation()
        return n

    def restore_key(self, lid, name, typed):
        a = self.account(lid)
        f = a.folder(name)
        import stargate_vault
        try:
            blob = a._run(self.rc.run, a.env(), ["cat", a.base(f) + join(f.get("path", ""), stargate_vault.RECORD)], 120)
        except FileNotFoundError:
            raise self.h.PathError("That Drive folder isn't encrypted by Stargate") from None
        try:
            self.vault.restore(typed, blob)
        except ValueError as e:
            raise self.h.PathError(str(e)) from None
        if not f.get("encrypted"):
            self._save_folder(a, name, encrypted=True, enc_id=blob[8:24].hex())

    def ack(self, lid, folder):
        a = self.account(lid)
        with self.lock:
            for f in a.folders():
                if f["name"] == folder:
                    f["acked"] = True
            self._save()

    def acked(self, lid, folder):
        a = self.accounts.get(lid)
        return not a or any(f["name"] == folder and f.get("acked") for f in a.folders())

    def rename(self, lid, label):
        a = self.account(lid)
        label = str(label or "").strip()[:40]
        if not label:
            raise self.h.PathError("Give it a name")
        with self.lock:
            a.rec["label"] = label
            self._save()
        self.changed()

    # -- signing out: the token and every trace of the account go
    def signout(self, lid):
        a = self.account(lid)
        with self.lock:
            self.broker.detach(lid)
            self.accounts.pop(lid, None)
            (self.data.get("accounts") or {}).pop(lid, None)
            self._save()
        self.cache.forget(lid)
        try:
            self.forget_index(lid)
        except Exception:
            pass
        offl = self.cfg.get("offload_rules") or []
        if any(lid in json.dumps(r) for r in offl):
            self.cfg["offload_rules"] = [r for r in offl if lid not in json.dumps(r)]
            self.save_cfg()
        self.changed()
        return a.name

    def forget_everything(self):
        """When this computer stops being the hub, it signs out of Google."""
        for lid in list(self.accounts):
            try:
                self.signout(lid)
            except Exception:
                pass
        try:
            os.remove(self.path)
        except OSError:
            pass
        shutil.rmtree(self.cache.root, ignore_errors=True)
