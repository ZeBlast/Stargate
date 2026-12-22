"""Integrity scrub: a slow weekly re-read of every shared file.

Each computer (the hub, and each linked computer through its "scrub" op)
walks its own shared folders and re-reads files it hasn't checked in the
last week, a few files a minute, only while nothing else is going on. Each
file's SHA-256 is compared with the one in the hash cache:

  * same size and date, same fingerprint: fine (its check date moves on)
  * size or date changed: it was edited; the new fingerprint is recorded
  * same size and date, different fingerprint: the contents changed without
    the file being saved. That's what disk damage (bit rot) or tampering
    looks like. It is reported, never "fixed": nothing is changed or deleted.

Files never fingerprinted before are recorded on the way, which also lets
favourites and albums follow files renamed outside Stargate.
"""
import hashlib
import os
import threading
import time

WEEK = 7 * 86400
PIECE = 1 << 20
MAX_RATE = 40 << 20  # bytes a second while reading: leaves the disk to everything else


class Stopped(Exception):
    pass


def throttled_sha256(should_stop=None, rate=MAX_RATE):
    def read(path):
        h = hashlib.sha256()
        t0, n = time.monotonic(), 0
        with open(path, "rb") as f:
            while True:
                if should_stop and should_stop():
                    raise Stopped
                b = f.read(PIECE)
                if not b:
                    break
                h.update(b)
                n += len(b)
                ahead = n / rate - (time.monotonic() - t0)
                if ahead > 0:
                    time.sleep(min(ahead, 1))
        return h.hexdigest()
    return read


class Walker:
    """Goes through one computer's shared folders, a few files per step."""

    def __init__(self, roots, hashes, hidden, every=WEEK):
        self.roots, self.hashes, self.hidden, self.every = roots, hashes, hidden, every
        self.gen = None
        self.lock = threading.Lock()
        self.started = None

    def _files(self):
        for share, root in sorted(self.roots().items()):
            for dirpath, dirs, files in os.walk(root):
                dirs[:] = sorted(d for d in dirs if not self.hidden(d))
                for f in sorted(files):
                    if self.hidden(f):
                        continue
                    full = os.path.join(dirpath, f)
                    yield share, os.path.relpath(full, root).replace(os.sep, "/"), full

    def step(self, budget=4, should_stop=None):
        """Check up to budget files that are due. Returns what it found:
        {checked, bytes, done, problems: [...], fine: [(share, path)]}."""
        out = {"checked": 0, "bytes": 0, "done": False, "problems": [], "fine": []}
        if not self.lock.acquire(blocking=False):
            return out
        try:
            if self.gen is None:
                self.gen, self.started = self._files(), time.time()
            due_before = time.time() - self.every
            read = throttled_sha256(should_stop)
            while out["checked"] < budget:
                if should_stop and should_stop():
                    break
                try:
                    share, rel, full = next(self.gen)
                except StopIteration:
                    self.gen = None
                    out["done"] = True
                    break
                try:
                    st = os.stat(full)
                    if not os.path.isfile(full):
                        continue
                    row = self.hashes.row(full)
                    if row and (row[0], row[1]) == (st.st_size, st.st_mtime_ns) and (row[3] or 0) > due_before:
                        continue  # checked this week
                    res, info = self.hashes.scrub(full, read=read)
                except Stopped:
                    break
                except OSError:
                    continue
                out["checked"] += 1
                out["bytes"] += st.st_size
                if res == "mismatch":
                    out["problems"].append({"share": share, "path": rel, **info})
                elif res in ("ok", "changed", "new"):
                    out["fine"].append((share, rel))
        finally:
            self.lock.release()
        return out


class Report:
    """What the hub shows (.secrets/scrub.json): per computer, when its last
    full check finished, and every file that failed one."""

    def __init__(self, path, write_json):
        import json
        self.path, self.write_json = path, write_json
        self.lock = threading.Lock()
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("computers", {})
        self.data.setdefault("problems", {})

    def save(self):
        self.write_json(self.path, self.data, private=True)

    def due(self, cid, every=WEEK):
        c = self.data["computers"].get(cid) or {}
        return c.get("running") or time.time() - (c.get("finished") or 0) > every

    def record(self, cid, name, res):
        """Fold one step's results in. Returns the new problems."""
        new = []
        with self.lock:
            c = self.data["computers"].setdefault(cid, {})
            c["name"] = name
            if not c.get("running"):
                c.update(running=True, started=int(time.time()), checked=0, bytes=0)
            c["checked"] = c.get("checked", 0) + res.get("checked", 0)
            c["bytes"] = c.get("bytes", 0) + res.get("bytes", 0)
            c["last_step"] = int(time.time())
            for share, rel in res.get("fine", []):
                self.data["problems"].pop(f"{cid}|{share}|{rel}", None)
            for p in res.get("problems", []):
                key = f"{cid}|{p['share']}|{p['path']}"
                if key not in self.data["problems"]:
                    new.append(p)
                self.data["problems"][key] = {**p, "computer": cid, "device": name,
                                              "found": self.data["problems"].get(key, {}).get("found") or int(time.time())}
            if res.get("done"):
                c.update(running=False, finished=int(time.time()))
                c["last_pass"] = {"started": c.get("started"), "finished": c["finished"], "checked": c["checked"],
                                  "bytes": c["bytes"]}
            self.save()
        return new

    def dismiss(self, key=None):
        with self.lock:
            if key:
                found = self.data["problems"].pop(key, None) is not None
            else:
                found = bool(self.data["problems"])
                self.data["problems"] = {}
            self.save()
            return found

    def restart(self):
        with self.lock:
            for c in self.data["computers"].values():
                c["finished"] = 0
            self.save()

    def public(self):
        with self.lock:
            probs = sorted(({"key": k, **v} for k, v in self.data["problems"].items()), key=lambda p: -p["found"])
            return {"computers": self.data["computers"], "problems": probs}


class Background:
    """On a linked computer: the hub asks now and then ("scrub" op). Each ask
    collects what the last background step found and starts the next one,
    so a big file never holds up the link."""

    def __init__(self, walker):
        self.walker = walker
        self.lock = threading.Lock()
        self.pending = {"checked": 0, "bytes": 0, "done": False, "problems": [], "fine": []}
        self.thread = None

    def _run(self, budget):
        res = self.walker.step(budget)
        with self.lock:
            p = self.pending
            p["checked"] += res["checked"]
            p["bytes"] += res["bytes"]
            p["done"] = p["done"] or res["done"]
            p["problems"] += res["problems"]
            p["fine"] += res["fine"]

    def poll(self, budget=4):
        with self.lock:
            out = self.pending
            self.pending = {"checked": 0, "bytes": 0, "done": False, "problems": [], "fine": []}
            running = self.thread is not None and self.thread.is_alive()
            if not running:
                self.thread = threading.Thread(target=self._run, args=(budget,), daemon=True, name="scrub")
                self.thread.start()
        out["running"] = running
        return out
