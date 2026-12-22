"""Automatic encrypted hub backup to a USB drive.

The owner picks one approved, read-write external drive and types a backup
passphrase once. Stargate keeps only the key made from it (stargate_backup
.seal_key: Argon2id with its own salt), protected for this Windows account
(DPAPI) on Windows and inside the locked .secrets folder everywhere. Whenever
that drive is plugged into the hub PC and the last backup is older than the
chosen interval, the hub writes a normal .sgb backup (the same format as
Back up..., opened with the same passphrase) to "Stargate backups" on the
drive and keeps the newest few. A lost drive reveals nothing without the
passphrase; the file names say nothing about the hub.

The record (.secrets/backup-status.json) also remembers when any backup was
last made, by hand or automatically, for the Health page. Neither file goes
into a backup (stargate_backup.SKIP_NAMES).
"""
import base64
import datetime
import json
import os
import re
import threading
import time

import stargate_backup

FOLDER = "Stargate backups"
NAME_RE = re.compile(r"^stargate-backup-\d{4}-\d\d-\d\d(-\d{4})?\.sgb$")
KEEP_DEFAULT, KEEP_MIN, KEEP_MAX = 5, 1, 30
EVERY_DEFAULT_H = 24
EVERY_CHOICES_H = (6, 24, 168)  # every 6 hours, daily, weekly
RETRY_AFTER = 3600              # after a failure, try again an hour later


def _protect(raw):
    import stargate_cloud  # DPAPI on Windows, the same helper the Google sign-ins use
    return stargate_cloud.protect(base64.b64encode(raw).decode())


def _unprotect(value):
    import stargate_cloud
    return base64.b64decode(stargate_cloud.unprotect(value))


def file_name(now=None):
    t = datetime.datetime.fromtimestamp(now or time.time())
    return f"stargate-backup-{t:%Y-%m-%d-%H%M}.sgb"


class AutoBackup:
    def __init__(self, secrets_dir):
        self.secrets_dir = secrets_dir
        self.lock = threading.Lock()
        self.running = False

    # ------------------------------------------------------------ records
    @property
    def key_path(self):
        return os.path.join(self.secrets_dir, "auto-backup.json")

    @property
    def status_path(self):
        return os.path.join(self.secrets_dir, "backup-status.json")

    def _read(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                v = json.load(f)
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    def settings(self):
        return self._read(self.key_path)

    def status(self):
        return self._read(self.status_path)

    def record(self, **kw):
        with self.lock:
            st = self.status()
            st.update(kw)
            self._write(self.status_path, st)

    def made(self, how, where="", when=None):
        """Any backup that was made: by hand ("manual") or here ("auto")."""
        when = int(when or time.time())
        kw = {"last": when, "last_how": how}
        if how == "auto":
            kw.update(auto_last=when, auto_where=where, auto_error=None, auto_failed_at=None)
        self.record(**kw)

    # ------------------------------------------------------------ set up
    def setup(self, drive_id, passphrase, every_h=EVERY_DEFAULT_H, keep=KEEP_DEFAULT):
        if not drive_id:
            raise stargate_backup.BackupError("Choose a drive.")
        every_h = int(every_h) if int(every_h or 0) in EVERY_CHOICES_H else EVERY_DEFAULT_H
        keep = max(KEEP_MIN, min(KEEP_MAX, int(keep or KEEP_DEFAULT)))
        salt, key = stargate_backup.seal_key(passphrase)
        with self.lock:
            self._write(self.key_path, {"drive": str(drive_id), "every_h": every_h, "keep": keep,
                                        "salt": salt.hex(), "key": _protect(key), "since": int(time.time())})
        self.record(auto_error=None, auto_failed_at=None)
        return self.public()

    def change(self, every_h=None, keep=None, drive_id=None):
        with self.lock:
            s = self.settings()
            if not s:
                raise stargate_backup.BackupError("Automatic backup isn't set up.")
            if every_h is not None and int(every_h) in EVERY_CHOICES_H:
                s["every_h"] = int(every_h)
            if keep is not None:
                s["keep"] = max(KEEP_MIN, min(KEEP_MAX, int(keep)))
            if drive_id:
                s["drive"] = str(drive_id)
            self._write(self.key_path, s)
        return self.public()

    def turn_off(self):
        with self.lock:
            try:
                os.remove(self.key_path)
            except FileNotFoundError:
                pass
        self.record(auto_error=None, auto_failed_at=None)

    def sealed(self):
        s = self.settings()
        if not s.get("key"):
            return None
        try:
            return bytes.fromhex(s["salt"]), _unprotect(s["key"])
        except Exception:  # noqa: BLE001
            raise stargate_backup.BackupError(
                "The automatic backup's key can't be read on this PC (was it restored from another PC?). "
                "Set automatic backup up again.") from None

    def public(self):
        s, st = self.settings(), self.status()
        return {"on": bool(s.get("key")), "drive": s.get("drive"), "every_h": s.get("every_h", EVERY_DEFAULT_H),
                "keep": s.get("keep", KEEP_DEFAULT), "since": s.get("since"),
                "last": st.get("last"), "last_how": st.get("last_how"), "auto_last": st.get("auto_last"),
                "error": st.get("auto_error"), "failed_at": st.get("auto_failed_at"), "running": self.running,
                "choices": list(EVERY_CHOICES_H)}

    # ------------------------------------------------------------ running
    def due(self, now=None):
        now = now or time.time()
        s, st = self.settings(), self.status()
        if not s.get("key") or self.running:
            return False
        if st.get("auto_failed_at") and now - st["auto_failed_at"] < RETRY_AFTER:
            return False
        return now - (st.get("auto_last") or 0) >= int(s.get("every_h") or EVERY_DEFAULT_H) * 3600 - 60

    def run(self, data_dir, drive_root, version="", now=None):
        """Write one backup to the drive and prune old ones. Returns the
        file's name; raises BackupError (also recorded for the Health page)."""
        with self.lock:
            if self.running:
                raise stargate_backup.BackupError("A backup is already being made.")
            self.running = True
        now = now or time.time()
        try:
            sealed = self.sealed()
            if not sealed:
                raise stargate_backup.BackupError("Automatic backup isn't set up.")
            if not drive_root or not os.path.isdir(drive_root):
                raise stargate_backup.BackupError("The backup drive isn't plugged in.")
            folder = os.path.join(drive_root, FOLDER)
            os.makedirs(folder, exist_ok=True)
            # A folder on the drive that is really a link elsewhere (a prepared
            # stick) must not make the hub write or prune outside the drive.
            real_root, real = os.path.realpath(drive_root), os.path.realpath(folder)
            if os.path.islink(folder) or os.path.dirname(real) != real_root:
                raise stargate_backup.BackupError(f"“{FOLDER}” on the drive is a link to somewhere else, so nothing "
                                                  "was written. Rename or remove it.")
            name = file_name(now)
            stargate_backup.export(data_dir, self.secrets_dir, os.path.join(folder, name), "", False, version,
                                   sealed=sealed)
            self.prune(folder, int(self.settings().get("keep") or KEEP_DEFAULT), keep_name=name)
            self.made("auto", where=name, when=now)
            return name
        except stargate_backup.BackupError as e:
            self.record(auto_error=str(e), auto_failed_at=int(now))
            raise
        except OSError as e:
            msg = f"Couldn't write to the backup drive: {e.strerror or e}"
            self.record(auto_error=msg, auto_failed_at=int(now))
            raise stargate_backup.BackupError(msg) from None
        finally:
            self.running = False

    @staticmethod
    def prune(folder, keep, keep_name=None):
        """Keep the newest `keep` backups this feature made; other files in
        the folder (copies the owner put there) are never touched."""
        try:
            names = sorted((n for n in os.listdir(folder) if NAME_RE.match(n)), reverse=True)
        except OSError:
            return []
        gone = []
        for n in names[keep:]:
            if n == keep_name:
                continue
            try:
                os.remove(os.path.join(folder, n))
                gone.append(n)
            except OSError:
                pass
        return gone
