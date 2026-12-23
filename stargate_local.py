"""Things the browser does for the computer it's open on.

The switches for "this computer" (start and stop, shared folders, linking,
away mode, the shared clipboard, start at sign-in) live in the browser. This
module holds the parts that aren't web pages:

  * DirSizer: what a folder holds, everything inside it added up, worked out
    in the background and kept for a little while (folder sizes in the file
    list, the preview panel and the header).
  * This PC: the whole file system of the hub computer as one more place to
    browse, for the hub's owner on the hub computer only (see stargate.py,
    PC_SHARE and local_owner()).
  * Text files that can be created and edited in the browser.
  * Start at sign-in, and reading/writing this computer's clipboard without
    a window (for the shared clipboard sync).
"""
import os
import queue
import shutil
import string
import subprocess
import stargate_proc  # every child program starts without a console window
import sys
import threading
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))


# ================================================================ folder sizes

# Linux pseudo-filesystems: never walked when adding up This PC's folders.
VIRTUAL_DIRS = {"/proc", "/sys", "/dev", "/run", "/snap"}


class DirSizer:
    """Adds up folders in the background. A folder's total includes every
    folder inside it, and every folder walked on the way is remembered too,
    so opening a sub-folder afterwards shows its size at once."""

    TTL = 120          # seconds a finished total is trusted
    FORGET = 45        # a walk nobody has asked about for this long stops

    def __init__(self, skip=None, submit=None):
        # submit(fn, path, key) hands a walk to the hub's background
        # queue (stargate_queue); without it, one thread of its own.
        self.submit = submit
        self.lock = threading.Lock()
        self.done = {}      # path -> (result, when)
        self.live = {}      # path -> result being counted (partial)
        self.wanted = {}    # path -> last time someone asked
        self.q = queue.LifoQueue()  # the folder looked at last goes first
        self.skip = skip or (lambda name: False)
        self.worker = None

    @staticmethod
    def _key(path):
        return os.path.normcase(os.path.abspath(path))

    def get(self, path, max_age=None, stale_ok=False):
        """Its total if known (possibly partial while counting), else None,
        and starts counting it. max_age: how long a total is trusted (TTL
        by default). stale_ok: an older total is still shown while it's
        counted again (This PC, big folders aren't walked from
        scratch every time you look)."""
        k = self._key(path)
        now = time.time()
        with self.lock:
            self.wanted[k] = now
            d = self.done.get(k)
            if d and now - d[1] < (max_age or self.TTL):
                return d[0]
            live = self.live.get(k)
            if d and stale_ok:
                if live is None:
                    self.live[k] = {"bytes": 0, "files": 0, "dirs": 0, "partial": True, "_queued": True}
                    if self.submit:
                        self.submit(self._one, path, k)
                    else:
                        self.q.put(path)
                        self._ensure_worker()
                return d[0]
            if live is None:
                self.live[k] = {"bytes": 0, "files": 0, "dirs": 0, "partial": True, "_queued": True}
                if self.submit:
                    self.submit(self._one, path, k)
                else:
                    self.q.put(path)
                    self._ensure_worker()
                return None
            return {kk: v for kk, v in live.items() if not kk.startswith("_")}

    def invalidate(self, path):
        """Something changed in this folder: it and every folder above it
        are counted again next time."""
        k = self._key(path)
        with self.lock:
            for p in list(self.done):
                if k == p or k.startswith(p.rstrip(os.sep) + os.sep):
                    self.done.pop(p, None)

    def _ensure_worker(self):
        if self.worker and self.worker.is_alive():
            return
        self.worker = threading.Thread(target=self._run, name="stargate-dirsize", daemon=True)
        self.worker.start()

    def _run(self):
        while True:
            try:
                path = self.q.get(timeout=30)
            except queue.Empty:
                return
            self._one(path, self._key(path))

    def _one(self, path, k):
        with self.lock:
            d = self.done.get(k)
            if d and time.time() - d[1] < self.TTL:
                self.live.pop(k, None)
                return
            if time.time() - self.wanted.get(k, 0) > self.FORGET:
                self.live.pop(k, None)  # nobody is looking any more (it waited in the queue)
                return
        try:
            self._walk_top(path, k)
        except Exception:
            with self.lock:
                self.live.pop(k, None)

    def _walk_top(self, top, k):
        live = self.live.setdefault(k, {"bytes": 0, "files": 0, "dirs": 0, "partial": True})
        live.pop("_queued", None)
        state = {"n": 0, "stop": False}
        try:
            top_dev = os.stat(top).st_dev
        except OSError:
            top_dev = 0

        def walk(path, depth):
            tot = [0, 0, 0]
            try:
                it = os.scandir(path)
            except OSError:
                return tot, False
            ok = True
            with it:
                for e in it:
                    state["n"] += 1
                    if state["n"] % 2000 == 0:
                        with self.lock:
                            asked = self.wanted.get(k, 0)
                        if time.time() - asked > self.FORGET:
                            state["stop"] = True
                    if state["stop"]:
                        return tot, False
                    if self.skip(e.name):
                        continue
                    try:
                        if e.is_symlink():
                            continue  # never followed: a link can point anywhere, even back up
                        if e.is_dir(follow_symlinks=False):
                            if e.path in VIRTUAL_DIRS:
                                continue  # /proc, /sys...: not files, and endless
                            if top_dev and os.name != "nt":
                                d = e.stat(follow_symlinks=False).st_dev
                                if d and d != top_dev:
                                    continue  # another disk mounted inside: counted on its own
                            if depth > 120:
                                ok = False
                                continue
                            sub, sub_ok = walk(e.path, depth + 1)
                            tot[0] += sub[0]
                            tot[1] += sub[1]
                            tot[2] += sub[2] + 1
                            ok = ok and sub_ok
                        else:
                            st = e.stat(follow_symlinks=False)
                            tot[0] += st.st_size
                            tot[1] += 1
                            live["bytes"] += st.st_size
                            live["files"] += 1
                    except OSError:
                        ok = False
            if ok:
                with self.lock:
                    self.done[self._key(path)] = ({"bytes": tot[0], "files": tot[1], "dirs": tot[2], "partial": False},
                                                  time.time())
            return tot, ok

        tot, ok = walk(top, 0)
        with self.lock:
            self.live.pop(k, None)
            if not ok and not state["stop"]:
                # Some of it couldn't be read (no permission): what could be is the answer.
                self.done[k] = ({"bytes": tot[0], "files": tot[1], "dirs": tot[2], "partial": False, "unreadable": True},
                                time.time())


# ================================================================ text files in the browser

EDITABLE_EXT = set("""txt md markdown csv tsv json jsonc xml yml yaml toml ini cfg conf log py pyw js mjs ts tsx jsx css
scss less html htm svg sh bash zsh bat cmd ps1 psm1 c h cpp hpp cc java kt cs go rs rb php pl lua sql r m swift
gradle properties env gitignore gitattributes editorconfig dockerfile makefile tex bib srt vtt nfo diff patch""".split())
MAX_EDIT = 2 * 1024 * 1024


def is_editable(name, size=0):
    base = name.lower()
    ext = base.rsplit(".", 1)[-1] if "." in base else base
    return (ext in EDITABLE_EXT or base in ("readme", "license", "makefile", "dockerfile")) and (size or 0) <= MAX_EDIT


def read_text(full):
    """(text, newline, bom) of a file that can be edited, or raise ValueError."""
    size = os.path.getsize(full)
    if size > MAX_EDIT:
        raise ValueError(f"It's too big to edit here ({size >> 10} KB; up to {MAX_EDIT >> 20} MB).")
    with open(full, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    if bom:
        raw = raw[3:]
    if b"\x00" in raw:
        raise ValueError("It isn't a text file (it has binary data).")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1252")
        except UnicodeDecodeError:
            raise ValueError("It isn't saved as UTF-8 text, so editing here could damage it.") from None
        raise ValueError("It isn't saved as UTF-8 text (it looks like an older Windows encoding), so editing "
                         "here could change characters. Open it in an editor on the computer instead.") from None
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline, bom


def encode_text(text, newline="\n", bom=False):
    text = str(text).replace("\r\n", "\n")
    if newline == "\r\n":
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8")
    if len(data) > MAX_EDIT:
        raise ValueError(f"That's more than {MAX_EDIT >> 20} MB of text.")
    return (b"\xef\xbb\xbf" if bom else b"") + data


def stamp(full):
    """What the file was when it was opened, to notice someone else changed it."""
    st = os.stat(full)
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


# ================================================================ This PC (the hub computer's own files)

SYSTEM_NAMES = {"$recycle.bin", "system volume information", "pagefile.sys", "hiberfil.sys", "swapfile.sys",
                "dumpstack.log.tmp", "$windows.~bt", "$windows.~ws", "config.msi", "recovery", "$sysreset",
                "proc", "sys", "dev", "run", "lost+found"}


_DRIVES = {"at": 0.0, "list": [], "busy": False}
_DRIVES_LOCK = threading.Lock()
DRIVES_TTL = 120  # seconds; a drive plugged in shows up within this, or at once with "Check drives again"


def _probe_drives():
    """The drive letters Windows has, without touching the drives themselves:
    GetLogicalDrives plus GetDriveTypeW. Asking each drive whether it exists
    (as before) spun up sleeping disks, woke network drives and waited on
    empty card readers every time This PC was opened."""
    out = []
    try:
        import ctypes
        k = ctypes.windll.kernel32
        mask = k.GetLogicalDrives()
    except Exception:  # noqa: BLE001
        return out
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        try:
            kind = k.GetDriveTypeW(f"{letter}:\\")
        except Exception:  # noqa: BLE001
            kind = 0
        if kind in (0, 1):  # DRIVE_UNKNOWN, DRIVE_NO_ROOT_DIR
            continue
        out.append(f"{letter}:")
    return out


def windows_drives(refresh=False):
    """This PC's drive letters, remembered for DRIVES_TTL seconds and looked
    at again in the background after that, so opening This PC never waits."""
    if os.name != "nt":
        return []
    now = time.time()
    with _DRIVES_LOCK:
        fresh = _DRIVES["at"] and now - _DRIVES["at"] < DRIVES_TTL
        if refresh or not _DRIVES["at"]:
            _DRIVES["list"], _DRIVES["at"] = _probe_drives(), now
            return list(_DRIVES["list"])
        if not fresh and not _DRIVES["busy"]:
            _DRIVES["busy"] = True

            def again():
                found = _probe_drives()
                with _DRIVES_LOCK:
                    _DRIVES["list"], _DRIVES["at"], _DRIVES["busy"] = found, time.time(), False
            threading.Thread(target=again, name="stargate-drives", daemon=True).start()
        return list(_DRIVES["list"])


def is_drive_root(path):
    """C:\\, D:\\ ... or / (and /Volumes/X on a Mac): a whole disk."""
    p = os.path.abspath(path)
    if os.name == "nt":
        return len(p) <= 3 and p[1:2] == ":"
    return p == "/" or (sys.platform == "darwin" and os.path.dirname(p) == "/Volumes")


def pc_path(rel):
    """This PC's rel path -> a real path. On Windows "C:/Users/x" -> C:\\Users\\x
    (rel "" is the list of drives); elsewhere "home/x" -> /home/x."""
    rel = (rel or "").replace("\\", "/").strip("/")
    if os.name == "nt":
        if not rel:
            return None
        drive, _, rest = rel.partition("/")
        if len(drive) != 2 or drive[1] != ":" or not drive[0].isalpha():
            raise ValueError("Bad path")
        return os.path.join(drive.upper() + "\\", *[p for p in rest.split("/") if p])
    return "/" + rel


def pc_rel(path):
    """A real path -> This PC's rel path (the inverse of pc_path)."""
    path = os.path.abspath(path)
    if os.name == "nt":
        drive, rest = os.path.splitdrive(path)
        return (drive.upper() + "/" + rest.replace("\\", "/").strip("/")).rstrip("/")
    return path.strip("/")


_PLACES = {"at": 0.0, "list": None}


def pc_places(refresh=False):
    """Shortcuts shown at the top of This PC, remembered like the drives."""
    now = time.time()
    if refresh or _PLACES["list"] is None or now - _PLACES["at"] > DRIVES_TTL or os.name == "nt":
        if refresh or _PLACES["list"] is None or now - _PLACES["at"] > DRIVES_TTL:
            _PLACES["list"], _PLACES["at"] = _pc_places(refresh), now
        elif os.name == "nt":  # the drive part can change between looks; it is cached on its own
            _PLACES["list"] = [p for p in _PLACES["list"] if p["kind"] != "drive"] + \
                [{"name": d, "rel": d, "kind": "drive"} for d in windows_drives()]
    return [dict(p) for p in _PLACES["list"]]


def _pc_places(refresh=False):
    """Shortcuts shown at the top of This PC: home and its usual folders, and
    each drive (Windows) or the whole file system."""
    home = os.path.expanduser("~")
    places = [("Home", home)]
    for n in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "Movies", "OneDrive"):
        p = os.path.join(home, n)
        if os.path.isdir(p):
            places.append((n, p))
    out = [{"name": n, "rel": pc_rel(p), "kind": "place"} for n, p in places]
    if os.name == "nt":
        out += [{"name": d, "rel": d, "kind": "drive"} for d in windows_drives(refresh)]
    else:
        out.append({"name": "Computer (/)", "rel": "", "kind": "drive"})
        if sys.platform == "darwin" and os.path.isdir("/Volumes"):
            out.append({"name": "Volumes", "rel": "Volumes", "kind": "drive"})
    return out


def pc_hidden(name):
    return name.startswith(".") or name.lower() in SYSTEM_NAMES or name.lower() in ("desktop.ini", "thumbs.db")


# ================================================================ start at sign-in

def _pythonw():
    exe = sys.executable
    if os.name == "nt":
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(w):
            return w
    return exe


# ---------------------------------------------------------------- "Send to > Stargate" in File Explorer
# One small script in the user's SendTo folder; File Explorer lists it under
# right-click > Send to. It runs `stargate.py --send` with the chosen files and
# folders, which sends them to the hub (from a linked computer) or into the
# hub's upload folder (on the hub itself). Delete the file and the entry goes.

def sendto_path():
    if os.name != "nt":
        return None
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "SendTo", "Stargate.cmd")


def sendto_available():
    return sendto_path() is not None


def sendto_on():
    p = sendto_path()
    return bool(p and os.path.exists(p))


def _python_console():
    """python.exe next to pythonw.exe, so the Send to window shows what happened."""
    exe = sys.executable
    if os.name == "nt" and os.path.basename(exe).lower() == "pythonw.exe":
        c = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(c):
            return c
    return exe


def _cmd_path(p):
    # Inside a batch file cmd.exe expands %NAME% even within quotes, so a
    # literal % in a folder name is written %%. (& and the like are safe
    # inside the quotes these paths always sit in.)
    return p.replace("%", "%%")


def sendto_script(python, app_dir):
    # The file is UTF-8 and cmd.exe reads a batch file in the console's code
    # page, so switch the console to UTF-8 first (chcp 65001) for a user or
    # install folder with letters outside ASCII, like C:\Users\Zoë.
    return ("@echo off\r\n"
            "chcp 65001 >nul\r\n"
            "rem Made by Stargate (This computer > Send to Stargate). Delete this file to remove the menu entry.\r\n"
            f'cd /d "{_cmd_path(app_dir)}"\r\n'
            f'"{_cmd_path(python)}" "{_cmd_path(os.path.join(app_dir, "stargate.py"))}" --send %*\r\n'
            "if errorlevel 1 (pause) else (timeout /t 4 >nul)\r\n")


def set_sendto(on):
    p = sendto_path()
    if p is None:
        raise ValueError("Send to is a File Explorer menu, so it's only on Windows. Use: python stargate.py --send FILE")
    if not on:
        if os.path.exists(p):
            os.remove(p)
        return
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(sendto_script(_python_console(), APP_DIR))


def autostart_path(name="Stargate"):
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs",
                            "Startup", f"{name}.vbs")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/LaunchAgents/local.stargate." + ("app" if name == "Stargate" else "connect") + ".plist")
    return os.path.expanduser("~/.config/autostart/" + ("stargate" if name == "Stargate" else "stargate-connect") + ".desktop")


def autostart_on():
    return os.path.exists(autostart_path()) or os.path.exists(autostart_path("Stargate Connect"))


def set_autostart(on):
    """Start Stargate in the background when you sign in to this computer
    (no window, no browser tab: open it from the bookmark when you want it)."""
    old = autostart_path("Stargate Connect")
    if os.path.exists(old):
        os.remove(old)
    path = autostart_path()
    if not on:
        if os.path.exists(path):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    script = os.path.join(APP_DIR, "stargate_app.py")
    if os.name == "nt":
        q = lambda s: s.replace('"', '""')  # noqa: E731
        body = ('Set sh = CreateObject("WScript.Shell")\r\n'
                f'sh.CurrentDirectory = "{q(APP_DIR)}"\r\n'
                f'sh.Run """{q(_pythonw())}"" ""{q(script)}"" --background", 0, False\r\n')
    elif sys.platform == "darwin":
        from xml.sax.saxutils import escape
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>local.stargate.app</string>
  <key>ProgramArguments</key><array><string>{escape(sys.executable)}</string><string>{escape(script)}</string><string>--background</string></array>
  <key>WorkingDirectory</key><string>{escape(APP_DIR)}</string>
  <key>RunAtLoad</key><true/>
</dict></plist>
"""
    else:
        body = (f"[Desktop Entry]\nType=Application\nName=Stargate\n"
                f'Exec="{sys.executable}" "{script}" --background\nPath={APP_DIR}\nX-GNOME-Autostart-enabled=true\n')
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)


# ================================================================ this computer's clipboard, without a window

def _run(cmd, data=None, timeout=3):
    flags = 0x08000000 if os.name == "nt" else 0  # no console window
    return stargate_proc.run(cmd, input=data, capture_output=True, timeout=timeout, creationflags=flags)


def clipboard_read():
    """The text on this computer's clipboard, or None (empty, not text, or
    no way to read it here)."""
    try:
        if os.name == "nt":
            return _win_clip_read()
        if sys.platform == "darwin":
            r = _run(["pbpaste"])
            return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
        for cmd in (["wl-paste", "-n", "-t", "text"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "-b", "-o"]):
            if shutil.which(cmd[0]):
                r = _run(cmd)
                return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def clipboard_write(text):
    try:
        if os.name == "nt":
            return _win_clip_write(text)
        data = str(text).encode("utf-8")
        if sys.platform == "darwin":
            return _run(["pbcopy"], data).returncode == 0
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-b", "-i"]):
            if shutil.which(cmd[0]):
                return _run(cmd, data).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def clipboard_available():
    if os.name == "nt" or sys.platform == "darwin":
        return True
    return any(shutil.which(c) for c in ("wl-paste", "xclip", "xsel"))


def _win_clip_read():
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    CF_UNICODETEXT = 13
    for _ in range(5):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def _win_clip_write(text):
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    data = str(text).encode("utf-16-le") + b"\x00\x00"
    for _ in range(5):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        return bool(user32.SetClipboardData(13, h))
    finally:
        user32.CloseClipboard()


class ClipboardSync:
    """Sync this computer's clipboard with the shared clipboard, from the
    background service (the old desktop window did this with Tk). call(op,
    body) talks to the hub; is_private(text) is the password guess."""

    def __init__(self, call, is_private, max_text):
        self.call, self.is_private, self.max_text = call, is_private, max_text
        self.stop_ev = threading.Event()
        self.last = clipboard_read()  # what's already there isn't sent
        self.got = set()

    def start(self):
        threading.Thread(target=self._pull, name="stargate-clip-pull", daemon=True).start()
        threading.Thread(target=self._watch, name="stargate-clip-watch", daemon=True).start()
        return self

    def stop(self):
        self.stop_ev.set()

    def _pull(self):
        latest, me, first, cleared = 0, None, True, None
        while not self.stop_ev.is_set():
            try:
                r = self.call("get", {"after": latest, "wait": 0 if first else 25})
                me = r.get("me")
                if cleared is not None and r.get("cleared", 0) != cleared:
                    if clipboard_read() in self.got:  # Clear all: drop what came from it here too
                        self.last = ""
                        clipboard_write("")
                    self.got.clear()
                cleared = r.get("cleared", 0)
                if not first:
                    for it in r.get("items") or []:
                        if it.get("kind") == "text" and it.get("from_id") != me:
                            self.got.add(it["text"])
                            self.last = it["text"]
                            clipboard_write(it["text"])
                latest, first = r.get("latest", latest), False
            except Exception:
                self.stop_ev.wait(5)

    def _watch(self):
        while not self.stop_ev.wait(1):
            text = clipboard_read()
            if text and text != self.last:
                self.last = text
                if not self.is_private(text) and len(text.encode("utf-8")) <= self.max_text:
                    try:
                        self.call("put", {"text": text})
                    except Exception:
                        pass
