"""One low-priority queue for the hub's background work.

Folder sizes, the weekly integrity check (scrub), video conversions and
thumbnails made ahead of time all wait here and run on at most
min(2, logical cores - 1) worker threads, at a lowered OS priority where the
system allows it per thread (Linux, Windows).

Interactive requests jump the queue: while anything a person is waiting for
is running, the workers start
nothing new from the queue; they finish what they're doing and wait. Work
already running isn't interrupted, so a long background job can't be cut
off half way, but nothing new piles on while someone is waiting.

depth() is what the Storage page's resource card shows."""
import bisect
import itertools
import os
import threading
import time

LOW, NORMAL = 10, 5


def worker_count(cores=None):
    cores = cores if cores is not None else (os.cpu_count() or 2)
    return max(1, min(2, cores - 1))


def _lower_this_thread():
    """Best effort: this worker thread runs below normal priority."""
    try:
        if os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            k.SetThreadPriority(k.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
        elif hasattr(os, "setpriority") and hasattr(threading, "get_native_id"):
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)  # Linux: per thread
    except Exception:  # noqa: BLE001 - an unsupported system just runs it at normal priority
        pass


class Task:
    def __init__(self, kind, fn, args, key):
        self.kind, self.fn, self.args, self.key = kind, fn, args, key
        self.done = threading.Event()
        self.result = self.error = None
        self.cancelled = False

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise TimeoutError
        if self.error is not None:
            raise self.error
        return self.result


class BackgroundQueue:
    def __init__(self, workers=None, interactive_slots=None):
        self.workers = workers or worker_count()
        self.cv = threading.Condition()
        self.items = []        # (prio, order, Task), kept sorted
        self.keys = {}         # key -> Task waiting or running (so the same work isn't queued twice)
        self.running = {}      # kind -> count
        self.interactive = 0   # requests someone is waiting for, running now
        self.done_count = 0
        self.seq = itertools.count()
        self.threads = []
        self.paused_since = None
        self._slots = threading.BoundedSemaphore(interactive_slots or max(2, min(6, os.cpu_count() or 2)))

    # ---- background work
    def submit(self, kind, fn, *args, prio=LOW, key=None, lifo=False):
        """Queue fn(*args). Returns its Task (an existing one if `key` is
        already waiting or running). lifo: newest first within its priority
        (folder sizes: the folder looked at last goes first)."""
        with self.cv:
            if key is not None and key in self.keys:
                return self.keys[key]
            t = Task(kind, fn, args, key)
            n = next(self.seq)
            # Put it in its place (a 10,000-photo folder queues 10,000
            # thumbnails; sorting the whole list each time took seconds)
            bisect.insort(self.items, (prio, -n if lifo else n, t), key=lambda x: (x[0], x[1]))
            if key is not None:
                self.keys[key] = t
            self._ensure_threads()
            self.cv.notify()
            return t

    def cancel(self, key):
        with self.cv:
            t = self.keys.get(key)
            if t and any(x[2] is t for x in self.items):
                self.items = [x for x in self.items if x[2] is not t]
                self.keys.pop(key, None)
                t.cancelled = True
                t.done.set()
                return True
        return False

    def _ensure_threads(self):
        self.threads = [t for t in self.threads if t.is_alive()]
        while len(self.threads) < self.workers:
            th = threading.Thread(target=self._work, name=f"stargate-bg-{len(self.threads)}", daemon=True)
            self.threads.append(th)
            th.start()

    def _work(self):
        _lower_this_thread()
        while True:
            with self.cv:
                while not self.items or self.interactive:
                    self.cv.wait(timeout=5)
                _prio, _o, t = self.items.pop(0)
                self.running[t.kind] = self.running.get(t.kind, 0) + 1
            try:
                t.result = t.fn(*t.args)
            except BaseException as e:  # noqa: BLE001 - reported to whoever waits on it
                t.error = e
            finally:
                with self.cv:
                    self.running[t.kind] -= 1
                    if t.key is not None and self.keys.get(t.key) is t:
                        self.keys.pop(t.key, None)
                    self.done_count += 1
                    self.cv.notify_all()
                t.done.set()

    # ---- interactive work
    def interactive_call(self, fn, *args):
        """Run fn(*args) now, in this request's thread, for someone who is
        waiting. While it runs, the background workers start nothing new."""
        with self.cv:
            self.interactive += 1
        try:
            with self._slots:
                return fn(*args)
        finally:
            with self.cv:
                self.interactive -= 1
                self.cv.notify_all()

    # ---- what the Storage page shows
    def depth(self):
        with self.cv:
            by = {}
            for _p, _o, t in self.items:
                by[t.kind] = by.get(t.kind, 0) + 1
            return {"waiting": len(self.items), "running": sum(self.running.values()),
                    "interactive": self.interactive, "workers": self.workers, "done": self.done_count,
                    "by_kind": by, "running_kinds": {k: v for k, v in self.running.items() if v}}

    def idle(self, timeout=10):
        """For tests: wait until nothing is waiting or running."""
        end = time.time() + timeout
        with self.cv:
            while self.items or any(self.running.values()):
                left = end - time.time()
                if left <= 0:
                    return False
                self.cv.wait(left)
        return True


QUEUE = BackgroundQueue()
