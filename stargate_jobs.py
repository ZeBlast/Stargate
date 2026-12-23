"""Safe file moves, a transfer queue and file fingerprints for Stargate.

Three things live here, used by the hub and by linked computers alike:

  * HashCache: SHA-256 fingerprints of files, remembered by path, size and
    modification time, so a file is only read once to fingerprint it.
  * place_file / copy_stream: the only way a file is ever put into a folder.
    It's written under a hidden temporary name next to its destination,
    flushed to disk, checked against its expected SHA-256, and only then
    renamed into place in one step. Other programs never see half a file,
    and a damaged copy is thrown away instead of delivered.
  * Jobs: a queue of copy and move jobs that runs on the hub, one at a time,
    optionally at a time you choose. Jobs survive a restart of the hub.
"""
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time

PIECE = 1024 * 1024
TEMP_SUFFIX = ".stargate-part"
POLICIES = ("skip", "replace", "keep_both", "rename")


# ================================================================ fingerprints

def sha256_file(path, progress=None, cancel=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(4 * PIECE)
            if not chunk:
                break
            h.update(chunk)
            if progress:
                progress(len(chunk))
            if cancel and cancel():
                raise Cancelled()
    return h.hexdigest()


class HashCache:
    """sha256 by (path, size, mtime). Stored in a small SQLite file."""

    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS h (path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, sha TEXT, seen INTEGER)")
        self.db.commit()
        self.busy = {}  # path -> Event, so two threads don't hash the same file at once

    def known(self, path):
        try:
            st = os.stat(path)
        except OSError:
            return None
        with self.lock:
            row = self.db.execute("SELECT size, mtime, sha FROM h WHERE path=?", (path,)).fetchone()
        if row and row[0] == st.st_size and row[1] == st.st_mtime_ns:
            return row[2]
        return None

    def get(self, path):
        sha = self.known(path)
        if sha:
            return sha
        with self.lock:
            ev = self.busy.get(path)
            mine = ev is None
            if mine:
                ev = self.busy[path] = threading.Event()
        if not mine:
            ev.wait(600)
            return self.known(path) or self.get(path)
        try:
            st = os.stat(path)
            sha = sha256_file(path)
            st2 = os.stat(path)
            if (st.st_size, st.st_mtime_ns) == (st2.st_size, st2.st_mtime_ns):  # didn't change while reading
                self.put(path, sha, st2)
            return sha
        finally:
            with self.lock:
                self.busy.pop(path, None)
            ev.set()

    def put(self, path, sha, st=None):
        st = st or os.stat(path)
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO h VALUES (?,?,?,?,?)",
                            (path, st.st_size, st.st_mtime_ns, sha, int(time.time())))
            self.db.commit()

    def row(self, path):
        """(size, mtime_ns, sha, last checked) on record for path, or None."""
        with self.lock:
            return self.db.execute("SELECT size, mtime, sha, seen FROM h WHERE path=?", (path,)).fetchone()

    def paths_with(self, sha):
        """Files last seen with this fingerprint (to follow a renamed favourite)."""
        with self.lock:
            return [r[0] for r in self.db.execute("SELECT path FROM h WHERE sha=?", (sha,)).fetchall()]

    def paths_by_size(self, size, limit=20):
        """Files last seen at exactly this size (is a phone's photo here already?)."""
        with self.lock:
            return [r[0] for r in self.db.execute("SELECT path FROM h WHERE size=? LIMIT ?", (size, limit)).fetchall()]

    def scrub(self, path, read=None):
        """Integrity scrub: read the file again and compare with the
        fingerprint on record. Returns (result, info):
          "new"      nothing on record: recorded now
          "changed"  its size or date changed, so it was edited: recorded again, silently
          "ok"       same size, date and fingerprint: the check date is updated
          "mismatch" same size and date but different contents (bit rot or
                     tampering): reported, and the record is left as it was."""
        st = os.stat(path)
        with self.lock:
            row = self.db.execute("SELECT size, mtime, sha, seen FROM h WHERE path=?", (path,)).fetchone()
        sha = (read or sha256_file)(path)
        st2 = os.stat(path)
        if (st.st_size, st.st_mtime_ns) != (st2.st_size, st2.st_mtime_ns):
            return "busy", {}  # changing as we read it: try another time
        if not row:
            self.put(path, sha, st2)
            return "new", {"sha": sha}
        if (row[0], row[1]) != (st2.st_size, st2.st_mtime_ns):
            self.put(path, sha, st2)
            return "changed", {"sha": sha}
        if row[2] == sha:
            with self.lock:
                self.db.execute("UPDATE h SET seen=? WHERE path=?", (int(time.time()), path))
                self.db.commit()
            return "ok", {"sha": sha}
        return "mismatch", {"expected": row[2], "actual": sha, "last_good": row[3], "size": st2.st_size,
                            "mtime": int(st2.st_mtime)}

    def forget(self, path):
        with self.lock:
            self.db.execute("DELETE FROM h WHERE path=?", (path,))
            self.db.commit()


# ================================================================ safe placement

class Cancelled(Exception):
    pass


class Damaged(Exception):
    """The bytes that arrived don't match what was sent."""


_place_lock = threading.Lock()


def temp_name(folder, name):
    return os.path.join(folder, f".{secrets.token_hex(4)}.{name[:80]}{TEMP_SUFFIX}")


# ---------------------------------------------------------------- durable renames
# A rename isn't on disk until the folder's entry is. On
# Windows, MoveFileEx with MOVEFILE_WRITE_THROUGH doesn't return until the
# move is flushed; elsewhere the folder itself is fsynced after the rename.

def fsync_dir(folder):
    if os.name == "nt":
        return
    try:
        fd = os.open(folder or ".", os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass  # some filesystems can't fsync a folder
    finally:
        os.close(fd)


def durable_replace(src, dst):
    if os.name == "nt":
        # Windows refuses to replace a file another program has open at that
        # moment (a reader, the antivirus, the search indexer), so try again
        # for up to about 2 seconds before giving up.
        for wait in (0, .02, .05, .1, .2, .3, .5, .8):
            if wait:
                time.sleep(wait)
            try:
                import ctypes
                from ctypes import wintypes
                move = ctypes.windll.kernel32.MoveFileExW
                move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
                move.restype = wintypes.BOOL
                if move(os.path.abspath(src), os.path.abspath(dst), 0x1 | 0x8):  # REPLACE_EXISTING | WRITE_THROUGH
                    return
            except (OSError, AttributeError, ImportError):
                pass
            try:
                os.replace(src, dst)
                return
            except PermissionError:
                if wait == .8:
                    raise
        return
    os.replace(src, dst)
    fsync_dir(os.path.dirname(os.path.abspath(dst)))


def write_durable(path, data, mode=None):
    """Write a small file (settings, state, job list) so that after a crash or
    power cut it's either the old version or the new one, complete."""
    tmp = f"{path}.{secrets.token_hex(3)}.tmp"
    with open(tmp, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    if mode is not None and os.name == "posix":
        os.chmod(tmp, mode)
    try:
        durable_replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def copy_stream(read, dst, size=None, expect_sha=None, progress=None, cancel=None):
    """Write everything `read(n)` returns into dst, flush it to disk and check
    its size and SHA-256. Returns the SHA-256. Raises Damaged on mismatch."""
    h = hashlib.sha256()
    got = 0
    with open(dst, "wb") as f:
        while size is None or got < size:
            chunk = read(PIECE if size is None else min(PIECE, size - got))
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if progress:
                progress(len(chunk))
            if cancel and cancel():
                raise Cancelled()
        f.flush()
        os.fsync(f.fileno())
    if size is not None and got != size:
        raise Damaged(f"only {got} of {size} bytes arrived")
    sha = h.hexdigest()
    if expect_sha and sha != expect_sha.lower():
        raise Damaged("the copy's fingerprint doesn't match the original")
    return sha


def resolve_name(folder, name, policy, new_name=None):
    """Where a file called `name` should go in `folder` under `policy`.
    Returns (target path, outcome) where outcome says what will happen."""
    target = os.path.join(folder, name)
    if policy == "rename" and new_name:
        target = os.path.join(folder, new_name)
        if os.path.exists(target):
            return _unique(folder, new_name), "renamed"
        return target, "renamed"
    if not os.path.exists(target):
        return target, "placed"
    if policy == "skip":
        return target, "skipped"
    if policy == "replace":
        return target, "replaced"
    return _unique(folder, name), "kept_both"


def _unique(folder, name):
    base, ext = os.path.splitext(name)
    i = 2
    while True:
        cand = os.path.join(folder, f"{base} ({i}){ext}")
        if not os.path.exists(cand):
            return cand
        i += 1


def place_file(tmp, folder, name, policy="keep_both", new_name=None, sha=None, mtime=None,
               trash=None, hashes=None):
    """Move a finished, verified temp file (already in `folder` or on the same
    drive) to its final name. Same content already there counts as done.
    Returns (final path, outcome)."""
    with _place_lock:
        existing = os.path.join(folder, name)
        if sha and os.path.isfile(existing) and os.path.getsize(existing) == os.path.getsize(tmp):
            have = hashes.get(existing) if hashes else sha256_file(existing)
            if have == sha:
                os.remove(tmp)
                return existing, "identical"
        target, outcome = resolve_name(folder, name, policy, new_name)
        if outcome == "skipped":
            os.remove(tmp)
            return target, outcome
        if outcome == "replaced" and os.path.exists(target):
            # The old version goes to the Recycle Bin, never
            # into thin air. If that can't be done (no Recycle Bin tool, file
            # locked, bin full...), nothing is overwritten: both are kept.
            try:
                if not trash:
                    raise OSError("no Recycle Bin")
                trash(target)
            except Exception:
                target, outcome = _unique(folder, name), "kept_both"
            else:
                if os.path.exists(target):  # trash said yes but the file's still there
                    target, outcome = _unique(folder, name), "kept_both"
        if mtime:
            os.utime(tmp, (mtime, mtime))
        durable_replace(tmp, target)  # one step: the file is either all there or not at all
    if sha and hashes:
        try:
            hashes.put(target, sha)
        except OSError:
            pass
    return target, outcome


# ================================================================ transfer queue

class Jobs:
    """A queue of copy/move jobs. One runs at a time; jobs with a `run_at`
    time wait until then. `runner(job, ctl)` does the work and reports
    progress through ctl."""

    def __init__(self, path, runner):
        self.path = path
        self.runner = runner
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.jobs = {}
        self.order = []
        try:
            with open(path, encoding="utf-8") as f:
                for j in json.load(f):
                    if j.get("status") == "running":
                        j["status"] = "queued"  # the hub stopped mid-job: start that job again
                        j["note"] = "Restarted after the hub was closed"
                    self.jobs[j["id"]] = j
                    self.order.append(j["id"])
        except (OSError, ValueError):
            pass
        threading.Thread(target=self._loop, name="stargate-jobs", daemon=True).start()

    def _save(self):
        write_durable(self.path, json.dumps([self.jobs[i] for i in self.order]))

    def add(self, job):
        job = {"id": secrets.token_hex(6), "created": int(time.time()), "status": "queued",
               "bytes_total": 0, "bytes_done": 0, "files_total": 0, "files_done": 0, "current": "",
               "results": {}, "errors": [], **job}
        if job.get("run_at") and job["run_at"] > time.time():
            job["status"] = "scheduled"
        with self.lock:
            self.jobs[job["id"]] = job
            self.order.append(job["id"])
            # keep the list short: forget old finished jobs
            done = [i for i in self.order if self.jobs[i]["status"] in ("done", "failed", "cancelled")]
            for i in done[:-60]:
                self.order.remove(i)
                del self.jobs[i]
            self._save()
        self.wake.set()
        return job

    def list(self):
        with self.lock:
            return [dict(self.jobs[i]) for i in self.order]

    def get(self, jid):
        return self.jobs.get(jid)

    def busy(self):
        """True while a job is running, waiting its turn or scheduled for later
        (a "Tonight" transfer): the hub PC may be kept awake for it."""
        with self.lock:
            return any(self.jobs[i]["status"] in ("running", "queued", "scheduled") for i in self.order)

    def action(self, jid, act):
        with self.lock:
            j = self.jobs.get(jid)
            if not j:
                raise KeyError(jid)
            st = j["status"]
            if act == "cancel" and st in ("queued", "scheduled", "paused", "running"):
                j["cancel"] = True
                if st != "running":
                    j["status"] = "cancelled"
            elif act == "pause" and st in ("queued", "scheduled", "running"):
                j["pause"] = True
                if st != "running":
                    j["status"] = "paused"
            elif act == "resume" and st == "paused":
                j.pop("pause", None)
                j["status"] = "scheduled" if j.get("run_at", 0) > time.time() else "queued"
            elif act == "run" and st in ("scheduled", "paused"):
                j.pop("pause", None)
                j["run_at"] = None
                j["status"] = "queued"
            elif act == "retry" and st in ("failed", "cancelled"):
                for k in ("cancel", "pause"):
                    j.pop(k, None)
                j.update(status="queued", errors=[], note="")
            elif act == "remove" and st in ("done", "failed", "cancelled"):
                self.order.remove(jid)
                del self.jobs[jid]
            else:
                raise ValueError(f"Can't {act} a job that is {st}")
            self._save()
        self.wake.set()
        return j

    def _next(self):
        now = time.time()
        with self.lock:
            for i in self.order:
                j = self.jobs[i]
                if j["status"] == "scheduled" and (j.get("run_at") or 0) <= now:
                    j["status"] = "queued"
                if j["status"] == "queued":
                    j["status"] = "running"
                    j["started"] = int(now)
                    self._save()
                    return j
        return None

    def _loop(self):
        while True:
            j = self._next()
            if not j:
                self.wake.wait(5)
                self.wake.clear()
                continue
            ctl = JobControl(self, j)
            try:
                self.runner(j, ctl)
                if j.get("cancel"):
                    j["status"] = "cancelled"
                elif j.get("pause"):
                    j["status"] = "paused"
                else:
                    j["status"] = "failed" if j["errors"] and not j["files_done"] else "done"
            except Cancelled:
                j["status"] = "paused" if j.get("pause") and not j.get("cancel") else "cancelled"
            except Exception as e:  # one broken job never stops the queue
                j["errors"].append(f"{type(e).__name__}: {e}")
                j["status"] = "failed"
            j["finished"] = int(time.time())
            j["current"] = ""
            with self.lock:
                self._save()


class JobControl:
    def __init__(self, jobs, job):
        self.jobs, self.job = jobs, job
        self._last = 0

    def stopped(self):
        return bool(self.job.get("cancel") or self.job.get("pause"))

    def check(self):
        if self.stopped():
            raise Cancelled()

    def add_bytes(self, n):
        self.job["bytes_done"] += n
        now = time.time()
        if now - self._last > 2:
            self._last = now
            with self.jobs.lock:
                self.jobs._save()

    def file_done(self, outcome):
        self.job["files_done"] += 1
        r = self.job["results"]
        r[outcome] = r.get(outcome, 0) + 1
        with self.jobs.lock:
            self.jobs._save()

    def error(self, what, msg):
        self.job["errors"].append(f"{what}: {msg}")
        self.job["errors"] = self.job["errors"][-50:]
