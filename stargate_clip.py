"""Shared clipboard.

Copy on one device, paste on another: the hub keeps the last few things sent
to the shared clipboard, in memory only. Nothing is written to disk, and it
all goes when the hub stops, after a day (clipboard_hours), or when you clear
it. Text up to 64 KB and images (PNG/JPEG) up to 5 MB.

Who may read it: linked computers, the Stargate window on the hub PC, and
paired devices the owner allowed (off for newly paired devices, never
for View-only ones). Clear all also tells synced computers to remove what
they got from it from their own clipboard.

Who sends what:
  * browsers: the clipboard panel (Ctrl+Shift+V, or Menu > Shared clipboard)
  * computers with the Stargate app: automatic, if you turn it on for that
    computer (off by default); items a password manager marks as private are
    skipped
  * the Android app: Send clipboard (share sheet or quick-settings tile)
"""
import hashlib
import secrets
import threading
import time

MAX_TEXT = 64 * 1024
MAX_IMAGE = 5 * 1024 * 1024
IMAGE_TYPES = {"image/png", "image/jpeg"}


class Clipboard:
    def __init__(self, max_items=20, hours=24):
        self.max_items = max_items
        self.ttl = hours * 3600
        self.items = []          # newest last
        self.seq = 0
        self.cleared = 0         # goes up on every Clear all: synced computers drop what they got (N3c)
        self.cond = threading.Condition()

    def _prune(self):
        cutoff = time.time() - self.ttl
        self.items = [i for i in self.items if i["at"] >= cutoff][-self.max_items:]

    def add(self, kind, data, source, source_id=""):
        if kind == "text":
            if not isinstance(data, str) or not data.strip():
                raise ValueError("Nothing to send")
            if len(data.encode("utf-8")) > MAX_TEXT:
                raise ValueError("That's more than 64 KB of text. Send it as a file instead.")
        elif kind in IMAGE_TYPES:
            if not data or len(data) > MAX_IMAGE:
                raise ValueError("Images on the shared clipboard can be up to 5 MB.")
        else:
            raise ValueError("Only text and PNG or JPEG images")
        digest = hashlib.sha256(data.encode("utf-8") if kind == "text" else data).hexdigest()
        with self.cond:
            self._prune()
            if self.items and self.items[-1]["hash"] == digest:
                return self.public(self.items[-1])  # the same thing again (e.g. synced back): no new item
            self.seq += 1
            item = {"id": secrets.token_hex(6), "seq": self.seq, "kind": kind, "data": data, "hash": digest,
                    "from": str(source or "")[:60], "from_id": source_id, "at": time.time()}
            self.items.append(item)
            self._prune()
            self.cond.notify_all()
            return self.public(item)

    @staticmethod
    def public(i):
        out = {k: i[k] for k in ("id", "seq", "kind", "from", "from_id", "at")}
        if i["kind"] == "text":
            out["text"] = i["data"]
        else:
            out["size"] = len(i["data"])
        return out

    def list(self, after=0):
        with self.cond:
            self._prune()
            return [self.public(i) for i in self.items if i["seq"] > after], self.seq

    def wait(self, after, timeout=25):
        """Long poll: return as soon as there's something newer than `after`."""
        end = time.time() + max(0, min(timeout, 55))
        with self.cond:
            while self.seq <= after:
                left = end - time.time()
                if left <= 0:
                    break
                self.cond.wait(left)
        return self.list(after)

    def image(self, item_id):
        with self.cond:
            for i in self.items:
                if i["id"] == item_id and i["kind"] != "text":
                    return i["kind"], i["data"]
        return None

    def delete(self, item_id):
        with self.cond:
            n = len(self.items)
            self.items = [i for i in self.items if i["id"] != item_id]
            self.cond.notify_all()
            return len(self.items) != n

    def clear(self):
        with self.cond:
            self.items = []
            self.cleared += 1
            self.seq += 1   # wakes everyone waiting, so they hear about it now
            self.cond.notify_all()


# ---------------------------------------------------------------- desktop helpers

def looks_secret(text):
    """A guess for clipboards where we can't see the password manager's
    "don't sync this" mark: one word of 8-64 characters mixing letters,
    digits and symbols, or a key/token block."""
    t = (text or "").strip()
    if "-----BEGIN" in t and "PRIVATE KEY" in t:
        return True
    if " " in t or "\n" in t or not 8 <= len(t) <= 64:
        return False
    classes = sum((any(c.islower() for c in t), any(c.isupper() for c in t), any(c.isdigit() for c in t),
                   any(not c.isalnum() for c in t)))
    return classes >= 3 and not t.startswith(("http://", "https://", "www."))


def windows_clipboard_private():
    """Windows: password managers (and Windows itself) put a format named
    ExcludeClipboardContentFromMonitorProcessing on things clipboard tools
    must not copy elsewhere. True if it's there now."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        fmts = [user32.RegisterClipboardFormatW(n) for n in
                ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory",
                 "CanUploadToCloudClipboard")]
        if user32.IsClipboardFormatAvailable(fmts[0]):
            return True
        # The other two say "no" with a 0 DWORD; treat their presence as private too.
        return bool(user32.IsClipboardFormatAvailable(fmts[1]) or user32.IsClipboardFormatAvailable(fmts[2]))
    except Exception:
        return False
