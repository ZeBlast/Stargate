"""Linked computers for Stargate.

A laptop (or any other computer) can share some of its folders *into* the
hub, so you can browse them, see photo thumbnails, view files and read
their metadata from the main PC or your phone, without copying anything
onto the PC first.

How it works:
  * The laptop runs this same program in "linked" mode. It doesn't run a
    server and opens no ports. Instead it keeps a few encrypted HTTPS
    connections open *to the hub* (long polling), and the hub passes
    requests down them: "list this folder", "make a thumbnail", "read this
    file's metadata", "send bytes 0-1 MB of this video".
  * The laptop only answers those read-only requests, and only for the
    folders listed in its own config.json. It checks every path itself
    with the same rules as the hub, so even the hub can't reach anything
    else on the laptop, and can't change or delete anything.
  * The laptop trusts the hub by its certificate authority, whose
    fingerprint is part of the one-time link code. The hub trusts the
    laptop by a random 256-bit key (stored only as a hash on the hub).
  * Files are streamed straight through for viewing with "don't store"
    headers. Nothing is written to the hub PC's disk unless you choose
    Copy to PC or Send to…, and those go through the landing zone.
"""
import hashlib
import hmac
import http.client
import ipaddress
import errno
import json
import os
import queue
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.parse

LINK_OPS = ("list", "thumb", "preview", "meta", "file", "search", "hash", "index", "extract",
            "view", "viewpart", "space", "storage", "rehome", "put", "mkdir", "rename", "trash", "delete",
            "restore", "purge", "rotate", "scrub", "snap", "drives", "eject", "viewdone", "viewalive", "cache", "dirsize", "smallcopy")
WRITE_OPS = ("put", "mkdir", "rename", "trash", "delete", "restore", "purge", "rotate")  # only for read-write folders there
# What a linked computer is asked to do waits in line by priority.
# A remote computer answers only a few requests at once (3 for the VM), and
# a photo folder asks for every thumbnail as soon as it opens: clicking a
# file there used to wait behind all of them. Work nobody is looking at
# yet goes after what someone just clicked.
BACKGROUND_OPS = frozenset(("thumb", "dirsize", "index", "extract", "hash", "cache", "viewalive", "scrub", "smallcopy"))
ACTIVE = [0]            # requests this agent is answering right now (for the resource meter)
POLL_WAIT = 25          # seconds the hub holds a poll open
ONLINE_GRACE = 45       # a laptop counts as online this long after its last poll
REPLY_WAIT = 20         # seconds the hub waits for the laptop to start answering
# The outbound channel (vm-outbound): a presence poll is answered every
# HEARTBEAT seconds, and a remote computer silent for REMOTE_GRACE (more
# than two heartbeats) is treated as gone by the hub. The VM side gives up
# on a connection that's silent for POLL_WAIT + 15 = 40 s. (Tests shorten
# the heartbeat with STARGATE_HEARTBEAT.)
HEARTBEAT = max(1, int(os.environ.get("STARGATE_HEARTBEAT") or 20))
REMOTE_GRACE = 2 * HEARTBEAT + 5


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


# ================================================================ hub side

class Pending:
    def __init__(self, op, args):
        self.rid = secrets.token_hex(12)
        self.op, self.args = op, args
        self.got = threading.Event()
        self.done = threading.Event()
        self.meta = None
        self.rfile = None
        self.length = 0

    def read_all(self, limit=16 << 20):
        try:
            if self.length > limit:
                raise ValueError("reply too large")
            return self.rfile.read(self.length)
        finally:
            self.done.set()


class LinkBroker:
    """Keeps track of linked computers and passes requests to them."""

    def __init__(self, state):
        self.state = state               # the hub's State (state.json)
        self.guard = None                # guard(lid, op, args) may refuse (a device's folder rules)
        self.lock = threading.Lock()
        self.queues = {}                 # link id -> PriorityQueue of (priority, order, Pending)
        self.seq = 0
        self.pending = {}                # rid -> Pending
        self.seen = {}                   # link id -> (time of last poll, share names)
        self.codes = {}                  # one-time link codes -> expiry
        self.polling = {}                # link id -> number of polls waiting right now
        self.writable = {}               # link id -> folder names that accept files
        self.offers = {}                 # data id -> (link id, path, expiry): files a linked computer may fetch
        self.virtual = {}                # link id -> an in-process stand-in (a Google Drive account, stargate_cloud)
        self.deposit = {}                # link id -> folder names that take deposits only (outbound-channel computers)
        self.waiting = {}                # link id -> when a computer waiting for approval last called in
        self.idle = threading.Event()    # never set: presence polls wait on it
        for lid, l in (state.data.get("links") or {}).items():
            if l.get("deposit"):
                self.deposit[lid] = set(l["deposit"])

    # cloud accounts answer like a linked computer, from inside the hub --------
    def attach(self, lid, agent):
        with self.lock:
            self.virtual[lid] = agent
            self.writable[lid] = agent.writable()

    def detach(self, lid):
        with self.lock:
            self.virtual.pop(lid, None)
            self.writable.pop(lid, None)

    def is_cloud(self, lid):
        return lid in self.virtual

    def name_of(self, lid):
        a = self.virtual.get(lid)
        return a.name if a else self.links().get(lid, {}).get("name", "Computer")

    # linking -----------------------------------------------------------
    def new_code(self, remote=False):
        return new_link_code(self.state, remote=remote)

    def codes_open(self, remote=False):
        self.state.reload()
        now = time.time()
        return any(t > now for t in (self.state.data.get(_codes_key(remote)) or {}).values())

    def join(self, code, name, remote=False, phone=None):
        # One-time link codes live (hashed) in state.json, so the Stargate
        # app and the command line can make them too. A code made for the
        # outbound channel works only there, and a home-network code only at home.
        with self.state.lock:
            self.state.reload(force=True)
            exp = (self.state.data.get(_codes_key(remote)) or {}).pop(sha(str(code or "")), 0)
            self.state.save()
        if exp < time.time():
            return None
        lid = secrets.token_hex(4)
        token = secrets.token_urlsafe(32)
        rec = {"name": (str(name or "Computer").strip() or "Computer")[:40],
               "token_hash": sha(token), "created": int(time.time())}
        if remote:
            # Linked over the outbound channel: nothing is asked of it until the
            # owner approves it on the hub (PIN and step-up).
            rec.update(remote=True, pending=True)
        if phone:
            rec["phone"] = str(phone)  # the paired phone whose folders these are
        with self.state.lock:
            self.state.reload(force=True)
            self.state.data.setdefault("links", {})[lid] = rec
            self.state.save()
        return lid, token

    def set_phones(self, found):
        """{link id: device id}: older links learn their phone."""
        if not found:
            return
        with self.state.lock:
            self.state.reload(force=True)
            for lid, dev in found.items():
                l = self.state.data.get("links", {}).get(lid)
                if l is not None and not l.get("phone"):
                    l["phone"] = dev
            self.state.save()

    def is_remote(self, lid):
        return bool(self.links().get(lid, {}).get("remote"))

    def is_pending(self, lid):
        return bool(self.links().get(lid, {}).get("pending"))

    def approve(self, lid):
        with self.state.lock:
            self.state.reload(force=True)
            l = self.state.data.get("links", {}).get(lid)
            if not l or not l.get("pending"):
                return False
            l.pop("pending", None)
            l["approved_at"] = int(time.time())
            self.state.save()
        return True

    def links(self):
        self.state.reload()
        return dict(self.state.data.get("links", {}))

    def auth(self, header):
        """'Link <id>.<key>' -> link id, or None."""
        if not header or not header.startswith("Link "):
            return None
        lid, _, token = header[5:].strip().partition(".")
        link = self.links().get(lid)
        if link and hmac.compare_digest(link["token_hash"], sha(token)):
            return lid
        return None

    def unlink(self, lid):
        with self.state.lock:
            self.state.reload(force=True)
            gone = self.state.data.get("links", {}).pop(lid, None)
            self.state.save()
        with self.lock:
            self.seen.pop(lid, None)
            self.deposit.pop(lid, None)
            self.waiting.pop(lid, None)
        return bool(gone)

    def summary(self, include_cloud=True):
        now = time.time()
        out = []
        for lid, l in self.links().items():
            t, shares = self.seen.get(lid, (0, []))
            if l.get("remote"):
                online = now - t < REMOTE_GRACE  # its presence poll calls in every HEARTBEAT seconds
            else:
                online = now - t < ONLINE_GRACE and (self.polling.get(lid, 0) > 0 or now - t < 5)
            rec = {"id": lid, "name": l["name"], "online": online and not l.get("pending"), "shares": shares,
                   "writable": sorted(self.writable.get(lid, ())),
                   "created": l.get("created", 0), "last_seen": int(t) or None, "phone": l.get("phone")}
            if l.get("remote"):
                w = self.waiting.get(lid, 0)
                rec.update(remote=True, pending=bool(l.get("pending")), deposit=sorted(self.deposit.get(lid, ())),
                           waiting_online=bool(l.get("pending")) and now - w < ONLINE_GRACE,
                           overlay_ip=l.get("overlay_ip"), overlay_name=l.get("overlay_name"))
            out.append(rec)
        if include_cloud:
            out += [a.summary() for a in list(self.virtual.values())]
        out.sort(key=lambda x: (bool(x.get("cloud")), x["name"].lower()))
        return out

    # traffic -------------------------------------------------------------
    def poll(self, lid, shares, writable=(), deposit=(), presence=False):
        """One long poll from a linked computer. presence: the outbound
        channel's heartbeat connection, which never carries a request, so
        a big transfer on the others can't hold up "it's still there"."""
        grew = False
        with self.lock:
            self.seen[lid] = (time.time(), [str(s)[:80] for s in shares][:50])
            self.writable[lid] = {str(s)[:80] for s in writable if s in shares}
            if lid in self.deposit or deposit:
                # Once a computer said a folder is deposit-only, it stays so on
                # the hub for good (state.json), whatever later polls say.
                new = self.deposit.get(lid, set()) | {str(s)[:80] for s in deposit if s in shares}
                grew = new != self.deposit.get(lid)
                self.deposit[lid] = new
            q = self.queues.setdefault(lid, queue.PriorityQueue())
            self.polling[lid] = self.polling.get(lid, 0) + 1
        if grew:
            with self.state.lock:
                self.state.reload(force=True)
                l = self.state.data.get("links", {}).get(lid)
                if l is not None:
                    l["deposit"] = sorted(self.deposit[lid])
                    self.state.save()
        if presence:
            try:
                self.idle.wait(HEARTBEAT)
            finally:
                with self.lock:
                    self.polling[lid] -= 1
                    self.seen[lid] = (time.time(), self.seen[lid][1])
            return None
        try:
            end = time.time() + POLL_WAIT
            while True:
                _, _, p = q.get(timeout=max(0.01, end - time.time()))
                with self.lock:
                    wanted = p.rid in self.pending
                if wanted:
                    break
                # whoever asked has given up (it timed out): don't send it on
        except queue.Empty:
            return None
        finally:
            with self.lock:
                self.polling[lid] -= 1
        with self.lock:
            self.seen[lid] = (time.time(), self.seen[lid][1])
        return p

    def call(self, lid, op, args, wait=REPLY_WAIT):
        """Send one request to a linked computer and wait until it starts
        answering. The caller must read the reply (or call done.set())."""
        if self.guard is not None:
            self.guard(lid, op, args)
        agent = self.virtual.get(lid)
        if agent is not None:
            if not agent.online() and agent.state != "unknown":
                raise LinkOffline(agent.problem or "Google Drive can't be reached right now")
            return agent.call(op, args)
        if self.is_pending(lid):
            raise LinkOffline("Waiting for your approval (Devices)")
        remote = self.is_remote(lid)
        t, _ = self.seen.get(lid, (0, []))
        idle = time.time() - t
        if (remote and idle > REMOTE_GRACE) or (not remote and (idle > ONLINE_GRACE or (idle > 5 and not self.polling.get(lid)))):
            raise LinkOffline()
        p = Pending(op, args)
        with self.lock:
            self.pending[p.rid] = p
            q = self.queues.setdefault(lid, queue.PriorityQueue())
            self.seq += 1
            seq = self.seq
        p.lid = lid
        q.put((1 if op in BACKGROUND_OPS else 0, seq, p))
        # Wait in short steps: a computer that vanished (its other poll threads
        # stopped calling in) is given up on at once, not after the whole wait.
        end = time.time() + wait
        while not p.got.wait(min(2, max(0.01, end - time.time()))):
            idle = time.time() - self.seen.get(lid, (0, []))[0]
            # A remote computer's heartbeat stopping means its channel is gone,
            # even if a dead poll is still counted here.
            gone = idle > REMOTE_GRACE if remote else (idle > ONLINE_GRACE and not self.polling.get(lid))
            if gone or time.time() >= end:
                with self.lock:
                    self.pending.pop(p.rid, None)
                raise LinkOffline()
        return p

    def offer(self, lid, path, ttl=3600):
        """Let one linked computer download one file from the hub once (used
        when the hub sends a file to a read-write folder on that computer)."""
        did = secrets.token_urlsafe(18)
        with self.lock:
            now = time.time()
            self.offers = {k: v for k, v in self.offers.items() if v[2] > now}
            self.offers[did] = (lid, path, now + ttl)
        return did

    def take_offer(self, lid, did):
        with self.lock:
            o = self.offers.pop(did, None)
        if not o or o[0] != lid or o[2] < time.time():
            return None
        return o[1]

    def take_reply(self, lid, rid):
        with self.lock:
            p = self.pending.pop(rid, None)
        if p is None or getattr(p, "lid", None) != lid:
            return None
        return p

    def call_json(self, lid, op, args, wait=REPLY_WAIT):
        p = self.call(lid, op, args, wait)
        data = json.loads(p.read_all() or b"{}")
        if p.meta.get("status", 200) >= 400:
            raise LinkError(p.meta.get("status"), data.get("error") or "The other computer refused")
        return data


def _codes_key(remote):
    return "remote_link_codes" if remote else "link_codes"


def new_link_code(state, ttl=600, remote=False):
    code = secrets.token_urlsafe(18)
    key = _codes_key(remote)
    with state.lock:
        state.reload(force=True)
        now = time.time()
        codes = {h: t for h, t in (state.data.get(key) or {}).items() if t > now}
        codes[sha(code)] = now + ttl
        state.data[key] = codes
        state.save()
    return code


class LinkOffline(Exception):
    pass


class _Wait(Exception):
    """Linked, waiting for the owner's approval on the hub."""


class LinkError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status


# ================================================================ laptop side

def _is_private_host(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost" or host.endswith(".local")
    return ip.is_private or ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")


class LinkAgent:
    """Runs on the laptop. Answers the hub's read-only requests for the
    folders in this computer's config.json."""
    profile = None   # stargate_remote.Profile on a computer that can only dial out (vm-outbound)

    def __init__(self, hub, link, threads=6, profile=None):
        self.h = hub                        # namespace with cfg, resolve, kind_of, thumbnail, ...
        self.profile = profile              # stargate_remote.Profile for a computer that can only dial out
        self.url = link["hub"]
        u = urllib.parse.urlsplit(self.url)
        self.host, self.port = u.hostname, u.port or 443
        self.auth = f"Link {link['id']}.{link['token']}"
        self.ca_file = link["ca_file"]
        d = os.path.dirname(link["ca_file"])
        self.cert_file, self.key_file = os.path.join(d, "link-cert.pem"), os.path.join(d, "link-key.pem")
        self.ctx = self.make_ctx()
        self.threads = profile.connections if profile else threads
        self.stop = threading.Event()
        self.status = "starting"
        self.version_warning = None  # set when the hub runs another major version
        self.conns = set()

    def writable_list(self):
        """Folders the hub may change: the ones chosen here, plus external
        drives the hub approved as read-write."""
        if self.profile:
            return self.profile.writable()  # the Inbox, and only for deposits
        return list(self.h.cfg.get("writable") or []) + list(self.h.cfg.get("_drive_rw") or [])

    def log(self, msg):
        print("  " + msg, flush=True)

    def make_ctx(self):
        """Checks the hub's certificate, and shows this computer's own
        certificate (mutual TLS) once it has one."""
        ctx = ssl.create_default_context(cafile=self.ca_file)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        if os.path.exists(self.cert_file) and os.path.exists(self.key_file):
            ctx.load_cert_chain(self.cert_file, self.key_file)
        return ctx

    def ensure_cert(self):
        """Get this computer's certificate (links made before certificates
        existed) or renew it when it has under 60 days left. The key is made
        here and never leaves this computer."""
        import stargate_mtls
        left = stargate_mtls.cert_days_left(self.cert_file) if os.path.exists(self.key_file) else None
        if left is not None and left > stargate_mtls.LINK_RENEW_DAYS:
            return False
        key_pem, csr = stargate_mtls.make_csr()
        r = self.post_json("/link/cert", {"csr": csr})
        if not r.get("cert"):
            return False
        save_link_cert(os.path.dirname(self.ca_file), r["cert"], key_pem)
        self.ctx = self.make_ctx()
        self.log("Got a new certificate from the hub." if left is None else "Renewed this computer's certificate.")
        for c in list(self.conns):  # reconnect with it
            try:
                c.close()
            except OSError:
                pass
        return True

    def start(self):
        """Run in background threads (for the Connect window)."""
        for i in range(self.threads):
            threading.Thread(target=self.loop, name=f"stargate-link-{i}", daemon=True).start()
        if self.profile:
            # The outbound channel's heartbeat: its own connection, never
            # given a request, so presence keeps flowing during big transfers.
            threading.Thread(target=self.loop, args=(True,), name="stargate-link-presence", daemon=True).start()
        threading.Thread(target=self.maintain_loop, name="stargate-link-maintain", daemon=True).start()

    def maintain_loop(self):
        """Certificates (this computer's, and away mode's) are checked when
        the link comes up, and every 6 hours after."""
        while not self.stop.wait(6 * 3600):
            if self.status == "online" and getattr(self.h, "maintain", None):
                try:
                    self.h.maintain(self)
                except Exception as e:
                    self.log(f"Certificate check failed: {e}")

    def conn(self, timeout=POLL_WAIT + 15):
        if self.profile:
            c = self.profile.connect(self.host, self.port, self.ctx, timeout)
        else:
            c = http.client.HTTPSConnection(self.host, self.port, context=self.ctx, timeout=timeout)
        self.conns.add(c)
        return c

    def shutdown(self):
        """Stop sharing now: drop every open connection to the hub."""
        self.stop.set()
        for c in list(self.conns):
            try:
                if c.sock:
                    c.sock.shutdown(socket.SHUT_RDWR)
                c.close()
            except OSError:
                pass
        self.status = "stopped"

    def headers(self, extra=None):
        h = {"Authorization": self.auth, "X-Stargate": "1", "Host": f"{self.host}:{self.port}",
             "User-Agent": "Stargate-Link"}
        if extra:
            h.update(extra)
        return h

    def run(self):
        self.start()
        while not self.stop.is_set():
            time.sleep(1)

    def _hello_extra(self):
        if self.profile:
            import stargate_remote
            return stargate_remote.hello_extra(self.profile)
        return {}

    def _pending(self, r):
        """A computer linked over the outbound channel waits for the owner's
        approval on the hub before anything is asked of it."""
        if self.status != "pending":
            self.status = "pending"
            self.log("Linked, and waiting for approval on the hub (Devices). Checking again in a while.")

    def _delay(self, n):
        if self.profile:
            return self.profile.backoff(n)
        return min(2 ** n, 30)

    def loop(self, presence=False):
        backoff = 1
        tries = 0
        c = None
        while not self.stop.is_set():
            try:
                if c is None:
                    c = self.conn()
                if self.status != "online":
                    # A quick hello first, so "connected" shows at once rather
                    # than after the first long poll.
                    c.request("POST", "/link/hello", body=b"", headers=self.headers(
                        {"Content-Length": "0", "X-Stargate-Version": str(getattr(self.h, "version", ""))}))
                    r = c.getresponse()
                    hello_reply = r.read()
                    if r.status == 200 and getattr(self.h, "version_mismatch", None):
                        try:
                            warn = self.h.version_mismatch(json.loads(hello_reply or b"{}").get("version"))
                        except ValueError:
                            warn = None
                        if warn and warn != self.version_warning:
                            self.log("Version check: " + warn)
                        self.version_warning = warn
                    if r.status == 401:
                        self.status = "unlinked"
                        self.log("The hub no longer accepts this computer (it was unlinked). Link it again.")
                        self.stop.set()
                        return
                    if r.status == 403 and json.loads(hello_reply or b"{}").get("pending"):
                        self._pending(r)
                        raise _Wait()
                    if r.status == 200 and self.status != "online":
                        self.status = "online"
                        self.log(f"Connected to the hub at {self.url}. Your shared folders are visible there.")
                        if getattr(self.h, "maintain", None):
                            threading.Thread(target=self.h.maintain, args=(self,), daemon=True).start()
                hello = {"shares": list(self.h.cfg["_shares"].keys()), "writable": self.writable_list(),
                         **self._hello_extra()}
                if presence:
                    hello["presence"] = True
                if getattr(self.h, "volumes", None):
                    hello["volumes"] = self.h.volumes()  # external drives plugged in here (no paths)
                if self.h.cfg.get("away_mode") and self.h.cfg.get("away_share") in self.h.cfg["_shares"]:
                    hello["away_share"] = self.h.cfg["away_share"]  # the hub copies these home
                body = json.dumps(hello).encode()
                c.request("POST", "/link/poll", body=body, headers=self.headers({"Content-Type": "application/json"}))
                r = c.getresponse()
                data = r.read()
                if r.status == 401:
                    self.status = "unlinked"
                    self.log("The hub no longer accepts this computer (it was unlinked). Link it again.")
                    self.stop.set()
                    return
                if r.status == 403 and json.loads(data or b"{}").get("pending"):
                    self._pending(r)
                    raise _Wait()
                if r.status == 410:
                    # The hub switched to another computer: its old address says where.
                    moved = (json.loads(data or b"{}") or {}).get("moved")
                    if moved and self.rehome(moved):
                        raise OSError("the hub moved")
                if r.status != 200:
                    raise OSError(f"hub answered {r.status}")
                if self.status != "online":
                    self.status = "online"
                    self.log(f"Connected to the hub at {self.url}. Your shared folders are visible there.")
                backoff = 1
                tries = 0
                req = json.loads(data or b"{}")
                if req.get("rid") and not presence:
                    self.answer(c, req)
            except _Wait:
                # Approval pending: keep the connection, ask again in a while.
                if self.stop.wait(self._delay(min(tries, 3))):
                    return
                tries += 1
                continue
            except (OSError, ssl.SSLError, http.client.HTTPException, ValueError) as e:
                if isinstance(e, ssl.SSLCertVerificationError):
                    # Not the hub this computer was linked to (its CA is pinned): it
                    # is sent nothing, and nothing it asks is answered.
                    if self.status != "wrong-hub":
                        self.status = "wrong-hub"
                        self.log("The server at the hub's address isn't the hub this computer was linked to "
                                 "(certificate verify failed). Not talking to it; trying again later.")
                elif self.status != "offline" and backoff >= 2:  # one dropped connection is normal
                    self.status = "offline"
                    self.log(f"Can't reach the hub ({type(e).__name__}). Retrying in the background...")
                try:
                    if c:
                        c.close()
                        self.conns.discard(c)
                except Exception:
                    pass
                c = None
                if self.stop.is_set():
                    return
                self.stop.wait(self._delay(tries) if self.profile else backoff)
                tries += 1
                backoff = min(backoff * 2, 30)

    def rehome(self, url):
        """Follow the hub to its new computer. Only to an https address on the
        home network, and the new hub must still prove it holds the same
        certificate authority (every connection checks it)."""
        url = str(url or "").rstrip("/")
        if self.profile:
            return False  # an outbound-only computer talks to the one hub address it was linked to
        if not url.startswith("https://") or not _is_private_host(url) or url == self.url:
            return False
        u = urllib.parse.urlsplit(url)
        self.url, self.host, self.port = url, u.hostname, u.port or 443
        if getattr(self.h, "save_link_hub", None):
            try:
                self.h.save_link_hub(url)
            except OSError:
                pass
        self.log(f"The hub moved to {url}. Connecting there.")
        for c in list(self.conns):
            try:
                c.close()
            except OSError:
                pass
        return True

    def op_rehome(self, args):
        url = str(args.get("url") or "")
        threading.Timer(0.5, self.rehome, args=(url,)).start()
        return {"status": 200}, b'{"ok": true}'

    def leave(self):
        """Tell the hub to forget this computer (used by Unlink)."""
        c = self.conn(timeout=10)
        c.request("POST", "/link/leave", body=b"", headers=self.headers({"Content-Length": "0"}))
        c.getresponse().read()

    def post_json(self, path, obj, timeout=30):
        c = self.conn(timeout=timeout)
        try:
            c.request("POST", path, body=json.dumps(obj).encode(), headers=self.headers({"Content-Type": "application/json"}))
            r = c.getresponse()
            data = json.loads(r.read() or b"{}")
        finally:
            c.close()
            self.conns.discard(c)
        if r.status != 200:
            raise OSError(data.get("error") or f"hub answered {r.status}")
        return data

    def pairing_url(self):
        """A one-time link that opens the hub in this computer's browser,
        already paired."""
        c = self.conn(timeout=15)
        c.request("POST", "/link/pair", body=b"", headers=self.headers({"Content-Length": "0"}))
        r = c.getresponse()
        data = json.loads(r.read() or b"{}")
        if r.status != 200:
            raise OSError(data.get("error") or f"hub answered {r.status}")
        return data["url"]

    # requests ------------------------------------------------------------
    def answer(self, c, req):
        ACTIVE[0] += 1
        try:
            self._answer(c, req)
        finally:
            ACTIVE[0] -= 1

    def _answer(self, c, req):
        op, args = req.get("op"), req.get("args") or {}
        try:
            if op not in LINK_OPS:
                raise PermissionError("Not allowed")
            if self.profile:
                self.profile.allow(op, args)
            if op in WRITE_OPS and str(args.get("share", "")) not in self.writable_list():
                raise PermissionError("That folder is read only on the other computer")
            if self.profile and op in ("index", "search"):
                meta, body = self.profile.op(op, args)  # Published only, never the Inbox
            elif self.profile and str(args.get("share", "")) == self.profile.inbox:
                if op == "put":
                    meta, body = self.profile.deposit(self, args)
                else:  # space
                    self.profile.space(int(args.get("size") or 0))
                    meta, body = {"status": 200}, b'{"ok": true, "warn": []}'
            else:
                meta, body = getattr(self, "op_" + op)(args)
        except (self.h.PathError, PermissionError) as e:
            meta, body = {"status": 403}, json.dumps({"error": str(e) or "Not allowed"}).encode()
        except FileNotFoundError:
            meta, body = {"status": 404}, json.dumps({"error": "Not found on the other computer"}).encode()
        except FileExistsError:
            meta, body = {"status": 409}, json.dumps({"error": "Something with that name is already there"}).encode()
        except self.h.Damaged as e:
            meta, body = {"status": 422}, json.dumps({"error": f"Arrived damaged ({e}), not saved"}).encode()
        except OSError as e:
            st = 507 if e.errno == errno.ENOSPC else 500  # 507: won't fit (disk or folder limit)
            meta, body = {"status": st}, json.dumps({"error": e.strerror or "Couldn't read it"}).encode()
        self.send_reply(c, req["rid"], meta, body)

    def send_reply(self, c, rid, meta, body):
        """body is bytes, or (path, start, length) to stream from a file."""
        if isinstance(body, tuple):
            path, start, length = body
        else:
            length = len(body)
        hdr = self.headers({"X-Reply": urllib.parse.quote(json.dumps(meta)), "Content-Length": str(length),
                            "Content-Type": "application/octet-stream"})
        c.putrequest("POST", f"/link/reply/{rid}", skip_host=True, skip_accept_encoding=True)
        for k, v in hdr.items():
            c.putheader(k, v)
        c.endheaders()
        if isinstance(body, tuple):
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    c.send(chunk)
                    left -= len(chunk)
        elif body:
            c.send(body)
        # The hub answers once the bytes have been passed on to the viewer,
        # which can take a while for a big download.
        c.sock.settimeout(3600)
        r = c.getresponse()
        c.sock.settimeout(POLL_WAIT + 15)
        r.read()

    def path(self, args):
        share = str(args.get("share", ""))
        if share not in self.h.cfg["_shares"]:
            raise self.h.PathError("Unknown folder")
        return self.h.resolve(share, str(args.get("path", "")))

    def op_list(self, args):
        full = self.path(args)
        if not os.path.isdir(full):
            raise FileNotFoundError
        entries = []
        with os.scandir(full) as it:
            for e in it:
                if self.h.hidden(e.name):
                    continue
                try:
                    st = e.stat()
                    is_dir = e.is_dir()
                except OSError:
                    continue
                entries.append({"name": e.name, "dir": is_dir, "size": 0 if is_dir else st.st_size,
                                "mtime": int(st.st_mtime), "kind": "dir" if is_dir else self.h.kind_of(e.name)})
        return {"status": 200}, json.dumps({"entries": entries}).encode()

    def op_dirsize(self, args):
        """Folder sizes (everything inside added up) for the hub's list."""
        share = str(args.get("share", ""))
        if share not in self.h.cfg["_shares"]:
            raise FileNotFoundError
        names = [str(n) for n in (args.get("names") or [])][:400]
        r = self.h.dir_sizes(share, str(args.get("path", "")).strip("/"), names) if getattr(self.h, "dir_sizes", None) else {"sizes": {}}
        return {"status": 200}, json.dumps(r).encode()

    def op_meta(self, args):
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        return {"status": 200}, json.dumps(self.h.read_metadata(full)).encode()

    def op_search(self, args):
        return {"status": 200}, json.dumps(self.h.search_local(str(args.get("q", "")), limit=150)).encode()

    def op_thumb(self, args):
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        ext = os.path.splitext(full)[1].lower()
        if self.h.have_pil and ext in self.h.thumbable:
            try:
                t = self.h.thumbnail(full)
                return {"status": 200, "ctype": "image/jpeg", "size": len(t), "thumbnail": True}, t
            except Exception:
                pass
        return self.op_file({**args, "range": None})

    def op_preview(self, args):
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        if not getattr(self.h, "preview_of", None):
            return self.op_file({**args, "range": None})
        src, ctype = self.h.preview_of(full)
        if isinstance(src, bytes):  # a screen-size copy, kept encrypted until the viewer closes
            return {"status": 200, "ctype": ctype, "size": len(src), "name": os.path.basename(full)}, src
        size = os.path.getsize(src)
        return {"status": 200, "ctype": ctype, "size": size, "name": os.path.basename(full)}, (src, 0, size)

    def op_smallcopy(self, args):
        """A copy of a photo, quality 95, made in memory; nothing is kept
        here: 512 px for the hub's smart search, or up to 2048 ("px") for
        Text in photos. The answer says the size it was made for."""
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        fn = getattr(self.h, "small_copy", None)
        try:
            px = max(256, min(2048, int(args.get("px") or 512)))
        except (TypeError, ValueError):
            px = 512
        try:
            data = fn(full, px) if fn else None
        except Exception:  # noqa: BLE001 - not a photo, or one Pillow can't read
            data = None
        if not data:
            return {"status": 415}, json.dumps({"error": "Not a photo this computer can read"}).encode()
        return {"status": 200, "ctype": "image/jpeg", "size": len(data), "px": px}, data

    def op_viewdone(self, args):
        """The viewer on the hub closed: remove what it needed here."""
        full = self.path(args)
        fn = getattr(self.h, "view_done", None)
        return {"status": 200}, json.dumps({"removed": fn(full) if fn else 0}).encode()

    def op_viewalive(self, args):
        vc = getattr(self.h, "viewcache", None)
        if vc:
            vc().touch(self.path(args))
        return {"status": 200}, b"{}"

    def op_cache(self, args):
        """Sizes of this computer's cache, clear part of it, or set its cap."""
        fn = getattr(self.h, "cache_op", None)
        return {"status": 200}, json.dumps(fn(args) if fn else {}).encode()

    # in-browser viewing: this computer reads its own file (stargate_view)
    def _view(self):
        v = getattr(self.h, "view", None)
        if not v:
            raise FileNotFoundError  # an older Stargate on this computer
        return v

    def op_view(self, args):
        full = self.path(args)
        return {"status": 200}, json.dumps(self._view().view(full)).encode()

    def op_viewpart(self, args):
        full = self.path(args)
        data, ctype = self._view().view_part(full, int(args.get("part", 0)))
        return {"status": 200, "ctype": ctype, "size": len(data), "name": os.path.basename(full)}, data

    def op_file(self, args):
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        ctype = self.h.mimetypes.guess_type(full)[0] or "application/octet-stream"
        name = os.path.basename(full)
        if args.get("clean") and self.h.cfg.get("strip_metadata", True):
            data = self.h.clean_image(full, ctype)
            if data is not None:
                return {"status": 200, "ctype": ctype, "size": len(data), "name": name, "cleaned": True}, data
        return self._ranged(full, args, ctype, name)

    def _ranged(self, full, args, ctype, name):
        st = os.stat(full)
        size = st.st_size
        etag = f'"{st.st_mtime_ns:x}-{size:x}"'
        start, end, status = 0, size - 1, 200
        rng = args.get("range")
        if rng and str(rng).startswith("bytes=") and size > 0:
            a, _, b = str(rng)[6:].split(",")[0].partition("-")
            try:
                if a == "":
                    start = max(0, size - int(b))
                else:
                    start = int(a)
                    end = min(int(b), size - 1) if b else size - 1
                if start > end or start >= size:
                    raise ValueError
                status = 206
            except ValueError:
                return {"status": 416, "size": size}, b""
        length = end - start + 1 if size else 0
        if args.get("head"):
            length = 0
        meta = {"status": status, "ctype": ctype, "size": size, "start": start, "end": end, "etag": etag, "name": name,
                "mtime": int(st.st_mtime)}
        return meta, (full, start, length)

    # fingerprints, for "already on the PC" badges and duplicate checks -----
    def op_hash(self, args):
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        return {"status": 200}, json.dumps({"sha256": self.h.hashes.get(full), "size": os.path.getsize(full)}).encode()

    def op_index(self, args):
        """Every file in the shared folders: [folder, path, size, mtime]."""
        out, limit = [], 200_000
        for share, root in self.h.cfg["_shares"].items():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not self.h.hidden(d)]
                rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
                rel_dir = "" if rel_dir == "." else rel_dir
                for n in filenames:
                    if self.h.hidden(n):
                        continue
                    try:
                        st = os.stat(os.path.join(dirpath, n))
                    except OSError:
                        continue
                    out.append([share, f"{rel_dir}/{n}" if rel_dir else n, st.st_size, int(st.st_mtime)])
                    if len(out) >= limit:
                        break
        return {"status": 200}, json.dumps({"files": out, "truncated": len(out) >= limit}).encode()

    def op_extract(self, args):
        """For the hub's search: when a photo was taken, and (only if the hub
        asks and this computer allows it) the words inside a document."""
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        allow = bool(args.get("text")) and self.h.cfg.get("share_contents_for_search", True)
        r = self.h.extract(full, allow)
        if not args.get("gps"):
            r.pop("gps", None)  # where a photo was taken goes to the hub only while its Places is on
        return {"status": 200}, json.dumps(r).encode()

    def op_snap(self, args):
        """Every file below a folder, [path, size, mtime], for pipelines
        (what's there, and what's new in a watched folder)."""
        full = self.path(args)
        if not os.path.isdir(full):
            raise FileNotFoundError
        snap = self.h.snapshot(full)
        return {"status": 200}, json.dumps({"files": [[p, s, m] for p, (s, m) in snap.items()]}).encode()

    # external drives: the hub says which may be shared ------------------
    def op_drives(self, args):
        vols = self.h.set_drives(args.get("approvals") or {}) if getattr(self.h, "set_drives", None) else []
        return {"status": 200}, json.dumps({"volumes": vols}).encode()

    def op_eject(self, args):
        if not getattr(self.h, "eject", None):
            raise PermissionError("Not allowed")
        ok, msg = self.h.eject(str(args.get("id") or ""))
        return {"status": 200}, json.dumps({"ok": ok, "message": msg}).encode()

    # storage: this computer guards its own drive and folder limits -------
    def op_space(self, args):
        self.path(args)
        warn = self.h.space_check(str(args.get("share", "")), str(args.get("path", "")).strip("/"), int(args.get("size") or 0))
        return {"status": 200}, json.dumps({"ok": True, "warn": warn}).encode()

    def op_storage(self, args):
        return {"status": 200}, json.dumps(self.h.storage_report()).encode()

    # read-write folders ----------------------------------------------------
    def op_put(self, args):
        """Fetch a file the hub offers and save it here, checked and in one step."""
        from stargate_jobs import copy_stream, place_file, temp_name
        folder = self.path(args)
        if not os.path.isdir(folder):
            raise FileNotFoundError
        name = self.h.safe_filename(args.get("name"))
        size, sha = int(args.get("size", -1)), str(args.get("sha256") or "")
        if getattr(self.h, "space_check", None) and size > 0:
            self.h.space_check(str(args.get("share", "")), str(args.get("path", "")).strip("/"), size)
        tmp = temp_name(folder, name)
        c = self.conn(timeout=60)
        try:
            c.request("GET", "/link/data/" + urllib.parse.quote(str(args.get("data", ""))), headers=self.headers())
            r = c.getresponse()
            if r.status != 200:
                r.read()
                raise OSError(0, f"the hub answered {r.status}")
            copy_stream(r.read, tmp, size=size if size >= 0 else None, expect_sha=sha or None)
            final, outcome = place_file(tmp, folder, name, args.get("policy") or "keep_both", args.get("new_name") and
                                        self.h.safe_filename(args.get("new_name")), sha=sha or None,
                                        mtime=args.get("mtime"), trash=self.h.trash, hashes=self.h.hashes)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        finally:
            c.close()
            self.conns.discard(c)
        return {"status": 200}, json.dumps({"name": os.path.basename(final), "outcome": outcome}).encode()

    def op_mkdir(self, args):
        parent = self.path(args)
        name = self.h.safe_filename(args.get("name"))
        os.makedirs(os.path.join(parent, name), exist_ok=True)
        return {"status": 200}, b'{"ok": true}'

    def op_rename(self, args):
        full = self.path(args)
        if full == self.path({**args, "path": ""}):
            raise PermissionError("Can't rename a shared folder itself")
        target = os.path.join(os.path.dirname(full), self.h.safe_filename(args.get("name")))
        if os.path.exists(target):
            raise FileExistsError
        os.rename(full, target)
        return {"status": 200}, json.dumps({"name": os.path.basename(target)}).encode()

    def op_scrub(self, args):
        """This computer's part of the weekly integrity check. Reports what
        the last few files showed and checks the next few in the background."""
        import stargate_scrub
        if getattr(self, "scrubber", None) is None:
            self.scrubber = stargate_scrub.Background(stargate_scrub.Walker(
                lambda: self.h.cfg["_shares"], self.h.hashes, self.h.hidden))
        try:
            self.scrubber.walker.every = max(1.0, float(args.get("every") or stargate_scrub.WEEK))
        except (TypeError, ValueError):
            pass
        res = self.scrubber.poll(max(1, min(int(args.get("budget") or 4), 50)))
        return {"status": 200}, json.dumps(res).encode()

    def op_rotate(self, args):
        """Rotate a photo here, where it lives (JPEG: lossless)."""
        import stargate_rotate
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        try:
            r = stargate_rotate.rotate_file(full, str(args.get("dir", "")))
        except stargate_rotate.CantRotate as e:
            return {"status": 400}, json.dumps({"error": str(e)}).encode()
        try:
            self.h.hashes.forget(full)
            self.h.hashes.get(full)  # the new fingerprint, so a scrub doesn't mistake it for damage
        except OSError:
            pass
        return {"status": 200}, json.dumps({"ok": True, **r}).encode()

    def op_trash(self, args):
        """Into Stargate's Trash in this shared folder (hidden, same disk),
        so the hub's Trash page can put it back; the Recycle Bin if that fails."""
        import stargate_trash
        full = self.path(args)
        root = self.path({**args, "path": ""})
        if full == root:
            raise PermissionError("Can't delete a shared folder itself")
        try:
            tid, size, is_dir = stargate_trash.move_in(root, full)
            return {"status": 200}, json.dumps({"ok": True, "id": tid, "size": size, "dir": is_dir}).encode()
        except OSError:
            pass
        if not self.h.trash:
            raise PermissionError("Deleting here needs the send2trash package on that computer (pip install send2trash)")
        size, is_dir = stargate_trash.tree_size(full), os.path.isdir(full)
        self.h.trash(full)
        return {"status": 200}, json.dumps({"ok": True, "size": size, "dir": is_dir}).encode()

    def op_restore(self, args):
        import stargate_trash
        root = self.path({**args, "path": ""})
        folder = self.path(args)
        name = stargate_trash.restore(root, str(args.get("id", "")), folder, str(args.get("policy") or "ask"),
                                     trash_old=self.h.trash)
        return {"status": 200}, json.dumps({"ok": True, "name": name}).encode()

    def op_purge(self, args):
        import stargate_trash
        root = self.path({**args, "path": ""})
        stargate_trash.purge(root, str(args.get("id", "")), to_bin=self.h.trash if args.get("to_bin") else None)
        return {"status": 200}, b'{"ok": true}'

    def op_delete(self, args):
        """Delete a file straight away (no Recycle Bin): only for the original
        of a file the hub has already moved and checked, when you've chosen
        that in Storage. Folders are never deleted this way."""
        full = self.path(args)
        if not os.path.isfile(full):
            raise FileNotFoundError
        os.remove(full)
        return {"status": 200}, b'{"ok": true}'


def parse_link_code(text):
    """Accepts the one-paste code (FH1-...) or the whole --link command.
    Returns (hub_url, code, fingerprint)."""
    import base64
    text = (text or "").strip()
    for word in text.split():
        if word.startswith("FH1-"):
            raw = word[4:] + "=" * (-len(word[4:]) % 4)
            try:
                d = json.loads(base64.urlsafe_b64decode(raw))
                return d["h"], d["c"], d["f"]
            except (ValueError, KeyError):
                raise ValueError("That link code looks damaged. Copy it again from the hub.")
    parts = text.split()
    if "--link" in parts:
        i = parts.index("--link")
        if len(parts) >= i + 4:
            return parts[i + 1], parts[i + 2], parts[i + 3]
    raise ValueError("Paste the link code from the hub (Menu › Devices › Link a computer).")


def save_link_cert(secrets_dir, cert_pem, key_pem):
    for fname, data in (("link-key.pem", key_pem), ("link-cert.pem", cert_pem)):
        path = os.path.join(secrets_dir, fname)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data.encode() if isinstance(data, str) else data)
            f.flush()
            os.fsync(f.fileno())
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def _connect(host, port, ctx, timeout, proxy=None):
    if proxy:  # an outbound-only computer: only ever through its CONNECT proxy
        c = http.client.HTTPSConnection(proxy[0], proxy[1], context=ctx, timeout=timeout)
        c.set_tunnel(host, port)
        return c
    return http.client.HTTPSConnection(host, port, context=ctx, timeout=timeout)


def redeem(hub_url, code, fingerprint, name, secrets_dir, proxy=None, remote=False):
    """Join a hub with a one-time link code. Returns the link record to save.
    remote: the vm-outbound profile, which links only to an overlay address."""
    if remote:
        import stargate_remote
        if not hub_url.startswith("https://") or not stargate_remote.overlay_host(urllib.parse.urlsplit(hub_url).hostname):
            raise SystemExit("This computer links only to the hub's overlay address (https://100.x.y.z:PORT or a tailnet name).")
    elif not hub_url.startswith("https://") or not _is_private_host(hub_url):
        raise SystemExit("The hub address must be https:// and on your home network.")
    u = urllib.parse.urlsplit(hub_url)
    # 1. Fetch the hub's CA and check it against the fingerprint in the code,
    #    so a look-alike server on the network can't pose as your hub.
    raw = ssl._create_unverified_context()
    c = _connect(u.hostname, u.port or 443, raw, 15, proxy)
    c.request("GET", "/ca.crt", headers={"Host": u.netloc})
    r = c.getresponse()
    pem = r.read()
    if r.status != 200:
        raise SystemExit(f"Couldn't reach the hub at {hub_url} (answer {r.status}).")
    if pem.lstrip().startswith(b"-----BEGIN"):
        der = ssl.PEM_cert_to_DER_cert(pem.decode())
    else:  # the hub serves its CA in DER form, which phones prefer
        der = pem
        pem = ssl.DER_cert_to_PEM_cert(der).encode()
    fp = hashlib.sha256(der).hexdigest()
    if not hmac.compare_digest(fp[:len(fingerprint)].lower(), fingerprint.lower()) or len(fingerprint) < 32:
        raise SystemExit("The hub's certificate doesn't match the link code. Not linking.")
    ca_file = os.path.join(secrets_dir, "hub-ca.pem")
    with open(ca_file, "wb") as f:
        f.write(pem)
    # 2. From here on, every connection checks the hub's certificate properly.
    ctx = ssl.create_default_context(cafile=ca_file)
    c = _connect(u.hostname, u.port or 443, ctx, 15, proxy)
    # This computer's own certificate (mutual TLS): the key is made here and
    # stays here; the hub signs the request.
    try:
        import stargate_mtls
        key_pem, csr = stargate_mtls.make_csr()
    except ImportError:
        key_pem = csr = None
    if remote and not csr:
        raise SystemExit("A remote computer needs its own certificate: install the 'cryptography' package first.")
    c.request("POST", "/link/join", body=json.dumps({"code": code, "name": name, "csr": csr}).encode(),
              headers={"Host": u.netloc, "Content-Type": "application/json", "X-Stargate": "1"})
    r = c.getresponse()
    data = json.loads(r.read() or b"{}")
    if r.status != 200:
        raise SystemExit("The hub refused the link code: " + data.get("error", str(r.status)))
    if data.get("cert") and key_pem:
        save_link_cert(secrets_dir, data["cert"], key_pem)
    return {"hub": f"https://{u.netloc}", "id": data["id"], "token": data["token"], "ca_file": "hub-ca.pem",
            "hub_name": data.get("name", "")}
