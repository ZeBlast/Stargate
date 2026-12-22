"""How far along opening a file from somewhere else has got.

Opening a file that lives on a linked computer (the VM) or in a Google
Drive account used to show only "Opening..." until it was ready. While
the hub fetches it, it now notes what it's doing here, and the viewer asks
(GET /api/opening?id=...) a few times a second to show it: who it's
waiting on, how many bytes have come, how fast, and about how long is left.

Keys are (link id, folder, path): the same words the hub uses to ask the
other computer or the Drive account, so both ends name a file the same
way without passing anything else around. Nothing here is written to disk
and an entry goes as soon as its file has arrived (or failed).
"""
import os
import threading
import time

KEEP_DONE = 3.0   # seconds a finished entry is still answered (the page's last look)


class Opening:
    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def begin(self, key, stage="waiting", total=None):
        """Something is being fetched for `key`. Several requests for the same
        file share one entry."""
        now = time.time()
        with self.lock:
            it = self.items.get(key)
            if it and not it.get("ended"):
                it["users"] += 1
                return
            self.items[key] = {"stage": stage, "t0": now, "done": 0, "total": total, "users": 1,
                               "samples": [(now, 0)], "file": None}

    def update(self, key, done=None, total=None, stage=None):
        with self.lock:
            it = self.items.get(key)
            if not it:
                return
            if stage:
                it["stage"] = stage
            if total is not None:
                it["total"] = total
            if done is not None:
                it["done"] = done
                self._sample(it, done)

    def add(self, key, n):
        with self.lock:
            it = self.items.get(key)
            if it:
                it["done"] += n
                self._sample(it, it["done"])

    def watch_file(self, key, path, total):
        """Bytes arrive in a file someone else writes (rclone): its size is the progress."""
        with self.lock:
            it = self.items.get(key)
            if it:
                it.update(file=path, total=total, stage="fetching")

    def end(self, key):
        with self.lock:
            it = self.items.get(key)
            if not it:
                return
            it["users"] -= 1
            if it["users"] <= 0:
                it["ended"] = time.time()
        self._trim()

    @staticmethod
    def _sample(it, done):
        now = time.time()
        s = it["samples"]
        if not s or now - s[-1][0] >= 0.2:
            s.append((now, done))
            while len(s) > 2 and now - s[0][0] > 3:
                s.pop(0)

    def get(self, key):
        with self.lock:
            it = self.items.get(key)
            if not it:
                return None
            if it.get("file"):
                try:
                    it["done"] = os.path.getsize(it["file"])
                except OSError:
                    pass
                self._sample(it, it["done"])
            now = time.time()
            s = it["samples"]
            rate = 0.0
            if len(s) >= 2 and s[-1][0] > s[0][0]:
                rate = max(0.0, (s[-1][1] - s[0][1]) / (s[-1][0] - s[0][0]))
            total, done = it["total"], it["done"]
            left = (total - done) / rate if rate > 0 and total else None
            return {"stage": "done" if it.get("ended") else it["stage"], "done": done, "total": total,
                    "rate": round(rate), "elapsed": round(now - it["t0"], 1),
                    "left": round(left, 1) if left is not None else None}

    def _trim(self):
        now = time.time()
        with self.lock:
            for k in [k for k, v in self.items.items() if v.get("ended") and now - v["ended"] > KEEP_DONE]:
                del self.items[k]
            if len(self.items) > 500:  # something never ended: forget the oldest
                for k in sorted(self.items, key=lambda k: self.items[k]["t0"])[:100]:
                    del self.items[k]


OPENING = Opening()


class Tracked:
    """with Tracked(key): ... begin on enter, end on leave."""

    def __init__(self, key, stage="waiting", total=None):
        self.key, self.stage, self.total = key, stage, total

    def __enter__(self):
        OPENING.begin(self.key, self.stage, self.total)
        return OPENING

    def __exit__(self, *exc):
        OPENING.end(self.key)
        return False
