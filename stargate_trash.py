"""In-hub Trash with restore.

Deleting through Stargate (the web app, the Android app, the network drive,
or on a linked computer's read-write folder) moves the file or folder into
a hidden ".stargate-trash" folder at the top of its shared folder, on the
same disk, so it takes no time and no extra space. A record of it (name,
original folder, which device deleted it, when, size) is kept so the Trash
page can list it and put it back.

  * Restore moves it back to its original folder (made again if it's gone).
    If something with that name is there now, you choose: keep both,
    replace (the newer one goes to the Trash) or skip.
  * Delete permanently removes it now (PIN).
  * After trash_days (30), it moves on to the computer's own Recycle Bin /
    Trash, as a delete did before; so nothing is ever lost silently.
  * If it can't be moved into the hidden folder (another disk, permissions),
    it goes straight to the Recycle Bin and the Trash page says so: restore
    it from there.

Names starting with "." are never listed, opened, indexed or searched by
Stargate, so the trash folder is invisible to devices, the drive and search.
The same functions run on a linked computer, for its own folders.
"""
import json
import os
import secrets
import shutil
import threading
import time

TRASH_DIR = ".stargate-trash"
DEFAULT_DAYS = 30


def _hide(path):
    if os.name == "nt":  # also hidden in File Explorer
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)
        except (OSError, AttributeError):
            pass


def tree_size(path):
    if not os.path.isdir(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    n = 0
    for dirpath, _, files in os.walk(path):
        for f in files:
            try:
                n += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return n


def trash_root(share_root):
    return os.path.join(share_root, TRASH_DIR)


def move_in(share_root, full):
    """Move full (inside share_root) into its trash. Returns (id, size, is_dir).
    Raises OSError if it can't (another disk, permissions...)."""
    root = trash_root(share_root)
    if not os.path.isdir(root):
        os.makedirs(root, exist_ok=True)
        _hide(root)
    tid = secrets.token_hex(8)
    slot = os.path.join(root, tid)
    os.mkdir(slot)
    is_dir = os.path.isdir(full)
    size = tree_size(full)
    try:
        os.rename(full, os.path.join(slot, os.path.basename(full)))  # same disk: instant, nothing copied
    except OSError:
        os.rmdir(slot)
        raise
    return tid, size, is_dir


def _item(share_root, tid):
    if not tid or not all(c in "0123456789abcdef" for c in tid):
        raise FileNotFoundError
    slot = os.path.join(trash_root(share_root), tid)
    names = os.listdir(slot) if os.path.isdir(slot) else []
    if len(names) != 1:
        raise FileNotFoundError
    return slot, os.path.join(slot, names[0])


def unique(folder, name):
    base, ext = os.path.splitext(name)
    n, cand = 2, name
    while os.path.lexists(os.path.join(folder, cand)):
        cand = f"{base} ({n}){ext}"
        n += 1
    return cand


def restore(share_root, tid, folder, policy="ask", trash_old=None):
    """Put an item back into folder (an absolute path inside share_root).
    policy: "ask" (raise FileExistsError if the name is taken), "keep_both",
    "replace" (the file there now is trashed first, via trash_old) or "skip".
    Returns the name it has now, or None if skipped."""
    slot, src = _item(share_root, tid)
    name = os.path.basename(src)
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, name)
    if os.path.lexists(target):
        if policy == "skip":
            return None
        if policy == "keep_both":
            name = unique(folder, name)
            target = os.path.join(folder, name)
        elif policy == "replace" and trash_old:
            trash_old(target)
            if os.path.lexists(target):
                raise PermissionError("Couldn't move the file that's there now out of the way")
        else:
            raise FileExistsError
    os.rename(src, target)
    os.rmdir(slot)
    return name


def purge(share_root, tid, to_bin=None):
    """Remove an item for good, or (to_bin) hand it to the Recycle Bin."""
    slot, src = _item(share_root, tid)
    if to_bin:
        to_bin(src)
    elif os.path.isdir(src) and not os.path.islink(src):
        shutil.rmtree(src)
    else:
        os.remove(src)
    shutil.rmtree(slot, ignore_errors=True)


class Records:
    """The hub's list of what's in the Trash (.secrets/trash.json). Items on
    linked computers are listed here too; their files stay on that computer."""

    def __init__(self, path, write_json):
        self.path = path
        self.write_json = write_json
        self.lock = threading.Lock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def all(self):
        with self.lock:
            return self._load()

    def add(self, rec):
        rec = {"id": secrets.token_hex(6), "at": int(time.time()), **rec}
        with self.lock:
            items = self._load()
            items.append(rec)
            self.write_json(self.path, items, private=True)
        return rec

    def get(self, rid):
        return next((r for r in self.all() if r["id"] == rid), None)

    def drop(self, rid):
        with self.lock:
            items = self._load()
            keep = [r for r in items if r["id"] != rid]
            if len(keep) != len(items):
                self.write_json(self.path, keep, private=True)
            return len(keep) != len(items)

    def expired(self, days):
        cutoff = time.time() - days * 86400
        return [r for r in self.all() if r.get("at", 0) < cutoff]
