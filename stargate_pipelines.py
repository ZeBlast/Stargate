"""Pipelines for Stargate: saved "when this happens, copy or move these files
there" rules that run on their own.

The hub keeps every pipeline (config "pipelines") and decides when one fires;
the copying itself is an ordinary job on the hub's transfer queue, so it is
resumable, checked by SHA-256 at the destination, and anything that arrives
on a computer goes through the landing zone's virus check. This module holds
the parts that don't need the hub: checking a pipeline as saved, schedules
and cool-downs, the folder watcher, the record of files already handled, and
run reports. stargate.py wires them to devices, drives and the job queue.

Triggers
  manual     the Run now button only
  schedule   daily or weekly at a time
  device     a linked computer (or the phone's folder sharing) comes online
  drive      an approved external drive is plugged into any computer
  folder     files are added to a folder: fires once the new
             files have stopped changing for `settle` seconds
  phone      the Android app, on home Wi-Fi, asks the hub what's due and
             uploads new photos itself (the phone opens no port)

Safety (same rules as offload rules)
  * a new or changed pipeline first does a dry run that moves nothing; it
    runs for real only after someone checks that and confirms with the PIN
  * every run leaves a report; a pipeline pauses itself when more than 10 %
    of a run's files fail
  * "move" only from read-write folders; originals go to the Recycle Bin
    unless the per-device or per-pipeline setting says delete
"""
import datetime
import json
import os
import re
import secrets
import sqlite3
import threading
import time

TRIGGERS = ("manual", "schedule", "device", "drive", "folder", "phone")
KINDS = {"photos": ("photo",), "videos": ("video",), "audio": ("audio",),
         "docs": ("doc", "pdf", "sheet", "slides"), "archives": ("archive",)}
LAYOUTS = ("keep", "date", "flat")
CONFLICTS = ("keep_both", "skip", "replace")
PAUSE_AT = 0.10
DRIVE_PREFIX = "@drive:"
MAX_PIPELINES = 50
SETUP_KEYS = ("trigger", "sources", "dest", "action", "kinds", "older_days", "min_mb", "only_new", "layout",
              "conflict", "originals", "phone")


class Invalid(ValueError):
    pass


def drive_token(share):
    """'@drive:<id>' -> the drive id, else None. A pipeline names a drive this
    way so it works whichever computer the drive is plugged into."""
    if isinstance(share, str) and share.startswith(DRIVE_PREFIX):
        vid = share[len(DRIVE_PREFIX):]
        if re.fullmatch(r"vol-[0-9a-z-]{1,40}", vid):
            return vid
    return None


def _int(v, lo, hi, default=0):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def _place(d):
    d = d if isinstance(d, dict) else {}
    return {"share": str(d.get("share") or "")[:200], "path": str(d.get("path") or "").strip("/")[:1000]}


def clean(p, known_share=None):
    """A pipeline as saved: only known fields, each checked. known_share(s)
    says whether a share id names a folder this hub knows (drive tokens are
    always accepted: the drive may be unplugged right now)."""
    p = p if isinstance(p, dict) else {}
    t = p.get("trigger") if isinstance(p.get("trigger"), dict) else {}
    ttype = t.get("type") if t.get("type") in TRIGGERS else "manual"
    trig = {"type": ttype}
    if ttype == "schedule":
        trig["when"] = t.get("when") if t.get("when") in ("daily", "weekly") else "daily"
        trig["at"] = t.get("at") if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(t.get("at") or "")) else "02:00"
        trig["day"] = _int(t.get("day"), 0, 6)
    elif ttype in ("device", "phone"):
        trig["dev"] = str(t.get("dev") or "")[:40]
        if not trig["dev"]:
            raise Invalid("Choose the device whose arrival starts this pipeline")
    elif ttype == "drive":
        trig["drive"] = str(t.get("drive") or "")[:60]
        if not drive_token(DRIVE_PREFIX + trig["drive"]):
            raise Invalid("Choose the drive that starts this pipeline")
    elif ttype == "folder":
        trig.update(_place(t))
        trig["settle"] = _int(t.get("settle"), 5, 3600, 30)
        if not trig["share"]:
            raise Invalid("Choose the folder to watch")
    srcs = [_place(s) for s in (p.get("sources") or [])[:10] if isinstance(s, dict)]
    srcs = [s for s in srcs if s["share"]]
    if ttype == "folder" and not srcs:
        srcs = [{"share": trig["share"], "path": trig["path"]}]
    dest = _place(p.get("dest"))
    out = {
        "id": re.sub(r"[^0-9a-z]", "", str(p.get("id") or ""))[:20] or secrets.token_hex(5),
        "name": (str(p.get("name") or "").strip()[:80] or "Pipeline"),
        "enabled": bool(p.get("enabled", True)),
        "trigger": trig,
        "sources": srcs,
        "dest": dest,
        "action": "move" if p.get("action") == "move" else "copy",
        "kinds": [k for k in (p.get("kinds") or []) if k in KINDS],
        "older_days": _int(p.get("older_days"), 0, 36500),
        "min_mb": _int(p.get("min_mb"), 0, 10_000_000),
        "only_new": bool(p.get("only_new", True)),
        "layout": p.get("layout") if p.get("layout") in LAYOUTS else "keep",
        "conflict": p.get("conflict") if p.get("conflict") in CONFLICTS else "keep_both",
        "originals": p.get("originals") if p.get("originals") in ("default", "trash", "delete") else "default",
        "cooldown_min": _int(p.get("cooldown_min"), 0, 7 * 24 * 60, 60),
        "eject_after": bool(p.get("eject_after")),
        "notify": bool(p.get("notify", True)),
    }
    # One half of a two-way wormhole names its other half. Both
    # halves only copy, and a file whose name is already on the other side
    # is skipped (never "keep both"), so the two can't bounce copies back
    # and forth.
    pair = re.sub(r"[^0-9a-z]", "", str(p.get("pair") or ""))[:20]
    if pair and pair != out["id"] and ttype != "phone":
        out["pair"] = pair
        out["action"] = "copy"
        if out["conflict"] == "keep_both":
            out["conflict"] = "skip"
    if ttype == "phone":
        ph = p.get("phone") if isinstance(p.get("phone"), dict) else {}
        out["phone"] = {"photos": bool(ph.get("photos", True)), "videos": bool(ph.get("videos", True)),
                        "from": ph.get("from") if ph.get("from") in ("all", "new") else "all",
                        "when": ph.get("when") if ph.get("when") in ("charging_or_30", "any") else "charging_or_30"}
        out["sources"] = []  # the phone sends its own camera roll
        out["action"] = "copy"  # Android asks before every deletion, so a phone pipeline never moves
        if out["layout"] == "keep":
            out["layout"] = "date"
    elif not srcs:
        raise Invalid("Choose at least one folder to take files from")
    if not dest["share"]:
        raise Invalid("Choose where the files go")
    for s in srcs + [dest]:
        if known_share and not drive_token(s["share"]) and not known_share(s["share"]):
            raise Invalid(f"Unknown folder: {s['share']}")
    for s in srcs:
        if s["share"] == dest["share"] and (dest["path"] + "/").startswith((s["path"] + "/") if s["path"] else ""):
            raise Invalid("The destination can't be inside a folder the pipeline takes files from")
    return out


def reverse_of(p, rid=None):
    """The way back of a one-way pipeline, for a two-way wormhole: from its
    destination to its (single) source, started the same way. A "files are
    added to a folder" trigger watches the other end instead."""
    if p["trigger"]["type"] == "phone":
        raise Invalid("A phone's camera roll can only send, so this wormhole stays one way")
    if len(p["sources"]) != 1:
        raise Invalid("A two-way wormhole joins exactly two folders")
    src, dest = p["sources"][0], p["dest"]
    trig = dict(p["trigger"])
    if trig["type"] == "folder":
        trig.update(share=dest["share"], path=dest["path"])
    back = {k: v for k, v in p.items() if k in SETUP_KEYS or k in ("name", "enabled", "cooldown_min", "notify", "eject_after")}
    back.update(id=rid or "", name=(p["name"][:73] + " (back)"), trigger=trig, sources=[dict(dest)], dest=dict(src),
                action="copy", pair=p["id"])
    return back


# ---------------------------------------------------------------- the wormhole map

MAP_TYPES = ("dev", "drive", "phone", "folder")
MAP_MAX = 300


def clean_map(nodes):
    """Where the boxes sit on the Wormholes page's map. Only placement: a
    box is a device, a drive, a phone or one folder, by id, plus x/y."""
    out, seen = [], set()
    for n in (nodes if isinstance(nodes, list) else [])[:MAP_MAX]:
        if not isinstance(n, dict) or n.get("t") not in MAP_TYPES:
            continue
        x = {"t": n["t"]}
        try:
            x["x"] = max(-100000, min(100000, int(float(n.get("x") or 0))))
            x["y"] = max(-100000, min(100000, int(float(n.get("y") or 0))))
        except (TypeError, ValueError):
            continue
        if n["t"] == "folder":
            pl = _place(n)
            if not pl["share"] or not pl["path"]:
                continue
            x.update(pl)
            key = ("folder", pl["share"], pl["path"])
        else:
            x["id"] = str(n.get("id") or "")[:60]
            if not re.fullmatch(r"[0-9A-Za-z_.:-]{1,60}", x["id"]):
                continue
            key = (n["t"], x["id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(x)
    return out


def same_setup(a, b):
    return bool(a) and bool(b) and all(a.get(k) == b.get(k) for k in SETUP_KEYS)


def next_run(p, after=None):
    """When a scheduled pipeline fires next (local time), or None."""
    t = p.get("trigger") or {}
    if t.get("type") != "schedule" or not p.get("enabled", True):
        return None
    now = datetime.datetime.fromtimestamp(after or time.time())
    hh, mm = (int(x) for x in t.get("at", "02:00").split(":"))
    at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if t.get("when") == "weekly":
        at += datetime.timedelta(days=(int(t.get("day", 0)) - at.weekday()) % 7)
        if at <= now:
            at += datetime.timedelta(days=7)
    elif at <= now:
        at += datetime.timedelta(days=1)
    return int(at.timestamp())


def cooled(p, now=None):
    """Has the cool-down since the last automatic start passed? (A phone that
    drops off Wi-Fi and comes back five times starts one run, not five.)"""
    last = (p.get("fired") or 0)
    return (now or time.time()) - last >= p.get("cooldown_min", 60) * 60


def date_folder(ts):
    """'2026/11' for a photo taken (or a file changed) in November 2026."""
    if not ts:
        return "Undated"
    try:
        d = datetime.datetime.fromtimestamp(ts)
    except (OverflowError, OSError, ValueError):
        return "Undated"
    return f"{d.year:04d}/{d.month:02d}"


def sub_for(p, rel_in_source, when):
    """The folder (below the destination) a file goes to."""
    if p.get("layout") == "date":
        return date_folder(when)
    if p.get("layout") == "flat":
        return ""
    return rel_in_source.rsplit("/", 1)[0] if "/" in rel_in_source else ""


# ---------------------------------------------------------------- folder watcher

class Watch:
    """New files in one folder, reported once they've settled.

    feed(snapshot) takes {relative path: (size, mtime)} as it is now and
    returns the files that are new (or changed) since the watch started and
    haven't changed for `settle` seconds. The first snapshot is the baseline:
    files already there when the pipeline was saved don't count as added."""

    def __init__(self, settle=30):
        self.settle = settle
        self.known = None       # path -> (size, mtime) already reported or there at the start
        self.pending = {}       # path -> ((size, mtime), first seen like that)

    def dump(self):
        return {"settle": self.settle, "known": {p: list(sig) for p, sig in (self.known or {}).items()}}

    def load(self, data):
        """Pick up where the last run of the hub left off, so files added
        while it was off still count as new."""
        try:
            self.known = {str(p): tuple(sig) for p, sig in (data.get("known") or {}).items()}
        except (AttributeError, TypeError, ValueError):
            self.known = None

    def feed(self, snap, now=None):
        now = now or time.time()
        if self.known is None:
            self.known = dict(snap)
            return []
        ready = []
        for path, sig in snap.items():
            if self.known.get(path) == sig:
                continue
            was = self.pending.get(path)
            if not was or was[0] != sig:
                self.pending[path] = (sig, now)  # new, or still being written
                continue
            if now - was[1] >= self.settle:
                ready.append(path)
        for path in ready:
            self.known[path] = self.pending.pop(path)[0]
        for path in [p for p in self.pending if p not in snap]:
            self.pending.pop(path)  # gone again before it settled (a temp file)
        for path in [p for p in self.known if p not in snap]:
            self.known.pop(path)    # deleted or moved away: if it comes back, it's new again
        return sorted(ready)


def snapshot_local(root, hidden, limit=50_000):
    """{relative path: (size, mtime)} for every file under root."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not hidden(d)]
        rel = os.path.relpath(dirpath, root).replace(os.sep, "/")
        rel = "" if rel == "." else rel
        for n in filenames:
            if hidden(n) or n.startswith("~$"):
                continue
            try:
                st = os.stat(os.path.join(dirpath, n))
            except OSError:
                continue
            out[f"{rel}/{n}" if rel else n] = (st.st_size, int(st.st_mtime))
            if len(out) >= limit:
                return out
    return out


# ---------------------------------------------------------------- files already handled

class Seen:
    """Which source files a pipeline has already copied, so "only new files"
    means new to this pipeline (not just newer than a date: a photo you
    receive today can be dated last year)."""

    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS seen (pid TEXT, key TEXT, size INTEGER, mtime INTEGER, t INTEGER,"
                        " PRIMARY KEY (pid, key))")
        self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    def filter_new(self, pid, files):
        """files: [{"key", "size", "mtime"}] -> the ones not handled yet (or changed since)."""
        if not files:
            return []
        with self.lock:
            have = {}
            keys = [f["key"] for f in files]
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                q = f"SELECT key, size, mtime FROM seen WHERE pid=? AND key IN ({','.join('?' * len(chunk))})"
                for k, s, m in self.db.execute(q, [pid] + chunk):
                    have[k] = (s, m)
        return [f for f in files if have.get(f["key"]) != (f.get("size") or 0, int(f.get("mtime") or 0))]

    def mark(self, pid, files):
        now = int(time.time())
        with self.lock:
            self.db.executemany("INSERT OR REPLACE INTO seen VALUES (?,?,?,?,?)",
                                [(pid, f["key"], f.get("size") or 0, int(f.get("mtime") or 0), now) for f in files])
            self.db.commit()

    def count(self, pid):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM seen WHERE pid=?", (pid,)).fetchone()[0]

    def forget(self, pid):
        with self.lock:
            self.db.execute("DELETE FROM seen WHERE pid=?", (pid,))
            self.db.commit()


# ---------------------------------------------------------------- run reports

class Reports:
    """One record per run (and per dry run), kept in a small JSON file. A
    report starts "running" with the job's id and is filled in when the job
    ends: copied, skipped, held by the virus check, failed."""

    def __init__(self, path, write_json, keep=300):
        self.path, self.write_json, self.keep = path, write_json, keep
        self.lock = threading.Lock()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def add(self, rep):
        rep = {"id": secrets.token_hex(5), "t": int(time.time()), **rep}
        with self.lock:
            reps = self.load()
            reps.append(rep)
            self.write_json(self.path, reps[-self.keep:], private=True)
        return rep

    def get(self, rid):
        return next((r for r in self.load() if r.get("id") == rid), None)

    def list(self, pid=None, limit=None):
        reps = [r for r in self.load() if not pid or r.get("pipeline") == pid]
        reps.reverse()
        return reps[:limit] if limit else reps

    def finalize(self, jobs):
        """Fill in finished runs from their jobs ({id: job}). Returns the
        reports finished now, each with "pause": True when more than 10 % of
        its files failed."""
        out = []
        with self.lock:
            reps = self.load()
            changed = False
            for rep in reps:
                if rep.get("final"):
                    continue
                j = jobs.get(rep.get("job"))
                if j and j["status"] not in ("done", "failed", "cancelled"):
                    continue
                changed = True
                rep["final"] = True
                rep["ended"] = int(time.time())
                if not j:
                    rep["status"] = "unknown"
                    continue
                res = j.get("results") or {}
                skipped = res.get("skipped", 0) + res.get("identical", 0)
                held = res.get("held", 0) + res.get("blocked", 0)
                failed = max(0, (j.get("files_total") or rep.get("files") or 0) - j.get("files_done", 0))
                rep.update(status=j["status"], copied=max(0, j.get("files_done", 0) - skipped - held), skipped=skipped,
                           held=held, failed=failed, errors=(j.get("errors") or [])[-50:],
                           bytes_done=j.get("bytes_done", 0))
                total = rep.get("files") or 0
                if total and failed / total > PAUSE_AT:
                    rep["pause"] = True
                out.append((rep, j))
            if changed:
                self.write_json(self.path, reps, private=True)
        return out

    def update(self, rid, **fields):
        with self.lock:
            reps = self.load()
            for r in reps:
                if r.get("id") == rid:
                    r.update(fields)
            self.write_json(self.path, reps, private=True)


# ---------------------------------------------------------------- templates

def templates(phone_devices, drives, upload_share):
    """The two built-in starting points (your examples), filled in with what
    this hub has, for the page to offer under "New from template"."""
    phone = phone_devices[0] if phone_devices else None
    drive = drives[0] if drives else None
    return [
        {"key": "phone-photos", "title": "Phone photos come home",
         "text": "When your phone is on home Wi-Fi, copy its new photos and videos to the hub, sorted by month.",
         "pipeline": {"name": "Phone photos come home", "trigger": {"type": "phone", "dev": phone["id"] if phone else ""},
                      "dest": {"share": upload_share or "", "path": "Photos"}, "layout": "date", "only_new": True,
                      "action": "copy", "cooldown_min": 60, "conflict": "skip",
                      "phone": {"photos": True, "videos": True, "from": "all", "when": "charging_or_30"}}},
        {"key": "drive-dump", "title": "Back up to a drive when it's plugged in",
         "text": "When the drive is plugged into any of your computers, copy new and changed files from the folders you pick onto it.",
         "pipeline": {"name": f"Back up to {drive['name']}" if drive else "Back up to my drive",
                      "trigger": {"type": "drive", "drive": drive["id"] if drive else ""},
                      "dest": {"share": DRIVE_PREFIX + drive["id"] if drive else "", "path": "Backup"},
                      "layout": "keep", "only_new": True, "action": "copy", "cooldown_min": 0,
                      "conflict": "replace", "eject_after": False}},
    ]
