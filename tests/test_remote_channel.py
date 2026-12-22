"""The remote channel to a VM that can only dial out
(a cloud VM), and pilot tests 1 to 7.

Unit tests (any machine): the ACL policy's one-way shape, the vm-outbound
profile's rules (what the hub may ask, names, backoff, the proxy setting,
the listening-socket self-check), and the hub's heartbeat bookkeeping.

The pilot (Linux, root): the real hub and the real VM agent as separate
processes, with the VM in its own network namespace that reaches the
"tailnet" only through an HTTP CONNECT proxy, the way the VM platform's
client-only Tailscale works:

   host (the hub)                 sgr-ts (the VM's tailnet client)      sgr-vm (the VM)
   100.100.7.1 channel  <--veth-- 100.100.7.2 / .5 / .6 egress  <--veth-- 10.200.0.2
   127.0.0.1   home network        proxies on 10.200.0.1:3128-3130          |
   10.201.0.1  <------------------------ a direct route the VM must never use

The hub's tailnet client is a stand-in (`tailscale status --json` from a
file the test edits). The published folder is a real read-only bind mount
in the VM's own mount namespace, and the Inbox lives on a real 16 MB file
system, so the OS-level backstops are the real thing.
tests/test_remote_real_overlay.py runs the channel over a real tailnet.
"""
import base64
import hashlib
import http.client
import json
import os
import select
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

from hubtest import APP, Hub, free_port, wait_for

sys.path.insert(0, APP)
import stargate_link  # noqa: E402
import stargate_overlay  # noqa: E402
import stargate_remote  # noqa: E402

HUB_OV, VM_OV, IMPOSTOR, STRANGER, TB_OV, IMP_OV = ("100.100.7.1", "100.100.7.2", "100.100.7.3", "100.100.7.4",
                                                    "100.100.7.5", "100.100.7.6")
NS_TS, NS_VM = "sgr-ts", "sgr-vm"
PROXY_IP = "10.200.0.1"
DIRECT_VM = "10.201.0.2"
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

FAKE_TS = r'''#!/usr/bin/env python3
# Stand-in for the hub's tailnet client: answers from a JSON file the test edits.
import json, os, sys
with open(os.environ["STARGATE_FAKE_TS"]) as f:
    st = json.load(f)
if st.get("down"):
    print("failed to connect to local tailscaled", file=sys.stderr); sys.exit(1)
a = sys.argv[1:]
if a[:2] == ["status", "--json"]:
    print(json.dumps(st["status"]))
elif a[:2] == ["debug", "prefs"]:
    print(json.dumps(st["prefs"]))
else:
    sys.exit(2)
'''

# "Remove the VM's node from the tailnet": here, take it out of the stand-in's
# view (fails on purpose while a marker file exists, to test the report).
REVOKE = r'''#!/usr/bin/env python3
import json, os, sys
path = os.environ["STARGATE_FAKE_TS"]
if os.path.exists(path + ".fail"):
    sys.exit(3)
with open(path) as f:
    st = json.load(f)
st["status"]["Peer"] = {k: v for k, v in st["status"]["Peer"].items() if sys.argv[1] not in v["TailscaleIPs"]}
with open(path + ".tmp", "w") as f:
    json.dump(st, f)
os.replace(path + ".tmp", path)
'''

VM_SCANNER = r'''
import sys
data = open(sys.argv[1], "rb").read()
if b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE" in data:
    print("Eicar-Signature"); sys.exit(1)
sys.exit(0)
'''

# A test build of the VM: the same program, but it tells the hub that
# Published takes deposits too, and (while a flag file exists) its own
# app-level checks are taken out, to show the read-only mount still refuses.
TEST_BUILD = r'''
import os, sys
sys.path.insert(0, sys.argv.pop(1))
flag = sys.argv.pop(1)
import stargate_remote
stargate_remote.hello_extra = lambda p: {"profile": "vm-outbound", "deposit": [p.inbox, p.published], "readonly": []}
real_allow = stargate_remote.Profile.allow
stargate_remote.Profile.allow = lambda self, op, args: None if os.path.exists(flag) else real_allow(self, op, args)
stargate_remote.Profile.writable = lambda self: [self.inbox, self.published]   # TEST BUILD ONLY
import stargate
stargate.main()
'''


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def sh(*cmd, check=True):
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


class in_netns:
    """Make sockets in another network namespace (this thread only; a
    socket keeps the namespace it was made in). None: stay put."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        if self.name:
            self.home = open("/proc/thread-self/ns/net")
            with open(f"/run/netns/{self.name}") as f:
                os.setns(f.fileno(), os.CLONE_NEWNET)
        return self

    def __exit__(self, *exc):
        if self.name:
            os.setns(self.home.fileno(), os.CLONE_NEWNET)
            self.home.close()


# ====================================================================== unit tests

class ACLPolicy(unittest.TestCase):
    """The shipped policy lets the VM reach exactly the hub's
    channel port, and nothing reach the VM."""

    def setUp(self):
        with open(os.path.join(APP, "deploy", "vm-outbound", "acl-policy.hujson")) as f:
            self.text = f.read()

    def test_shipped_policy_is_one_way_vm_to_hub(self):
        self.assertEqual(stargate_overlay.check_policy(self.text, 8767), [])
        pol = stargate_overlay.parse_hujson(self.text)
        self.assertEqual(len(pol["acls"]), 1)
        self.assertEqual(pol["acls"][0]["src"], ["tag:stargate-vm"])
        self.assertEqual(pol["acls"][0]["dst"], ["tag:stargate-hub:8767"])
        self.assertEqual(stargate_link_port(), 8767)

    def test_bad_policies_are_caught(self):
        pol = stargate_overlay.parse_hujson(self.text)

        def bad(change):
            p = json.loads(json.dumps(pol))
            change(p)
            return stargate_overlay.check_policy(json.dumps(p), 8767)
        # The old direction (owner devices -> the VM) is now wrong.
        self.assertTrue(bad(lambda p: p["acls"].append(
            {"action": "accept", "src": ["tag:stargate-hub"], "dst": ["tag:stargate-vm:8765"]})))
        self.assertTrue(bad(lambda p: p["acls"].append({"action": "accept", "src": ["*"], "dst": ["*:*"]})))
        self.assertTrue(bad(lambda p: p["acls"][0].update(dst=["tag:stargate-hub:8767", "tag:stargate-hub:22"])))
        self.assertTrue(bad(lambda p: p["acls"][0].update(dst=["tag:stargate-hub:*"])))
        self.assertTrue(bad(lambda p: p["acls"][0].update(dst=["100.100.1.1:8767"])))
        self.assertTrue(bad(lambda p: p["acls"][0].update(src=["tag:stargate-vm", "autogroup:member"])))
        self.assertTrue(bad(lambda p: p.update(ssh=[{"action": "accept", "src": ["tag:stargate-hub"],
                                                       "dst": ["tag:stargate-vm"], "users": ["root"]}])))
        self.assertTrue(bad(lambda p: p.update(autoApprovers={"exitNode": ["tag:stargate-vm"]})))
        self.assertTrue(bad(lambda p: p.update(acls=[])))
        self.assertTrue(bad(lambda p: p["acls"][0].update(proto="udp")))
        self.assertTrue(bad(lambda p: p["tagOwners"].pop("tag:stargate-hub")))
        self.assertTrue(stargate_overlay.check_policy(self.text, 9999))
        self.assertTrue(stargate_overlay.check_policy("{ not json", 8767))

    def test_overlay_ranges(self):
        for ip in ("100.64.0.1", "100.127.255.254", "fd7a:115c:a1e0::5", "::ffff:100.100.1.1"):
            self.assertTrue(stargate_overlay.in_overlay(ip), ip)
        for ip in ("100.63.255.255", "100.128.0.1", "192.168.1.5", "127.0.0.1", "fd00::1", "bad"):
            self.assertFalse(stargate_overlay.in_overlay(ip), ip)

    def test_coordinator_named(self):
        self.assertEqual(stargate_overlay.coordinator_of("https://controlplane.tailscale.com")["kind"], "tailscale")
        self.assertIn("hs.example.net", stargate_overlay.coordinator_of("https://hs.example.net")["label"])


def stargate_link_port():
    import stargate
    return stargate.CHANNEL_PORT


class VMProfileRules(unittest.TestCase):
    """The vm-outbound profile's own checks, on the VM side."""

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="stargate-vmprofile-")
        self.pub, self.inbox, self.landing = (os.path.join(self.base, n) for n in ("pub", "inbox", "landing"))
        for d in (self.pub, self.inbox, self.landing):
            os.makedirs(d)
        with open(os.path.join(self.pub, "a.txt"), "w") as f:
            f.write("published")
        with open(os.path.join(self.inbox, "secret.txt"), "w") as f:
            f.write("deposited earlier")
        cfg = {"_shares": {"Published": self.pub, "Inbox": self.inbox}, "landing_dir": self.landing,
               "remote": {"published": "Published", "inbox": "Inbox", "proxy": "http://127.0.0.1:1055",
                          "inbox_quota_gb": 0.001, "deposit_max_gb": 0.0005}}
        import stargate
        self.h = types.SimpleNamespace(cfg=cfg, scanner=object(), safe_filename=stargate.safe_filename,
                                       hidden=stargate.hidden_name, kind_of=stargate.kind_of, log_event=lambda *a, **k: None,
                                       PathError=stargate.PathError, Damaged=stargate.Damaged, resolve=stargate.resolve)
        self.link = {"hub": "https://100.100.9.1:8767"}

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    @staticmethod
    def real(problems):
        """The vm-outbound profile only runs on the Linux VM; elsewhere it also
        (rightly) says it needs Linux. These tests are about the other rules."""
        return [p for p in problems if "needs Linux (/proc)" not in p]

    def test_good_settings_pass(self):
        p = stargate_remote.Profile(self.h, self.link)
        self.assertEqual(self.real(p.problems), [])
        self.assertEqual(p.proxy, ("127.0.0.1", 1055))

    def test_unsafe_settings_refuse_to_start(self):
        def problems(**change):
            h = types.SimpleNamespace(**vars(self.h))
            h.cfg = json.loads(json.dumps(self.h.cfg))
            for k, v in change.items():
                if k == "link":
                    continue
                h.cfg[k] = v
            if change.get("noscanner"):
                h.scanner = None
            return self.real(stargate_remote.Profile(h, change.get("link", self.link)).problems)
        self.assertTrue(problems(link={"hub": "https://192.168.1.10:8767"}))       # not the overlay
        self.assertTrue(problems(link={"hub": "https://hub.tail1234.ts.net:8767"}))  # a name, not the exact address
        self.assertTrue(problems(_shares={"Published": self.pub, "Inbox": self.inbox, "Other": self.base}))
        self.assertTrue(problems(noscanner=True))
        self.assertTrue(problems(away_mode=True))
        # Hub features that would open doors are simply off, whatever config.json says.
        h = types.SimpleNamespace(**vars(self.h))
        h.cfg = dict(self.h.cfg, clipboard=True, network_drive=True, writable=["Published"])
        self.assertEqual(self.real(stargate_remote.Profile(h, self.link).problems), [])
        self.assertEqual((h.cfg["clipboard"], h.cfg["network_drive"], h.cfg["writable"]), (False, False, []))
        with self.assertRaises(stargate_remote.ProfileError):
            stargate_remote.parse_proxy("http://user:pass@127.0.0.1:1055")

    def test_hub_may_only_read_published_and_deposit_in_inbox(self):
        p = stargate_remote.Profile(self.h, self.link)
        p.allow("list", {"share": "Published", "path": ""})
        p.allow("file", {"share": "Published", "path": "a.txt"})
        p.allow("put", {"share": "Inbox"})
        p.allow("index", {})
        for op, share in (("put", "Published"), ("mkdir", "Published"), ("rename", "Published"), ("delete", "Published"),
                          ("trash", "Published"), ("list", "Inbox"), ("file", "Inbox"), ("thumb", "Inbox"),
                          ("meta", "Inbox"), ("hash", "Inbox"), ("view", "Inbox"), ("rename", "Inbox"),
                          ("delete", "Inbox"), ("rehome", ""), ("list", "Other"), ("index", "Inbox")):
            with self.assertRaises(PermissionError, msg=(op, share)):
                p.allow(op, {"share": share, "path": ""})

    def test_requests_answered_through_the_agent(self):
        """The same path a request over the channel takes (LinkAgent._answer)."""
        p = stargate_remote.Profile(self.h, self.link)
        agent = stargate_link.LinkAgent.__new__(stargate_link.LinkAgent)
        agent.h, agent.profile = self.h, p
        sent = []
        agent.send_reply = lambda c, rid, meta, body: sent.append((meta, body))
        for op, args in (("list", {"share": "Inbox", "path": ""}), ("file", {"share": "Inbox", "path": "secret.txt"}),
                         ("put", {"share": "Published", "path": "", "name": "x", "size": 1, "sha256": "0" * 64}),
                         ("delete", {"share": "Published", "path": "a.txt"})):
            agent._answer(None, {"rid": "r", "op": op, "args": args})
            meta, body = sent.pop()
            self.assertEqual(meta["status"], 403, (op, args, body))
            self.assertNotIn(b"deposited earlier", body)
        # index and search answer for Published only, never naming what's in the Inbox
        agent._answer(None, {"rid": "r", "op": "index", "args": {}})
        meta, body = sent.pop()
        self.assertEqual(meta["status"], 200)
        self.assertIn(b"a.txt", body)
        self.assertNotIn(b"secret", body)
        agent._answer(None, {"rid": "r", "op": "search", "args": {"q": "secret"}})
        self.assertEqual(json.loads(sent.pop()[1])["results"], [])
        self.assertEqual(os.listdir(self.inbox), ["secret.txt"])
        self.assertTrue(os.path.exists(os.path.join(self.pub, "a.txt")))

    def test_quota_and_cap_before_a_byte(self):
        p = stargate_remote.Profile(self.h, self.link)
        with self.assertRaises(OSError):
            p.space(p.max_file + 1)
        p.open["x"] = p.quota  # a deposit still arriving holds its declared size
        with self.assertRaises(OSError):
            p.space(1)

    def test_deposit_names_are_made_safe(self):
        import stargate
        for raw, want in (("../../etc/evil.txt", "evil.txt"), ("/abs/path.txt", "path.txt"), ("‮gpj.exe", "gpj.exe"),
                          ("tab\there\x7f\x85.txt", "tabhere.txt"), ("-rf", "rf"), (".hidden", "hidden")):
            self.assertEqual(stargate_remote.deposit_name(raw, stargate.safe_filename), want, raw)
        self.assertLessEqual(len(stargate_remote.deposit_name("é" * 400 + ".txt", stargate.safe_filename).encode()), 180)

    def test_backoff_bounds(self):
        self.assertEqual((stargate_remote.BACKOFF_MIN, stargate_remote.BACKOFF_MAX), (5, 300))
        for n in range(30):
            d = stargate_remote.jittered(n)
            base = min(300, 5 * 2 ** min(n, 10))
            self.assertGreaterEqual(d, base / 2)
            self.assertLessEqual(d, base)
        self.assertLessEqual(max(stargate_remote.jittered(20) for _ in range(50)), 300)

    @unittest.skipUnless(os.path.exists("/proc/net/tcp"), "Linux only")
    def test_listening_socket_is_found(self):
        self.assertEqual(stargate_remote.own_listeners(), [])
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen()
        try:
            self.assertEqual(stargate_remote.own_listeners(), [s.fileno()])
            self.assertEqual(stargate_remote.listeners_now(), [s.fileno()])
        finally:
            s.close()
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.bind(("127.0.0.1", 0))  # bound, unconnected UDP: can receive from anyone
        try:
            self.assertEqual(stargate_remote.own_listeners(), [u.fileno()])
            u.connect(("127.0.0.1", 9))  # connected to one peer: not a listener
            self.assertEqual(stargate_remote.own_listeners(), [])
        finally:
            u.close()


class Heartbeat(unittest.TestCase):
    """The hub side of the channel's heartbeat."""

    def test_presence_poll_never_takes_a_request(self):
        st = types.SimpleNamespace(data={"links": {"aaaa0001": {"name": "VM", "remote": True, "token_hash": "x"}}},
                                   lock=threading.Lock(), reload=lambda force=False: None, save=lambda: None)
        b = stargate_link.LinkBroker(st)
        b.idle.wait = lambda t: None  # don't actually wait the heartbeat out
        q = b.queues.setdefault("aaaa0001", __import__("queue").PriorityQueue())
        req = stargate_link.Pending("list", {})
        b.pending[req.rid] = req
        q.put((0, 0, req))  # (priority, order, request)
        self.assertIsNone(b.poll("aaaa0001", ["Published", "Inbox"], ["Inbox"], deposit=["Inbox"], presence=True))
        self.assertEqual(q.qsize(), 1)  # still there for a request connection
        self.assertEqual(b.deposit["aaaa0001"], {"Inbox"})
        self.assertEqual(st.data["links"]["aaaa0001"]["deposit"], ["Inbox"])  # remembered for good
        self.assertIs(b.poll("aaaa0001", ["Published", "Inbox"], [], deposit=[]), req)
        self.assertEqual(b.deposit["aaaa0001"], {"Inbox"})  # a later poll can't take it back
        self.assertTrue(b.summary()[0]["online"])
        b.seen["aaaa0001"] = (time.time() - stargate_link.REMOTE_GRACE - 1, ["Published"])
        self.assertFalse(b.summary()[0]["online"])
        with self.assertRaises(stargate_link.LinkOffline):
            b.call("aaaa0001", "list", {})

    def test_documented_numbers(self):
        if not os.environ.get("STARGATE_HEARTBEAT"):
            self.assertEqual(stargate_link.HEARTBEAT, 20)
            self.assertEqual(stargate_link.REMOTE_GRACE, 45)
        self.assertGreater(stargate_link.POLL_WAIT + 15, stargate_link.HEARTBEAT)


# ====================================================================== the pilot

def can_simulate():
    if not sys.platform.startswith("linux") or os.geteuid() != 0 or not hasattr(os, "setns"):
        return False
    return all(shutil.which(t) for t in ("ip", "unshare", "mount", "mkfs.ext4", "ss"))


class Proxy:
    """The VM platform's HTTP CONNECT proxy: listens in the VM's tailnet
    namespace, connects out from one tailnet address, and lets through only
    destinations the VM's owner approved. Can be killed (the VM's overlay
    goes away) and throttled (to catch a transfer mid-way)."""

    def __init__(self, port, egress, approved):
        self.port, self.egress, self.approved = port, egress, set(approved)
        self.asked, self.socks, self.rate = [], set(), None
        self.lsock = None
        self.lock = threading.Lock()

    def start(self):
        with in_netns(NS_TS):
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((PROXY_IP, self.port))
            s.listen(64)
        self.lsock = s
        threading.Thread(target=self._accept, args=(s,), daemon=True).start()
        return self

    def kill(self):
        s, self.lsock = self.lsock, None
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)  # wakes the accept() waiting on it
            except OSError:
                pass
            s.close()
        with self.lock:
            socks, self.socks = list(self.socks), set()
        for c in socks:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()

    def _accept(self, s):
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        with self.lock:
            self.socks.add(c)
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                b = c.recv(4096)
                if not b:
                    return c.close()
                head += b
            line = head.split(b"\r\n", 1)[0].decode()
            parts = line.split()
            if len(parts) < 2 or parts[0] != "CONNECT":
                c.sendall(b"HTTP/1.1 405 Only CONNECT\r\n\r\n")
                return c.close()
            target = parts[1]
            self.asked.append(target)
            if target not in self.approved:
                c.sendall(b"HTTP/1.1 403 Not approved by the VM's owner\r\n\r\n")
                return c.close()
            host, port = target.rsplit(":", 1)
            with in_netns(NS_TS):
                u = socket.socket()
            u.bind((self.egress, 0))
            u.settimeout(5)
            try:
                u.connect((host, int(port)))
            except OSError:
                c.sendall(b"HTTP/1.1 502 Unreachable\r\n\r\n")
                u.close()
                return c.close()
            u.settimeout(None)
            with self.lock:
                self.socks.add(u)
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            rest = head.split(b"\r\n\r\n", 1)[1]
            if rest:
                u.sendall(rest)
            self._pump(c, u)
        except OSError:
            pass
        finally:
            with self.lock:
                self.socks.discard(c)
            c.close()

    def _pump(self, a, b):
        try:
            while True:
                r, _, _ = select.select([a, b], [], [], 1)
                if self.lsock is None and not r:
                    return
                for s in r:
                    data = s.recv(16384)
                    if not data:
                        return
                    (b if s is a else a).sendall(data)
                    if self.rate:
                        time.sleep(len(data) / self.rate)
        except (OSError, ValueError):
            return
        finally:
            for s in (a, b):
                try:
                    s.close()
                except OSError:
                    pass
            with self.lock:
                self.socks.discard(b)


class VM:
    """One VM process (the vm-outbound profile), in the VM's network
    namespace, with the published folder mounted read-only in its own mount
    namespace."""

    def __init__(self, base, name, pub, inbox, landing, proxy_port, test_build=None, home=None, netns=NS_VM,
                 proxy_host=None, quota_gb=0.004, max_gb=0.0025):
        self.name, self.netns = name, netns
        self.home = home or os.path.join(base, "vm-" + name)
        os.makedirs(self.home, exist_ok=True)
        self.pub, self.inbox, self.landing = pub, inbox, landing
        os.makedirs(inbox, exist_ok=True)
        os.makedirs(landing, exist_ok=True)
        sc = os.path.join(base, "bin", "vmscanner.py")
        proxy_host = proxy_host or (PROXY_IP if netns else "127.0.0.1")
        conf = {
            "name": name, "mode": "linked", "remote_profile": "vm-outbound",
            "shares": {"Published": pub, "Inbox": inbox}, "landing_dir": landing,
            "transfers_dir": os.path.join(self.home, "transfers"),
            "scanner": [sys.executable, sc, "{file}"], "require_scan": True, "min_free_mb": 0,
            "remote": {"published": "Published", "inbox": "Inbox", "proxy": f"http://{proxy_host}:{proxy_port}",
                       "inbox_quota_gb": quota_gb, "deposit_max_gb": max_gb},
        }
        cpath = os.path.join(self.home, "config.json")
        if not os.path.exists(cpath):
            with open(cpath, "w") as f:
                json.dump(conf, f)
        self.env = dict(os.environ, STARGATE_HOME=self.home, PYTHONUNBUFFERED="1", STARGATE_HEARTBEAT="3",
                        STARGATE_TEST_BACKOFF_MIN="1", STARGATE_TEST_BACKOFF_MAX="4")
        self.test_build = test_build
        self.proc, self.log = None, None

    def cli(self, *args):
        pre = ["ip", "netns", "exec", self.netns] if self.netns else []
        return subprocess.run([*pre, sys.executable, os.path.join(APP, "stargate.py"), *args], cwd=APP, env=self.env,
                              capture_output=True, text=True, timeout=60)

    def start(self):
        self.log = open(os.path.join(self.home, "vm.log"), "a")
        if self.test_build:
            prog = [sys.executable, "-c", TEST_BUILD, APP, self.test_build]
        else:
            prog = [sys.executable, os.path.join(APP, "stargate.py")]
        q = " ".join("'" + a.replace("'", "'\\''") + "'" for a in prog)
        script = f"mount --bind '{self.pub}' '{self.pub}' && mount -o remount,bind,ro '{self.pub}' && exec {q}"
        pre = ["ip", "netns", "exec", self.netns] if self.netns else []
        self.proc = subprocess.Popen([*pre, "unshare", "-m", "--propagation", "private", "sh", "-c", script], cwd=APP,
                                     env=self.env, stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        return self

    def read_log(self):
        if self.log:
            self.log.flush()
        try:
            with open(os.path.join(self.home, "vm.log")) as f:
                return f.read()
        except OSError:
            return ""

    def link(self):
        with open(os.path.join(self.home, ".secrets", "link.json")) as f:
            return json.load(f)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.log:
            self.log.close()


def peer(ip, name, nid, tag="tag:stargate-vm"):
    return {"ID": nid, "HostName": name, "DNSName": name + ".tail.", "TailscaleIPs": [ip], "Online": True,
            "KeyExpiry": iso(time.time() + 60 * 86400), "Tags": [tag]}


@unittest.skipUnless(can_simulate(), "needs Linux, root, ip, unshare, ss and mkfs.ext4 to simulate the VM and its tailnet")
class ChannelPilot(unittest.TestCase):
    """Pilot tests 1 to 7 against a running hub and VM. The methods run
    in order and build on each other, like the pilot itself."""

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="stargate-channel-")
        try:
            cls._setup()
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def _net(cls):
        for ns in (NS_TS, NS_VM):
            sh("ip", "netns", "del", ns, check=False)
        for dev in ("sgr-h0", "sgr-h2"):
            sh("ip", "link", "del", dev, check=False)
        for ns in (NS_TS, NS_VM):
            sh("ip", "netns", "add", ns)
            sh("ip", "-n", ns, "link", "set", "lo", "up")
        for ip in (HUB_OV, IMPOSTOR, STRANGER):
            sh("ip", "addr", "add", ip + "/32", "dev", "lo", check=False)
        # host <-> the VM's tailnet client
        sh("ip", "link", "add", "sgr-h0", "type", "veth", "peer", "name", "sgr-t0", "netns", NS_TS)
        sh("ip", "link", "set", "sgr-h0", "up")
        for ip in (VM_OV, TB_OV, IMP_OV):
            sh("ip", "route", "add", ip + "/32", "dev", "sgr-h0")
            sh("ip", "-n", NS_TS, "addr", "add", ip + "/32", "dev", "sgr-t0")
        sh("ip", "-n", NS_TS, "link", "set", "sgr-t0", "up")
        sh("ip", "-n", NS_TS, "route", "add", "100.100.7.0/29", "dev", "sgr-t0")
        # the VM's tailnet client <-> the VM (the proxy link)
        sh("ip", "-n", NS_TS, "link", "add", "sgr-t1", "type", "veth", "peer", "name", "sgr-v1", "netns", NS_VM)
        sh("ip", "-n", NS_TS, "addr", "add", PROXY_IP + "/30", "dev", "sgr-t1")
        sh("ip", "-n", NS_VM, "addr", "add", "10.200.0.2/30", "dev", "sgr-v1")
        sh("ip", "-n", NS_TS, "link", "set", "sgr-t1", "up")
        sh("ip", "-n", NS_VM, "link", "set", "sgr-v1", "up")
        # a direct route from the VM to the hub's tailnet address, which the agent must never use
        sh("ip", "link", "add", "sgr-h2", "type", "veth", "peer", "name", "sgr-v2", "netns", NS_VM)
        sh("ip", "addr", "add", "10.201.0.1/30", "dev", "sgr-h2")
        sh("ip", "link", "set", "sgr-h2", "up")
        sh("ip", "-n", NS_VM, "addr", "add", DIRECT_VM + "/30", "dev", "sgr-v2")
        sh("ip", "-n", NS_VM, "link", "set", "sgr-v2", "up")
        sh("ip", "-n", NS_VM, "route", "add", "100.100.7.0/24", "via", "10.201.0.1")
        for conf in ("all", "default", "sgr-h0", "sgr-h2", "lo"):
            sh("sysctl", "-qw", f"net.ipv4.conf.{conf}.rp_filter=0", check=False)

    @classmethod
    def _setup(cls):
        cls._net()
        bindir = os.path.join(cls.base, "bin")
        os.makedirs(bindir)
        for name, text in (("tailscale", FAKE_TS), ("revoke.py", REVOKE), ("vmscanner.py", VM_SCANNER)):
            p = os.path.join(bindir, name)
            with open(p, "w") as f:
                f.write(text)
            os.chmod(p, 0o755)
        cls.pub = os.path.join(cls.base, "published")
        os.makedirs(os.path.join(cls.pub, "notes"))
        with open(os.path.join(cls.pub, "readme.txt"), "w") as f:
            f.write("harmless pilot file\n")
        with open(os.path.join(cls.pub, "notes", "a.txt"), "w") as f:
            f.write("note a\n")
        with open(os.path.join(cls.pub, "big.bin"), "wb") as f:
            f.write(os.urandom(3 << 20))
        # The Inbox (and the landing zone) on their own small file system: the OS-level hard quota.
        cls.img = os.path.join(cls.base, "inbox.img")
        cls.inbox_fs = os.path.join(cls.base, "inbox-fs")
        os.makedirs(cls.inbox_fs)
        sh("fallocate", "-l", "16M", cls.img)
        sh("mkfs.ext4", "-q", "-F", "-E", "nodiscard", cls.img)
        sh("mount", "-o", "loop,noexec,nosuid,nodev", cls.img, cls.inbox_fs)
        cls.ts = os.path.join(cls.base, "ts-state.json")
        cls.write_ts(peers=[peer(VM_OV, "cloud-vm", "21"), peer(TB_OV, "cloud-vm-test", "25"),
                            peer(STRANGER, "my-phone", "31", tag="tag:stargate-owner")])
        cls.ch = free_port()
        cls.hub = Hub(cfg={"name": "Home PC", "remote_channel": {
            "enabled": True, "address": HUB_OV, "port": cls.ch, "overlay_check_seconds": 2,
            "revoke_cmd": [sys.executable, os.path.join(bindir, "revoke.py"), "{ip}"]}},
            env={"STARGATE_TAILSCALE": os.path.join(bindir, "tailscale"), "STARGATE_FAKE_TS": cls.ts,
                 "STARGATE_HEARTBEAT": "3"})
        cls.hub.login()
        if not wait_for(lambda: cls.remote()["listening"], timeout=20, step=1):
            raise RuntimeError("channel didn't start:\n" + cls.hub.read_log())
        target = f"{HUB_OV}:{cls.ch}"
        cls.proxy = Proxy(3128, VM_OV, [target]).start()
        cls.proxy_tb = Proxy(3129, TB_OV, [target]).start()
        cls.vm = VM(cls.base, "Cloud VM", cls.pub, os.path.join(cls.inbox_fs, "inbox"),
                    os.path.join(cls.inbox_fs, "landing"), 3128)
        cls.link_vm(cls.vm)
        cls.vm.start()

    @classmethod
    def remote(cls):
        st, obj, _ = cls.hub.request("GET", "/api/remote")
        assert st == 200, (st, obj)
        return obj

    @classmethod
    def link_vm(cls, vm):
        st, obj, _ = cls.hub.post("/api/remote/new")
        assert st == 200, (st, obj)
        r = vm.cli("--link", obj["code"].split()[-1])
        assert r.returncode == 0 and "outbound channel" in r.stdout, r.stdout + r.stderr
        vm.lid = vm.link()["id"]

    @classmethod
    def write_ts(cls, peers=None, down=False, running=True):
        try:
            with open(cls.ts) as f:
                st = json.load(f)
        except OSError:
            st = {"prefs": {"ControlURL": "https://controlplane.tailscale.com", "ShieldsUp": False}, "status": {}}
        st["down"] = down
        st["status"]["BackendState"] = "Running" if running else "Stopped"
        st["status"]["Self"] = {"HostName": "home-pc", "TailscaleIPs": [HUB_OV], "Tags": ["tag:stargate-hub"],
                                "KeyExpiry": iso(time.time() + 60 * 86400)}
        if peers is not None:
            st["status"]["Peer"] = {p["ID"]: p for p in peers}
        with open(cls.ts + ".tmp", "w") as f:
            json.dump(st, f)
        os.replace(cls.ts + ".tmp", cls.ts)

    @classmethod
    def tearDownClass(cls):
        for name in ("vm", "tb", "imp"):
            v = getattr(cls, name, None)
            if v:
                v.stop()
        for name in ("proxy", "proxy_tb", "proxy_imp"):
            p = getattr(cls, name, None)
            if p:
                p.kill()
        if getattr(cls, "hub", None):
            cls.hub.stop()
        for ns in (NS_TS, NS_VM):
            sh("ip", "netns", "del", ns, check=False)
        for dev in ("sgr-h0", "sgr-h2"):
            sh("ip", "link", "del", dev, check=False)
        for ip in (HUB_OV, IMPOSTOR, STRANGER):
            sh("ip", "addr", "del", ip + "/32", "dev", "lo", check=False)
        sh("umount", os.path.join(cls.base, "inbox-fs"), check=False)
        shutil.rmtree(cls.base, ignore_errors=True)

    # ------------------------------------------------------------------ helpers
    def links(self):
        st, obj, _ = self.hub.request("GET", "/api/shares")
        self.assertEqual(st, 200, obj)
        return {l["id"]: l for l in obj["links"]}

    def online(self, vm):
        return (self.links().get(vm.lid) or {}).get("online")

    def share(self, vm, name):
        return f"@link:{vm.lid}:{name}"

    def deposit(self, share, name, data, extra=None):
        st, s, _ = self.hub.post("/api/up/start", {"share": share, "name": name, "size": len(data),
                                                   "key": f"{name}|{len(data)}|{time.time()}", **(extra or {})})
        if st != 200:
            return st, s
        off = 0
        while off < len(data):
            piece = data[off:off + s["piece"]]
            st, r, _ = self.hub.request("PUT", "/api/up/chunk", piece, headers={
                "X-Upload": s["uid"], "X-Offset": str(off), "X-Chunk-SHA256": hashlib.sha256(piece).hexdigest(),
                "Content-Type": "application/octet-stream"})
            self.assertEqual(st, 200, r)
            off = r["received"]
        st, obj, _ = self.hub.post("/api/up/finish", {"uid": s["uid"]}, timeout=60)
        return st, obj

    def activity(self):
        try:
            with open(os.path.join(self.hub.home, ".secrets", "activity.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def landing_items(self):
        st, obj, _ = self.hub.request("GET", "/api/landing")
        return obj.get("items", [])

    def channel(self, path, method="GET", body=None, cert=None, src=STRANGER, timeout=5):
        ctx = ssl.create_default_context(cafile=self.hub.ca)
        if cert:
            ctx.load_cert_chain(*cert)
        c = http.client.HTTPSConnection(HUB_OV, self.ch, context=ctx, timeout=timeout, source_address=(src, 0))
        h = {"Host": f"{HUB_OV}:{self.ch}", "X-Stargate": "1"}
        if body is not None:
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()

    def refused_before_answer(self, *a, **kw):
        try:
            st, _ = self.channel(*a, **kw)
        except (ssl.SSLError, ConnectionError, http.client.HTTPException, OSError):
            return True
        return st in (401, 403)

    # ------------------------------------------------------------------ shape
    def test_00_shape_channel_on_overlay_only_and_vm_listens_on_nothing(self):
        out = sh("ss", "-ltnH", check=False).stdout
        mine = [line for line in out.splitlines() if f":{self.ch} " in line + " "]
        self.assertTrue(mine)
        self.assertTrue(all(f"{HUB_OV}:{self.ch}" in line for line in mine), mine)
        from cryptography import x509
        with open(os.path.join(self.hub.home, ".secrets", "server.pem"), "rb") as f:
            cert = x509.load_pem_x509_certificate(f.read())
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertIn(HUB_OV, [str(i) for i in san.get_values_for_type(x509.IPAddress)])
        # The VM: nothing listening in its namespace at all (TCP or UDP).
        vm_listen = sh("ip", "netns", "exec", NS_VM, "ss", "-ltunH", check=False).stdout.strip()
        self.assertEqual(vm_listen, "", vm_listen)
        self.assertTrue(wait_for(lambda: "listens on nothing" in self.vm.read_log(), timeout=20), self.vm.read_log())

    def test_01_not_over_the_overlay_or_not_a_peer_gets_nothing(self):
        with self.assertRaises((ssl.SSLError, ConnectionError, OSError)):
            self.channel("/ca.crt", src="127.0.0.1")
        with self.assertRaises((ssl.SSLError, ConnectionError, OSError)):
            self.channel("/ca.crt", src=IMPOSTOR)  # a tailnet address, but no node the hub's client knows
        ev = [e for e in self.activity() if e["do"] == "remote.refused"]
        self.assertTrue(any(e.get("why") == "not-overlay" for e in ev), ev)
        self.assertTrue(any(e.get("why") == "not-a-peer" for e in ev), ev)
        # The home-network listener doesn't answer over the tailnet either.
        with self.assertRaises((ssl.SSLError, ConnectionError, OSError)):
            c = http.client.HTTPSConnection("127.0.0.1", self.hub.port, context=ssl._create_unverified_context(),
                                            timeout=5, source_address=(STRANGER, 0))
            c.request("GET", "/api/me")
            c.getresponse().read()

    # ------------------------------------------------------------------ pairing
    def test_02_linked_vm_waits_for_the_owners_approval(self):
        rep = self.remote()
        vm = [c for c in rep["computers"] if c["id"] == self.vm.lid][0]
        self.assertTrue(vm["pending"])
        self.assertEqual(vm["cert"], "waiting-for-approval")
        self.assertTrue(wait_for(lambda: [c for c in self.remote()["computers"] if c["id"] == self.vm.lid][0]["waiting_online"],
                                 timeout=20, step=1), self.vm.read_log())
        self.assertFalse(self.online(self.vm))
        st, obj, _ = self.hub.post("/api/list", {"share": self.share(self.vm, "Published"), "path": ""})
        self.assertNotEqual(st, 200)
        self.assertIn("approval", json.dumps(obj))
        # Approving needs the PIN (step-up): a fresh sign-in has it.
        st, obj, _ = self.hub.post("/api/remote/approve", {"id": self.vm.lid})
        self.assertEqual(st, 200, obj)
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=30), self.vm.read_log())
        l = self.links()[self.vm.lid]
        self.assertEqual(sorted(l["shares"]), ["Inbox", "Published"])
        self.assertEqual(l["deposit"], ["Inbox"])
        self.assertEqual(l["writable"], ["Inbox"])
        acts = [e["do"] for e in self.activity()]
        for a in ("remote.code", "remote.linked", "remote.approved", "remote.connect"):
            self.assertIn(a, acts)
        self.assertEqual(set(self.proxy.asked), {f"{HUB_OV}:{self.ch}"})  # the one approved address, nothing else

    # ------------------------------------------------------------------ pilot test 1
    def test_10_browse_published_and_writes_refused(self):
        st, obj, _ = self.hub.post("/api/list", {"share": self.share(self.vm, "Published"), "path": ""})
        self.assertEqual(st, 200, obj)
        files = {e["name"]: e for e in obj["entries"]}
        self.assertIn("readme.txt", files)
        r, data = self.hub.request("GET", "/f/" + files["readme.txt"]["id"], raw=True)
        self.assertEqual(data, b"harmless pilot file\n")
        st, obj = self.deposit(self.share(self.vm, "Published"), "x.txt", b"write attempt")
        self.assertIn(st, (403, 400), obj)
        for path, body in (("/api/mkdir", {"share": self.share(self.vm, "Published"), "path": "", "name": "n"}),
                           ("/api/rename", {"id": files["readme.txt"]["id"], "name": "y.txt"})):
            st, obj, _ = self.hub.post(path, body)
            self.assertNotEqual(st, 200, (path, obj))
        self.assertEqual(sorted(os.listdir(self.pub)), ["big.bin", "notes", "readme.txt"])

    def test_11_published_read_only_at_the_vm_and_at_the_os(self):
        """A test build of the VM that claims Published takes deposits: its own
        check refuses (app layer); with that check taken out too, the
        read-only mount still refuses (OS layer)."""
        flag = os.path.join(self.base, "tb-bypass")
        tb = VM(self.base, "Cloud VM test build", self.pub, os.path.join(self.inbox_fs, "inbox-tb"),
                os.path.join(self.inbox_fs, "landing-tb"), 3129, test_build=flag)
        type(self).tb = tb
        self.link_vm(tb)
        tb.start()
        self.assertEqual(self.hub.post("/api/remote/approve", {"id": tb.lid})[0], 200)
        self.assertTrue(wait_for(lambda: self.online(tb), timeout=30), tb.read_log())
        self.assertIn("Published", self.links()[tb.lid]["deposit"])  # the hub was told so
        # App layer on the VM: refused there.
        st, obj = self.deposit(self.share(tb, "Published"), "app-layer.txt", b"should never land")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["status"], "failed", obj)
        self.assertIn("Not allowed on this computer", obj.get("detail", ""))
        # OS layer: the app check is gone, the mount refuses.
        open(flag, "w").close()
        st, obj = self.deposit(self.share(tb, "Published"), "os-layer.txt", b"should never land")
        self.assertEqual(obj["status"], "failed", obj)
        self.assertTrue("Read-only" in obj.get("detail", "") or "30" in obj.get("detail", ""), obj)
        self.assertEqual(sorted(os.listdir(self.pub)), ["big.bin", "notes", "readme.txt"])
        self.assertTrue(self.online(tb))  # and it carries on
        os.remove(flag)

    def test_12_port_scan_of_the_vm_finds_nothing_open(self):
        """Pilot test 1: the VM's tailnet address (and its own addresses) accept nothing."""
        def scan(host, ports, src=None):
            found, lock = [], threading.Lock()
            todo = iter(ports)

            def work():
                for p in todo:
                    s = socket.socket()
                    s.settimeout(0.5)
                    try:
                        if src:
                            s.bind((src, 0))
                        if s.connect_ex((host, p)) == 0:
                            with lock:
                                found.append(p)
                    except OSError:
                        pass
                    finally:
                        s.close()
            ts = [threading.Thread(target=work) for _ in range(128)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            return found
        self.assertEqual(scan(VM_OV, range(1, 65536), src=STRANGER), [])
        self.assertEqual(scan(DIRECT_VM, range(1, 65536)), [])

    # ------------------------------------------------------------------ pilot test 2
    def test_20_deposit_only_inbox(self):
        inbox = self.share(self.vm, "Inbox")
        st, obj = self.deposit(inbox, "note.txt", b"first version")
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["status"], "delivered", obj)
        self.assertTrue(obj.get("deposit"))
        self.assertNotIn("name", obj)  # never says what it was called on the VM
        with open(os.path.join(self.vm.inbox, "note.txt"), "rb") as f:
            self.assertEqual(f.read(), b"first version")
        # Can't list it...
        st, obj, _ = self.hub.post("/api/list", {"share": inbox, "path": ""})
        self.assertEqual(st, 403)
        self.assertTrue(obj.get("deposit"))
        # ...or check it for duplicates (it never says what's there)...
        st, obj, _ = self.hub.post("/api/check", {"dest": {"share": inbox}, "files": [{"name": "note.txt", "size": 13}]})
        self.assertEqual(st, 200, obj)
        self.assertFalse(obj["files"][0].get("exists"))
        # ...and can't overwrite it: the same name again, asking to replace it, into a subfolder.
        st, obj = self.deposit(inbox, "note.txt", b"second version",
                               extra={"policy": "replace", "path": "sub", "new_name": "note.txt"})
        self.assertEqual(obj["status"], "delivered", obj)
        with open(os.path.join(self.vm.inbox, "note.txt"), "rb") as f:
            self.assertEqual(f.read(), b"first version")
        with open(os.path.join(self.vm.inbox, "note (2).txt"), "rb") as f:
            self.assertEqual(f.read(), b"second version")
        for name in ("../../etc/evil.txt", "‮gpj.exe", "-rf", ".hidden"):
            st, obj = self.deposit(inbox, name, b"x")
            self.assertEqual(obj.get("status"), "delivered", (name, obj))
        names = set(os.listdir(self.vm.inbox))
        self.assertTrue({"evil.txt", "gpj.exe", "rf", "hidden"} <= names, names)
        self.assertFalse(any(n.startswith((".", "-")) or "‮" in n for n in names))
        # A folder or a move into it is refused; a copy job is fine.
        with open(os.path.join(self.hub.shares["Pictures"], "x.jpg"), "wb") as f:
            f.write(b"not really a photo")
        st, obj, _ = self.hub.post("/api/jobs", {"kind": "move", "items": [{"share": "Pictures", "path": "x.jpg"}],
                                                 "dest": {"share": inbox, "path": ""}})
        self.assertEqual(st, 400, obj)
        self.assertIn("copied", obj["error"])
        st, obj, _ = self.hub.post("/api/jobs", {"kind": "copy", "items": [{"share": "Pictures", "path": "x.jpg"}],
                                                 "dest": {"share": inbox, "path": ""}})
        self.assertEqual(st, 200, obj)
        self.assertTrue(wait_for(lambda: "x.jpg" in os.listdir(self.vm.inbox), timeout=30))
        self.assertTrue(os.path.exists(os.path.join(self.hub.shares["Pictures"], "x.jpg")))

    # ------------------------------------------------------------------ pilot test 6
    def test_30_eicar_is_quarantined_on_the_vm(self):
        st, obj = self.deposit(self.share(self.vm, "Inbox"), "eicar.com", EICAR)
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["status"], "quarantined", obj)
        self.assertNotIn("eicar.com", os.listdir(self.vm.inbox))
        q = os.path.join(self.vm.landing, "quarantine")
        recs = [json.load(open(os.path.join(q, n))) for n in os.listdir(q) if n.endswith(".json")]
        self.assertTrue(any(r["verdict"] == "threat" for r in recs), recs)
        it = [i for i in self.landing_items() if i["name"] == "eicar.com"][0]
        self.assertIn("Quarantined on Cloud VM", it["detail"])
        # Something the hub's own scanner flags never even reaches the VM.
        before = len(os.listdir(q))
        st, obj = self.deposit(self.share(self.vm, "Inbox"), "fake.bin", b"FAKE-VIRUS here")
        self.assertIn(obj["status"], ("quarantined", "blocked"), obj)
        self.assertEqual(len(os.listdir(q)), before)

    def test_40_quota_and_cap_stop_cleanly(self):
        inbox = self.share(self.vm, "Inbox")
        st, obj, _ = self.hub.post("/api/up/start", {"share": inbox, "name": "big.bin", "size": int(0.0025 * (1 << 30)) + 1})
        self.assertEqual(st, 507, obj)  # bigger than the per-file cap: refused before a byte
        n = 0
        while True:
            st, obj = self.deposit(inbox, f"fill{n}.bin", os.urandom(1 << 20))
            if st != 200:
                break
            self.assertEqual(obj["status"], "delivered", obj)
            n += 1
            self.assertLess(n, 10)
        self.assertEqual(st, 507, obj)
        self.assertGreater(n, 0)
        self.assertFalse([x for x in os.listdir(self.vm.landing) if x.endswith(".part")])
        self.assertTrue(self.online(self.vm))

    # ------------------------------------------------------------------ pilot test 3
    def test_50_tailnet_node_without_certificate_gets_nothing(self):
        # No remote link code open: the handshake itself needs a certificate.
        with self.assertRaises((ssl.SSLError, ConnectionError, OSError)):
            self.channel("/ca.crt")
        self.assertTrue(wait_for(lambda: "remote.nocert" in [e["do"] for e in self.activity()], timeout=5))
        # While a code is open: the CA and joining, nothing else.
        st, obj, _ = self.hub.post("/api/remote/new")
        self.assertEqual(st, 200)
        st, data = self.channel("/ca.crt")
        self.assertEqual(st, 200)
        for path, method in (("/link/poll", "POST"), ("/link/hello", "POST"), ("/api/shares", "GET"), ("/api/me", "GET"),
                             ("/", "GET"), ("/link/data/x", "GET")):
            self.assertTrue(self.refused_before_answer(path, method, {} if method == "POST" else None), path)
        st, data = self.channel("/link/join", "POST", {"code": "wrong", "name": "x", "csr": "x"})
        self.assertEqual(st, 403)
        st, data = self.channel("/link/join", "POST", {"code": obj["code"], "name": "no-csr"})
        self.assertEqual(st, 400)  # a remote computer must have its own certificate
        # The owner's home-network link code is no good on the channel, and a
        # remote code is no good at home.
        st, home, _ = self.hub.post("/api/links/new")
        raw = home["code"][4:]
        code = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))["c"]
        st, data = self.channel("/link/join", "POST", {"code": code, "name": "x", "csr": "x"})
        self.assertEqual(st, 403)

    def test_51_vm_pointed_at_a_different_hub_refuses_to_serve(self):
        """A look-alike hub at another tailnet address, with its own CA: the VM
        (which pins the real hub's CA from pairing) never sends it a byte of
        HTTP, so it can't ask for anything."""
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate")])
        import ipaddress
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=30))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(IMPOSTOR))]), False)
                .sign(key, hashes.SHA256()))
        cp, kp = os.path.join(self.base, "imp.crt"), os.path.join(self.base, "imp.key")
        with open(cp, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(kp, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(cp, kp)
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((IMPOSTOR, self.ch))
        srv.listen(16)
        seen = {"tcp": 0, "http": 0}

        def serve():
            while True:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                seen["tcp"] += 1
                try:
                    s = ctx.wrap_socket(c, server_side=True)
                    s.settimeout(3)
                    if s.recv(1):
                        seen["http"] += 1
                except (OSError, ssl.SSLError):
                    pass
                finally:
                    c.close()
        threading.Thread(target=serve, daemon=True).start()
        # A copy of the real VM's identity, pointed at the look-alike.
        home = os.path.join(self.base, "vm-imp")
        shutil.copytree(self.vm.home, home, ignore=shutil.ignore_patterns("vm.log", "cache*"))
        with open(os.path.join(home, ".secrets", "link.json")) as f:
            link = json.load(f)
        link["hub"] = f"https://{IMPOSTOR}:{self.ch}"
        with open(os.path.join(home, ".secrets", "link.json"), "w") as f:
            json.dump(link, f)
        type(self).proxy_imp = Proxy(3130, IMP_OV, [f"{IMPOSTOR}:{self.ch}"]).start()
        with open(os.path.join(home, "config.json")) as f:
            conf = json.load(f)
        conf["remote"]["proxy"] = f"http://{PROXY_IP}:3130"
        conf["shares"]["Inbox"] = os.path.join(self.inbox_fs, "inbox-imp")
        with open(os.path.join(home, "config.json"), "w") as f:
            json.dump(conf, f)
        imp = VM(self.base, "imp", self.pub, conf["shares"]["Inbox"], self.vm.landing, 3130, home=home)
        type(self).imp = imp
        imp.start()
        try:
            self.assertTrue(wait_for(lambda: seen["tcp"] >= 2, timeout=30), imp.read_log())
            time.sleep(2)
            self.assertEqual(seen["http"], 0)
            self.assertIn("isn't the hub this computer was linked to", imp.read_log())
        finally:
            imp.stop()
            srv.close()
            self.proxy_imp.kill()

    # ------------------------------------------------------------------ pilot test 5
    def test_60_channel_killed_mid_browse_and_mid_deposit(self):
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=30))
        st, obj, _ = self.hub.post("/api/list", {"share": self.share(self.vm, "Published"), "path": ""})
        big = [e for e in obj["entries"] if e["name"] == "big.bin"][0]
        self.proxy.rate = 256 * 1024  # 3 MB takes about 12 s
        got = {}

        def browse():
            try:
                r, data = self.hub.request("GET", "/f/" + big["id"], raw=True, timeout=60)
                got["len"] = len(data)
            except Exception as e:  # cut off mid-way
                got["err"] = type(e).__name__
        t = threading.Thread(target=browse)
        t.start()
        time.sleep(2)
        self.proxy.kill()  # the channel goes away
        t.join(60)
        self.assertTrue(got.get("err") or got.get("len", 0) < (3 << 20), got)
        self.assertTrue(wait_for(lambda: not self.online(self.vm), timeout=30))
        self.proxy.rate = None
        self.proxy.start()
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=40), self.vm.read_log())
        # Mid-deposit: the VM is fetching the file when the channel drops.
        self.proxy.rate = 128 * 1024  # 2 MB takes about 16 s
        result = {}

        def send():
            result["r"] = self.deposit(self.share(self.vm, "Inbox"), "cut.bin", os.urandom(2 << 20))
        # Room for it first: empty what the quota test filled (on the VM's side, by its owner).
        for n in os.listdir(self.vm.inbox):
            if n.startswith("fill"):
                os.remove(os.path.join(self.vm.inbox, n))
        t = threading.Thread(target=send)
        t.start()
        self.assertTrue(wait_for(lambda: any(x.endswith(".part") for x in os.listdir(self.vm.landing)), timeout=30))
        time.sleep(1)
        self.proxy.kill()
        t.join(90)
        st, obj = result["r"]
        self.assertEqual(st, 200, obj)
        self.assertEqual(obj["status"], "interrupted", obj)
        self.assertNotIn("cut.bin", os.listdir(self.vm.inbox))
        self.assertTrue(wait_for(lambda: not [x for x in os.listdir(self.vm.landing) if x.endswith(".part")], timeout=60))
        it = [i for i in self.landing_items() if i["name"] == "cut.bin"][0]
        self.assertEqual(it["status"], "error")
        self.assertIn("Interrupted", it["detail"])
        # Back by itself, with a fresh handshake; the interrupted deposit isn't resumed.
        self.proxy.rate = None
        self.proxy.start()
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=40), self.vm.read_log())
        time.sleep(6)
        self.assertNotIn("cut.bin", os.listdir(self.vm.inbox))
        it = [i for i in self.landing_items() if i["name"] == "cut.bin"][0]
        self.assertEqual(it["status"], "error")
        st, obj = self.deposit(self.share(self.vm, "Inbox"), "after.txt", b"works again")
        self.assertEqual(obj["status"], "delivered", obj)

    # ------------------------------------------------------------------ pilot test 7
    def test_70_overlay_loss_is_a_clean_offline_state(self):
        before = len(self.activity())
        self.proxy.kill()  # the VM's tailnet goes away
        self.assertTrue(wait_for(lambda: not self.online(self.vm), timeout=30))
        st, obj, _ = self.hub.post("/api/list", {"share": self.share(self.vm, "Published"), "path": ""})
        self.assertNotEqual(st, 200)
        self.assertNotIn("certificate", json.dumps(obj).lower())
        # The hub at home carries on as before.
        st, obj, _ = self.hub.post("/api/list", {"share": "Pictures", "path": ""})
        self.assertEqual(st, 200)
        time.sleep(8)  # the VM retries with backoff meanwhile...
        new = self.activity()[before:]
        # ...never by the direct route, and never as an auth failure.
        self.assertFalse([e for e in new if e.get("ip") == DIRECT_VM], new)
        self.assertFalse([e for e in new if e["do"] in ("remote.nocert", "remote.badcert", "remote.badcode")], new)
        self.assertNotIn("no longer accepts", self.vm.read_log())
        self.proxy.start()
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=40))
        # The hub's own tailnet down: the channel answers nothing until it's back.
        self.write_ts(running=False)
        self.assertTrue(wait_for(lambda: not self.online(self.vm), timeout=40))
        self.assertIn("overlay.down", [e["do"] for e in self.activity()])
        self.write_ts(running=True)
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=40))

    # ------------------------------------------------------------------ pilot tests 3 and 4
    def test_80_revoked_certificate_is_refused_at_reconnect(self):
        """The certificate half alone already shuts a VM out (its tailnet node
        is left in place here: the removal command fails on purpose)."""
        tb = self.tb
        open(self.ts + ".fail", "w").close()
        try:
            st, rec, _ = self.hub.post("/api/remote/remove", {"id": tb.lid}, timeout=60)
        finally:
            os.remove(self.ts + ".fail")
        self.assertEqual(st, 200, rec)
        self.assertEqual(rec["cert"], "revoked")
        self.assertEqual(rec["overlay"], "still-present")
        n = len(self.proxy_tb.asked)
        self.assertTrue(wait_for(lambda: len(self.proxy_tb.asked) > n + 1, timeout=30))  # it keeps trying...
        self.assertNotIn(tb.lid, self.links())  # ...and gets nothing
        self.assertTrue(wait_for(lambda: any(e["do"] in ("remote.badcert", "remote.nocert") and e.get("ip") == TB_OV
                                             for e in self.activity()), timeout=30))
        # Once its node is removed from the tailnet, Settings sees both halves done.
        self.write_ts(peers=[peer(VM_OV, "cloud-vm", "21"), peer(STRANGER, "my-phone", "31", tag="tag:stargate-owner")])
        time.sleep(3)
        gone = [r for r in self.remote()["removed"] if r["id"] == tb.lid][0]
        self.assertEqual((gone["cert"], gone["overlay"]), ("revoked", "removed"))

    def test_90_remove_remote_access_both_halves(self):
        self.assertTrue(wait_for(lambda: self.online(self.vm), timeout=40))
        st, rec, _ = self.hub.post("/api/remote/remove", {"id": self.vm.lid}, timeout=60)
        self.assertEqual(st, 200, rec)
        self.assertEqual(rec["cert"], "revoked")
        self.assertEqual(rec["overlay"], "removed")
        self.assertEqual(rec["overlay_cmd"], "ok")
        self.assertTrue(wait_for(lambda: self.vm.lid not in self.links(), timeout=5))
        n = len(self.proxy.asked)
        self.assertTrue(wait_for(lambda: len(self.proxy.asked) > n, timeout=30))  # reconnect attempts...
        time.sleep(3)
        self.assertNotIn(self.vm.lid, self.links())  # ...are refused
        self.assertTrue(any(e["do"] == "remote.refused" and e.get("ip") == VM_OV and e.get("why") == "not-a-peer"
                            for e in self.activity()))
        gone = [r for r in self.remote()["removed"] if r["id"] == self.vm.lid][0]
        self.assertEqual((gone["cert"], gone["overlay"]), ("revoked", "removed"))
        self.assertEqual(self.remote()["overlay"]["coordinator"]["kind"], "tailscale")
        self.assertIn("remote.removed", [e["do"] for e in self.activity()])

    def test_99_activity_log_has_no_content(self):
        with open(os.path.join(self.hub.home, ".secrets", "activity.jsonl")) as f:
            raw = f.read()
        for word in ("first version", "EICAR-STANDARD", "evil"):
            self.assertNotIn(word, raw)
        self.assertIn("remote.connect", raw)
        # The only tailnet destination either VM ever asked for: the hub's channel.
        self.assertEqual(set(self.proxy.asked) | set(self.proxy_tb.asked), {f"{HUB_OV}:{self.ch}"})


if __name__ == "__main__":
    unittest.main()
