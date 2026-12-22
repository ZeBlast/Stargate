"""Files arriving at the hub from other devices, while they arrive.

A phone's camera backup (the Android app PUTs one file after another to
/api/upload) and uploads from another browser (/api/up/*) used to be
invisible: files just appeared in the folder. Each upload is now counted
here while its bytes come in and while the landing zone checks it, and
uploads from one device close together in time form one "arrival" (a
batch). The In transit page, the dock and the Starmap show them.

Nothing here leaves the hub. The list is served only to the owner's own
devices (GET /api/jobs, "incoming"); the live stream only says "transfers
changed", never a name.
"""

import itertools
import threading
import time
from collections import deque

IDLE = 30          # seconds without a new file before an arrival counts as finished
KEEP = 120         # seconds a finished arrival stays listed
STALE = 15 * 60    # an upload that stopped mid-way (phone left the Wi-Fi) is dropped after this
NOTIFY_EVERY = 1.0  # at most one "transfers changed" per second while bytes flow


class Incoming:
    def __init__(self, clock=time.time, on_change=None):
        self.clock = clock
        self.on_change = on_change
        self.lock = threading.Lock()
        self.files = {}      # key -> one file on its way in
        self.batches = {}    # (dev, via) -> the arrival it belongs to
        self.done = []       # finished arrivals, newest last
        self._seq = itertools.count(1)
        self._told = 0.0

    # --- one file -----------------------------------------------------------
    def begin(self, key, dev, via, share, path, name, size, got=0, batch_total=None, batch_index=None):
        now = self.clock()
        with self.lock:
            self._prune(now)
            b = self.batches.get((dev, via))
            if b is None:
                b = self.batches[(dev, via)] = {
                    "id": f"in{next(self._seq)}", "dev": dev, "via": via, "share": share, "path": path,
                    "started": now, "last": now, "files_done": 0, "files_failed": 0, "bytes_done": 0,
                    "total": None, "base": 0, "samples": deque(maxlen=12)}
            if batch_total:
                try:
                    total, index = int(batch_total), int(batch_index or 0)
                    if total > 0:
                        # the phone says how many are in this run: "12 of 340"
                        b["total"] = total
                        b["base"] = max(0, b["files_done"] + b["files_failed"] - index)
                except (TypeError, ValueError):
                    pass
            if (b["share"], b["path"]) != (share, path):
                b["share"], b["path"] = share, path
            old = self.files.pop(key, None)
            self.files[key] = {"batch": b, "name": name, "size": max(0, int(size or 0)), "got": int(got or 0),
                               "phase": "receiving", "last": now, "was": old["got"] if old else 0}
            b["last"] = now
        self._notify(force=True)

    def progress(self, key, got):
        now = self.clock()
        with self.lock:
            f = self.files.get(key)
            if not f:
                return
            f["got"] = max(f["got"], int(got))
            f["last"] = f["batch"]["last"] = now
            self._sample(f["batch"], now)
        self._notify()

    def add(self, key, n):
        with self.lock:
            f = self.files.get(key)
            got = (f["got"] + n) if f else 0
        if f:
            self.progress(key, got)

    def checking(self, key):
        with self.lock:
            f = self.files.get(key)
            if f:
                f["phase"] = "checking"
                f["got"] = max(f["got"], f["size"])
                f["last"] = f["batch"]["last"] = self.clock()
        self._notify(force=True)

    def end(self, key, ok=True):
        now = self.clock()
        with self.lock:
            f = self.files.pop(key, None)
            if not f:
                return
            b = f["batch"]
            if ok:
                b["files_done"] += 1
                b["bytes_done"] += max(f["size"], f["got"])
            else:
                b["files_failed"] += 1
            b["last"] = now
            self._sample(b, now, force=True)
            key_b = next((k for k, v in self.batches.items() if v is b), None)
            busy = any(x["batch"] is b for x in self.files.values())
            if key_b and not busy and b["total"] and b["files_done"] + b["files_failed"] - b["base"] >= b["total"]:
                del self.batches[key_b]  # the phone said how many: that was the last one
                b["finished"] = now
                self.done.append(b)
        self._notify(force=True)

    # --- what pages see -------------------------------------------------------
    def snapshot(self):
        now = self.clock()
        with self.lock:
            self._prune(now)
            out = []
            for b in list(self.batches.values()) + self.done:
                files = [f for f in self.files.values() if f["batch"] is b]
                partial = sum(min(f["got"], f["size"] or f["got"]) for f in files)
                moved = b["bytes_done"] + partial
                live = any(v is b for v in self.batches.values())
                rate = 0.0
                old = [s for s in b["samples"] if now - s[0] <= 8]
                if live and len(old) >= 2 and now - old[-1][0] < 5 and old[-1][0] > old[0][0]:
                    rate = max(0.0, (old[-1][1] - old[0][1]) / (old[-1][0] - old[0][0]))
                status = ("receiving" if any(f["phase"] == "receiving" for f in files)
                          else "checking" if files else "waiting" if live else "done")
                total = b["total"]
                count = b["files_done"] + b["files_failed"] - b["base"]
                out.append({
                    "id": b["id"], "dev": b["dev"], "via": b["via"], "share": b["share"], "path": b["path"],
                    "status": status, "started": b["started"], "last": b["last"],
                    "files_done": b["files_done"], "files_failed": b["files_failed"],
                    "files_total": max(total, count + len(files)) if total else None,
                    "bytes_done": moved,
                    "bytes_total": moved + sum(max(0, f["size"] - f["got"]) for f in files),
                    "current": [{"name": f["name"], "size": f["size"], "got": min(f["got"], f["size"] or f["got"]),
                                 "phase": f["phase"]} for f in files][:4],
                    "rate": round(rate),
                })
            return out

    def active(self):
        with self.lock:
            self._prune(self.clock())
            return len(self.batches)

    # --- housekeeping -----------------------------------------------------------
    def _sample(self, b, now, force=False):
        """Bytes so far, a few times a second at most, for the speed."""
        if not force and b["samples"] and now - b["samples"][-1][0] < 0.5:
            return
        partial = sum(min(f["got"], f["size"] or f["got"]) for f in self.files.values() if f["batch"] is b)
        b["samples"].append((now, b["bytes_done"] + partial))

    def _prune(self, now):
        for k in [k for k, f in self.files.items() if now - f["last"] > STALE]:
            f = self.files.pop(k)
            f["batch"]["files_failed"] += 1
        busy = {id(f["batch"]) for f in self.files.values()}
        for k, b in list(self.batches.items()):
            if id(b) not in busy and now - b["last"] > IDLE:
                del self.batches[k]
                b["finished"] = now
                self.done.append(b)
        self.done = [b for b in self.done if now - b["finished"] < KEEP][-20:]

    def _notify(self, force=False):
        if not self.on_change:
            return
        now = self.clock()
        if not force and now - self._told < NOTIFY_EVERY:
            return
        self._told = now
        try:
            self.on_change()
        except Exception:  # noqa: BLE001 - telling pages is best effort
            pass
