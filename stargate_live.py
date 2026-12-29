"""Live folder updates: the hub tells open pages when the folder
they're showing has changed, so files appear and disappear without a reload.

How it works
  * A page opens one Server-Sent Events stream (GET /api/live) and says
    which folder it shows with POST /api/live/watch. Folder names travel in
    the POST body, never in an address, like everywhere else in Stargate.
  * Events carry no file names: only "the folder you're watching changed"
    (or "the landing zone changed"). The page then asks for the folder again
    through the normal listing, which applies the device's folder rules, so
    an event can never show more than the page could already see.
  * One background thread looks only at folders someone is watching right
    now. Every second it checks each one's own modified time (one stat; it
    changes when a file is added, removed or renamed), and every few
    seconds it lists the folder to catch files that grew or were saved over
    (and drives like exFAT that don't update a folder's time). Bigger folders
    are listed less often. Writes the hub makes itself (uploads, landing
    zone, deletes...) nudge it so those show at once.
  * A linked computer's folder is asked for over the existing link every
    few seconds, only while a page is showing it and the computer is online.
    Cloud folders are never polled (that would talk to Google).
  * Each stream re-checks, before every event, that the device or guest may
    still see that folder. Nothing here talks to anything but the browsers
    on the home network that opened a stream.
"""
import hashlib
import itertools
import os
import queue
import secrets
import threading
import time

TICK = 1.0               # seconds between checks of a watched folder's own time
FULL_MIN = 3.0           # list a watched folder at least this often...
FULL_PER_ENTRY = 1 / 2000  # ...plus this many seconds per entry it holds
FULL_MAX = 30.0
LINK_MIN = 5.0           # a linked computer's folder: asked for this often...
LINK_PER_ENTRY = 1 / 1000
LINK_MAX = 60.0
LINK_FAIL_WAIT = 30.0    # ...and left alone this long after it didn't answer
MAX_PER_OWNER = 8        # streams one device (or guest) may hold open
MAX_STREAMS = 64         # streams in all: each one holds a connection and a thread
HEARTBEAT = 20.0


RECENT_NS = 2_000_000_000  # a folder time this fresh may hide a second change (Windows)


def folder_sig(full, hide):
    """(signature, entries) of what a listing of `full` would show, or
    ("gone", 0) when the folder isn't there any more."""
    h = hashlib.blake2b(digest_size=16)
    n = 0
    try:
        with os.scandir(full) as it:
            rows = []
            for e in it:
                if hide(e.name):
                    continue
                try:
                    st = e.stat()
                    d = e.is_dir()
                except OSError:
                    continue
                rows.append(f"{e.name}\0{int(d)}\0{0 if d else st.st_size}\0{int(st.st_mtime)}")
    except (FileNotFoundError, NotADirectoryError):
        return "gone", 0
    except OSError:
        return None, 0  # can't read it just now (a drive waking up): try again later
    rows.sort()
    for r in rows:
        h.update(r.encode("utf-8", "surrogatepass"))
        h.update(b"\n")
        n += 1
    return h.hexdigest(), n


def entries_sig(entries):
    h = hashlib.blake2b(digest_size=16)
    rows = sorted(f"{e.get('name')}\0{int(bool(e.get('dir')))}\0{e.get('size') or 0}\0{e.get('mtime') or 0}"
                  for e in entries)
    for r in rows:
        h.update(r.encode("utf-8", "surrogatepass"))
        h.update(b"\n")
    return h.hexdigest()


class Target:
    """One folder someone is watching. `key` is (share, rel) as the page
    names it. Exactly one of `full` (a folder on this computer) or
    `remote` (a callable returning a linked computer's entries) is set."""

    def __init__(self, key, full=None, remote=None, hide=None):
        self.key, self.full, self.remote, self.hide = key, full, remote, hide or (lambda n: n.startswith("."))
        self.sig = None
        self.dir_mtime = None
        self.next_full = 0.0
        self.next_remote = 0.0
        self.entries = 0


class Stream:
    def __init__(self, owner):
        self.id = secrets.token_urlsafe(12)
        self.owner = owner              # ("dev", id) or ("guest", id)
        self.q = queue.Queue(maxsize=64)
        self.closed = False
        self.target = None              # Target, or None
        self.allowed = None             # () -> bool: may the owner still see self.target?
        self.landing = False
        self.pending = set()            # event kinds queued and not read yet
        self.opened = time.time()

    def push(self, kind, data):
        """Queue one event; one of each kind waiting is enough."""
        if self.closed or kind in self.pending:
            return
        self.pending.add(kind)
        try:
            self.q.put_nowait((kind, data))
        except queue.Full:
            self.pending.discard(kind)

    def next(self, timeout):
        try:
            kind, data = self.q.get(timeout=timeout)
        except queue.Empty:
            return None
        self.pending.discard(kind)
        return kind, data


class Live:
    def __init__(self, tick=TICK, clock=time.monotonic):
        self.tick = tick
        self.clock = clock
        self.lock = threading.Lock()
        self.streams = {}
        self.targets = {}              # key -> Target (shared by every stream watching it)
        self.wake = threading.Event()
        self.thread = None
        self.stopped = False
        self._seq = itertools.count()

    # streams ---------------------------------------------------------------
    def open(self, owner):
        s = Stream(owner)
        with self.lock:
            mine = sorted((x for x in self.streams.values() if x.owner == owner), key=lambda x: x.opened)
            drop = mine[:max(0, len(mine) - MAX_PER_OWNER + 1)]
            if len(self.streams) - len(drop) >= MAX_STREAMS:
                others = sorted((x for x in self.streams.values() if x not in drop), key=lambda x: x.opened)
                drop += others[:len(self.streams) - len(drop) - MAX_STREAMS + 1]
            for x in drop:
                self._close(x)
            self.streams[s.id] = s
        self.start()
        return s

    def _close(self, s):
        s.closed = True
        self.streams.pop(s.id, None)
        try:
            s.q.put_nowait(("bye", {}))
        except queue.Full:
            pass

    def close(self, s):
        with self.lock:
            self._close(s)
            self._prune()

    def close_owner(self, owner):
        with self.lock:
            for s in [x for x in self.streams.values() if x.owner == owner]:
                self._close(s)
            self._prune()

    def get(self, sid, owner):
        with self.lock:
            s = self.streams.get(str(sid or ""))
            return s if s and s.owner == owner else None

    def count(self):
        with self.lock:
            return len(self.streams)

    # what each stream watches ---------------------------------------------------
    def watch(self, s, target=None, allowed=None, landing=None):
        """Point a stream at a folder (or none). A Target already watched by
        another stream is shared, so two pages on one folder cost one check."""
        with self.lock:
            if target is not None:
                t = self.targets.get(target.key)
                if t is None or t.full != target.full or (t.remote is None) != (target.remote is None):
                    t = self.targets[target.key] = target
                s.target, s.allowed = t, allowed
            else:
                s.target, s.allowed = None, None
            if landing is not None:
                s.landing = bool(landing)
            self._prune()
        self.wake.set()

    def _prune(self):
        live = {s.target.key for s in self.streams.values() if s.target}
        for k in [k for k in self.targets if k not in live]:
            del self.targets[k]

    def watching(self):
        with self.lock:
            return sorted(self.targets)

    # events from the rest of the hub ------------------------------------------
    def publish_landing(self):
        with self.lock:
            streams = [s for s in self.streams.values() if s.landing]
        for s in streams:
            s.push("landing", {})

    def publish_transfers(self):
        """Something is arriving (or stopped): pages on In transit, the
        dock and the Starmap ask /api/jobs again. Owner pages only (the same
        streams that hear about the landing zone); no names."""
        with self.lock:
            streams = [s for s in self.streams.values() if s.landing]
        for s in streams:
            s.push("transfers", {})

    def nudge(self, links=False):
        """Something on the hub just changed a folder: look now, not in a second."""
        if links:
            now = self.clock()
            with self.lock:
                for t in self.targets.values():
                    if t.remote is not None:
                        t.next_remote = min(t.next_remote, now + 1.0)
        self.wake.set()

    # the watcher ----------------------------------------------------------------
    def start(self):
        with self.lock:
            if self.thread or self.stopped:
                return
            self.thread = threading.Thread(target=self._loop, name="stargate-live", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped = True
        with self.lock:
            for s in list(self.streams.values()):
                self._close(s)
        self.wake.set()

    def _loop(self):
        while not self.stopped:
            self.wake.wait(self.tick)
            self.wake.clear()
            try:
                self.check()
            except Exception:  # noqa: BLE001 - a bad folder never stops live updates for the rest
                pass

    def check(self):
        """One pass over every watched folder. Returns the keys that changed."""
        with self.lock:
            targets = list(self.targets.values())
        changed = []
        now = self.clock()
        for t in targets:
            sig = self._look(t, now)
            if sig is None or sig == t.sig:
                continue
            first, t.sig = t.sig is None, sig
            if not first:
                changed.append(t.key)
                self._tell(t, sig)
        return changed

    def _look(self, t, now):
        if t.remote is not None:
            if now < t.next_remote:
                return None
            try:
                entries = t.remote()
            except FileNotFoundError:
                t.next_remote = now + LINK_MIN
                return "gone"
            except Exception:  # noqa: BLE001 - offline or busy: try later
                t.next_remote = now + LINK_FAIL_WAIT
                return None
            t.entries = len(entries)
            t.next_remote = now + min(LINK_MAX, LINK_MIN + t.entries * LINK_PER_ENTRY)
            return entries_sig(entries)
        try:
            m = os.stat(t.full).st_mtime_ns
        except FileNotFoundError:
            return "gone"
        except OSError:
            return None
        # A folder's time that moved in the last couple of seconds isn't
        # trusted: Windows doesn't move it again for a second change made
        # within about a second of the last, so such a folder is listed.
        if m == t.dir_mtime and now < t.next_full and time.time_ns() - m > RECENT_NS:
            return None
        t.dir_mtime = m
        sig, n = folder_sig(t.full, t.hide)
        if sig is None:
            return None
        t.entries = n
        t.next_full = now + min(FULL_MAX, FULL_MIN + n * FULL_PER_ENTRY)
        return sig

    def _tell(self, t, sig):
        with self.lock:
            streams = [s for s in self.streams.values() if s.target is t]
        share, rel = t.key
        for s in streams:
            ok = True
            if s.allowed is not None:
                try:
                    ok = bool(s.allowed())
                except Exception:  # noqa: BLE001 - when in doubt, say nothing
                    ok = False
            if not ok:
                with self.lock:
                    if s.target is t:
                        s.target, s.allowed = None, None
                    self._prune()
                s.push("folder", {"share": share, "path": rel, "gone": True})
                continue
            s.push("folder", {"share": share, "path": rel, "gone": sig == "gone"})
