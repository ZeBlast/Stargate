"""Local activity log.

A record, kept only on the hub PC, of the owner-level things that happened:
pairings and removals, guest links, deletes and restores, landing-zone
releases, offload runs, hub handovers, cloud sign-ins and settings changes.
Each line of .secrets/activity.jsonl is one event: when, which device,
what, and on what. Nothing is sent anywhere; only the hub's own web app
shows it (after the PIN), and "Clear activity log" starts it again.

This is not a network or access log: it doesn't record browsing, viewing or
searching, IP addresses of strangers, or anything about pages.
"""
import json
import os
import threading
import time

MAX_BYTES = 2 * 1024 * 1024     # then the file is rotated: one older file is kept
KEEP_DAYS = 365


class Activity:
    def __init__(self, path, max_bytes=MAX_BYTES):
        self.path = path
        self.old = path + ".1"
        self.max_bytes = max_bytes
        self.lock = threading.Lock()

    def add(self, who, action, target="", **extra):
        """who: a device id, "hub" (this PC), "app" (the Stargate window),
        "guest:<id>" or a linked computer "link:<id>"."""
        ev = {"t": int(time.time()), "who": str(who or "")[:80], "do": str(action)[:40], "on": str(target or "")[:300]}
        for k, v in extra.items():
            if v is not None and v != "":
                ev[k] = v if isinstance(v, (int, float, bool)) else str(v)[:300]
        line = json.dumps(ev, ensure_ascii=False) + "\n"
        with self.lock:
            try:
                if os.path.getsize(self.path) + len(line) > self.max_bytes:
                    os.replace(self.path, self.old)
            except OSError:
                pass
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, line.encode("utf-8"))
            finally:
                os.close(fd)
        return ev

    def read(self, limit=500, before=None):
        """Newest first."""
        out = []
        with self.lock:
            for p in (self.path, self.old):
                try:
                    with open(p, encoding="utf-8") as f:
                        lines = f.readlines()
                except OSError:
                    continue
                for ln in reversed(lines):
                    try:
                        ev = json.loads(ln)
                    except ValueError:
                        continue
                    if before and ev.get("t", 0) >= before:
                        continue
                    out.append(ev)
                    if len(out) >= limit:
                        return out
        return out

    def clear(self, who):
        """Delete the log. The first entry of the new one says who cleared it."""
        with self.lock:
            for p in (self.path, self.old):
                try:
                    os.remove(p)
                except OSError:
                    pass
        return self.add(who, "log.cleared")

    def size(self):
        n = 0
        for p in (self.path, self.old):
            try:
                n += os.path.getsize(p)
            except OSError:
                pass
        return n
