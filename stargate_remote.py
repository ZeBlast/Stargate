"""A remote computer that can only dial out: the
"vm-outbound" profile for a linked computer such as a cloud VM.

Some machines can't accept a connection at all: a cloud VM joins the tailnet
as a client only and reaches it only through an HTTP CONNECT proxy. So the
VM runs Stargate as a *linked computer* (stargate_link.LinkAgent), which
already works the right way round: it dials out to the hub and keeps a few
long-poll HTTPS connections open, and the hub sends its requests down them.
This module is what the profile adds on the VM's side:

  * the hub address must be the hub's exact overlay address, reached only
    through the configured CONNECT proxy when one is set; there is no
    fallback to any other route (overlay or nothing);
  * exactly two folders: Published (read-only, read requests only) and the
    Inbox (deposit-only: nothing can be listed, read, renamed, deleted or
    replaced there, not even what was just sent);
  * a deposit is checked against the per-file cap and the quota before a
    byte is fetched, can't grow past its declared size, is hashed while it
    arrives, scanned (ClamAV) in the landing zone on the Inbox's own file
    system, and only then put in the Inbox. If the name is taken by a
    different file it gets a " (2)" suffix; if the very same content is
    already there under that name it's kept once. A flagged
    or unscannable file stays in quarantine. Each outcome is also printed
    (the service's journal) without the file's name; the activity log
    (.secrets/activity.jsonl) has the same events;
  * the process may never listen on a socket: a self-check at start and
    every minute stops it if it finds one (Linux; fail closed elsewhere);
  * reconnects back off from 5 s to 5 minutes, with jitter.

Nothing here opens, unpacks or runs what arrives.
"""
import errno
import json
import os
import random
import re
import secrets
import threading
import time
import urllib.parse

PROFILE = "vm-outbound"
READ_OPS = ("list", "thumb", "preview", "meta", "file", "search", "hash", "index", "view", "viewpart",
            "viewdone", "viewalive", "cache", "space", "storage", "smallcopy")
INBOX_OPS = ("put", "space")
BACKOFF_MIN, BACKOFF_MAX = 5, 300      # seconds between reconnects (doubling, jittered)
# Tests may shorten these (never in a deployment: setup-vm.sh doesn't set them).
BACKOFF_MIN = float(os.environ.get("STARGATE_TEST_BACKOFF_MIN") or BACKOFF_MIN)
BACKOFF_MAX = float(os.environ.get("STARGATE_TEST_BACKOFF_MAX") or BACKOFF_MAX)
CONNECTIONS = 3                        # long-poll connections to the hub
SELF_CHECK_EVERY = 60
DEPOSIT_OPEN_MAX = 4
MEASURE_EVERY = 60                     # seconds a count of the Inbox's bytes is trusted
_BIDI = dict.fromkeys(list(range(0x7F, 0xA0)) + [0x200E, 0x200F, 0x061C] + list(range(0x202A, 0x202F))
                      + list(range(0x2066, 0x206A)))


class ProfileError(Exception):
    pass


def journal(msg):
    """One line on stdout, which systemd keeps in the
    service's journal, so deposits and scans can be followed during an
    incident (journalctl -u stargate-vm). Never a file name: those stay in
    the activity log on the VM."""
    print(f"  {time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


def overlay_host(host):
    """The hub's exact overlay IPv4 address (100.64.0.0/10). Not a name: the
    VM platform approves outbound requests per exact address, the hub's
    certificate authority may only vouch for private addresses (never a
    *.ts.net name), and a name would need a DNS lookup we don't want."""
    import ipaddress
    import stargate_overlay
    host = (host or "").strip("[]").lower()
    try:
        return ipaddress.ip_address(host).version == 4 and stargate_overlay.in_overlay(host)
    except ValueError:
        return False


def deposit_name(name, safe_filename):
    """A deposited file's name, made safe on arrival: no folders or
    absolute paths, no control characters (C0, DEL, C1), no bidirectional
    overrides that could disguise "gpj.exe" as "exe.jpg", no leading dots or
    dashes, and short enough for any file system once a " (2)" is added."""
    name = safe_filename(str(name or "").translate(_BIDI)).lstrip("-. ")
    while len(name.encode("utf-8")) > 180:
        base, ext = os.path.splitext(name)
        name = (base[:-1] + ext) if len(base) > 1 else name[:-1]
    return name or f"deposit-{int(time.time())}"


def jittered(n):
    """Delay before reconnect attempt n (0, 1, 2 ...): 5, 10, 20 ... 300 s,
    each between 50 % and 100 % of that, so many agents don't retry together."""
    base = min(BACKOFF_MAX, BACKOFF_MIN * (2 ** min(n, 10)))
    return base * (0.5 + random.random() / 2)


def parse_proxy(text):
    """"http://host:port" -> (host, port), or None. Only plain HTTP CONNECT
    proxies (what the VM platform provides); no credentials in the URL."""
    if not text:
        return None
    m = re.fullmatch(r"(?:http://)?\[?([A-Za-z0-9.:-]+?)\]?:(\d{1,5})/?", str(text).strip())
    if not m:
        raise ProfileError(f"remote.proxy must look like http://127.0.0.1:1055, not {text!r}")
    return m.group(1), int(m.group(2))


# ------------------------------------------------------------------ listening sockets

def _listening_inodes():
    found = set()
    for name in ("tcp", "tcp6", "udp", "udp6"):
        try:
            with open(f"/proc/net/{name}") as f:
                next(f)
                for line in f:
                    parts = line.split()
                    # TCP state 0A is LISTEN. A UDP socket that is bound but not
                    # connected to one peer (remote port 0) can receive from
                    # anyone, so it counts as listening too.
                    if parts[3] == "0A" if name.startswith("tcp") else parts[2].endswith(":0000"):
                        found.add(parts[9])
        except (OSError, StopIteration, IndexError):
            continue
    return found


def own_listeners(pid="self"):
    """Sockets this process listens on (Linux). Raises ProfileError where
    that can't be checked: the profile fails closed."""
    if not os.path.isdir(f"/proc/{pid}/fd") or not os.path.exists("/proc/net/tcp"):
        raise ProfileError("the vm-outbound profile needs Linux (/proc) to check it listens on nothing")
    listening = _listening_inodes()
    out = []
    for fd in os.listdir(f"/proc/{pid}/fd"):
        try:
            target = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        if target.startswith("socket:[") and target[8:-1] in listening:
            out.append(int(fd))
    return out


def listeners_now():
    """own_listeners(), asked twice a second apart so a socket that only
    exists for an instant isn't mistaken for a listener. Anything still
    there (or no way to check) is a failure."""
    try:
        first = set(own_listeners())
        if not first:
            return []
        time.sleep(1)
        return sorted(first & set(own_listeners()))
    except ProfileError as e:
        return [str(e)]


# ------------------------------------------------------------------ the profile

class Profile:
    """The VM side of the outbound channel. `h` is the agent's namespace
    (stargate.link_namespace): cfg, resolve, safe_filename, log_event ..."""

    def __init__(self, h, link):
        self.h = h
        cfg = h.cfg
        r = cfg.get("remote") or {}
        self.published, self.inbox = r.get("published"), r.get("inbox")
        self.proxy = parse_proxy(r.get("proxy") or os.environ.get("STARGATE_REMOTE_PROXY"))
        self.connections = max(1, min(6, int(r.get("connections") or CONNECTIONS)))
        try:
            self.quota = int(float(r.get("inbox_quota_gb", 10)) * (1 << 30))
            self.max_file = int(float(r.get("deposit_max_gb", 2)) * (1 << 30))
        except (TypeError, ValueError):
            self.quota = self.max_file = 0
        self.landing = os.path.abspath(cfg.get("landing_dir") or "")
        self.quarantine = os.path.join(self.landing, "quarantine")
        self.open = {}          # deposit id -> declared size (reserved in the quota)
        self._measured = None   # [bytes in Inbox + landing zone, when counted]
        self.lock = threading.Lock()
        # Hub features that open doors: off here, whatever config.json says.
        cfg.update(clipboard=False, clipboard_sync=False, network_drive=False, writable=[], peers=[])
        self.problems = self.check(cfg, link)

    def check(self, cfg, link):
        bad = []
        host = urllib.parse.urlsplit(str((link or {}).get("hub") or "")).hostname or ""
        if link and not overlay_host(host):
            bad.append(f"the hub address must be its exact overlay address (100.x.y.z), not {host!r} "
                       "(this profile never reaches the hub any other way)")
        shares = cfg.get("_shares") or {}
        if not self.published or self.published not in shares:
            bad.append("remote.published must name one of the shares")
        if not self.inbox or self.inbox not in shares:
            bad.append("remote.inbox must name one of the shares")
        if self.published and self.published == self.inbox:
            bad.append("the published folder and the Inbox must be different shares")
        extra = set(shares) - {self.published, self.inbox}
        if extra:
            bad.append(f"this profile shares exactly two folders; remove {sorted(extra)}")
        if self.quota <= 0 or self.max_file <= 0:
            bad.append("remote.inbox_quota_gb and remote.deposit_max_gb must be positive numbers")
        if not cfg.get("landing_dir"):
            bad.append("landing_dir must be set (on the Inbox's own file system)")
        elif self.inbox in shares:
            try:
                if os.stat(self.landing).st_dev != os.stat(shares[self.inbox]).st_dev:
                    bad.append("landing_dir must be on the same file system as the Inbox (its quota covers both)")
            except OSError:
                bad.append("landing_dir and the Inbox folder must exist")
        if not self.h.scanner:
            bad.append("no virus scanner found: install ClamAV (deposits are never delivered unscanned)")
        if cfg.get("away_mode"):
            bad.append("away_mode must be off in this profile")
        try:
            own_listeners()
        except ProfileError as e:
            bad.append(str(e))
        return bad

    # ----- what the hub may ask
    def writable(self):
        return [self.inbox]

    def allow(self, op, args):
        if op == "rehome":
            raise PermissionError("This computer only ever talks to the hub it was linked to")
        share = str(args.get("share", ""))
        if op in ("viewdone", "viewalive", "cache", "storage", "index", "search") and not share:
            return  # index and search are answered for Published only (Profile.op)
        if share == self.inbox:
            if op not in INBOX_OPS:
                raise PermissionError("This Inbox takes files but never shows them")
            return
        if share == self.published and op in READ_OPS:
            return
        raise PermissionError("Not allowed on this computer")

    # ----- reconnecting
    def backoff(self, n):
        return jittered(n)

    def connect(self, host, port, ctx, timeout):
        """A connection to the hub: through the CONNECT proxy when one is set
        (and then only through it), else straight to the overlay address."""
        import http.client
        if self.proxy:
            c = http.client.HTTPSConnection(self.proxy[0], self.proxy[1], context=ctx, timeout=timeout)
            c.set_tunnel(host, port)
        else:
            c = http.client.HTTPSConnection(host, port, context=ctx, timeout=timeout)
        return c

    # ----- the listening-socket self-check
    def watch_listeners(self, stop, on_fail):
        def loop():
            while not stop.wait(SELF_CHECK_EVERY):
                found = listeners_now()
                if found:
                    on_fail(found)
                    return
        threading.Thread(target=loop, name="stargate-listen-check", daemon=True).start()

    # ----- deposits
    def _tree_bytes(self, path):
        total = 0
        for root, dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
        return total

    def _on_disk(self, fresh=False):
        """Bytes in the Inbox + landing zone (quarantine included).
        Measured at most every MEASURE_EVERY seconds, not on every
        deposit (a full Inbox made each one walk the whole tree); deliveries
        in between are added as they land (Profile.landed). Call with
        self.lock held."""
        now = time.monotonic()
        if fresh or self._measured is None or now - self._measured[1] > MEASURE_EVERY:
            inbox = self.h.cfg["_shares"][self.inbox]
            self._measured = [self._tree_bytes(inbox) + self._tree_bytes(self.landing), now]
        return self._measured[0]

    def landed(self, size):
        """A deposit's bytes are now on disk (in the Inbox or quarantine)."""
        with self.lock:
            if self._measured is not None:
                self._measured[0] += size

    def used(self):
        """Inbox + landing zone (quarantine included) + the declared size of
        every deposit still arriving."""
        with self.lock:
            return self._on_disk() + sum(self.open.values())

    def space(self, size, reserve=None):
        """Refuses a deposit that would go over the cap or the quota. With
        `reserve`, the check and the reservation are one step, so two
        deposits arriving together can't both take the last free space.
        A refusal is always made on a fresh count: files moved out of
        the Inbox since the last count are never held against a deposit."""
        if size > self.max_file:
            raise OSError(errno.ENOSPC, f"Too big: files up to {self.max_file >> 20} MB")
        with self.lock:
            reserved = sum(self.open.values())
            if self._on_disk() + reserved + size > self.quota and \
                    self._on_disk(fresh=True) + reserved + size > self.quota:
                raise OSError(errno.ENOSPC, "Not enough space in this Inbox")
            if reserve is not None:
                self.open[reserve] = size

    def deposit(self, agent, args):
        """Fetch one file the hub offers into the landing zone, check it, scan
        it, and put it in the Inbox. Replies with the outcome only, never
        the name it was saved under (that would show what's already there)."""
        from stargate_jobs import copy_stream, place_file
        size, sha = int(args.get("size", -1)), str(args.get("sha256") or "").lower()
        if size < 0 or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise PermissionError("A deposit needs its size and SHA-256")
        name = deposit_name(args.get("name"), self.h.safe_filename)
        did = secrets.token_hex(8)
        with self.lock:
            if len(self.open) >= DEPOSIT_OPEN_MAX:
                raise OSError(errno.EBUSY, "Too many deposits at once")
        try:
            self.space(size, reserve=did)
        except OSError as e:
            journal(f"deposit {did} refused before download: {e.strerror or e} ({size} bytes)")
            raise
        os.makedirs(self.quarantine, exist_ok=True)
        part = os.path.join(self.landing, did + ".part")
        c = None
        try:
            c = agent.conn(timeout=60)
            c.request("GET", "/link/data/" + urllib.parse.quote(str(args.get("data", ""))),
                      headers=agent.headers())
            r = c.getresponse()
            if r.status != 200:
                r.read()
                raise OSError(0, f"the hub answered {r.status}")
            # Never more than declared: copy_stream stops at `size` and checks the SHA-256.
            copy_stream(r.read, part, size=size, expect_sha=sha)
            verdict, detail = self.scan(part)
            if verdict != "clean":
                q = os.path.join(self.quarantine, did)
                os.replace(part, q)
                self.landed(size)
                with open(q + ".json", "w", encoding="utf-8") as f:
                    json.dump({"id": did, "at": int(time.time()), "bytes": size, "sha256": sha,
                               "verdict": verdict, "detail": str(detail)[:200]}, f)
                self.h.log_event("hub", "deposit.quarantined", bytes=size, why=verdict)
                journal(f"deposit {did} quarantined ({verdict}): {size} bytes, sha256 {sha[:16]}..., "
                        f"kept in {self.quarantine}")
                return {"status": 200}, json.dumps({"deposit": "quarantined"}).encode()
            folder = self.h.cfg["_shares"][self.inbox]
            _, outcome = place_file(part, folder, name, "keep_both", sha=sha, mtime=args.get("mtime"))
            # The same content already there under the same
            # name is kept once. The hub is still told "delivered" (it is
            # there), so the answer can't be used to test what the Inbox holds.
            same = outcome == "identical"
            if not same:
                self.landed(size)
            self.h.log_event("hub", "deposit.identical" if same else "deposit.delivered", bytes=size)
            journal(f"deposit {did} " + ("already there (same name and content, kept once)" if same
                                         else "scanned clean and delivered")
                    + f": {size} bytes, sha256 {sha[:16]}...")
            return {"status": 200}, json.dumps({"deposit": "delivered"}).encode()
        except Exception as e:
            # The reason, but never str() of an OS error: that can carry a
            # path, which would have the file's name in it.
            if isinstance(e, OSError):
                why = (f"{type(e).__name__} {errno.errorcode.get(e.errno, e.errno)}" if e.errno
                       else str(e.strerror or type(e).__name__))  # errno 0: our own words, e.g. "the hub answered 502"
            elif type(e).__name__ == "Damaged":
                why = f"Damaged: {str(e)[:120]}"  # byte counts or a fingerprint mismatch, never a name
            else:
                why = type(e).__name__
            journal(f"deposit {did} failed, nothing delivered: {why}")
            raise
        finally:
            with self.lock:
                self.open.pop(did, None)
            if c is not None:
                c.close()
                agent.conns.discard(c)
            if os.path.exists(part):
                os.remove(part)

    # ----- index and search: Published only
    def _walk(self):
        root = self.h.cfg["_shares"][self.published]
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not self.h.hidden(d)]
            rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
            rel_dir = "" if rel_dir == "." else rel_dir
            for n, is_dir in [(d, True) for d in dirnames] + [(f, False) for f in filenames]:
                if is_dir or not self.h.hidden(n):
                    yield (f"{rel_dir}/{n}" if rel_dir else n), n, is_dir, os.path.join(dirpath, n)

    def op(self, op, args):
        if op == "index":
            out = []
            for rel, n, is_dir, full in self._walk():
                if is_dir:
                    continue
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                out.append([self.published, rel, st.st_size, int(st.st_mtime)])
                if len(out) >= 200_000:
                    break
            return {"status": 200}, json.dumps({"files": out}).encode()
        terms = str(args.get("q", "")).lower().split()
        results, deadline = [], time.time() + 5
        if terms:
            for rel, n, is_dir, full in self._walk():
                if all(t in n.lower() for t in terms):
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
                    results.append({"name": n, "share": self.published, "parent": parent, "dir": is_dir,
                                    "size": 0 if is_dir else st.st_size, "mtime": int(st.st_mtime),
                                    "kind": "dir" if is_dir else self.h.kind_of(n)})
                if len(results) >= 150 or time.time() > deadline:
                    break
        return {"status": 200}, json.dumps({"results": results, "truncated": len(results) >= 150}).encode()

    def scan(self, path):
        try:
            return self.h.scanner.scan(path)
        except Exception as e:  # can't be scanned: stays in quarantine
            return "error", type(e).__name__

    def quarantined(self):
        try:
            return sum(1 for n in os.listdir(self.quarantine) if n.endswith(".json"))
        except OSError:
            return 0


def hello_extra(profile):
    return {"profile": PROFILE, "deposit": [profile.inbox], "readonly": [profile.published]}

