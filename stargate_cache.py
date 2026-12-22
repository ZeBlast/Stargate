"""What viewing leaves behind, and nothing else.

Everything a computer keeps only because someone *looked* at a file lives in
one folder, `<data>/.cache`, protected like `.secrets` (only this account can
open it):

  thumbs/   small grid pictures. The one thing allowed to stay between
            sessions. Stored encrypted (AES-256-GCM) under a key kept
            in .secrets/cache.key, so the folder on its own shows nothing.
  view/     everything else a viewer needed: screen-size previews (also
            encrypted) and Google Drive files fetched to read. Removed when the viewer closes, after
            IDLE seconds without use (a phone that closed its tab), and in
            full every time the program starts (a crash or a kill).

A hard cap (cache_mb, 500 MB by default) covers both; past it, the least
recently used items go first. "Clear" removes what you ask for and says how
much it was.

Deletion is ordinary deletion: files are removed from the filesystem promptly.
Overwriting before deleting isn't attempted or promised, because on SSDs and
journaling filesystems it can't be guaranteed.

Saved files (Save, Download, files sent to a device's Inbox, folders you
share) are never in here and nothing in here touches them.
"""
import hashlib
import os
import secrets
import shutil
import threading
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"SGC1"
IDLE = 15 * 60            # a viewed item untouched this long is removed
DEFAULT_CAP_MB = 500


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _walk(root):
    out = []
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = os.path.join(dirpath, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out.append((max(st.st_atime, st.st_mtime), st.st_size, p))
    return out


class ViewCache:
    def __init__(self, root, secrets_dir, cap_mb=DEFAULT_CAP_MB, idle=IDLE, protect=None):
        self.root = root
        self.thumbs = os.path.join(root, "thumbs")
        # Medium images (2048 px) for the viewer, kept like thumbnails
        # but apart: outside the cap, through restarts, cleared on purpose.
        self.medium = os.path.join(root, "medium")
        self.view = os.path.join(root, "view")
        self.secrets_dir = secrets_dir
        self.cap = int(cap_mb) << 20
        self.idle = idle
        self.lock = threading.RLock()
        self.tags = {}        # file id -> set of paths in view/ made for it
        self.used = {}        # file id -> when a viewer last used it
        self.busy = {}        # path -> how many readers/writers have it open right now
        self.closed = set()   # busy paths whose viewer closed: removed on release
        self._key = None
        self.removed_total = 0
        self._trim_owed = 0   # bytes of thumbnails put since the last trim
        self._trim_t = 0.0
        for d in (self.root, self.thumbs, self.view, self.medium):
            os.makedirs(d, exist_ok=True)
        self.warning = None
        if protect:
            try:
                self.warning = protect(self.root) or None
            except Exception as e:  # never fatal, but said out loud
                self.warning = type(e).__name__
            if self.warning:
                print(f"  ! Couldn't make the cache folder private to your account ({self.warning}).")

    # ------------------------------------------------------------ keys
    def key(self):
        if self._key is None:
            path = os.path.join(self.secrets_dir, "cache.key")
            os.makedirs(self.secrets_dir, exist_ok=True)
            try:
                with open(path, "rb") as f:
                    k = f.read()
            except OSError:
                k = b""
            if len(k) != 32:
                k = secrets.token_bytes(32)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(k)
            self._key = k
        return self._key

    @staticmethod
    def name_of(*parts):
        return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()

    # ------------------------------------------------------------ encrypted blobs
    def _blob_path(self, area, name):
        base = self.thumbs if area == "thumbs" else self.medium if area == "medium" else os.path.join(self.view, area)
        return os.path.join(base, name[:2], name + ".sgc")

    def put(self, area, name, data, file_id=None):
        """Store bytes encrypted. area "thumbs" stays between sessions; any
        other area is under view/ and is removed with its file id."""
        path = self._blob_path(area, name)
        nonce = secrets.token_bytes(12)
        blob = MAGIC + nonce + AESGCM(self.key()).encrypt(nonce, data, (area + "/" + name).encode())
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{secrets.token_hex(4)}.tmp"
        with open(tmp, "wb") as f:
            f.write(blob)
        os.replace(tmp, path)
        if area == "medium":
            return path  # kept apart: not tagged to a viewer, not under the cap
        if file_id is not None and area != "thumbs":
            self.tag(file_id, path)
        if area == "thumbs":
            # Trimming walks the whole cache; with 10,000 thumbnails
            # being made, doing that after each one took longer than making
            # them. Small thumbnails trim every 4 MB or 10 s instead.
            with self.lock:
                self._trim_owed += len(blob)
                due = self._trim_owed >= (4 << 20) or time.monotonic() - self._trim_t > 10
                if due:
                    self._trim_owed, self._trim_t = 0, time.monotonic()
            if due:
                self.trim()
        else:
            self.trim()
        return path

    def get(self, area, name, file_id=None):
        path = self._blob_path(area, name)
        try:
            with open(path, "rb") as f:
                blob = f.read()
        except OSError:
            return None
        if blob[:4] != MAGIC or len(blob) < 4 + 12 + 16:
            self._drop(path)
            return None
        try:
            data = AESGCM(self.key()).decrypt(blob[4:16], blob[16:], (area + "/" + name).encode())
        except InvalidTag:
            self._drop(path)  # damaged or from another key: make it again
            return None
        try:
            os.utime(path)  # recently used
        except OSError:
            pass
        if file_id is not None and area not in ("thumbs", "medium"):
            self.tag(file_id, path)
        return data

    # ------------------------------------------------------------ plain session files
    def path(self, area, name, file_id=None):
        """A path under view/<area>/ for something that has to be a file
        (a Drive file rclone fetches)."""
        p = os.path.join(self.view, area, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if file_id is not None:
            self.tag(file_id, p)
        return p

    def tag(self, file_id, path):
        with self.lock:
            self.tags.setdefault(file_id, set()).add(path)
            self.used[file_id] = time.time()
            self.closed.discard(path)

    def touch(self, file_id):
        """A viewer still has this file open (it says so every few minutes)."""
        with self.lock:
            if file_id in self.tags:
                self.used[file_id] = time.time()

    def hold(self, path):
        with self.lock:
            self.busy[path] = self.busy.get(path, 0) + 1

    def release(self, path):
        with self.lock:
            n = self.busy.get(path, 0) - 1
            if n > 0:
                self.busy[path] = n
                return
            self.busy.pop(path, None)
            drop = path in self.closed
            self.closed.discard(path)
        if drop:
            self._drop(path)

    def serving(self, path):
        """with cache.serving(p): keep p while it's being sent."""
        cache = self

        class _Hold:
            def __enter__(self):
                cache.hold(path)
                return path

            def __exit__(self, *exc):
                cache.release(path)
        return _Hold()

    # ------------------------------------------------------------ removal
    def drop(self, area, name):
        """Remove one stored item."""
        return self._drop(self._blob_path(area, name))

    def _drop(self, path):
        n = _size(path)
        try:
            os.remove(path)
        except OSError:
            return 0
        self.removed_total += n
        return n

    def done(self, file_id):
        """The viewer showing this file closed: remove what it needed."""
        with self.lock:
            paths = self.tags.pop(file_id, set())
            self.used.pop(file_id, None)
            still = {p for ps in self.tags.values() for p in ps}  # another open viewer uses it too
            busy = [p for p in paths if p in self.busy and p not in still]
            self.closed.update(busy)  # removed the moment its last reader lets go
            paths = [p for p in paths if p not in self.busy and p not in still]
        removed = 0
        for p in paths:
            removed += self._drop(p)
        for p in paths + busy:
            removed += self._drop(p + ".part")
        return removed

    def sweep(self):
        """At start: nothing viewed survives a restart, only thumbnails."""
        removed = sum(s for _, s, _ in _walk(self.view))
        shutil.rmtree(self.view, ignore_errors=True)
        os.makedirs(self.view, exist_ok=True)
        for _, s, p in _walk(self.thumbs) + _walk(self.medium):
            if p.endswith((".tmp", ".part")) or not p.endswith(".sgc"):
                removed += self._drop(p)  # half-written, or a plaintext thumbnail from an old version
        with self.lock:
            self.tags.clear()
            self.used.clear()
        return removed

    def expire(self, now=None):
        """Viewed items nobody has touched for `idle` seconds (a closed tab
        never said goodbye)."""
        now = now or time.time()
        removed = 0
        with self.lock:
            busy = set(self.busy)
            last = {}
            for fid, ps in self.tags.items():
                for p in ps:
                    last[p] = max(last.get(p, 0), self.used.get(fid, 0))
        for t, _, p in _walk(self.view):
            if p not in busy and now - max(t, last.get(p, 0)) > self.idle:
                removed += self._drop(p)
        self._forget_missing()
        return removed

    def _forget_missing(self):
        with self.lock:
            for k in list(self.tags):
                self.tags[k] = {p for p in self.tags[k] if os.path.exists(p) or p in self.busy}
                if not self.tags[k]:
                    del self.tags[k]
                    self.used.pop(k, None)

    def trim(self, need=0):
        """Keep everything under the cap, least recently used first."""
        with self.lock:
            busy = set(self.busy)
        every = _walk(self.view) + _walk(self.thumbs)
        files = [f for f in every if f[2] not in busy and not f[2].endswith((".part", ".tmp"))]
        total = sum(s for _, s, _ in every)
        if total + need <= self.cap:
            return 0
        removed = 0
        # Viewer copies go before thumbnails (they're for one session
        # anyway); within each, least recently used first.
        for t, s, p in sorted(files, key=lambda f: (f[2].startswith(self.thumbs + os.sep), f[0])):
            if total + need <= self.cap:
                break
            if self._drop(p):
                total -= s
                removed += s
        self._forget_missing()
        return removed

    def room_for(self, nbytes):
        """Can something this big be cached at all (after evicting)?"""
        return nbytes <= self.cap

    def clear(self, what="all"):
        removed = 0
        if what in ("view", "all"):
            with self.lock:
                busy = set(self.busy)
            for _, _, p in _walk(self.view):
                if p not in busy:
                    removed += self._drop(p)
        if what in ("thumbs", "all"):
            for _, _, p in _walk(self.thumbs):
                removed += self._drop(p)
        if what == "medium":  # only on purpose: "all" is the viewing cache
            for _, _, p in _walk(self.medium):
                removed += self._drop(p)
        self._forget_missing()
        return removed

    def sizes(self):
        v = sum(s for _, s, _ in _walk(self.view))
        t = sum(s for _, s, _ in _walk(self.thumbs))
        m = sum(s for _, s, _ in _walk(self.medium))
        return {"view": v, "thumbs": t, "total": v + t, "medium": m, "cap": self.cap, "idle_minutes": self.idle // 60}

    def start(self, every=60):
        def loop():
            while True:
                time.sleep(every)
                try:
                    self.expire()
                    self.trim()
                except Exception as e:
                    print(f"  ! Cache check: {type(e).__name__}")
        threading.Thread(target=loop, name="stargate-cache", daemon=True).start()
        return self
