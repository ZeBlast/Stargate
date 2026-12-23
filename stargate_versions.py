"""File versions and the mass-change guard.

Versions: when a file on the hub is replaced or saved over (Replace when
copying or uploading, a wormhole set to replace, the text editor, a save
over the network drive), the file that was there is moved aside into a
hidden ".stargate-versions" folder at the top of its shared folder, on the
same disk, so it takes no time and no extra space at that moment. A record
(which file, when, its size and date, who replaced it and how) is kept in
.secrets/versions.json, so Info can list a file's older versions and put
one back.

  * Each file keeps its newest `versions_per_file` (10) older versions; an
    older one beyond that moves on to the computer's Recycle Bin.
  * After `versions_days` (30), a version moves on to the Recycle Bin too,
    as the Trash does, so nothing is ever lost silently.
  * Putting a version back keeps the file that's there now as a version
    first, so a restore can itself be undone.
  * Names starting with "." are never listed, opened, indexed or searched,
    so the versions folder is invisible to devices, the drive and search.

The guard: a program saving or deleting lots of files over the network
drive in a few minutes (a script gone wrong, or ransomware encrypting a
laptop's mapped drive) pauses that device's drive: it can still read, but
can't change anything until someone allows it again on the hub (PIN).
Files it already deleted are in the Trash; files it saved over are in
their versions.
"""
import collections
import json
import os
import secrets
import shutil
import threading
import time

import stargate_trash

VERSIONS_DIR = ".stargate-versions"
DEFAULT_DAYS = 30
DEFAULT_PER_FILE = 10
GUARD_FILES = 200
GUARD_MINUTES = 5


def versions_root(share_root):
    return os.path.join(share_root, VERSIONS_DIR)


def _hex(s):
    return bool(s) and all(c in "0123456789abcdef" for c in str(s))


class Versions:
    """Older versions of files in the hub's shared folders."""

    def __init__(self, path, write_json):
        self.records = stargate_trash.Records(path, write_json)
        self.lock = threading.Lock()

    def keep(self, share_root, share, rel, full, by=None, by_name=None, why="replaced",
             per_file=DEFAULT_PER_FILE, to_bin=None):
        """Move `full` (a file inside share_root) aside as an older version
        of share/rel. Returns the record. Raises OSError if it can't (another
        disk, permissions, not a plain file), leaving the file where it is."""
        if os.path.islink(full) or not os.path.isfile(full):
            raise OSError("only plain files get versions")
        st = os.stat(full)
        root = versions_root(share_root)
        if not os.path.isdir(root):
            os.makedirs(root, exist_ok=True)
            stargate_trash._hide(root)
        vid = secrets.token_hex(8)
        slot = os.path.join(root, vid)
        os.mkdir(slot)
        try:
            os.rename(full, os.path.join(slot, os.path.basename(full)))  # same disk: instant, nothing copied
        except OSError:
            os.rmdir(slot)
            raise
        rec = self.records.add({"vid": vid, "share": share, "root": share_root, "path": rel.strip("/"), "size": st.st_size,
                                "mtime": int(st.st_mtime), "by": by, "by_name": by_name, "why": why})
        self.trim(share_root, share, rel, per_file, to_bin)
        return rec

    def of(self, share, rel):
        """A file's older versions, newest first."""
        rel = rel.strip("/")
        mine = [(n, r) for n, r in enumerate(self.records.all()) if r.get("share") == share and r.get("path") == rel]
        return [r for _, r in sorted(mine, key=lambda x: (x[1].get("at", 0), x[0]), reverse=True)]  # newest kept last

    def counts(self, share, folder):
        """{name: number of versions} for the files directly in share/folder."""
        folder = folder.strip("/")
        out = {}
        for r in self.records.all():
            if r.get("share") != share:
                continue
            parent, _, name = str(r.get("path", "")).rpartition("/")
            if parent == folder:
                out[name] = out.get(name, 0) + 1
        return out

    def get(self, rid):
        return self.records.get(rid)

    def file_of(self, share_root, rec):
        """The stored older version's path. Raises FileNotFoundError."""
        if not _hex(rec.get("vid")):
            raise FileNotFoundError
        slot = os.path.join(versions_root(share_root), rec["vid"])
        names = os.listdir(slot) if os.path.isdir(slot) else []
        if len(names) != 1:
            raise FileNotFoundError
        return slot, os.path.join(slot, names[0])

    def purge(self, share_root, rec, to_bin=None):
        """Remove a version for good, or (to_bin) hand it to the Recycle Bin."""
        try:
            slot, src = self.file_of(share_root, rec)
        except FileNotFoundError:
            self.records.drop(rec["id"])
            return
        if to_bin:
            to_bin(src)
        else:
            os.remove(src)
        shutil.rmtree(slot, ignore_errors=True)
        self.records.drop(rec["id"])

    def trim(self, share_root, share, rel, per_file, to_bin=None):
        for rec in self.of(share, rel)[max(1, int(per_file)):]:
            try:
                self.purge(share_root, rec, to_bin)
            except OSError:
                pass

    def restore(self, share_root, rec, full, by=None, by_name=None, per_file=DEFAULT_PER_FILE, to_bin=None):
        """Put an older version back at `full`. The file there now becomes
        a version itself first. Returns the record of that one, or None."""
        with self.lock:
            slot, src = self.file_of(share_root, rec)
            now = None
            if os.path.lexists(full):
                now = self.keep(share_root, rec["share"], rec["path"], full, by, by_name, "before restore",
                                per_file=per_file + 1, to_bin=to_bin)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            try:
                os.rename(src, full)
            except OSError:
                if now:  # put back what was there, as it was
                    _, back = self.file_of(share_root, now)
                    os.rename(back, full)
                    shutil.rmtree(os.path.dirname(back), ignore_errors=True)
                    self.records.drop(now["id"])
                raise
            shutil.rmtree(slot, ignore_errors=True)
            self.records.drop(rec["id"])
            return now

    def expired(self, days):
        return self.records.expired(days)

    def follow(self, share, old_rel, new_rel):
        """A file or folder renamed or moved within its shared folder
        through Stargate: its versions follow it."""
        old_rel, new_rel = old_rel.strip("/"), new_rel.strip("/")
        if not old_rel or old_rel == new_rel:
            return 0
        with self.records.lock:
            items = self.records._load()
            n = 0
            for r in items:
                p = str(r.get("path", ""))
                if r.get("share") == share and (p == old_rel or p.startswith(old_rel + "/")):
                    r["path"] = new_rel + p[len(old_rel):]
                    n += 1
            if n:
                self.records.write_json(self.records.path, items, private=True)
        return n

    def usage(self):
        recs = self.records.all()
        return {"count": len(recs), "size": sum(r.get("size") or 0 for r in recs)}


class Guard:
    """Counts the files each device saves over or deletes through the
    network drive; one that passes `limit` files in `minutes` is paused
    until it's allowed again. The pauses outlast a restart of the hub."""

    def __init__(self, path, write_json, limit=GUARD_FILES, minutes=GUARD_MINUTES, now=time.time):
        self.path, self.write_json, self.now = path, write_json, now
        self.limit, self.minutes = limit, minutes
        self.lock = threading.Lock()
        self.seen = collections.defaultdict(collections.deque)
        try:
            with open(path, encoding="utf-8") as f:
                self.paused = {str(k): v for k, v in (json.load(f) or {}).items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            self.paused = {}

    def set_limits(self, limit, minutes):
        self.limit, self.minutes = max(10, int(limit)), max(1, float(minutes))

    def _save(self):
        self.write_json(self.path, self.paused, private=True)

    def note(self, dev, what="changed", n=1):
        """Count n changes by dev. Returns True when this pauses it."""
        if not dev:
            return False
        t = self.now()
        with self.lock:
            if dev in self.paused:
                return False
            q = self.seen[dev]
            q.extend([t] * n)
            while q and q[0] < t - self.minutes * 60:
                q.popleft()
            if len(q) < self.limit:
                return False
            self.paused[dev] = {"at": int(t), "count": len(q), "minutes": self.minutes, "last": what}
            q.clear()
            self._save()
            return True

    def is_paused(self, dev):
        return bool(dev) and dev in self.paused

    def resume(self, dev):
        with self.lock:
            self.seen.pop(dev, None)
            if self.paused.pop(dev, None) is None:
                return False
            self._save()
            return True

    def forget(self, dev):
        """A removed device: nothing left to pause or allow."""
        return self.resume(dev)

    def all(self):
        with self.lock:
            return {k: dict(v) for k, v in self.paused.items()}
