"""Updates for the hub app, by hand only.

Nothing checks for updates by itself. On This computer the owner presses
"Check for updates" against a place they chose: a folder (a USB stick, a
synced folder) or an https:// address of a release .zip. Only then is
anything read or fetched, and only that place (a URL: the .zip and its .sig,
nothing else, no details about this hub sent with it).

A release is used only if its signature checks out with the release key of
the copy ALREADY INSTALLED (deploy/vm-outbound/release-key.pub, the same
Ed25519 machinery as the VM's update.sh), so a download can't vouch for
itself. If anything is wrong, it stops and says why; nothing is replaced.

Installing replaces program files only. config.json, .secrets (keys, state),
.cache and .updates are never written (a release that tries is refused).
The files it replaces, and the list of files it adds, are kept in
.updates/previous, so "Roll back" puts the previous version back in one go.
"""
import importlib.util
import json
import os
import re
import shutil
import ssl
import time
import urllib.parse
import urllib.request
import zipfile

MAX_DOWNLOAD = 300 << 20
PROTECTED_TOP = {"config.json", ".secrets", ".cache", ".updates", ".git"}


class UpdateError(Exception):
    """Stop: say this to the owner, change nothing."""


def parse_version(v):
    """"17.2" -> (17, 2); anything else sorts lowest."""
    if not isinstance(v, str) or not re.fullmatch(r"\d+(\.\d+){0,3}", v.strip()):
        return (-1,)
    return tuple(int(x) for x in v.strip().split("."))


def _verifier(app_dir):
    path = os.path.join(app_dir, "tools", "verify_release.py")
    spec = importlib.util.spec_from_file_location("stargate_verify_release", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verify(app_dir, zip_path):
    """The signed manifest, or UpdateError saying why not. Always the
    installed copy's own key."""
    key = os.path.join(app_dir, "deploy", "vm-outbound", "release-key.pub")
    if not os.path.exists(zip_path + ".sig"):
        raise UpdateError("There's no signature file (.sig) next to the release, so it can't be trusted.")
    try:
        m = _verifier(app_dir).verify(zip_path, key)
    except ValueError as e:
        raise UpdateError(f"The release failed the signature check: {e}. Nothing was changed.") from None
    except OSError as e:
        raise UpdateError(f"Couldn't read the release ({e.strerror or e}).") from None
    if parse_version(m.get("version")) == (-1,):
        raise UpdateError("The signed release doesn't say which version it is.")
    return m


def _candidates(folder):
    try:
        names = os.listdir(folder)
    except OSError as e:
        raise UpdateError(f"Couldn't open that folder ({e.strerror or e}).") from None
    out = []
    for n in names:
        p = os.path.join(folder, n)
        if n.lower().endswith(".zip") and os.path.isfile(p) and os.path.isfile(p + ".sig"):
            try:
                with open(p + ".sig", encoding="utf-8") as f:
                    v = json.load(f).get("manifest", {}).get("version")
            except (OSError, ValueError, AttributeError):
                v = None
            out.append((parse_version(v), p))
    return sorted(out, reverse=True)


def _fetch(url, dst, limit):
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "Stargate-update"})
    with urllib.request.urlopen(req, timeout=60, context=ctx) as r:  # noqa: S310 - https only, checked by the caller
        n = int(r.headers.get("Content-Length") or 0)
        if n > limit:
            raise UpdateError("That download is far bigger than a Stargate release, so it wasn't fetched.")
        got = 0
        with open(dst, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > limit:
                    raise UpdateError("That download is far bigger than a Stargate release, so it was stopped.")
                f.write(chunk)


def check(source, app_dir, data_dir, current):
    """Look at the owner's chosen place now. Returns {"version", "newer",
    "file", "size", "path"} for the newest signed release there; raises
    UpdateError if there's none or its signature is bad."""
    source = (source or "").strip()
    if not source:
        raise UpdateError("Choose where to look first: a folder, or an https:// address of a release .zip.")
    if re.match(r"^[a-z][a-z0-9+.-]*://", source, re.I):
        u = urllib.parse.urlparse(source)
        if u.scheme != "https" or not u.hostname:
            raise UpdateError("Use an https:// address, so nobody on the way can change the download.")
        if not u.path.lower().endswith(".zip") or u.username or u.password:
            raise UpdateError("The address should point at the release .zip itself (its .sig is fetched next to it).")
        dl = os.path.join(data_dir, ".updates", "download")
        shutil.rmtree(dl, ignore_errors=True)
        os.makedirs(dl, exist_ok=True)
        path = os.path.join(dl, os.path.basename(u.path))
        try:
            _fetch(source, path, MAX_DOWNLOAD)
            _fetch(source + ".sig", path + ".sig", 64 << 10)
        except UpdateError:
            shutil.rmtree(dl, ignore_errors=True)
            raise
        except (OSError, ValueError) as e:
            shutil.rmtree(dl, ignore_errors=True)
            raise UpdateError(f"Couldn't download it ({getattr(e, 'reason', None) or e}).") from None
        cands = [(None, path)]
    else:
        folder = os.path.abspath(os.path.expanduser(source))
        if os.path.isfile(folder) and folder.lower().endswith(".zip"):
            cands = [(None, folder)]
        else:
            cands = _candidates(folder)
            if not cands:
                raise UpdateError("No signed Stargate release (a .zip with its .sig) in that folder.")
    path = cands[0][1]
    m = verify(app_dir, path)
    return {"version": m["version"], "newer": parse_version(m["version"]) > parse_version(current),
            "file": m["file"], "size": m["size"], "path": path, "current": current}


def _safe_members(z):
    out = []
    for info in z.infolist():
        n = info.filename
        if n.endswith("/"):
            continue
        parts = n.split("/")
        if n.startswith("/") or "\\" in n or ".." in parts or ":" in n or parts[0] != "stargate" or len(parts) < 2:
            raise UpdateError("The release holds a file outside its own folder, so it was refused.")
        rel = "/".join(parts[1:])
        if parts[1] in PROTECTED_TOP or (len(parts) == 2 and parts[1].endswith(".sgb")):
            raise UpdateError("The release tries to replace settings or keys, so it was refused.")
        out.append((info, rel))
    if not any(rel == "stargate.py" for _i, rel in out):
        raise UpdateError("That .zip isn't a Stargate release (no stargate.py in it).")
    return out


def _same_packages(z, app_dir):
    """An update can't install Python packages (that's the launcher's job,
    with their pinned hashes), so a release that needs different ones is
    refused here, with what to do instead."""
    try:
        new = z.read("stargate/requirements.txt")
    except KeyError:
        return
    try:
        with open(os.path.join(app_dir, "requirements.txt"), "rb") as f:
            cur = f.read()
    except OSError:
        cur = b""
    if new.replace(b"\r\n", b"\n") != cur.replace(b"\r\n", b"\n"):
        raise UpdateError("This release needs different helper packages, which an update from here can't install. "
                          "Unzip it into a new folder and start it with start-windows.bat instead (your settings "
                          "can come across with a backup and restore).")


def previous_info(data_dir):
    try:
        with open(os.path.join(data_dir, ".updates", "previous", "info.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def apply(zip_path, app_dir, data_dir, current):
    """Install a checked release over this copy. Returns the new version."""
    m = verify(app_dir, zip_path)  # again, right before use: the file may have changed since the check
    if parse_version(m["version"]) <= parse_version(current):
        raise UpdateError(f"That release ({m['version']}) isn't newer than this one ({current}).")
    upd = os.path.join(data_dir, ".updates")
    stage, prev_new = os.path.join(upd, "staging"), os.path.join(upd, "previous.new")
    for d in (stage, prev_new):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(stage)
    os.makedirs(os.path.join(prev_new, "files"))
    try:
        with zipfile.ZipFile(zip_path) as z:
            members = _safe_members(z)
            _same_packages(z, app_dir)
            for info, rel in members:
                dst = os.path.join(stage, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(info) as s, open(dst, "wb") as d:
                    shutil.copyfileobj(s, d)
        # What this copy has now, for rolling back.
        added, replaced = [], []
        for _info, rel in members:
            cur = os.path.join(app_dir, *rel.split("/"))
            if os.path.isfile(cur):
                keep = os.path.join(prev_new, "files", *rel.split("/"))
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copy2(cur, keep)
                replaced.append(rel)
            else:
                added.append(rel)
        with open(os.path.join(prev_new, "info.json"), "w", encoding="utf-8") as f:
            json.dump({"version": current, "to": m["version"], "added": added, "replaced": replaced,
                       "at": int(time.time())}, f)
    except (OSError, zipfile.BadZipFile) as e:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(prev_new, ignore_errors=True)
        raise UpdateError(f"Couldn't prepare the update ({getattr(e, 'strerror', None) or e}). Nothing was changed.") from None
    except UpdateError:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(prev_new, ignore_errors=True)
        raise
    # Only one previous version is kept.
    prev = os.path.join(upd, "previous")
    shutil.rmtree(prev, ignore_errors=True)
    os.replace(prev_new, prev)
    done = []
    try:
        for _info, rel in members:
            src = os.path.join(stage, *rel.split("/"))
            dst = os.path.join(app_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".sgupd"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            done.append(rel)
    except OSError as e:
        _put_back(app_dir, prev, done)
        raise UpdateError(f"Couldn't replace the program files ({e.strerror or e}). The previous version was put back.") from None
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return m["version"]


def _put_back(app_dir, prev, only=None):
    with open(os.path.join(prev, "info.json"), encoding="utf-8") as f:
        info = json.load(f)
    for rel in info["replaced"]:
        if only is not None and rel not in only:
            continue
        src = os.path.join(prev, "files", *rel.split("/"))
        dst = os.path.join(app_dir, *rel.split("/"))
        tmp = dst + ".sgupd"
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    for rel in info["added"]:
        if only is not None and rel not in only:
            continue
        try:
            os.remove(os.path.join(app_dir, *rel.split("/")))
        except OSError:
            pass
    return info


def rollback(app_dir, data_dir):
    """Put the previous version back. Returns its version."""
    prev = os.path.join(data_dir, ".updates", "previous")
    if not os.path.exists(os.path.join(prev, "info.json")):
        raise UpdateError("There's no previous version to go back to.")
    try:
        info = _put_back(app_dir, prev)
    except (OSError, ValueError, KeyError) as e:
        raise UpdateError(f"Couldn't put the previous version back ({e}).") from None
    shutil.rmtree(prev, ignore_errors=True)
    return info["version"]
