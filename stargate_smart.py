"""Smart search (find photos by what's in them).

The hub side. The models, numpy and onnxruntime live only in a child process
(stargate_smart_worker.py); the hub decodes photos with the Pillow it already
has, sends the worker small pixel arrays, and keeps the vectors it gets back
in .secrets/smart.db. Off by default; turning it off deletes everything."""
import array
import os
import queue
import sqlite3
import subprocess
import sys
import threading
import time

import stargate_proc
import stargate_smart_worker as worker

# The band shows photos whose match probability is at least this (config
# "smart_min"). Measured 2026-12-09 on 300 of the hub's phone photos and 12
# everyday queries, judged by eye: right matches scored 0.002-0.13, wrong ones
# mostly under 0.003 (a few cartoons and screenshots above). SigLIP's scores
# are low by nature; the order matters more than the number.
SMART_MIN_DEFAULT = 0.003
SMART_BAND = 50
# Similar photos: how alike two photos' vectors must be (cosine, 1 = the
# same picture), and how far apart in time they may have been taken.
SIMILAR_MIN_DEFAULT = 0.93
SIMILAR_WINDOW_DEFAULT = 15 * 60
SMART_ALL = 500

DIM = 768
VEC_BYTES = DIM * 2   # half precision


class SmartStore:
    """One vector per photo, keyed by (dev, share, path, size, mtime): an
    edited, moved or renamed photo is a new row. Rows made by another model
    are dropped when the store opens (a model upgrade re-does every photo)."""

    def __init__(self, path, model):
        self.path = path
        self.model = model
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("""CREATE TABLE IF NOT EXISTS vecs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, dev TEXT NOT NULL, share TEXT NOT NULL, path TEXT NOT NULL,
            size INTEGER NOT NULL, mtime INTEGER NOT NULL, model TEXT NOT NULL, vec BLOB NOT NULL,
            UNIQUE(dev, share, path, size, mtime))""")
        self.db.execute("DELETE FROM vecs WHERE model != ?", (model,))
        self.db.commit()
        self.keys = {(d, s, p, int(z), int(m)): i for i, d, s, p, z, m in
                     self.db.execute("SELECT id, dev, share, path, size, mtime FROM vecs")}

    @staticmethod
    def _key(k):
        d, s, p, z, m = k
        return (str(d), str(s), str(p), int(z or 0), int(m or 0))

    def put(self, rows, vecs):
        rows = [self._key(k) for k in rows]
        if len(vecs) != len(rows) * VEC_BYTES:
            raise ValueError(f"expected {len(rows)} vectors of {VEC_BYTES} bytes, got {len(vecs)} bytes")
        ids = []
        with self.lock:
            for n, k in enumerate(rows):
                self.db.execute("DELETE FROM vecs WHERE dev=? AND share=? AND path=? AND size=? AND mtime=?", k)
                cur = self.db.execute("INSERT INTO vecs (dev, share, path, size, mtime, model, vec) VALUES (?,?,?,?,?,?,?)",
                                      (*k, self.model, vecs[n * VEC_BYTES:(n + 1) * VEC_BYTES]))
                self.keys[k] = cur.lastrowid
                ids.append(cur.lastrowid)
            self.db.commit()
        return ids

    def id_of(self, dev, share, path, size, mtime):
        return self.keys.get(self._key((dev, share, path, size, mtime)))

    def missing(self, keys):
        return [k for k in keys if self._key(k) not in self.keys]

    def sweep(self, alive):
        alive = {self._key(k) for k in alive}
        with self.lock:
            gone = [(k, i) for k, i in self.keys.items() if k not in alive]
            for k, i in gone:
                self.db.execute("DELETE FROM vecs WHERE id=?", (i,))
                del self.keys[k]
            self.db.commit()
        return len(gone)

    def count(self):
        return len(self.keys)

    def bytes(self):
        return sum(os.path.getsize(self.path + x) for x in ("", "-wal", "-shm") if os.path.exists(self.path + x))

    def close(self):
        with self.lock:
            try:
                self.db.close()
            except sqlite3.Error:
                pass


def pixels_of(im):
    """What the model is given for one photo (a Pillow image, already turned
    upright): 224 x 224 RGB bytes, squeezed to a square, not cropped (SigLIP's
    own preprocessing). Bicubic, as the spike measured."""
    from PIL import Image
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, (30, 30, 30))
        rgba = im.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[-1])
        im = bg
    return im.convert("RGB").resize((worker.SIZE, worker.SIZE), Image.BICUBIC).tobytes()


def open_upright(src, draft=448):
    """A photo file (path or bytes) opened small: JPEG decoding goes straight
    to about twice the model's size, then EXIF rotation is applied."""
    import io
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src)
    im.draft("RGB", (draft, draft))
    return ImageOps.exif_transpose(im)


def remove_files(home, secrets_dir):
    """Everything smart search adds: .cache/smart and .secrets/smart.db."""
    import stargate_smart_setup
    for x in ("", "-wal", "-shm"):
        try:
            os.remove(os.path.join(secrets_dir, "smart.db") + x)
        except OSError:
            pass
    stargate_smart_setup.remove_all(home)


class WorkerDied(Exception):
    """The worker ended in the middle of a request, twice in a row."""


class EngineError(Exception):
    """The worker is running but its model couldn't start (the card, a file)."""


BELOW_NORMAL = 0x00004000  # Windows: the worker gives way to everything else on the PC
SEARCH_WAIT = 3  # seconds a search waits for a batch in progress; longer and Search answers without the band


class WorkerClient:
    """Talks to the worker process, starting it when needed. It exits by
    itself when idle; that's not a death. A worker that ends during a request
    is started once more and the request repeated; ending again raises WorkerDied."""

    label = "smart search"

    def __init__(self, db, models, engine="card", idle=600, site=None, env=None, log=None):
        self.db, self.models, self.engine, self.idle, self.site = db, models, engine, idle, site
        self.env = env or {}
        self.log = log
        self.proc = None
        self.replies = None
        self.deaths = 0
        self.info = None
        self.closed = False  # turned off: a search still on its way starts no new worker
        self.lock = threading.Lock()

    def _args(self):
        return [sys.executable, os.path.abspath(worker.__file__), "--db", self.db, "--models", self.models,
                "--engine", self.engine, "--idle", str(self.idle)]

    def _start(self):
        args = self._args()
        if self.site:
            args += ["--site", self.site]
        err = open(self.log, "ab") if self.log else subprocess.DEVNULL
        try:
            self.proc = stargate_proc.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                            env={**os.environ, **self.env},
                                            creationflags=BELOW_NORMAL if os.name == "nt" else 0)
        finally:
            if self.log:
                err.close()
        self.replies = q = queue.Queue()
        out = self.proc.stdout

        def reader():
            try:
                while True:
                    q.put(worker.read_frame(out))
            except Exception:  # noqa: BLE001 - the worker ended
                q.put(None)
        threading.Thread(target=reader, daemon=True).start()

    def _once(self, head, payload, timeout):
        if self.closed:
            raise WorkerDied(f"{self.label} was turned off")
        if self.proc is None or self.proc.poll() is not None:
            self._kill()
            self._start()  # first use, or it went quiet and left: not a death
        try:
            worker.write_frame(self.proc.stdin, head, payload)
            reply = self.replies.get(timeout=timeout)
        except queue.Empty:
            self._kill()
            raise TimeoutError(f"the {self.label} worker didn't answer in time")
        except OSError:
            reply = None
        if reply is None:
            self._kill()
            self.deaths += 1
            raise EOFError
        return reply

    def _call(self, head, payload=b"", timeout=120, wait=None):
        if not self.lock.acquire(timeout=-1 if wait is None else wait):
            raise TimeoutError(f"the {self.label} worker is busy")
        try:
            for attempt in (1, 2):
                try:
                    h, body = self._once(head, payload, timeout)
                except EOFError:
                    if attempt == 2:
                        raise WorkerDied(f"the {self.label} worker stopped")
                    continue
                self.deaths = 0 if attempt == 1 else self.deaths
                if not isinstance(h, dict):
                    raise EngineError(f"the {self.label} worker gave a broken answer")
                return h, body
        finally:
            self.lock.release()

    def _ok(self, h):
        if not h.get("ok"):
            raise EngineError(h.get("error") or f"the {self.label} worker refused")
        return h

    def raw(self, head, payload):
        """Tests: send any frame and return the reply's header."""
        return self._call(head, payload)[0]

    def hello(self):
        self.info = self._ok(self._call({"op": "hello"})[0])
        return self.info

    def embed(self, pixels):
        h, body = self._call({"op": "images", "n": len(pixels)}, b"".join(pixels))
        self._ok(h)
        return body

    def search(self, text, ids, minimum, limit, timeout=5):
        ids = array.array("q", ids)  # as bytes after the header: a big library's ids don't fit in one
        if sys.byteorder != "little":
            ids.byteswap()
        h, _ = self._call({"op": "search", "text": text, "n_ids": len(ids), "min": minimum, "limit": limit},
                          ids.tobytes(), timeout=timeout, wait=SEARCH_WAIT)
        self._ok(h)
        return [(int(i), float(s)) for i, s in h["hits"]], int(h["total"])

    def similar(self, ids, times, minimum, window, neighbours=40, timeout=60):
        """Groups of ids whose photos look nearly the same (see the worker's Matrix.similar)."""
        a, b = array.array("q", ids), array.array("q", times)
        if sys.byteorder != "little":
            a.byteswap()
            b.byteswap()
        h, _ = self._call({"op": "similar", "n": len(a), "min": minimum, "window": int(window),
                           "neighbours": int(neighbours)}, a.tobytes() + b.tobytes(), timeout=timeout, wait=30)
        self._ok(h)
        return [([int(i) for i in g], float(s)) for g, s in h["groups"]]

    def _kill(self):
        p, self.proc = self.proc, None
        if not p:
            return
        if p.poll() is None:
            try:
                p.kill()
                p.wait(5)
            except Exception:  # noqa: BLE001
                pass
        for f in (p.stdin, p.stdout):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        self.closed = True
        with self.lock:
            p = self.proc
            if p and p.poll() is None:
                try:
                    worker.write_frame(p.stdin, {"op": "quit"})
                    p.wait(3)
                except Exception:  # noqa: BLE001
                    pass
            self._kill()


BATCH = 32


class Smart:
    """Smart search on the hub: gets ready (packages, model, the card), then
    gives every photo in the index a vector, a batch at a time, only while
    the PC is idle and the hub quiet, and answers searches.

    `hooks` is what it needs from the hub, so this file doesn't import it:
      timeline(before, limit)  -> index photo rows, newest first (SEARCH.timeline)
      hub_image(row)           -> bytes or a path for one of the hub's photos, or None
      remote_image(row)        -> bytes of a linked computer's photo (raises when it can't)
      link_state(dev)          -> "ok", "offline", "old" or "gone"
      link_name(dev)           -> its name
      busy()                   -> is the hub busy (scrub_should_wait)
      idle_seconds()           -> seconds since the PC's keyboard or mouse was used
      submit(fn)               -> run fn through the background queue and wait
      index_ready()            -> may the sweep trust the index to be complete
    """

    def __init__(self, home, secrets_dir, cfg, hooks, after=None):
        import stargate_smart_setup as setup
        self.setup = setup
        self.home, self.cfg, self.hooks = home, cfg, hooks
        self.db_path = os.path.join(secrets_dir, "smart.db")
        self.fake = os.environ.get("STARGATE_SMART_FAKE") == "1"
        self.store = None
        self.client = None
        self.engine = "card"
        self.stop_event = threading.Event()
        self.thread = None
        self.lock = threading.Lock()
        self.state = "setting up"
        self.message = "Getting ready"
        self.device = ""
        self.engine_name = ""
        self.done = 0
        self.total = 0
        self.waiting = {}
        self.offline = {}
        self.failed = set()
        self.last_sweep = time.time()
        self.reason = None
        self.removing = False
        self.after = after  # the thread of the Smart turned off before this one, if it couldn't stop yet

    # ------------------------------------------------------------ status
    def status(self):
        return {"state": self.state, "done": self.done, "total": self.total, "engine": self.engine_name,
                "device": self.device, "message": self.message, "waiting": sorted(set(self.waiting.values())),
                "offline": sorted(set(self.offline.values()))}

    def ready(self):
        return self.state == "ready" and self.store is not None

    def _c(self, key, default):
        try:
            return float(self.cfg.get(key, default))
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------ running
    def start(self):
        self.thread = threading.Thread(target=self._run, name="stargate-smart", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(30)
        if self.client:
            self.client.close()
        if self.store:
            self.store.close()
        self.store = None
        self.state = "off"

    def remove_all(self):
        """Turned off: the worker, the vectors and the downloads go. If a
        download or pip was still finishing, the thread removes them again as it ends."""
        self.removing = True
        self.stop()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join()  # pip can't be interrupted: the files go once it has finished
        remove_files(self.home, os.path.dirname(self.db_path))

    def usage(self):
        st = self.store
        return {"bytes": self.setup.used_bytes(self.home) + (st.bytes() if st else 0),
                "photos": st.count() if st else 0}

    def _say(self, msg):
        self.message = msg

    def _make_client(self):
        sd = self.setup
        self.client = WorkerClient(self.db_path, sd.models_dir(self.home), engine=self.engine,
                                   idle=self._c("smart_worker_idle", 600),
                                   site=None if self.fake else sd.site_dir(self.home),
                                   log=os.path.join(sd.smart_dir(self.home), "worker.log"))
        info = self.client.hello()
        self.device, self.engine_name = info.get("device", ""), info.get("engine", "")

    def _get_ready(self):
        sd = self.setup
        os.makedirs(sd.smart_dir(self.home), exist_ok=True)
        sd.clean_partials(self.home)
        if not self.fake:
            if not sd.packages_ready(self.home):
                sd.install_packages(self.home, lambda m: self._say("Getting ready: " + m))
            sd.download(self.home, sd.CARD_FILES, lambda m: self._say("Getting ready: " + m), stop=self.stop_event)
        if self.stop_event.is_set():
            raise sd.SetupError("Stopped")
        self.store = SmartStore(self.db_path, worker.MODEL)
        self.engine = "card"
        try:
            self._make_client()
            self.reason = None
        except (EngineError, WorkerDied, TimeoutError) as e:
            self._to_processor(e)

    def _to_processor(self, why):
        """The card didn't work: the processor's model, and say why."""
        if self.client:
            self.client.close()
        reason = str(why).split(": ", 1)[-1][:200] or "the graphics card didn't work"
        if not self.fake:
            self.setup.download(self.home, self.setup.CPU_FILES, lambda m: self._say("Getting ready: " + m),
                                stop=self.stop_event)
        self.engine = "processor"
        self._make_client()
        self.reason = reason

    def _run(self):
        try:
            while self.after is not None and self.after.is_alive() and not self.stop_event.is_set():
                self._say("Getting ready: waiting for the last setup to stop")  # pip can't be interrupted
                self.after.join(1)
            if self.stop_event.is_set():
                return
            self._loop()
        finally:
            if self.removing:
                remove_files(self.home, os.path.dirname(self.db_path))

    def _loop(self):
        import stargate_smart_setup as sd
        try:
            self._get_ready()
        except Exception as e:  # noqa: BLE001 - shown on the setting
            if self.stop_event.is_set():
                return
            self.state, self.message = "error", "Couldn't set up: " + (str(e) or type(e).__name__)
            return
        self.state = "ready"
        self._show_progress()
        while not self.stop_event.is_set():
            try:
                self._pass()
                if time.time() - self.last_sweep > self._c("smart_sweep_seconds", 86400):
                    self.sweep()
            except (EngineError, WorkerDied, TimeoutError) as e:
                if self.engine == "card":
                    try:
                        self._to_processor(e)
                        continue
                    except Exception as e2:  # noqa: BLE001
                        e = e2
                self.state, self.message = "error", "Couldn't analyse photos: " + str(e)
                return
            except sd.SetupError as e:
                self.state, self.message = "error", "Couldn't set up: " + str(e)
                return
            except Exception as e:  # noqa: BLE001 - try again on the next round
                print(f"  ! Smart search: {e}")
            self.stop_event.wait(self._c("smart_poll_seconds", 60))

    def _show_progress(self, extra=None):
        if self.state != "ready":
            return
        msg = f"{self.done:,} of {self.total:,} photos · {self.device}"
        if self.engine == "processor" and getattr(self, "reason", None):
            msg = f"Using the processor: {self.reason} · {self.done:,} of {self.total:,} photos"
        self.message = msg + (f" · {extra}" if extra else "")

    def gates_open(self):
        if self.stop_event.is_set():
            return False
        if self.hooks.busy() or getattr(self.hooks, "fullscreen", lambda: False)():
            return False  # the hub is busy, or a game or film is on the screen
        return self.hooks.idle_seconds() >= self._c("smart_idle_seconds", 120)

    # ------------------------------------------------------------ the pass
    def _rows(self):
        before, out = None, []
        while True:
            rows = self.hooks.timeline(before, 2000)
            out += rows
            if len(rows) < 2000:
                return out
            before = (rows[-1]["date"], rows[-1]["id"])

    @staticmethod
    def key(e):
        return (e["dev"], e["share"], e["path"], int(e.get("size") or 0), int(e.get("mtime") or 0))

    def _pass(self):
        if self.total and not self.gates_open():  # someone's at the PC: no need to read the whole timeline
            if self.done < self.total:
                self._show_progress("waiting until you're away from the PC" if not self.hooks.busy() else "waiting for the hub to be quiet")
            return
        rows = self._rows()
        todo = [e for e in rows if self.store.id_of(*self.key(e)) is None and self.key(e) not in self.failed]
        self.total, self.done = len(rows), len(rows) - len(todo)
        waiting, offline, skip = {}, {}, set()
        for e in todo:
            if e["dev"] != "hub" and e["dev"] not in skip:
                state = self.hooks.link_state(e["dev"])
                if state != "ok":
                    skip.add(e["dev"])  # offline, or still on its photos wait
                    if state == "old":
                        waiting[e["dev"]] = self.hooks.link_name(e["dev"])
                    else:
                        offline[e["dev"]] = self.hooks.link_name(e["dev"])
        self.waiting, self.offline = waiting, offline
        todo = [e for e in todo if e["dev"] == "hub" or e["dev"] not in skip]
        if not todo:
            self._show_progress()
            return
        if not self.gates_open():
            self._show_progress("waiting until you're away from the PC" if not self.hooks.busy() else "waiting for the hub to be quiet")
            return
        for i in range(0, len(todo), BATCH):
            if not self.gates_open():
                break
            self.hooks.submit(lambda b=todo[i:i + BATCH]: self._batch(b, skip))
            self._show_progress()

    def _batch(self, rows, skip):
        keys, pix = [], []
        for e in rows:
            if e["dev"] in skip:
                continue
            try:
                if e["dev"] == "hub":
                    src = self.hooks.hub_image(e)
                else:
                    src = self.hooks.remote_image(e)
                if src is None and e["dev"] == "hub":
                    continue  # its folder or drive isn't there just now: tried again on the next pass
                if src is None:
                    raise ValueError("unreadable")
                pix.append(pixels_of(open_upright(src)))
                keys.append(self.key(e))
            except (ValueError, OSError, SyntaxError) as ex:
                if e["dev"] != "hub" and not isinstance(ex, ValueError) and self.hooks.link_state(e["dev"]) != "ok":
                    skip.add(e["dev"])  # it went offline: its photos wait for the next pass
                    continue
                self.failed.add(self.key(e))  # not tried again until it changes
            except Exception:  # noqa: BLE001 - a remote error: try it on another pass
                if e["dev"] != "hub":
                    skip.add(e["dev"])
                else:
                    self.failed.add(self.key(e))
        if pix:
            self.store.put(keys, self.client.embed(pix))
            self.done += len(keys)

    # ------------------------------------------------------------ the rest
    def sweep(self):
        """Vectors of photos no longer in the index go (daily)."""
        self.last_sweep = time.time()
        if not self.store or not self.hooks.index_ready():
            return 0
        return self.store.sweep({self.key(e) for e in self._rows()})

    def similar(self, rows):
        """rows: index photo rows this request may see. Groups of rows that
        look nearly the same and were taken close together, as
        [(rows, score)], biggest groups first; None if not ready."""
        if not self.ready():
            return None
        ids = {}
        for e in rows:
            i = self.store.id_of(*self.key(e))
            if i is not None:
                ids[i] = e
        if len(ids) < 2:
            return []
        times = [int(ids[i].get("taken") or ids[i].get("mtime") or 0) for i in ids]
        groups = self.client.similar(list(ids), times, self._c("similar_min", SIMILAR_MIN_DEFAULT),
                                     self._c("similar_window", SIMILAR_WINDOW_DEFAULT),
                                     timeout=self._c("similar_timeout", 120))
        return [([ids[i] for i in g if i in ids], s) for g, s in groups]

    def search(self, text, rows, limit):
        """rows: index photo rows this request may see, already filtered.
        [(row, score)] best first and how many matched; None if not ready."""
        if not self.ready() or not text.strip():
            return None
        ids = {}
        for e in rows:
            i = self.store.id_of(*self.key(e))
            if i is not None:
                ids[i] = e
        if not ids:
            return [], 0
        try:
            hits, total = self.client.search(text, list(ids), self._c("smart_min", SMART_MIN_DEFAULT), limit,
                                             timeout=self._c("smart_search_timeout", 15))
        except Exception:  # noqa: BLE001 - Search answers without its smart part
            return None
        return [(ids[i], s) for i, s in hits if i in ids], total
