"""Storage for Stargate: how full each drive is, how big each shared folder
is, and the two guards every write passes through.

1. Free space: a copy, move, upload or offload is refused before it starts
   if it would leave the drive with less than `min_free_mb` (1 GB by
   default) free.
2. Folder size limits: a folder can be given a limit. Past 90 % the page
   warns; a file that would take the folder over 100 % is refused (and an
   upload waiting in the landing zone stays there until there's room).

The same code runs on the hub and on each linked computer, and each one
guards its own folders with its own settings.
"""
import errno
import os
import shutil
import threading
import time

WARN_AT = 0.9
SIZE_TTL = 20  # seconds a measured folder size is trusted


class NoSpace(OSError):
    """Raised when something won't fit. Shown to people as it is."""

    def __init__(self, msg):
        super().__init__(errno.ENOSPC, msg)

    def __str__(self):
        return self.strerror


def fmt(n):
    """Sizes as the app shows them (1 KB = 1024 bytes, like Windows)."""
    n = float(n or 0)
    if n < 1024:
        return f"{n:.0f} B"
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1024
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if n < 10 else f"{n:.0f} {unit}"


def min_free(cfg):
    try:
        return max(0, int(cfg.get("min_free_mb", 1024))) << 20
    except (TypeError, ValueError):
        return 1 << 30


def existing(path):
    """The nearest folder that exists (a destination may not exist yet)."""
    path = os.path.abspath(path)
    while not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def mount_of(path):
    path = existing(path)
    if os.name == "nt":
        drive = os.path.splitdrive(path)[0]
        return (drive + "\\") if drive else path
    while not os.path.ismount(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def disk(path):
    u = shutil.disk_usage(existing(path))
    return {"total": u.total, "used": u.used, "free": u.free}


# ---------------------------------------------------------------- folder sizes

class Sizes:
    """Folder sizes, measured by walking the folder (hidden files count: they
    take space too) and kept for a few seconds. Writes that land in a folder
    are added straight away, so parallel uploads can't all squeeze past a
    limit at once."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cache = {}     # path -> (time, bytes, files)
        self.pending = {}   # token -> (path, bytes) still being written

    def measure(self, path, deadline=20):
        path = os.path.abspath(path)
        with self.lock:
            hit = self.cache.get(path)
            if hit and time.time() - hit[0] < SIZE_TTL:
                return hit[1], hit[2]
        total, files, stop = 0, 0, time.time() + deadline
        for dirpath, dirnames, filenames in os.walk(path):
            for f in filenames:
                try:
                    total += os.lstat(os.path.join(dirpath, f)).st_size
                    files += 1
                except OSError:
                    pass
            if time.time() > stop:
                break
        with self.lock:
            self.cache[path] = (time.time(), total, files)
        return total, files

    def reserved(self, path):
        path = os.path.abspath(path)
        with self.lock:
            old = time.time() - 6 * 3600  # an upload abandoned half-way stops counting
            return sum(n for p, n, t in self.pending.values() if t > old and (p == path or p.startswith(path + os.sep)))

    def reserve(self, token, path, n):
        with self.lock:
            self.pending[token] = (os.path.abspath(path), n, time.time())

    def release(self, token):
        with self.lock:
            self.pending.pop(token, None)

    def wrote(self, path, n):
        """Something was just written to (n > 0) or removed from (n < 0) path."""
        path = os.path.abspath(path)
        with self.lock:
            for p, (t, size, files) in list(self.cache.items()):
                if path == p or path.startswith(p + os.sep):
                    self.cache[p] = (t, max(0, size + n), files)


SIZES = Sizes()


# ---------------------------------------------------------------- limits

def limits(cfg):
    out = []
    for lim in cfg.get("limits") or []:
        try:
            out.append({"share": str(lim["share"]), "path": str(lim.get("path", "")).strip("/"), "bytes": int(lim["bytes"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def inside(rel, folder):
    rel, folder = rel.strip("/"), folder.strip("/")
    return folder == "" or rel == folder or rel.startswith(folder + "/")


def covering(cfg, share, rel):
    return [l for l in limits(cfg) if l["share"] == share and inside(rel, l["path"])]


def set_limit(cfg, share, rel, nbytes):
    rel = rel.strip("/")
    keep = [l for l in limits(cfg) if not (l["share"] == share and l["path"] == rel)]
    if nbytes:
        keep.append({"share": share, "path": rel, "bytes": int(nbytes)})
    cfg["limits"] = keep
    return keep


def label(share, rel):
    return rel.rsplit("/", 1)[-1] if rel else share


def check(cfg, resolve, share, rel, size, src=None, disk_check=True, landing=None,
          hint="Raise the limit on the Storage page or make room first."):
    """Refuse (NoSpace) if `size` more bytes won't fit in share/rel, either on
    the drive or under a folder limit. src=(share, rel) of a file being moved
    within the same computer: limits it's already inside don't count it
    twice. Returns warnings for limits that will be 90 % full or more."""
    size = max(0, int(size or 0))
    folder = resolve(share, rel)
    if disk_check:
        need = size + min_free(cfg)
        free = shutil.disk_usage(existing(folder)).free
        if free < need:
            raise NoSpace(f"Not enough space on {cfg.get('name') or 'this computer'}: {fmt(free)} free, "
                          f"{fmt(size)} needed, and Stargate always leaves {fmt(min_free(cfg))} free.")
    if landing and disk_check:
        free = shutil.disk_usage(existing(landing)).free
        if free < size + min_free(cfg) and mount_of(landing) != mount_of(folder):
            raise NoSpace(f"Not enough space in the landing zone: {fmt(free)} free, {fmt(size)} needed.")
    warn = []
    for lim in covering(cfg, share, rel):
        if src and src[0] == share and inside(src[1], lim["path"]):
            continue
        root = resolve(lim["share"], lim["path"])
        used = SIZES.measure(root)[0] + SIZES.reserved(root) if os.path.isdir(root) else 0
        if used + size > lim["bytes"]:
            raise NoSpace(f"“{label(lim['share'], lim['path'])}” has a {fmt(lim['bytes'])} limit and {fmt(used)} is used, "
                          f"so {fmt(size)} more won't fit. {hint}")
        if lim["bytes"] and (used + size) / lim["bytes"] >= WARN_AT:
            warn.append({"share": lim["share"], "path": lim["path"], "used": used + size, "bytes": lim["bytes"]})
    return warn


def reserve_for(cfg, resolve, share, rel, size, token):
    """After check(): count an upload that's still arriving against every
    limit it falls under, until release(token)."""
    for lim in covering(cfg, share, rel):
        SIZES.reserve(f"{token}|{lim['share']}|{lim['path']}", resolve(lim["share"], lim["path"]), size)


def release(token):
    with SIZES.lock:
        for k in [k for k in SIZES.pending if k.split("|", 1)[0] == token]:
            SIZES.pending.pop(k, None)


# ---------------------------------------------------------------- report

def report(cfg, shares, resolve):
    """This computer's drives, which shared folders are on which drive, and
    every folder limit with how full it is. `shares` = {name: root path}."""
    disks, on = {}, {}
    for name, root in shares.items():
        try:
            m = mount_of(root)
            if m not in disks:
                disks[m] = {"id": m, "label": m.rstrip("\\/") or m, **disk(root), "shares": []}
            disks[m]["shares"].append(name)
            on[name] = m
        except OSError:
            continue
    lims = []
    for lim in limits(cfg):
        if lim["share"] not in shares:
            continue
        try:
            root = resolve(lim["share"], lim["path"])
            used, files = SIZES.measure(root) if os.path.isdir(root) else (0, 0)
        except Exception:
            used, files = 0, 0
        lims.append({**lim, "used": used, "files": files, "pct": round(used / lim["bytes"], 4) if lim["bytes"] else 0})
    return {"disks": list(disks.values()), "share_disk": on, "limits": lims, "min_free": min_free(cfg)}


# ---------------------------------------------------------------- Free space over time
HISTORY_DAYS = 90


class History:
    """One free-space reading a day per disk, for 90 days
    (.secrets/storage-history.json): {computer: {disk: [[day, free, total]]}}."""

    def __init__(self, path, write_json):
        import json
        import threading
        self.path, self.write_json = path, write_json
        self.lock = threading.Lock()
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def add(self, computer, disks, day=None):
        import time
        day = day or time.strftime("%Y-%m-%d")
        with self.lock:
            c = self.data.setdefault(computer, {})
            for d in disks:
                if d.get("free") is None:
                    continue
                pts = [p for p in c.get(d["id"], []) if p[0] != day]
                pts.append([day, int(d["free"]), int(d.get("total") or 0)])
                c[d["id"]] = sorted(pts)[-HISTORY_DAYS:]
            self.write_json(self.path, self.data, private=True)

    def has_today(self, computer):
        import time
        day = time.strftime("%Y-%m-%d")
        return any(p and p[-1][0] == day for p in (self.data.get(computer) or {}).values())

    def get(self, computer):
        with self.lock:
            return {k: list(v) for k, v in (self.data.get(computer) or {}).items()}

    def forget(self, computer):
        with self.lock:
            if self.data.pop(computer, None) is not None:
                self.write_json(self.path, self.data, private=True)


def tree_bytes(path):
    """Everything in a folder, hidden files included (Stargate's own folders)."""
    if os.path.isfile(path):
        return os.path.getsize(path)
    n = 0
    for dirpath, _, files in os.walk(path):
        for f in files:
            try:
                n += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return n
