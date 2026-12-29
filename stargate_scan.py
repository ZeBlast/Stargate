"""Landing zone for Stargate.

Every file that arrives from another device (phone or laptop uploads,
and files sent to another device's Inbox) is written to the landing zone
first, a folder outside every shared folder that no device can open. A
virus scanner checks it there, and only clean files are moved on to where
they were going. Anything the scanner flags stays in the landing zone,
where it can only be deleted.

The scanning itself is done by an established scanner already on the PC:
  * Microsoft Defender (built into Windows), through its command-line tool
    MpCmdRun.exe
  * ClamAV (open source), through clamdscan or clamscan
  * or any command you name in config.json
"""
import glob
import hashlib
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import stargate_proc  # every child program starts without a console window
import threading
import time

ITEM_RE = re.compile(r"[0-9a-f]{16}")


def _durable_replace(src, dst):
    from stargate_jobs import durable_replace
    durable_replace(src, dst)


# ---------------------------------------------------------------- scanners

class Scanner:
    """Runs one scanner on one file. scan() returns (verdict, detail) where
    verdict is "clean", "threat" or "error"."""
    name = "?"

    def __init__(self, cmd, timeout):
        self.cmd = cmd
        self.timeout = timeout

    def run(self, args):
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW: no console window pops up
        p = stargate_proc.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                           timeout=self.timeout, **kw)
        return p.returncode, p.stdout.decode("utf-8", "replace")


class Defender(Scanner):
    name = "Microsoft Defender"

    def scan(self, path):
        # -DisableRemediation: report only, so the hub decides what happens
        # to the file (it stays in the landing zone).
        code, out = self.run([self.cmd, "-Scan", "-ScanType", "3", "-File", path, "-DisableRemediation"])
        if code == 0:
            return "clean", ""
        if code == 2:
            m = re.search(r"Threat\s*:\s*(.+)", out)
            return "threat", (m.group(1).strip() if m else "Threat found")
        return "error", f"Defender couldn't scan it (code {code})"


class ClamAV(Scanner):
    name = "ClamAV"

    def scan(self, path):
        code, out = self.run(self.cmd + ["--no-summary", path])
        if code == 2 and os.path.basename(self.cmd[0]).lower().startswith("clamdscan") and self.fallback:
            # clamd (the background service) isn't running: use the stand-alone scanner.
            code, out = self.run([self.fallback, "--no-summary", path])
        if code == 0:
            return "clean", ""
        if code == 1:
            m = re.search(r":\s*(.+?)\s+FOUND", out)
            return "threat", (m.group(1) if m else "Threat found")
        return "error", f"ClamAV couldn't scan it (code {code})"


class Custom(Scanner):
    name = "Custom scanner"

    def scan(self, path):
        args = [a.replace("{file}", path) for a in self.cmd]
        if not any("{file}" in a for a in self.cmd):
            args.append(path)
        code, out = self.run(args)
        if code == 0:
            return "clean", ""
        if code == 1:
            return "threat", (out.strip().splitlines() or ["Threat found"])[-1][:200]
        return "error", f"Scanner failed (code {code})"


def _defender_path():
    cands = []
    pd = os.environ.get("ProgramData", r"C:\ProgramData")
    # Defender updates itself into a versioned Platform folder; prefer the newest.
    plat = sorted(glob.glob(os.path.join(pd, "Microsoft", "Windows Defender", "Platform", "*", "MpCmdRun.exe")),
                  key=lambda p: [int(x) if x.isdigit() else 0 for x in os.path.basename(os.path.dirname(p)).split(".")])
    cands += reversed(plat)
    cands.append(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe"))
    return next((c for c in cands if os.path.isfile(c)), None)


def _clam_paths():
    extra = [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "ClamAV")] if os.name == "nt" else []
    path = os.pathsep.join([os.environ.get("PATH", "")] + extra)
    return shutil.which("clamdscan", path=path), shutil.which("clamscan", path=path)


def find_scanner(cfg):
    choice = cfg.get("scanner", "auto")
    timeout = int(cfg.get("scan_timeout", 600))
    if choice in (None, False, "none", "off"):
        return None
    if isinstance(choice, list) and choice:
        return Custom([str(a) for a in choice], timeout)
    if choice in ("auto", "defender") and os.name == "nt":
        p = _defender_path()
        if p:
            return Defender(p, timeout)
    if choice in ("auto", "clamav"):
        clamd, clam = _clam_paths()
        if clamd:
            s = ClamAV([clamd, "--fdpass"] if os.name != "nt" else [clamd], timeout)
            s.fallback = clam
            return s
        if clam:
            s = ClamAV([clam], timeout)
            s.fallback = None
            return s
    return None


# ---------------------------------------------------------------- landing zone

class Landing:
    """Files waiting in the landing zone. Each item is a folder
    <landing>/<id>/ holding the file, plus <landing>/<id>.json with where it
    is going and what the scanner said. Items are deleted from here once
    delivered, so the folder only ever holds what is in transit or held."""

    def __init__(self, folder, scanner, require_scan, deliver, workers=2):
        self.dir = os.path.abspath(os.path.expanduser(folder))
        os.makedirs(self.dir, exist_ok=True)
        self.scanner = scanner
        self.require_scan = require_scan
        self.deliver_fn = deliver  # (item, src_path) -> final path; raises on failure
        self.lock = threading.Lock()
        self.events = {}
        self.recent = {}  # item id -> how a delivered item ended up (its record is deleted on delivery)
        self.on_change = None  # called after any item arrives, changes or leaves (live pages)
        self.q = queue.Queue()
        for i in range(workers):
            threading.Thread(target=self._worker, name=f"stargate-scan-{i}", daemon=True).start()
        # Pick up anything left over from the last run.
        for it in self.items():
            if it["status"] in ("waiting", "scanning") or (it["status"] == "held" and it.get("reason") == "noscanner" and scanner):
                self._set(it, status="waiting")
                self.q.put(it["id"])

    # storage -------------------------------------------------------------
    def _meta(self, item_id):
        return os.path.join(self.dir, item_id + ".json")

    def _file(self, it):
        return os.path.join(self.dir, it["id"], it["name"])

    def get(self, item_id):
        if not ITEM_RE.fullmatch(str(item_id)):
            return None
        try:
            with open(self._meta(item_id), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _set(self, it, **kw):
        it.update(kw)
        from stargate_jobs import write_durable
        write_durable(self._meta(it["id"]), json.dumps(it))
        self._changed()

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001 - telling pages must never stop a delivery
                pass

    def delivered_since(self, t):
        """Items delivered at or after time t, newest first (in memory only)."""
        with self.lock:
            out = [it for it in self.recent.values() if it.get("delivered_at", 0) >= t]
        return sorted(out, key=lambda it: -it["delivered_at"])

    def items(self):
        out = []
        for n in sorted(os.listdir(self.dir)):
            if n.endswith(".json") and ITEM_RE.fullmatch(n[:-5]):
                it = self.get(n[:-5])
                if it:
                    out.append(it)
        return out

    def held_count(self):
        return sum(1 for it in self.items() if it["status"] in ("blocked", "held", "error"))

    # arriving -----------------------------------------------------------
    def new_slot(self, name):
        """Make an item folder and return (item_id, path to write the file to)."""
        item_id = secrets.token_hex(8)
        os.makedirs(os.path.join(self.dir, item_id))
        return item_id, os.path.join(self.dir, item_id, name)

    def submit(self, item_id, name, dest, mtime=None, from_dev=None, sha256=None, kind="upload"):
        it = {"id": item_id, "name": name, "dest": dest, "mtime": mtime, "from": from_dev, "kind": kind,
              "sha256": sha256, "received": int(time.time()), "status": "waiting", "detail": ""}
        try:
            it["size"] = os.path.getsize(self._file(it))
        except OSError:
            it["size"] = 0
        with self.lock:
            self.events[item_id] = threading.Event()
        self._set(it)
        self.q.put(item_id)
        return it

    def wait(self, item_id, timeout):
        ev = self.events.get(item_id)
        if ev:
            ev.wait(timeout)
        return self.get(item_id) or self.recent.get(item_id) or {"id": item_id, "status": "delivered"}

    # scanning -----------------------------------------------------------
    def _worker(self):
        while True:
            item_id = self.q.get()
            try:
                self.process(item_id)
            except Exception as e:  # never let one file stop the queue
                it = self.get(item_id)
                if it:
                    self._set(it, status="error", detail=f"Unexpected problem: {type(e).__name__}")
            finally:
                ev = self.events.pop(item_id, None)
                if ev:
                    ev.set()

    def process(self, item_id):
        it = self.get(item_id)
        if not it or it["status"] not in ("waiting",):
            return
        path = self._file(it)
        if not self.scanner:
            if self.require_scan:
                return self._set(it, status="held", reason="noscanner",
                                 detail="No virus scanner was found on the PC, so it hasn't been checked.")
            return self.deliver(it, note="unscanned")
        self._set(it, status="scanning", scanner=self.scanner.name)
        try:
            verdict, detail = self.scanner.scan(path)
        except subprocess.TimeoutExpired:
            verdict, detail = "error", "The scan took too long"
        except OSError as e:
            verdict, detail = "error", f"Couldn't start the scanner: {e.strerror}"
        if not os.path.exists(path):
            # Real-time protection can remove a file the moment it's written.
            verdict, detail = "threat", detail or "Removed by the PC's antivirus"
        if verdict == "clean":
            return self.deliver(it)
        if verdict == "threat":
            return self._set(it, status="blocked", detail=detail, scanned=int(time.time()))
        return self._set(it, status="error", detail=detail)

    def deliver(self, it, note=None):
        try:
            final = self.deliver_fn(it, self._file(it))
        except Exception as e:
            msg = getattr(e, "args", [""])[0] if getattr(e, "args", None) else type(e).__name__
            # The item comes back either way (release reads its status)
            self._set(it, status="error", detail=f"Couldn't deliver it: {msg}")
            return it
        self._remove(it)
        it.update(status="delivered", final_name=os.path.basename(str(final)), note=note,
                  outcome=it.pop("_outcome", None) or "placed", delivered_at=time.time())
        with self.lock:
            self.recent[it["id"]] = it
            if len(self.recent) > 2000:
                for k in list(self.recent)[:1000]:
                    del self.recent[k]
        self._changed()
        return it

    # actions from the app -------------------------------------------------
    def release(self, item_id):
        """Deliver a file that couldn't be scanned. Files the scanner flagged
        can't be released from the app."""
        it = self.get(item_id)
        if not it:
            raise KeyError(item_id)
        if it["status"] not in ("held", "error"):
            raise PermissionError("Files the virus scanner flagged can't be released.")
        return self.deliver(it, note="released")

    def rescan(self, item_id):
        it = self.get(item_id)
        if not it:
            raise KeyError(item_id)
        if it["status"] in ("waiting", "scanning"):
            return it
        if not os.path.exists(self._file(it)):
            raise FileNotFoundError
        with self.lock:
            self.events[item_id] = threading.Event()
        self._set(it, status="waiting", detail="")
        self.q.put(item_id)
        return it

    def delete(self, item_id):
        """Permanent: a flagged file shouldn't sit in the Recycle Bin."""
        it = self.get(item_id)
        if not it:
            raise KeyError(item_id)
        if it["status"] in ("waiting", "scanning"):
            raise PermissionError("It's being checked right now. Try again in a moment.")
        self._remove(it)

    def _remove(self, it):
        shutil.rmtree(os.path.join(self.dir, it["id"]), ignore_errors=True)
        try:
            os.remove(self._meta(it["id"]))
        except FileNotFoundError:
            pass

    # files saved over the network drive ----------------------------------
    def check_then_place(self, tmp, final, dest, from_dev=None):
        """A file saved over the network drive is written to a
        hidden temporary name in its folder, checked here, and only renamed
        into place if it's clean, so it never appears unchecked. The save
        takes as long as the scan. Returns None when placed, or a message:
        a flagged file goes to the landing zone (blocked), and so does one
        that couldn't be checked (held, like any other unchecked arrival)."""
        name = os.path.basename(final)
        verdict, detail = self.verdict(tmp)
        if verdict == "clean":
            hook = getattr(self, "before_replace", None)
            if hook and os.path.isfile(final):
                try:
                    hook(final, from_dev)  # the hub keeps the file being saved over as an older version
                except Exception as e:  # noqa: BLE001 - the save still goes ahead
                    print(f"  ! Before saving over {name}: {e}")
            _durable_replace(tmp, final)
            return None
        return self.hold(tmp, name, dest, from_dev, verdict, detail)

    def verdict(self, tmp):
        """("clean" | "threat" | "error" | "noscanner", detail) for a file about
        to be put in place. Empty files, and any file when no scan is
        required and there's no scanner, count as clean."""
        if os.path.getsize(tmp) == 0:
            return "clean", ""  # an empty file can't carry anything
        if not self.scanner:
            if not self.require_scan:
                return "clean", ""
            return "noscanner", "No virus scanner was found on the PC, so it hasn't been checked."
        try:
            verdict, detail = self.scanner.scan(tmp)
        except subprocess.TimeoutExpired:
            verdict, detail = "error", "The scan took too long"
        except OSError as e:
            verdict, detail = "error", f"Couldn't start the scanner: {e.strerror}"
        if not os.path.exists(tmp):
            verdict, detail = "threat", detail or "Removed by the PC's antivirus"
        return verdict, detail

    def hold(self, tmp, name, dest, from_dev, verdict, detail, kind="drive"):
        """A file that wasn't clean: into the landing zone (blocked or held).
        Returns the message to show."""
        item_id, slot = self.new_slot(name)
        it = {"id": item_id, "name": name, "dest": dest, "mtime": None, "from": from_dev, "kind": kind,
              "sha256": None, "received": int(time.time()), "detail": detail, "size": 0}
        if verdict == "threat" and not os.path.exists(tmp):
            os.rmdir(os.path.dirname(slot))
            self._set(it, status="blocked", scanned=int(time.time()))
            return f"The virus scanner flagged {name}: {detail}"
        try:
            shutil.move(tmp, slot)
            it["size"] = os.path.getsize(slot)
        except OSError:
            shutil.rmtree(os.path.dirname(slot), ignore_errors=True)
            return f"{name} couldn't be checked and wasn't saved"
        if verdict == "threat":
            self._set(it, status="blocked", scanned=int(time.time()))
            return f"The virus scanner flagged {name}: {detail}. It's in the landing zone."
        if verdict == "noscanner":
            self._set(it, status="held", reason="noscanner")
        else:
            self._set(it, status="error")
        return f"{name} couldn't be virus-checked, so it's waiting in the landing zone. {detail}"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
