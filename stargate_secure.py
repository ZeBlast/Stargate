"""Keeping .secrets private on disk.

.secrets holds the hub's certificate-authority key, the PIN hash, device and
link token hashes, and the search index. On macOS and Linux the folder is
made 0700 and its files 0600. On Windows the same is done with an access
control list: inheritance from the parent folder is removed and only the
signed-in Windows account gets access, using icacls (built into Windows).
The result is read back (as SDDL, for the folder and every file in it) and
checked, and Stargate then checks it can still read and write there itself,
so a failure is reported (and the owner's own access restored) rather than
assumed.
"""
import os
import re
import subprocess
import stargate_proc  # every child program starts without a console window
import tempfile

CREATE_NO_WINDOW = 0x08000000


def _run(cmd, run=stargate_proc.run):
    kw = {"capture_output": True, "text": True, "timeout": 30}
    if os.name == "nt":
        kw["creationflags"] = CREATE_NO_WINDOW
    return run(cmd, **kw)


def current_user_sid(run=stargate_proc.run):
    """The signed-in Windows account's SID, e.g. S-1-5-21-...-1001."""
    r = _run(["whoami", "/user", "/fo", "csv", "/nh"], run)
    m = re.search(r'"(S-1-[0-9-]+)"', r.stdout or "")
    if not m:
        raise OSError("couldn't read the Windows account's SID")
    return m.group(1)


def parse_sddl_dacl(sddl):
    """(protected, [ace sids]) from an SDDL string's DACL (allow entries)."""
    protected, allow, _deny = parse_sddl_aces(sddl)
    return protected, allow


def parse_sddl_aces(sddl):
    """(protected, [allow sids], [deny sids]) from an SDDL string's DACL."""
    m = re.search(r"D:([A-Z]*)((?:\([^)]*\))*)", sddl or "")
    if not m:
        return False, [], []
    flags, aces = m.group(1), m.group(2)
    allow, deny = [], []
    for ace in re.findall(r"\(([^)]*)\)", aces):
        parts = ace.split(";")
        if len(parts) >= 6 and parts[0] in ("A", "OA"):
            allow.append(parts[5])
        elif len(parts) >= 6 and parts[0] in ("D", "OD"):
            deny.append(parts[5])
    return "P" in flags, allow, deny


def read_dacls(path, run=stargate_proc.run):
    """[(name, sddl)] for the folder and everything in it, from icacls /save /T.
    The first entry is the folder itself."""
    fd, tmp = tempfile.mkstemp(suffix=".acl")
    os.close(fd)
    try:
        r = _run(["icacls", path, "/save", tmp, "/T", "/C", "/Q"], run)
        if r.returncode != 0:
            raise OSError((r.stderr or r.stdout or "icacls failed").strip())
        with open(tmp, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-16", errors="ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in raw[:8] \
            else raw.decode("utf-8", errors="ignore")
        out, name = [], None
        for line in text.splitlines():
            line = line.strip().lstrip("\ufeff")
            if not line:
                continue
            if re.match(r"^(O:|G:|D:|S:)", line):
                out.append((name or path, line))
                name = None
            else:
                name = line
        return out
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def read_dacl(path, run=stargate_proc.run):
    """The folder's own ACL as SDDL."""
    entries = read_dacls(path, run)
    return entries[0][1] if entries else ""


def canonical(trustee, sid):
    """An ACE's trustee as a SID. icacls writes well-known accounts as SDDL
    short names, and two of them are local accounts of this computer: LA, its
    built-in Administrator (RID 500), and LG, its Guest (RID 501). Either can
    be the signed-in account itself (a PC, or a CI runner, set up to run as
    the built-in Administrator), so they're worked out from the account's own
    machine SID rather than taken as somebody else."""
    if trustee in ("LA", "LG") and sid.startswith("S-1-5-21-"):
        return sid.rsplit("-", 1)[0] + ("-500" if trustee == "LA" else "-501")
    return trustee


def check_acls(entries, sid):
    """Problems with the saved ACLs: the folder must not inherit, and on the
    folder and every file in it the signed-in account must have access and
    nobody else may. Returns a list of messages (empty when all is right)."""
    problems = []
    for i, (name, sddl) in enumerate(entries):
        protected, allow, deny = parse_sddl_aces(sddl)
        allow, deny = [canonical(x, sid) for x in allow], [canonical(x, sid) for x in deny]
        what = "the folder" if i == 0 else os.path.basename(name.replace("\\", "/")) or name
        if i == 0 and not protected:
            problems.append("the folder still inherits permissions from its parent")
        if sid not in allow:
            problems.append(f"your own account has no access to {what}")
        if sid in deny:
            problems.append(f"your own account is blocked from {what}")
        others = sorted({x for x in allow if x != sid})
        if others:
            problems.append(f"other accounts still have access to {what}: " + ", ".join(others))
    return problems


def probe_access(path):
    """Can this process (running as the signed-in account) still use the
    folder? Writes, reads back and removes a small file, and opens every file
    already there. Returns None, or what couldn't be opened."""
    test = os.path.join(path, f".access-check-{os.getpid()}")
    try:
        with open(test, "w", encoding="utf-8") as f:
            f.write("ok")
        with open(test, encoding="utf-8") as f:
            if f.read() != "ok":
                return "a test file read back wrong"
    except OSError as e:
        return f"can't write in the folder ({e.strerror or e})"
    finally:
        try:
            os.remove(test)
        except OSError:
            pass
    for root, dirs, files in os.walk(path):
        for n in files:
            p = os.path.join(root, n)
            try:
                with open(p, "rb"):
                    pass
            except PermissionError as e:
                return f"can't open {os.path.relpath(p, path)} ({e.strerror or e})"
            except OSError:
                pass  # in use or just removed: not an access problem
    return None


# SDDL short names icacls can put in a saved ACL, as SIDs it accepts back.
SDDL_ALIASES = {"SY": "S-1-5-18", "BA": "S-1-5-32-544", "BU": "S-1-5-32-545", "BG": "S-1-5-32-546",
                "AU": "S-1-5-11", "WD": "S-1-1-0", "CO": "S-1-3-0", "CG": "S-1-3-1", "OW": "S-1-3-4",
                "IU": "S-1-5-4", "NU": "S-1-5-2", "AN": "S-1-5-7", "PU": "S-1-5-32-547", "LS": "S-1-5-19",
                "NS": "S-1-5-20", "AC": "S-1-15-2-1", "RC": "S-1-5-12", "WR": "S-1-5-33"}


def _sid_arg(sid):
    return "*" + SDDL_ALIASES.get(sid, sid)


def _lock_steps(path, sid, run):
    """The folder: no inheritance, full control for the signed-in account,
    every other account's entry removed. Everything inside: reset so it takes
    its access only from the folder (`/reset`). Granting on each file with
    folder-style inheritance flags left files on a Windows PC with no entries
    at all (2026-11-30), so files are never granted directly."""
    r = _run(["icacls", path, "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F", "/C", "/Q"], run)
    if r.returncode != 0:
        return (r.stderr or r.stdout or "icacls failed").strip()
    _protected, allow, deny = parse_sddl_aces(read_dacl(path, run))
    for other in sorted({canonical(x, sid) for x in allow + deny} - {sid}):
        _run(["icacls", path, "/remove", _sid_arg(other), "/C", "/Q"], run)
    _run(["icacls", path, "/remove:d", f"*{sid}", "/C", "/Q"], run)
    # Fails harmlessly ("file not found") when the folder is empty.
    _run(["icacls", os.path.join(path, "*"), "/reset", "/T", "/C", "/Q"], run)
    return None


def windows_lock(path, run=stargate_proc.run, probe=probe_access):
    """Only the current Windows account may open `path` (and what's in it).
    Returns None when that's verified, or a message saying what's wrong.

    After locking, it checks the ACL of the folder AND of every file in it,
    then checks that this process can still read and write there. If the
    signed-in account itself was shut out of anything, it runs the lock again
    and checks again, so a failure is always reported: the lock must never
    leave the owner unable to open their own files without saying so."""
    try:
        sid = current_user_sid(run)
        err = _lock_steps(path, sid, run)
        if err:
            return err
        problems = check_acls(read_dacls(path, run), sid)
        blocked = probe(path)
        if blocked or any("your own account" in p for p in problems):
            _lock_steps(path, sid, run)
            problems = check_acls(read_dacls(path, run), sid)
            blocked = probe(path)
        if blocked:
            problems.insert(0, f"Stargate {blocked}")
        return "; ".join(problems) or None
    except (OSError, subprocess.SubprocessError) as e:
        return str(e) or type(e).__name__


def posix_lock(path):
    try:
        os.chmod(path, 0o700)
        for name in os.listdir(path):
            p = os.path.join(path, name)
            if os.path.isfile(p) and not os.path.islink(p):
                os.chmod(p, 0o600)
        mode = os.stat(path).st_mode & 0o777
        return None if mode & 0o077 == 0 else f"permissions are {oct(mode)}"
    except OSError as e:
        return str(e)


def lock_secrets(path):
    """Make .secrets private to this account. Returns None or a warning."""
    if os.name == "nt":
        return windows_lock(path)
    return posix_lock(path)
