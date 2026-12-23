"""Text in photos and scans: search finds the words in screenshots, photos of
receipts and signs, and scanned PDFs.

The hub side. onnxruntime, numpy and the models live only in a child process
(stargate_ocr_worker.py); the hub opens each picture with the Pillow it
already has, sends the worker its pixels, and puts the words it gets back
into the search index (.secrets/search.db) beside the file's name, where an
ordinary search finds them. Off by default; turning it off deletes the
downloads and every word it found.

Everything it downloads goes in .cache/ocr/ under Stargate's folder: the
packages (pip --target, hashes required) in site/, the models in models/.
The models are PaddleOCR's PP-OCRv4 (Apache-2.0), taken from the RapidOCR
package on PyPI (rapidocr_onnxruntime, Apache-2.0): the wheel is fetched from
one pinned address, checked against its SHA-256, and only the three model
files inside are kept, each checked against its own SHA-256."""
import hashlib
import io
import os
import shutil
import threading
import urllib.error
import urllib.request
import zipfile

import stargate_ocr_worker as worker
import stargate_smart
import stargate_smart_setup as setup

WHEEL_URL = ("https://files.pythonhosted.org/packages/ba/12/1e5497183bdbe782dbb91bad1d0d2297dba4d2831b2652657f7517bfc6df/"
             "rapidocr_onnxruntime-1.4.4-py3-none-any.whl")
WHEEL_SIZE = 14915192
WHEEL_SHA = "971d7d5f223a7a808662229df1ef69893809d8457d834e6373d3854bc1782cbf"
MODEL_FILES = {   # name in models/ -> (path inside the wheel, size, SHA-256)
    worker.DET: ("rapidocr_onnxruntime/models/ch_PP-OCRv4_det_infer.onnx", 4745517,
                 "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9"),
    worker.CLS: ("rapidocr_onnxruntime/models/ch_ppocr_mobile_v2.0_cls_infer.onnx", 585532,
                 "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
    worker.REC: ("rapidocr_onnxruntime/models/ch_PP-OCRv4_rec_infer.onnx", 10857958,
                 "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"),
}
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements-ocr.txt")
PACKAGES_SIZE = "about 100 MB"

PHOTO_EXT = ("jpg", "jpeg", "png", "webp", "bmp", "heic", "heif")  # what the hub's viewer opens (not GIF, RAW)
MAX_PDF_PAGES = 20     # scanned pages read from one PDF
MAX_TEXT = 20000       # characters kept from one file
SIDE = worker.MAX_SIDE  # a picture's long side as the worker gets it
BATCH = 8              # files read per job in the background queue


class SetupError(setup.SetupError):
    pass


def ocr_dir(home):
    return os.path.join(home, ".cache", "ocr")


def models_dir(home):
    return os.path.join(ocr_dir(home), "models")


def site_dir(home):
    return os.path.join(ocr_dir(home), "site")


def models_ready(home):
    d = models_dir(home)
    return all(os.path.isfile(os.path.join(d, n)) and os.path.getsize(os.path.join(d, n)) == size
               for n, (_, size, _) in MODEL_FILES.items())


def packages_ready(home):
    return os.path.isdir(os.path.join(site_dir(home), "onnxruntime"))


def used_bytes(home):
    total = 0
    for d, _, names in os.walk(ocr_dir(home)):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(d, n))
            except OSError:
                pass
    return total


def clean_partials(home):
    for d in (models_dir(home), ocr_dir(home)):
        if os.path.isdir(d):
            for n in os.listdir(d):
                if n.endswith(".part"):
                    p = os.path.join(d, n)
                    shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else _drop(p)


def _drop(p):
    try:
        os.remove(p)
    except OSError:
        pass


def download_models(home, progress, url=WHEEL_URL, size=WHEEL_SIZE, sha=WHEEL_SHA, files=None, stop=None,
                    chunk=1 << 20):
    """Fetch the RapidOCR wheel, check it, keep the three model files inside
    (each checked too) and delete the wheel. Raises SetupError."""
    files = files or MODEL_FILES
    if all(os.path.isfile(os.path.join(models_dir(home), n)) and os.path.getsize(os.path.join(models_dir(home), n)) == s
           for n, (_, s, _) in files.items()):
        return
    os.makedirs(models_dir(home), exist_ok=True)
    part = os.path.join(ocr_dir(home), "models.whl.part")
    h, done = hashlib.sha256(), 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Stargate"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            while True:
                if stop is not None and stop.is_set():
                    raise SetupError("Stopped")
                buf = r.read(chunk)
                if not buf:
                    break
                f.write(buf)
                h.update(buf)
                done += len(buf)
                progress(f"Downloading the models: {done / 1e6:,.0f} MB of {size / 1e6:,.0f} MB")
        if os.path.getsize(part) != size or h.hexdigest() != sha:
            raise SetupError("The models' download didn't match what Stargate expects; nothing was kept")
        with zipfile.ZipFile(part) as z:
            got = {}
            for name, (inner, fsize, fsha) in files.items():   # every file checked before any is kept
                data = z.read(inner)
                if len(data) != fsize or hashlib.sha256(data).hexdigest() != fsha:
                    raise SetupError(f"The model file {name} didn't match what Stargate expects; nothing was kept")
                got[name] = data
        for name, data in got.items():
            final = os.path.join(models_dir(home), name)
            with open(final + ".part", "wb") as f:
                f.write(data)
            os.replace(final + ".part", final)
    except (urllib.error.URLError, OSError, zipfile.BadZipFile, KeyError) as e:
        if isinstance(e, urllib.error.HTTPError):
            raise SetupError(f"Couldn't download the models ({e.code} from files.pythonhosted.org)") from e
        if isinstance(e, (zipfile.BadZipFile, KeyError)):
            raise SetupError("The models' download wasn't what Stargate expects; nothing was kept") from e
        raise SetupError("No internet connection (couldn't reach files.pythonhosted.org)") from e
    finally:
        _drop(part)


def remove_files(home):
    """Everything Text in photos adds to disk: .cache/ocr. (The words it put
    in the search index go with SearchIndex.clear_ocr.)"""
    return setup.remove_all(home, folder=ocr_dir(home))


def pixels(src, side=SIDE):
    """A picture (path, bytes or a Pillow image) as the worker gets it:
    upright, RGB on white, its long side at most `side`. (w, h, bytes)."""
    from PIL import Image, ImageOps
    im = src if isinstance(src, Image.Image) else Image.open(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src)
    if im.format == "JPEG":
        im.draft("RGB", (side, side))
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P", "PA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))   # screenshots with see-through parts: text shows on white
        bg.paste(rgba, mask=rgba.split()[-1])
        im = bg
    im = im.convert("RGB")
    if max(im.size) > side:
        im.thumbnail((side, side), Image.LANCZOS)
    return im.size[0], im.size[1], im.tobytes()


def scanned_pages(path, limit=MAX_PDF_PAGES):
    """The pictures of a PDF's pages that have no text of their own (scans):
    the biggest picture on each such page, at most `limit` pages."""
    import pypdf
    out = []
    reader = pypdf.PdfReader(path)
    for i, page in enumerate(reader.pages):
        if i >= 200 or len(out) >= limit:
            break
        try:
            if len((page.extract_text() or "").strip()) > 20:
                continue   # the page has its own words: search inside documents already reads them
            best = None
            for img in page.images:
                im = img.image
                if im is not None and (best is None or im.size[0] * im.size[1] > best.size[0] * best.size[1]):
                    best = im
            if best is not None and min(best.size) >= 200:
                out.append(best)
        except Exception:  # noqa: BLE001 - a page pypdf can't take apart is skipped
            continue
    return out


class _Later(Exception):
    """A file to try again on a later pass (its computer is slow, or it's in use)."""


class OcrClient(stargate_smart.WorkerClient):
    label = "text reading"

    def _args(self):
        import sys
        return [sys.executable, os.path.abspath(worker.__file__), "--models", self.models, "--idle", str(self.idle)]

    def read(self, w, h, data, timeout=120):
        hd, _ = self._call({"op": "read", "w": w, "h": h}, data, timeout=timeout)
        if not hd.get("ok") and hd.get("unreadable"):
            raise ValueError("the model couldn't read this picture")  # read, with no words
        self._ok(hd)
        return str(hd.get("text") or "")


class Ocr:
    """Text in photos on the hub: gets ready (packages, models), then reads
    every photo in the index, and the scanned pages of the hub's PDFs, a few
    at a time, only while the PC is idle and the hub quiet.

    `hooks` is what it needs from the hub, so this file doesn't import it:
      todo(limit, skip)   -> index rows still to read, newest first, leaving out the computers and
                             (computer, folder) pairs in skip: dicts with id, dev, share, path, size, mtime, ext
      counts()            -> (read, all) of the files it reads
      save(row, text)     -> put the words in the index (or mark it read with none)
      hub_image(row)      -> bytes or a path for one of the hub's photos, or None (not there just now)
      hub_pdf(row)        -> the path of one of the hub's PDFs, or None
      remote_image(row)   -> bytes of a linked computer's photo, 2048 px (raises when it can't;
                             ValueError("old") if that computer's Stargate can't send that size)
      link_state(dev)     -> "ok", "offline", "old" or "gone"
      link_name(dev)      -> its name
      busy()              -> is the hub busy
      idle_seconds()      -> seconds since the PC's keyboard or mouse was used
      submit(fn)          -> run fn through the background queue and wait
    """

    def __init__(self, home, cfg, hooks, after=None):
        self.home, self.cfg, self.hooks = home, cfg, hooks
        self.fake = os.environ.get("STARGATE_OCR_FAKE") == "1"
        self.client = None
        self.stop_event = threading.Event()
        self.thread = None
        self.state = "setting up"
        self.message = "Getting ready"
        self.done = 0
        self.total = 0
        self.waiting, self._waiting = {}, {}
        self.offline, self._offline = {}, {}
        self.removing = False
        self.after = after

    def status(self):
        return {"state": self.state, "done": self.done, "total": self.total, "message": self.message,
                "waiting": sorted(set(self.waiting.values())), "offline": sorted(set(self.offline.values()))}

    def ready(self):
        return self.state == "ready"

    def _c(self, key, default):
        try:
            return float(self.cfg.get(key, default))
        except (TypeError, ValueError):
            return default

    def usage(self):
        return {"bytes": used_bytes(self.home), "read": self.done}

    # ------------------------------------------------------------ running
    def start(self):
        self.thread = threading.Thread(target=self._run, name="stargate-ocr", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(30)
        if self.client:
            self.client.close()
        self.state = "off"

    def remove_all(self):
        """Turned off: the worker and the downloads go (the hub clears the words)."""
        self.removing = True
        self.stop()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join()  # pip can't be interrupted: the files go once it has finished
        remove_files(self.home)

    def _say(self, msg):
        self.message = msg

    def _get_ready(self):
        os.makedirs(ocr_dir(self.home), exist_ok=True)
        clean_partials(self.home)
        if not self.fake:
            if not packages_ready(self.home):
                setup.install_packages(self.home, lambda m: self._say("Getting ready: " + m),
                                       requirements=REQUIREMENTS, dest=site_dir(self.home), size=PACKAGES_SIZE)
            download_models(self.home, lambda m: self._say("Getting ready: " + m), stop=self.stop_event)
        if self.stop_event.is_set():
            raise SetupError("Stopped")
        self.client = OcrClient(None, models_dir(self.home), idle=self._c("ocr_worker_idle", 600),
                                site=None if self.fake else site_dir(self.home),
                                log=os.path.join(ocr_dir(self.home), "worker.log"))
        self.client.hello()

    def _run(self):
        try:
            while self.after is not None and self.after.is_alive() and not self.stop_event.is_set():
                self._say("Getting ready: waiting for the last setup to stop")
                self.after.join(1)
            if not self.stop_event.is_set():
                self._loop()
        finally:
            if self.removing:
                remove_files(self.home)

    def _loop(self):
        try:
            self._get_ready()
        except Exception as e:  # noqa: BLE001 - shown on the setting
            if not self.stop_event.is_set():
                self.state, self.message = "error", "Couldn't set up: " + (str(e) or type(e).__name__)
            return
        self.state = "ready"
        self._show_progress()
        while not self.stop_event.is_set():
            try:
                self._pass()
            except (stargate_smart.EngineError, stargate_smart.WorkerDied) as e:
                self.state, self.message = "error", "Couldn't read pictures: " + str(e)
                return
            except Exception as e:  # noqa: BLE001 - try again on the next round
                print(f"  ! Text in photos: {e}")
            self.stop_event.wait(self._c("ocr_poll_seconds", 60))

    def _show_progress(self, extra=None):
        if self.state != "ready":
            return
        try:
            self.done, self.total = self.hooks.counts()
        except Exception:  # noqa: BLE001 - the numbers stay as they were
            pass
        msg = f"{self.done:,} of {self.total:,} photos and scans read"
        self.message = msg + (f" · {extra}" if extra else "")

    def gates_open(self):
        if self.stop_event.is_set():
            return False
        if self.hooks.busy() or getattr(self.hooks, "fullscreen", lambda: False)():
            return False
        return self.hooks.idle_seconds() >= self._c("ocr_idle_seconds", 120)

    def _wait_note(self):
        return "waiting until you're away from the PC" if not self.hooks.busy() else "waiting for the hub to be quiet"

    # ------------------------------------------------------------ the pass
    def _pass(self):
        """Reads what's still to read, a batch at a time, while the gates stay
        open. Each batch either reads its files or sets their computer (or,
        on the hub, their folder) aside until the next pass, so a pass ends."""
        self._waiting, self._offline = {}, {}   # shown once the pass ends, so the setting doesn't flicker
        skip = set()   # computers, and (computer, folder) pairs, left for the next pass
        try:
            while not self.stop_event.is_set():
                if not self.gates_open():
                    self._show_progress(self._wait_note())
                    return
                rows = self.hooks.todo(BATCH * 4, skip)
                for r in rows:
                    if r["dev"] != "hub" and r["dev"] not in skip:
                        st = self.hooks.link_state(r["dev"])
                        if st != "ok":
                            skip.add(r["dev"])
                            if st != "gone":  # unlinked: not offline, just no longer read
                                (self._waiting if st == "old" else self._offline)[r["dev"]] = self.hooks.link_name(r["dev"])
                rows = [r for r in rows if r["dev"] not in skip][:BATCH]
                if not rows:
                    self._show_progress()
                    return
                self.hooks.submit(lambda b=rows: self._batch(b, skip))
                self._show_progress()
        finally:
            self.waiting, self.offline = self._waiting, self._offline

    def _batch(self, rows, skip):
        for r in rows:
            if self.stop_event.is_set():
                return
            if r["dev"] in skip or (r["dev"], r["share"]) in skip:
                continue
            try:
                text = self._read(r)
            except (stargate_smart.EngineError, stargate_smart.WorkerDied, TimeoutError):
                raise
            except _Later:  # a linked computer too slow just now, or a hub file in use
                skip.add(r["dev"] if r["dev"] != "hub" else (r["dev"], r["share"]))
                continue
            except ValueError as e:   # not something it can read: marked read, tried again when it changes
                if r["dev"] != "hub" and str(e) == "old":
                    skip.add(r["dev"])
                    self._waiting[r["dev"]] = self.hooks.link_name(r["dev"])
                    continue
                text = ""
            except Exception:  # noqa: BLE001 - a linked computer went away, or a file Pillow choked on
                if r["dev"] != "hub":
                    skip.add(r["dev"])
                    if self.hooks.link_state(r["dev"]) != "ok":
                        self._offline[r["dev"]] = self.hooks.link_name(r["dev"])
                    continue
                text = ""
            if text is None:
                skip.add((r["dev"], r["share"]))  # its folder or drive isn't there just now
                continue
            self.hooks.save(r, text[:MAX_TEXT])

    def _read(self, r):
        """The words in one file, '' for none, None to try again later."""
        if r["ext"] == "pdf":
            path = self.hooks.hub_pdf(r)
            if path is None:
                return None
            parts = []
            for page in scanned_pages(path):
                parts.append(self.client.read(*pixels(page)))
            return "\n".join(p for p in parts if p)
        try:
            src = self.hooks.hub_image(r) if r["dev"] == "hub" else self.hooks.remote_image(r)
        except TimeoutError as e:  # the link, not the reader: that computer waits for the next pass
            raise _Later(str(e)) from e
        except (PermissionError, BlockingIOError, InterruptedError) as e:  # in use just now
            raise _Later(str(e)) from e
        if src is None:
            if r["dev"] == "hub":
                return None
            raise ValueError("unreadable")
        try:
            w, h, data = pixels(src)
        except (OSError, SyntaxError) as e:
            raise ValueError("not a picture Pillow can open") from e
        return self.client.read(w, h, data)
