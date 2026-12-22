"""External drives (SSDs, USB sticks, SD cards) for Stargate.

Finds the drives plugged into this computer and says which is which by the
drive itself (its volume serial number or filesystem UUID), not by its drive
letter or mount path, so the same SSD is the same drive whether Windows calls
it E: or F:. Nothing here shares anything: the hub decides which drives are
shared (only ones you approved) and how (read only unless you chose
read-write). Only the standard library and tools that come with the OS.

  list_volumes()   the drives plugged in now, as dicts:
                   {id, label, fs, path, total, free, removable}
  eject(vol)       ask the OS to make it safe to unplug
  Monitor          checks every few seconds and calls back on plug and unplug
  too_big(fs, n)   a file that this drive's filesystem can't hold (FAT32: 4 GB)

For tests and demos, STARGATE_FAKE_VOLUMES=<folder> makes every subfolder of
<folder> that holds a .stargate-volume.json ({"id", "label", "fs"}) count as a
plugged-in drive. Removing or renaming that file "unplugs" it.
"""
import json
import os
import re
import shutil
import subprocess
import stargate_proc  # every child program starts without a console window
import sys
import threading
import time

FAKE_ENV = "STARGATE_FAKE_VOLUMES"
FAKE_FILE = ".stargate-volume.json"
FAT32_MAX = (4 << 30) - 1
FAT_NAMES = {"fat", "fat32", "vfat", "msdos", "fat16", "fat12"}
NO_PERMISSIONS = FAT_NAMES | {"exfat"}


def clean_id(raw):
    raw = re.sub(r"[^0-9A-Za-z-]", "", str(raw or ""))[:40]
    return f"vol-{raw.lower()}" if raw else ""


def too_big(fs, size):
    """An error message if a file of `size` bytes can't go on a drive with
    this filesystem, else None."""
    if str(fs or "").lower() in FAT_NAMES and size > FAT32_MAX:
        return ("This drive is formatted FAT32, which can't hold files over 4 GB. "
                "Reformat it as exFAT or NTFS to copy files this big.")
    return None


def fs_note(fs):
    f = str(fs or "").lower()
    if f in FAT_NAMES:
        return "FAT32: files up to 4 GB, no file permissions"
    if f == "exfat":
        return "exFAT: no file permissions are kept"
    return ""


def _usage(path):
    try:
        u = shutil.disk_usage(path)
        return u.total, u.free
    except OSError:
        return 0, 0


# ----------------------------------------------------------------- per system

def _fake(root):
    out = []
    try:
        entries = sorted(os.scandir(root), key=lambda e: e.name)
    except OSError:
        return out
    for e in entries:
        meta = os.path.join(e.path, FAKE_FILE)
        if not e.is_dir() or not os.path.isfile(meta):
            continue
        try:
            with open(meta, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        total, free = _usage(e.path)
        if m.get("total"):
            total = int(m["total"])
            free = min(free, int(m.get("free") or free))
        out.append({"id": clean_id(m.get("id") or e.name), "label": str(m.get("label") or e.name)[:60],
                    "fs": str(m.get("fs") or "exfat"), "path": e.path, "total": total, "free": free,
                    "removable": True})
    return out


def _windows():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    k32.SetErrorMode(1)  # SEM_FAILCRITICALERRORS: an empty card reader mustn't pop up a dialog
    system = (os.environ.get("SystemDrive") or "C:").upper().rstrip("\\")
    mask = k32.GetLogicalDrives()
    out = []
    for i in range(26):
        if not mask & (1 << i):
            continue
        letter = f"{chr(65 + i)}:"
        root = letter + "\\"
        kind = k32.GetDriveTypeW(root)
        if kind not in (2, 3) or letter == system:  # 2 removable (sticks, SD), 3 fixed (USB SSDs show as fixed)
            continue
        label, fsname = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        serial, maxlen, flags = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        if not k32.GetVolumeInformationW(root, label, 261, ctypes.byref(serial), ctypes.byref(maxlen),
                                         ctypes.byref(flags), fsname, 261):
            continue  # a card reader with no card in it
        total, free = _usage(root)
        out.append({"id": clean_id(f"{serial.value:08X}"), "label": label.value or f"Drive {letter}",
                    "fs": fsname.value.lower(), "path": root, "total": total, "free": free,
                    "removable": kind == 2, "letter": letter})
    return out


_MAC_IDS = {}


def _mac():
    out = []
    try:
        names = os.listdir("/Volumes")
    except OSError:
        return out
    root_dev = os.stat("/").st_dev
    for n in names:
        p = os.path.join("/Volumes", n)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if os.path.islink(p) or st.st_dev == root_dev or not os.path.isdir(p):
            continue  # "Macintosh HD" is a link back to /
        key = (p, st.st_dev)
        if key not in _MAC_IDS:
            uuid, fs = "", ""
            try:
                import plistlib
                r = stargate_proc.run(["diskutil", "info", "-plist", p], capture_output=True, timeout=10)
                info = plistlib.loads(r.stdout) if r.returncode == 0 else {}
                uuid = info.get("VolumeUUID") or info.get("DiskUUID") or ""
                fs = (info.get("FilesystemType") or info.get("FilesystemName") or "").lower()
                internal = info.get("Internal") and not info.get("RemovableMedia") and not info.get("Ejectable")
                if internal:
                    uuid = ""  # an internal disk's second volume: not an external drive
                    fs = "internal"
            except (OSError, ValueError, subprocess.SubprocessError):
                uuid = f"{st.st_dev:x}"
            _MAC_IDS[key] = (uuid, fs)
        uuid, fs = _MAC_IDS[key]
        if not uuid:
            continue
        total, free = _usage(p)
        out.append({"id": clean_id(uuid), "label": n, "fs": fs or "unknown", "path": p,
                    "total": total, "free": free, "removable": True})
    return out


def _unescape(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def _linux_ids(folder):
    out = {}
    try:
        for n in os.listdir(folder):
            out[os.path.realpath(os.path.join(folder, n))] = _unescape(n.replace("\\x20", " "))
    except OSError:
        pass
    return out


def _linux():
    out = []
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    uuids, labels = _linux_ids("/dev/disk/by-uuid"), _linux_ids("/dev/disk/by-label")
    for line in lines:
        left, _, right = line.partition(" - ")
        parts, rparts = left.split(), right.split()
        if len(parts) < 5 or len(rparts) < 2:
            continue
        mnt = _unescape(parts[4])
        if not (mnt.startswith("/media/") or mnt.startswith("/run/media/") or mnt.startswith("/mnt/")):
            continue
        fs, dev = rparts[0], rparts[1]
        real = os.path.realpath(dev) if dev.startswith("/dev/") else dev
        uid = uuids.get(real) or ""
        if not uid:
            continue  # not a disk partition (a bind mount, a network share...)
        total, free = _usage(mnt)
        out.append({"id": clean_id(uid), "label": labels.get(real) or os.path.basename(mnt), "fs": fs,
                    "path": mnt, "total": total, "free": free, "removable": True, "device": real})
    return out


def list_volumes():
    fake = os.environ.get(FAKE_ENV)
    if fake:
        return _fake(fake)
    try:
        if sys.platform == "win32":
            return _windows()
        if sys.platform == "darwin":
            return _mac()
        return _linux()
    except Exception as e:  # never take the app down over drive detection
        print(f"  ! Couldn't list drives: {e}")
        return []


def eject(vol):
    """Ask the OS to make the drive safe to unplug. Returns (ok, message).
    Running copies to or from it must be finished or paused first."""
    path = vol.get("path") or ""
    if os.environ.get(FAKE_ENV):
        try:
            os.replace(os.path.join(path, FAKE_FILE), os.path.join(path, FAKE_FILE + ".ejected"))
            return True, "Safe to unplug"
        except OSError as e:
            return False, str(e)
    try:
        if sys.platform == "win32":
            letter = vol.get("letter") or path[:2]
            ps = ("$d=(New-Object -ComObject Shell.Application).Namespace(17).ParseName('%s');"
                  "if($d){$d.InvokeVerb('Eject')}" % letter.replace("'", ""))
            stargate_proc.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, timeout=30, creationflags=0x08000000)
            time.sleep(2)
            gone = not os.path.exists(letter + "\\")
            return gone, "Safe to unplug" if gone else ("Windows didn't eject it. Close any window showing "
                                                        "this drive and try again, or use Safely Remove Hardware.")
        if sys.platform == "darwin":
            r = stargate_proc.run(["diskutil", "eject", path], capture_output=True, text=True, timeout=60)
            return r.returncode == 0, "Safe to unplug" if r.returncode == 0 else (r.stderr or r.stdout).strip()
        dev = vol.get("device")
        if dev and shutil.which("udisksctl"):
            r = stargate_proc.run(["udisksctl", "unmount", "-b", dev], capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                stargate_proc.run(["udisksctl", "power-off", "-b", dev], capture_output=True, timeout=60)
                return True, "Safe to unplug"
            return False, (r.stderr or r.stdout).strip()
        r = stargate_proc.run(["umount", path], capture_output=True, text=True, timeout=60)
        return r.returncode == 0, "Safe to unplug" if r.returncode == 0 else (r.stderr or r.stdout).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


class Monitor:
    """Looks for drives every `every` seconds. on_change(plugged, unplugged)
    gets the volumes that appeared and the ones that went away."""

    def __init__(self, on_change=None, every=5, lister=list_volumes):
        self.on_change, self.every, self.lister = on_change, every, lister
        self.lock = threading.Lock()
        self.now = {}
        self.stop = threading.Event()

    def volumes(self):
        with self.lock:
            return [dict(v) for v in self.now.values()]

    def get(self, vid):
        with self.lock:
            v = self.now.get(vid)
            return dict(v) if v else None

    def check(self):
        vols = {v["id"]: v for v in self.lister() if v.get("id")}
        with self.lock:
            plugged = [v for k, v in vols.items() if k not in self.now or self.now[k]["path"] != v["path"]]
            unplugged = [v for k, v in self.now.items() if k not in vols]
            self.now = vols
        if (plugged or unplugged) and self.on_change:
            try:
                self.on_change(plugged, unplugged)
            except Exception as e:
                print(f"  ! Drive change: {e}")
        return plugged, unplugged

    def start(self):
        def loop():
            while not self.stop.is_set():
                self.check()
                self.stop.wait(self.every)
        threading.Thread(target=loop, name="stargate-drives", daemon=True).start()
        return self
