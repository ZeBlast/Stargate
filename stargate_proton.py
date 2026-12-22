"""Share a file or folder beyond your home network through Proton Drive.

Off until you turn it on (Menu > Stars > Proton Drive). Only the hub runs it:
phones and laptops never talk to Proton.

Stargate drives Proton's own official command-line tool, "proton-drive"
(https://proton.me/download/drive/cli, MIT source at
github.com/ProtonDriveApps/sdk, folder cli/). Stargate doesn't talk to Proton
itself and doesn't use any unofficial API: everything below is a command that
tool offers.

Sharing a file or folder:
  1. proton-drive filesystem create-folder   a new folder for this share, inside
                                             "Stargate shares" in My files
  2. proton-drive filesystem upload          the file or folder, encrypted on the
                                             hub before it leaves (Proton is end
                                             to end encrypted, names included)
  3. proton-drive sharing set-url            a public link, viewer only, with
                                             your optional password and end date
When the link's end date passes, Stargate moves the copy to Proton's trash
(if you left that ticked), so nothing lingers in your Drive.

What reaches Proton: the sign-in, the encrypted files you choose to share,
their encrypted names, and the link settings. Proton's tool also uploads small
encrypted previews of photos (as Proton's own apps do) and, if your Proton
account allows it under Settings > Privacy, anonymous crash reports and usage
counts. Nothing else from your computers: no other names, no search words.

Sign-in: "proton-drive auth login" shows a Proton sign-in page in a browser
(on the hub, or on your phone from the link Stargate shows). Proton's tool
keeps the session in Windows Credential Manager, encrypted for the hub's
Windows user account. Stargate never sees your Proton password or session.
Its cache lives in .secrets/proton/ on the hub.

A link password you type is passed to Proton's tool on its command line, so
other programs running as the same Windows user on the hub could see it while
it runs (a second or two). It isn't saved anywhere by Stargate.
"""
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import stargate_proc  # every child program starts without a console window
import sys
import threading
import time

NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # no console window flashing up on Windows
BASE = "Stargate shares"         # folder in My files that holds every share
ROOT = "/my-files"
CHECK_EVERY = 300                # seconds a "still signed in?" answer is reused
SIGNIN_TTL = 600                 # a sign-in waits this long for you to finish in the browser
SWEEP_EVERY = 600                # seconds between looks for links that have ended
MAX_SHARES = 200
MAX_PASSWORD = 50                # Proton's limit for a link's custom password
DOWNLOAD_URL = "https://proton.me/download/drive/cli"


class ProtonError(Exception):
    """Something the person can act on, in words for them."""


def find_cli(app_dir):
    exe = "proton-drive.exe" if os.name == "nt" else "proton-drive"
    for p in (os.path.join(app_dir, "tools", exe), os.path.join(app_dir, exe)):
        if os.path.isfile(p):
            return p
    local = os.environ.get("LOCALAPPDATA")
    if local:
        for p in (os.path.join(local, "Programs", "proton-drive", exe), os.path.join(local, "proton-drive", exe)):
            if os.path.isfile(p):
                return p
    return shutil.which("proton-drive")


def hidden(name):
    n = name.lower()
    return name.startswith(".") or n in ("desktop.ini", "thumbs.db") or n.endswith(".part")


def survey(path):
    """Size, file count and hidden-file count of what's about to be shared."""
    if os.path.isfile(path):
        return {"kind": "file", "size": os.path.getsize(path), "files": 1, "hidden": 0}
    size = files = hid = 0
    for top, dirs, names in os.walk(path):
        hid += sum(1 for d in dirs if hidden(d))
        for n in names:
            files += 1
            hid += hidden(n)
            try:
                size += os.path.getsize(os.path.join(top, n))
            except OSError:
                pass
    return {"kind": "folder", "size": size, "files": files, "hidden": hid}


def clean_name(name):
    """A name Proton (and the CLI's path parser) is happy with."""
    name = re.sub(r"[\x00-\x1f/\\]", " ", str(name or "")).strip().strip(".")
    return re.sub(r"\s+", " ", name)[:120] or "Shared"


def parse_expiry(value, now=None):
    """'' | '1d' | '7d' | '30d' | 'YYYY-MM-DD' -> unix time of the end (or None)."""
    now = now or time.time()
    v = str(value or "").strip()
    if not v or v == "never":
        return None
    m = re.fullmatch(r"(\d{1,3})d", v)
    if m:
        days = int(m.group(1))
        if not 1 <= days <= 365:
            raise ProtonError("Choose between 1 and 365 days")
        return int(now + days * 86400)
    try:
        d = datetime.date.fromisoformat(v)
    except ValueError:
        raise ProtonError("That end date isn't a date") from None
    # the end of that day, on the hub's clock
    end = int(datetime.datetime.combine(d, datetime.time(23, 59, 59)).timestamp())
    if end <= now:
        raise ProtonError("Choose an end date after today")
    if end > now + 366 * 86400:
        raise ProtonError("Choose an end date within a year")
    return end


def iso_utc(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def first_line(text):
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("="):
            return ln[:300]
    return ""


class Proton:
    def __init__(self, app_dir, secrets_dir, cfg, save_cfg, protect, unprotect, log=None):
        self.app_dir, self.cfg, self.save_cfg = app_dir, cfg, save_cfg
        self.protect, self.unprotect = protect, unprotect
        self.log = log or (lambda *a, **k: None)
        self.home = os.path.join(secrets_dir, "proton")
        self.path = os.path.join(secrets_dir, "proton-shares.json")
        self.lock = threading.RLock()
        self.cli_lock = threading.Lock()   # one Proton command at a time: they share one cache
        self.signed = (None, 0.0)          # (True/False/None for "can't tell", when)
        self.signin = None                 # {"step", "url", "error", "started"}
        self._signin_proc = None
        self._ver = None
        self._pw = {}                      # link passwords, in memory only until the link is made
        self.jobs = []                     # share ids waiting for the worker
        self.wake = threading.Event()
        self.proc = {}                     # share id -> running Popen, so Cancel can stop it
        self.shares = self._load()
        for s in self.shares.values():     # a restart mid-upload: that one didn't finish
            if s.get("state") in ("waiting", "uploading", "linking"):
                s.update(state="failed", error="Stargate stopped before this finished. Share it again.")
        self._save()
        threading.Thread(target=self._worker, daemon=True, name="proton").start()

    # ------------------------------------------------------------ settings and state
    def enabled(self):
        return self.cfg.get("proton_enabled") is True

    def set_enabled(self, on):
        self.cfg["proton_enabled"] = bool(on)
        self.save_cfg()
        self.signed = (None, 0.0)

    def cmd(self):
        """How to start Proton's tool (a .py stand-in runs with this Python, for tests)."""
        p = self.cfg.get("proton_cli") or find_cli(self.app_dir)
        if not p or not os.path.isfile(p):
            return None
        return [sys.executable, p] if p.endswith(".py") else [p]

    def env(self):
        os.makedirs(self.home, exist_ok=True)
        e = dict(os.environ, PROTON_DRIVE_CACHE_DIR=self.home, PROTON_DRIVE_LOG_LEVEL="WARNING")
        e.pop("PROTON_DRIVE_CREDENTIALS_STORE", None)  # always the OS's own encrypted store
        return e

    def run(self, args, timeout=120, sid=None):
        c = self.cmd()
        if not c:
            raise ProtonError("Proton's command-line tool isn't installed on this hub")
        with self.cli_lock:
            p = stargate_proc.Popen(c + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env=self.env(), creationflags=NO_WINDOW, text=True, encoding="utf-8", errors="replace")
            if sid:
                self.proc[sid] = p
            try:
                out, err = p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                raise ProtonError("Proton took too long to answer. Try again.") from None
            finally:
                self.proc.pop(sid, None)
        return p.returncode, out, err

    def run_json(self, args, timeout=120, sid=None):
        code, out, err = self.run(args + ["--json"], timeout, sid)
        if code != 0:
            raise ProtonError(self.explain(err or out))
        out = out.strip()
        try:
            return json.loads(out) if out else {}
        except ValueError:
            # some commands print progress lines before the JSON
            last = out.splitlines()[-1] if out else ""
            try:
                return json.loads(last)
            except ValueError:
                return {}

    def explain(self, text):
        t = first_line(text)
        low = (text or "").lower()
        if "need to login" in low or "not logged in" in low or "unauthorized" in low:
            self.signed = (False, time.time())
            return "Proton signed Stargate out. Sign in again under Stars > Proton Drive."
        if "quota" in low or ("storage" in low and "full" in low):
            return "Your Proton Drive is full. Free up space there, or share something smaller."
        if "network" in low or "fetch failed" in low or "econn" in low or "timed out" in low:
            return "Couldn't reach Proton. Check the hub's internet connection."
        return t or "Proton's tool stopped with an error"

    def version(self):
        if self._ver is None and self.cmd():
            try:
                code, out, err = self.run(["version"], timeout=30)
                self._ver = first_line(out) if code == 0 else ""
            except (OSError, ProtonError):
                self._ver = ""
        return self._ver or ""

    def check(self, fresh=False):
        """Signed in? True, False, or None when Proton can't be reached."""
        ok, at = self.signed
        if not fresh and ok is not None and time.time() - at < CHECK_EVERY:
            return ok
        if not self.enabled() or not self.cmd():
            return False
        try:
            code, out, err = self.run(["filesystem", "info", ROOT, "--json"], timeout=60)
        except (OSError, ProtonError):
            self.signed = (None, time.time())
            return None
        low = (err + out).lower()
        if code == 0:
            ok = True
        elif "login" in low or "auth" in low:
            ok = False
        else:
            ok = None
        self.signed = (ok, time.time())
        return ok

    def status(self):
        c = self.cmd()
        with self.lock:
            shares = sorted((self.public(i, s) for i, s in self.shares.items()), key=lambda s: -s["created"])
        sig = dict(self.signin) if self.signin else None
        if sig and sig["step"] in ("waiting", "starting") and time.time() - sig["started"] > SIGNIN_TTL:
            self.signin_cancel()
            sig = dict(self.signin)
        return {"enabled": self.enabled(), "cli": {"found": bool(c), "version": self.version() if c and self.enabled() else "",
                                                   "download": DOWNLOAD_URL},
                "signed_in": self.check() if self.enabled() and c else False, "signin": sig,
                "shares": shares, "base": BASE}

    # ------------------------------------------------------------ sign in and out
    def signin_start(self):
        if not self.enabled():
            raise ProtonError("Turn on Proton Drive first")
        c = self.cmd()
        if not c:
            raise ProtonError("Install Proton's command-line tool on the hub first")
        self.signin_cancel()
        st = {"step": "starting", "url": "", "error": "", "started": time.time()}
        self.signin = st
        p = stargate_proc.Popen(c + ["auth", "login", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=self.env(), creationflags=NO_WINDOW, text=True,
                             encoding="utf-8", errors="replace")
        self._signin_proc = p

        def watch():
            for ln in p.stdout:
                ln = ln.strip()
                if ln.startswith("{"):
                    try:
                        url = str(json.loads(ln).get("signInUrl") or "")
                    except ValueError:
                        continue
                    if url.startswith("https://"):
                        st.update(step="waiting", url=url)
            err = p.stderr.read()
            code = p.wait()
            if self.signin is not st or st["step"] == "cancelled":
                return
            if code == 0:
                st.update(step="done", url="")
                self.signed = (True, time.time())
                self.log("proton.signin")
            else:
                st.update(step="failed", url="", error=first_line(err) or "Sign-in didn't finish")

        threading.Thread(target=watch, daemon=True, name="proton-signin").start()
        deadline = time.time() + 20                  # give the tool a moment to produce the link
        while time.time() < deadline and st["step"] == "starting":
            time.sleep(0.1)
        return dict(st)

    def signin_cancel(self):
        p, self._signin_proc = self._signin_proc, None
        if self.signin and self.signin["step"] in ("starting", "waiting"):
            self.signin.update(step="cancelled", url="")
        if p and p.poll() is None:
            p.kill()

    def signout(self):
        self.signin_cancel()
        if self.cmd():
            try:
                self.run(["auth", "logout"], timeout=60)
            except (OSError, ProtonError):
                pass
        self.signed = (False, time.time())
        self.log("proton.signout")

    # ------------------------------------------------------------ the shares
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.shares, f)
            os.replace(tmp, self.path)

    def public(self, sid, s):
        url = ""
        if s.get("url"):
            try:
                url = self.unprotect(s["url"])
            except Exception:  # noqa: BLE001 - a record from another Windows user
                url = ""
        return {"id": sid, "name": s["name"], "kind": s["kind"], "size": s.get("size", 0), "state": s["state"],
                "error": s.get("error", ""), "url": url, "exp": s.get("exp"), "password": bool(s.get("pw")),
                "created": s["created"], "remove_after": bool(s.get("remove_after")),
                "where": f"My files › {BASE} › {s['folder']}", "from": s.get("from", "")}

    def start_share(self, local, label_from, password="", expiry="", remove_after=True):
        if not self.enabled():
            raise ProtonError("Turn on Proton Drive first")
        if not self.cmd():
            raise ProtonError("Install Proton's command-line tool on the hub first")
        if self.check() is False:
            raise ProtonError("Sign in to Proton first")
        if not os.path.exists(local):
            raise FileNotFoundError(local)
        remote = os.path.basename(os.path.normpath(local))
        if not remote or remote in (".", "..") or os.path.dirname(os.path.normpath(local)) == os.path.normpath(local):
            raise ProtonError("Share a folder or file, not a whole drive")
        password = str(password or "")
        if len(password) > MAX_PASSWORD:
            raise ProtonError(f"Use a password of {MAX_PASSWORD} characters or fewer")
        if password and len(password) < 4:
            raise ProtonError("Use a password of at least 4 characters, or none")
        exp = parse_expiry(expiry)
        with self.lock:
            live = [s for s in self.shares.values() if s["state"] not in ("removed",)]
            if len(live) >= MAX_SHARES:
                raise ProtonError(f"There are already {MAX_SHARES} Proton shares. Remove some first.")
            sid = secrets.token_hex(5)
            name = remote
            folder = clean_name(time.strftime("%Y-%m-%d %H-%M ") + name)[:100].strip()
            info = survey(local)
            self.shares[sid] = {"name": name, "kind": info["kind"], "size": info["size"], "folder": folder,
                                "local": local, "from": label_from, "state": "waiting", "exp": exp,
                                "pw": bool(password), "remove_after": bool(remove_after) and exp is not None,
                                "created": int(time.time())}
            self._pw[sid] = password
            self.jobs.append(sid)
        self._save()
        self.wake.set()
        return sid

    def cancel(self, sid):
        with self.lock:
            s = self.shares.get(sid)
            if not s:
                raise FileNotFoundError
            if sid in self.jobs:
                self.jobs.remove(sid)
            if s["state"] in ("waiting", "uploading", "linking"):
                s.update(state="cancelled", error="")
        p = self.proc.get(sid)
        if p and p.poll() is None:
            p.kill()
        self._save()

    def remove(self, sid, why="removed"):
        """Stop the link and move this share's folder to Proton's trash."""
        with self.lock:
            s = self.shares.get(sid)
            if not s:
                raise FileNotFoundError
        if s["state"] in ("waiting", "uploading", "linking"):
            self.cancel(sid)
        folder = f"{ROOT}/{BASE}/{s['folder']}"
        if s.get("uploaded"):
            if s.get("url"):
                try:
                    self.run_json(["sharing", "remove-url", f"{folder}/{s['name']}"])
                except ProtonError as e:
                    if "not found" not in str(e).lower():
                        raise
            try:
                self.run_json(["filesystem", "trash", folder])
            except ProtonError as e:
                if "not found" not in str(e).lower():
                    raise
        with self.lock:
            self.shares.pop(sid, None)
        self._save()
        self.log("proton." + why, s["name"])

    def sweep(self):
        """Links whose end date has passed: move their copies to Proton's trash."""
        now = time.time()
        for sid, s in list(self.shares.items()):
            if s.get("state") == "ready" and s.get("remove_after") and s.get("exp") and s["exp"] < now:
                try:
                    self.remove(sid, why="expired")
                except (OSError, ProtonError):
                    pass  # try again next time (offline, signed out)

    def _worker(self):
        last_sweep = 0.0
        while True:
            self.wake.wait(60)
            self.wake.clear()
            while True:
                with self.lock:
                    sid = self.jobs.pop(0) if self.jobs else None
                if not sid:
                    break
                try:
                    self._do(sid)
                except Exception as e:  # noqa: BLE001 - shown on the share, never crashes the hub
                    with self.lock:
                        s = self.shares.get(sid)
                        if s and s["state"] != "cancelled":
                            s.update(state="failed", error=str(e) if isinstance(e, ProtonError)
                                     else "Something went wrong: " + type(e).__name__)
                    self._save()
                finally:
                    self._pw.pop(sid, None)
            if self.enabled() and time.time() - last_sweep > SWEEP_EVERY:
                last_sweep = time.time()
                try:
                    self.sweep()
                except Exception:  # noqa: BLE001
                    pass

    def _set(self, sid, **kw):
        with self.lock:
            s = self.shares.get(sid)
            if not s or s["state"] == "cancelled":
                return None
            s.update(kw)
        self._save()
        return s

    def _do(self, sid):
        s = self._set(sid, state="uploading")
        if not s:
            return
        base = f"{ROOT}/{BASE}"
        try:
            self.run_json(["filesystem", "create-folder", ROOT, BASE])
        except ProtonError as e:
            if "exist" not in str(e).lower():
                raise
        self.run_json(["filesystem", "create-folder", base, s["folder"]])
        folder = f"{base}/{s['folder']}"
        s = self._set(sid, uploaded=True)
        if not s:
            return self._trash_quietly(folder)
        # hours for a big folder is fine: no time limit, Cancel stops it
        self.run_json(["filesystem", "upload", "--file-conflict-strategy", "rename",
                       "--folder-conflict-strategy", "merge", s["local"], folder], timeout=None, sid=sid)
        s = self._set(sid, state="linking")
        if not s:
            return self._trash_quietly(folder)
        args = ["sharing", "set-url", f"{folder}/{s['name']}", "--role", "viewer"]
        pw = self._pw.get(sid) or ""
        if pw:
            args += ["--password", pw]
        if s.get("exp"):
            args += ["--expiration", iso_utc(s["exp"])]
        res = self.run_json(args, sid=sid)
        url = str(((res or {}).get("urlAccess") or {}).get("url") or "")
        if not url.startswith("https://"):
            raise ProtonError("Proton made the copy but didn't return a link. Make one in the Proton Drive app: "
                              f"My files › {BASE} › {s['folder']}.")
        self._set(sid, state="ready", url=self.protect(url), error="")
        self.log("proton.shared", s["name"], kind=s["kind"], size=s.get("size", 0),
                 until=s.get("exp"), password=bool(pw))

    def _trash_quietly(self, folder):
        try:
            self.run_json(["filesystem", "trash", folder])
        except (OSError, ProtonError):
            pass
