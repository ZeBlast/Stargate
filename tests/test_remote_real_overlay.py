"""The remote channel over a REAL tailnet, on one Linux machine.

Four network namespaces on a private bridge stand in for four machines:

  sgq-coord   the coordinator: Headscale, with the SHIPPED access policy
              (deploy/vm-outbound/acl-policy.hujson; its one Headscale change
              is "autogroup:admin" -> a user, as its header says)
  sgq-hub     the hub PC: tailscaled with a kernel TUN, tagged stargate-hub,
              and the real hub with its channel on the tailnet address
  sgq-vm      the cloud VM: tailscaled in userspace mode with an outbound HTTP
              CONNECT proxy and NO tailnet interface (the VM platform's
              client-only Tailscale), tagged stargate-vm, and the real
              vm-outbound agent that reaches the hub only through that proxy
  sgq-nocert  another node tagged stargate-vm, with no Stargate certificate

WireGuard, the coordinator's policy as each client enforces it, the node
keys and the proxy are all the real thing; only the "internet" between them
is a bridge with no route anywhere else. What this does NOT have is the VM
platform's own approval of each destination (tests/test_remote_channel.py
simulates that) or Tailscale's hosted coordinator (Headscale stands in).

Needs root, Linux, /dev/net/tun and headscale, tailscale and tailscaled in
the folder named by STARGATE_PILOT_BIN. Skipped otherwise.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from hubtest import APP, Hub, wait_for
from test_remote_channel import EICAR, VM, VM_SCANNER, in_netns, sh

BIN = os.environ.get("STARGATE_PILOT_BIN", "")
NS = {"coord": "sgq-coord", "hub": "sgq-hub", "vm": "sgq-vm", "nocert": "sgq-nocert"}
LAN = {"coord": "10.97.0.1", "hub": "10.97.0.2", "vm": "10.97.0.3", "nocert": "10.97.0.4"}
CHANNEL = 8767          # the port the shipped policy names
PROXY = {"vm": 3128, "nocert": 3129}

# Headscale settings for the stand-in coordinator: no update checks, no
# log upload, no outside relay maps, its own relay only for its own nodes.
HS_CONF = """\
server_url: http://{coord}:8080
listen_addr: {coord}:8080
metrics_listen_addr: 127.0.0.1:9090
grpc_listen_addr: 127.0.0.1:50443
grpc_allow_insecure: false
noise:
  private_key_path: {d}/noise_private.key
prefixes:
  v4: 100.64.0.0/10
  v6: fd7a:115c:a1e0::/48
  allocation: sequential
derp:
  server:
    enabled: true
    region_id: 999
    region_code: "home"
    region_name: "Own relay"
    verify_clients: true
    stun_listen_addr: "{coord}:3478"
    private_key_path: {d}/derp_server_private.key
    automatically_add_embedded_derp_region: true
    ipv4: {coord}
  urls: []
  paths: []
  auto_update_enabled: false
disable_check_updates: true
ephemeral_node_inactivity_timeout: 30m
database:
  type: sqlite
  sqlite:
    path: {d}/db.sqlite
    write_ahead_log: true
log:
  level: info
  format: text
policy:
  mode: file
  path: {policy}
dns:
  magic_dns: false
  base_domain: overlay.invalid
  override_local_dns: false
  nameservers:
    global: []
    split: {{}}
  search_domains: []
  extra_records: []
unix_socket: {d}/headscale.sock
unix_socket_permission: "0770"
logtail:
  enabled: false
randomize_client_port: false
"""

LISTEN = r'''
import socket, sys
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
h, p = sys.argv[1].rsplit(":", 1); s.bind((h, int(p))); s.listen()
while True:
    c, a = s.accept(); c.sendall(b"hello"); c.close()
'''


def ready():
    if not (sys.platform.startswith("linux") and os.geteuid() == 0 and os.path.exists("/dev/net/tun")):
        return False
    return all(os.access(os.path.join(BIN, b), os.X_OK) for b in ("headscale", "tailscale", "tailscaled"))


class NsHub(Hub):
    """The test hub, run (and talked to) inside the hub's namespace."""
    netns = NS["hub"]

    def _spawn(self):
        with in_netns(self.netns):
            super()._spawn()

    def request(self, *a, **kw):
        with in_netns(self.netns):
            return super().request(*a, **kw)


def via_proxy(who, target, timeout=8):
    """CONNECT through a node's tailnet proxy; returns (status line, first bytes after it)."""
    with in_netns(NS[who]):
        s = socket.create_connection(("127.0.0.1", PROXY[who]), timeout=timeout)
    try:
        s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        head = b""
        while b"\r\n\r\n" not in head:
            b = s.recv(4096)
            if not b:
                break
            head += b
        line = head.split(b"\r\n", 1)[0].decode(errors="replace")
        rest = head.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in head else b""
        if " 200" in line and not rest:
            try:
                rest = s.recv(64)
            except OSError:
                pass
        return line, rest
    except OSError as e:
        return f"error {type(e).__name__}", b""
    finally:
        s.close()


@unittest.skipUnless(ready(), "needs root, Linux, /dev/net/tun and STARGATE_PILOT_BIN with headscale, tailscale, tailscaled")
class RealTailnetChannel(unittest.TestCase):
    procs = []

    # ------------------------------------------------------------------ plumbing
    @classmethod
    def run_bg(cls, cmd, log):
        p = subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        cls.procs.append(p)
        return p

    @classmethod
    def hs(cls, *args):
        r = subprocess.run([os.path.join(BIN, "headscale"), "-c", cls.hs_conf, *args],
                           capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise RuntimeError(f"headscale {args}: {r.stdout} {r.stderr}")
        return r.stdout

    @classmethod
    def ts(cls, who, *args, check=True):
        r = subprocess.run(["ip", "netns", "exec", NS[who], os.path.join(BIN, "tailscale"),
                            f"--socket={cls.base}/{who}/ts.sock", *args], capture_output=True, text=True, timeout=60)
        if check and r.returncode:
            raise RuntimeError(f"tailscale {who} {args}: {r.stdout} {r.stderr}")
        return r.stdout

    @classmethod
    def nodes(cls):
        return json.loads(cls.hs("nodes", "list", "-o", "json") or "[]")

    @classmethod
    def key(cls, tag):
        return cls.hs("preauthkeys", "create", "-u", "1", "--tags", tag, "-e", "1h").strip().splitlines()[-1]

    @classmethod
    def up(cls, who, key=None):
        extra = [f"--authkey={key}"] if key else []
        cls.ts(who, "up", f"--login-server=http://{LAN['coord']}:8080", f"--hostname={who}-node",
               "--accept-dns=false", "--netfilter-mode=off", "--timeout=40s", *extra)

    @classmethod
    def setUpClass(cls):
        cls.procs, cls.inbox_fs = [], "/nonexistent"
        cls.base = tempfile.mkdtemp(prefix="stargate-realts-")
        try:
            cls._setup()
        except BaseException:
            cls.tearDownClass()  # unittest doesn't, when setUpClass fails: don't leave namespaces behind
            raise

    @classmethod
    def _net(cls):
        for ns in NS.values():
            sh("ip", "netns", "del", ns, check=False)
        for dev in ["sgq-br"] + [f"sgq-{w}" for w in NS]:
            sh("ip", "link", "del", dev, check=False)
        sh("ip", "link", "add", "sgq-br", "type", "bridge")
        sh("ip", "link", "set", "sgq-br", "up")
        for who, ns in NS.items():
            sh("ip", "netns", "add", ns)
            sh("ip", "link", "add", f"sgq-{who}", "type", "veth", "peer", "name", "eth0", "netns", ns)
            sh("ip", "link", "set", f"sgq-{who}", "master", "sgq-br", "up")
            sh("ip", "-n", ns, "addr", "add", LAN[who] + "/24", "dev", "eth0")
            sh("ip", "-n", ns, "link", "set", "eth0", "up")
            sh("ip", "-n", ns, "link", "set", "lo", "up")
            os.makedirs(os.path.join(cls.base, who))

    @classmethod
    def _setup(cls):
        cls._net()
        # The coordinator, with the SHIPPED policy.
        d = os.path.join(cls.base, "coord")
        with open(os.path.join(APP, "deploy", "vm-outbound", "acl-policy.hujson")) as f:
            pol = f.read()
        pol, n = re.subn(r'\["autogroup:admin"\]', '["owner@"]', pol)
        assert n == 2, pol
        policy = os.path.join(d, "acl-policy.hujson")
        with open(policy, "w") as f:
            f.write(pol)
        cls.hs_conf = os.path.join(d, "config.yaml")
        with open(cls.hs_conf, "w") as f:
            f.write(HS_CONF.format(coord=LAN["coord"], d=d, policy=policy))
        cls.run_bg(["ip", "netns", "exec", NS["coord"], os.path.join(BIN, "headscale"), "serve", "-c", cls.hs_conf],
                   os.path.join(d, "headscale.log"))
        assert wait_for(lambda: os.path.exists(os.path.join(d, "headscale.sock")), timeout=20), "headscale didn't start"
        time.sleep(1)
        cls.hs("users", "create", "owner")
        # The tailnet clients: the hub's with a real interface, the VM's and
        # the stranger's in userspace mode with only an outbound proxy.
        for who in ("hub", "vm", "nocert"):
            w = os.path.join(cls.base, who)
            cmd = ["ip", "netns", "exec", NS[who], os.path.join(BIN, "tailscaled"), f"--state={w}/state",
                   f"--socket={w}/ts.sock", f"--statedir={w}", "--port=41641"]
            if who == "hub":
                cmd.append("--tun=tailscale0")
            else:
                cmd += ["--tun=userspace-networking", f"--outbound-http-proxy-listen=127.0.0.1:{PROXY[who]}"]
            cls.run_bg(cmd, os.path.join(w, "tailscaled.log"))
        assert wait_for(lambda: all(os.path.exists(os.path.join(cls.base, w, "ts.sock")) for w in ("hub", "vm", "nocert")))
        time.sleep(1)
        cls.up("hub", cls.key("tag:stargate-hub"))
        cls.up("vm", cls.key("tag:stargate-vm"))
        cls.up("nocert", cls.key("tag:stargate-vm"))
        cls.ip = {w: cls.ts(w, "ip", "-4").strip() for w in ("hub", "vm", "nocert")}
        # The VM's namespace has no route to the tailnet at all: only the proxy.
        assert "100." not in sh("ip", "-n", NS["vm"], "route", "show", "table", "all").stdout
        # The hub's tailnet client, as the hub sees it.
        wrapper = os.path.join(cls.base, "hub", "tailscale")
        with open(wrapper, "w") as f:
            f.write(f'#!/bin/sh\nexec {BIN}/tailscale --socket={cls.base}/hub/ts.sock "$@"\n')
        os.chmod(wrapper, 0o755)
        # "Remove the VM's node from the tailnet": the coordinator's API, scripted.
        revoke = os.path.join(cls.base, "hub", "revoke.sh")
        with open(revoke, "w") as f:
            f.write(f'#!/bin/sh\nset -e\nID=$({BIN}/headscale -c {cls.hs_conf} nodes list -o json | '
                    f'{sys.executable} -c "import json,sys; print([n[\'id\'] for n in json.load(sys.stdin) '
                    f'if sys.argv[1] in n.get(\'ip_addresses\', [])][0])" "$1")\n'
                    f'exec {BIN}/headscale -c {cls.hs_conf} nodes delete -i "$ID" --force\n')
        os.chmod(revoke, 0o755)
        cls.hub = NsHub(cfg={"name": "Home PC", "remote_channel": {
            "enabled": True, "address": cls.ip["hub"], "port": CHANNEL, "overlay_check_seconds": 2,
            "revoke_cmd": [revoke, "{ip}"]}}, env={"STARGATE_TAILSCALE": wrapper, "STARGATE_HEARTBEAT": "3"})
        cls.hub.login()
        if not wait_for(lambda: cls.remote()["listening"], timeout=30, step=1):
            raise RuntimeError("channel didn't start:\n" + cls.hub.read_log())
        # The VM's folders: Published read-only in its own mount namespace,
        # the Inbox and landing zone on their own small file system.
        bindir = os.path.join(cls.base, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "vmscanner.py"), "w") as f:
            f.write(VM_SCANNER)
        cls.pub = os.path.join(cls.base, "published")
        os.makedirs(cls.pub)
        with open(os.path.join(cls.pub, "readme.txt"), "w") as f:
            f.write("harmless pilot file\n")
        cls.img = os.path.join(cls.base, "inbox.img")
        cls.inbox_fs = os.path.join(cls.base, "inbox-fs")
        os.makedirs(cls.inbox_fs)
        sh("fallocate", "-l", "32M", cls.img)
        sh("mkfs.ext4", "-q", "-F", "-E", "nodiscard", cls.img)
        sh("mount", "-o", "loop,noexec,nosuid,nodev", cls.img, cls.inbox_fs)
        cls.vm = VM(cls.base, "Cloud VM", cls.pub, os.path.join(cls.inbox_fs, "inbox"),
                    os.path.join(cls.inbox_fs, "landing"), PROXY["vm"], netns=NS["vm"], proxy_host="127.0.0.1",
                    quota_gb=0.02, max_gb=0.01)

    @classmethod
    def tearDownClass(cls):
        v = getattr(cls, "vm", None)
        if v:
            v.stop()
        if getattr(cls, "hub", None):
            cls.hub.stop()
        for p in reversed(cls.procs):
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        subprocess.run(["pkill", "-f", f"{cls.base}/"], check=False)
        sh("umount", cls.inbox_fs, check=False)
        for ns in NS.values():
            sh("ip", "netns", "del", ns, check=False)
        sh("ip", "link", "del", "sgq-br", check=False)
        shutil.rmtree(cls.base, ignore_errors=True)

    # ------------------------------------------------------------------ helpers
    @classmethod
    def remote(cls):
        st, obj, _ = cls.hub.request("GET", "/api/remote")
        assert st == 200, (st, obj)
        return obj

    def links(self):
        st, obj, _ = self.hub.request("GET", "/api/shares")
        self.assertEqual(st, 200, obj)
        return {l["id"]: l for l in obj["links"]}

    def online(self):
        return (self.links().get(self.vm.lid) or {}).get("online")

    def share(self, name):
        return f"@link:{self.vm.lid}:{name}"

    def activity(self):
        try:
            with open(os.path.join(self.hub.home, ".secrets", "activity.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def deposit(self, share, name, data):
        import hashlib
        st, s, _ = self.hub.post("/api/up/start", {"share": share, "name": name, "size": len(data),
                                                   "key": f"{name}|{len(data)}|{time.time()}"})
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
        st, obj, _ = self.hub.post("/api/up/finish", {"uid": s["uid"]}, timeout=90)
        return st, obj

    # ------------------------------------------------------------------ the access policy on the wire
    def test_0_policy_is_one_way_on_the_wire(self):
        # Each client's packet filter, as the coordinator pushed it from the shipped policy.
        hub_rules = json.loads(self.ts("hub", "debug", "netmap")).get("PacketFilterRules") or []
        self.assertEqual(len(hub_rules), 1, hub_rules)
        self.assertEqual(hub_rules[0]["IPProto"], [6])
        self.assertTrue(all(p["Ports"] == {"First": CHANNEL, "Last": CHANNEL} for p in hub_rules[0]["DstPorts"]))
        import ipaddress
        src = [ipaddress.ip_network(n) for n in hub_rules[0]["SrcIPs"]]
        for who in ("vm", "nocert"):  # the two stargate-vm nodes, and nobody else
            self.assertTrue(any(ipaddress.ip_address(self.ip[who]) in n for n in src), (who, src))
        self.assertFalse(any(ipaddress.ip_address(self.ip["hub"]) in n for n in src), src)
        self.assertLessEqual(sum(n.num_addresses for n in src if n.version == 4), 2, src)
        for who in ("vm", "nocert"):
            self.assertFalse(json.loads(self.ts(who, "debug", "netmap")).get("PacketFilterRules"), who)
        # VM -> the hub's channel port: through. VM -> any other port on the hub: not.
        lis = os.path.join(self.base, "listen.py")
        with open(lis, "w") as f:
            f.write(LISTEN)
        self.run_bg(["ip", "netns", "exec", NS["hub"], sys.executable, lis, f"{self.ip['hub']}:2222"], lis + ".log")
        time.sleep(1)
        with in_netns(NS["hub"]), socket.create_connection((self.ip["hub"], 2222), timeout=3) as s:
            self.assertEqual(s.recv(5), b"hello")  # it's there, from the hub itself
        line, rest = via_proxy("vm", f"{self.ip['hub']}:2222")
        self.assertNotEqual(rest, b"hello", line)
        line, _ = via_proxy("vm", f"{self.ip['hub']}:{CHANNEL}")
        self.assertIn(" 200", line)
        # VM -> another VM-tagged node: not even its proxy port.
        line, rest = via_proxy("vm", f"{self.ip['nocert']}:{PROXY['nocert']}")
        self.assertFalse(" 200" in line and rest, line)

    def test_1_port_scan_of_the_vm_from_the_hub(self):
        """Pilot test 1, on a real tailnet: from the hub (the only node
        the VM talks to), every TCP port on the VM's tailnet address. Nothing
        of Stargate's answers. The one port that can answer belongs to the
        VM's Tailscale client itself: its PeerAPI, which Tailscale lets
        through every node's packet filter by design (it checks each request
        itself), so no tailnet policy can close it. It is reported here, not
        hidden: see ARCHITECTURE.md, "Tailscale's own PeerAPI"."""
        peerapi = set()
        for pr in json.loads(self.ts("hub", "status", "--json")).get("Peer", {}).values():
            if self.ip["vm"] in pr.get("TailscaleIPs", []):
                peerapi = {int(u.rsplit(":", 1)[1]) for u in pr.get("PeerAPIURL") or []}
        self.assertEqual(len(peerapi), 1, peerapi)
        found, lock, todo = [], threading.Lock(), iter(range(1, 65536))

        def work():
            for p in todo:
                with in_netns(NS["hub"]):
                    s = socket.socket()
                s.settimeout(0.6)
                try:
                    if s.connect_ex((self.ip["vm"], p)) == 0:
                        with lock:
                            found.append(p)
                except OSError:
                    pass
                finally:
                    s.close()
        ts = [threading.Thread(target=work) for _ in range(512)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        print(f"\n  port scan of the VM's tailnet address: open {sorted(found)} "
              f"(Tailscale PeerAPI {sorted(peerapi)})", flush=True)
        self.assertTrue(set(found) <= peerapi, (found, peerapi))
        # And in the VM's namespace, no listening socket belongs to Stargate.
        for line in sh("ip", "netns", "exec", NS["vm"], "ss", "-ltunpH").stdout.splitlines():
            self.assertIn('"tailscaled"', line)

    def test_1b_what_the_vm_gets_from_the_hubs_peerapi(self):
        """The other direction: the VM can reach the hub's Tailscale PeerAPI
        the same way. Every request it can make there is refused by
        Tailscale (403): no files (Taildrop needs the same owner or a grant,
        and the policy has no grants), no DNS (the hub is not an exit node),
        no debug pages."""
        hp = None
        for pr in json.loads(self.ts("vm", "status", "--json")).get("Peer", {}).values():
            if self.ip["hub"] in pr.get("TailscaleIPs", []):
                hp = int(pr["PeerAPIURL"][0].rsplit(":", 1)[1])
        self.assertTrue(hp)
        for path, method in (("/", "GET"), ("/v0/env", "GET"), ("/v0/metrics", "GET"), ("/v0/goroutines", "GET"),
                             ("/v0/interfaces", "GET"), ("/v0/sockstats", "GET"), ("/v0/put/x.txt", "PUT"),
                             ("/dns-query?q=AAAA", "GET"), ("/v0/doctor", "POST"), ("/v0/ingress", "POST")):
            got = None
            for _ in range(10):  # the first packets can wait for the WireGuard path
                with in_netns(NS["vm"]):
                    s = socket.create_connection(("127.0.0.1", PROXY["vm"]), timeout=10)
                try:
                    s.sendall(f"CONNECT {self.ip['hub']}:{hp} HTTP/1.1\r\n\r\n".encode())
                    head = b""
                    while b"\r\n\r\n" not in head:
                        head += s.recv(4096) or b"\r\n\r\n"
                    if b" 200" not in head.split(b"\r\n", 1)[0]:
                        time.sleep(1)
                        continue
                    s.sendall(f"{method} {path} HTTP/1.0\r\nHost: x\r\nContent-Length: 0\r\n\r\n".encode())
                    data = b""
                    while True:
                        b = s.recv(4096)
                        if not b:
                            break
                        data += b
                    got = data.split(b"\r\n", 1)[0]
                    break
                except OSError:
                    time.sleep(1)
                finally:
                    s.close()
            self.assertTrue(got and (b" 403" in got or b" 404" in got or b" 405" in got), (path, got))

    # ------------------------------------------------------------------ pairing, pilot test 1
    def test_2_link_approve_browse(self):
        st, obj, _ = self.hub.post("/api/remote/new")
        self.assertEqual(st, 200, obj)
        r = self.vm.cli("--link", obj["code"].split()[-1])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("outbound channel", r.stdout)
        self.vm.lid = self.vm.link()["id"]
        type(self).vm.lid = self.vm.lid
        self.vm.start()
        self.assertTrue(wait_for(lambda: "listens on nothing" in self.vm.read_log(), timeout=30), self.vm.read_log())
        own = [line for line in sh("ip", "netns", "exec", NS["vm"], "ss", "-ltunpH").stdout.splitlines()
               if f"pid={self.vm.proc.pid}," in line]
        self.assertEqual(own, [])
        self.assertTrue(wait_for(lambda: [c for c in self.remote()["computers"] if c["id"] == self.vm.lid][0]
                                 .get("waiting_online"), timeout=30, step=1), self.vm.read_log())
        self.assertFalse(self.online())
        self.assertEqual(self.hub.post("/api/remote/approve", {"id": self.vm.lid})[0], 200)
        self.assertTrue(wait_for(self.online, timeout=40), self.vm.read_log())
        rec = [c for c in self.remote()["computers"] if c["id"] == self.vm.lid][0]
        self.assertEqual(rec.get("overlay_ip"), self.ip["vm"])
        st, obj, _ = self.hub.post("/api/list", {"share": self.share("Published"), "path": ""}, timeout=30)
        self.assertEqual(st, 200, obj)
        fid = [e for e in obj["entries"] if e["name"] == "readme.txt"][0]["id"]
        r, data = self.hub.request("GET", "/f/" + fid, raw=True, timeout=30)
        self.assertEqual(data, b"harmless pilot file\n")
        st, obj = self.deposit(self.share("Published"), "w.txt", b"write attempt")
        self.assertIn(st, (400, 403), obj)
        self.assertEqual(os.listdir(self.pub), ["readme.txt"])

    # ------------------------------------------------------------------ pilot tests 2 and 6
    def test_3_deposit_only_inbox_and_eicar(self):
        inbox = self.share("Inbox")
        for body in (b"over the real tailnet", b"again"):
            st, obj = self.deposit(inbox, "pilot.txt", body)
            self.assertEqual((st, obj.get("status")), (200, "delivered"), obj)
        names = sorted(n for n in os.listdir(self.vm.inbox) if n != "lost+found")
        self.assertEqual(names, ["pilot (2).txt", "pilot.txt"])
        with open(os.path.join(self.vm.inbox, "pilot.txt"), "rb") as f:
            self.assertEqual(f.read(), b"over the real tailnet")
        self.assertEqual(self.hub.post("/api/list", {"share": inbox, "path": ""})[0], 403)
        big = os.urandom(5 << 20)
        st, obj = self.deposit(inbox, "big.bin", big)
        self.assertEqual(obj.get("status"), "delivered", obj)
        with open(os.path.join(self.vm.inbox, "big.bin"), "rb") as f:
            self.assertEqual(f.read(), big)
        st, obj = self.deposit(inbox, "eicar.com", EICAR)
        self.assertEqual(obj.get("status"), "quarantined", obj)
        self.assertNotIn("eicar.com", os.listdir(self.vm.inbox))

    # ------------------------------------------------------------------ pilot test 3
    def test_4_tailnet_node_without_a_certificate_gets_nothing(self):
        import ssl
        # (the first packets can wait for the WireGuard path to this node)
        line = wait_for(lambda: (lambda l: l if " 200" in l else None)(via_proxy("nocert", f"{self.ip['hub']}:{CHANNEL}")[0]),
                        timeout=60, step=1)
        self.assertIn(" 200", line or "")  # the tailnet lets it reach the port (same tag as the VM)...
        with in_netns(NS["nocert"]):
            raw = socket.create_connection(("127.0.0.1", PROXY["nocert"]), timeout=10)
        try:
            raw.sendall(f"CONNECT {self.ip['hub']}:{CHANNEL} HTTP/1.1\r\n\r\n".encode())
            head = b""
            while b"\r\n\r\n" not in head:
                head += raw.recv(4096)
            ctx = ssl.create_default_context(cafile=self.hub.ca)
            ctx.check_hostname = False
            with self.assertRaises((ssl.SSLError, ConnectionError, OSError)):
                with ctx.wrap_socket(raw, server_hostname=self.ip["hub"]) as t:  # ...the hub doesn't
                    t.sendall(b"GET /ca.crt HTTP/1.1\r\nHost: x\r\n\r\n")
                    if not t.recv(100):
                        raise ConnectionError("closed")
        finally:
            raw.close()
        self.assertTrue(wait_for(lambda: any(e["do"] in ("remote.nocert", "remote.badcert")
                                             and e.get("ip") == self.ip["nocert"] for e in self.activity()), timeout=10))

    # ------------------------------------------------------------------ pilot test 7
    def test_5_overlay_loss_is_a_clean_offline_state(self):
        self.assertTrue(wait_for(self.online, timeout=30))
        before = len(self.activity())
        self.ts("vm", "down")
        try:
            self.assertTrue(wait_for(lambda: not self.online(), timeout=60))
            st, obj, _ = self.hub.post("/api/list", {"share": self.share("Published"), "path": ""})
            self.assertNotEqual(st, 200)
            self.assertNotIn("certificate", json.dumps(obj).lower())
            self.assertEqual(self.hub.post("/api/list", {"share": "Pictures", "path": ""})[0], 200)  # home: fine
            self.assertIsNone(self.vm.proc.poll())  # the VM agent keeps trying, no crash
            new = self.activity()[before:]
            self.assertFalse([e for e in new if e["do"] in ("remote.nocert", "remote.badcert", "remote.badcode")], new)
        finally:
            self.up("vm")
        self.assertTrue(wait_for(self.online, timeout=360, step=2), self.vm.read_log()[-2000:])  # backoff tops at 4 s here

    # ------------------------------------------------------------------ pilot test 4
    def test_6_remove_remote_access_both_halves(self):
        self.assertTrue(wait_for(self.online, timeout=60))
        st, rec, _ = self.hub.post("/api/remote/remove", {"id": self.vm.lid}, timeout=90)
        self.assertEqual(st, 200, rec)
        self.assertEqual((rec["cert"], rec["overlay_cmd"]), ("revoked", "ok"), rec)
        self.assertTrue(wait_for(lambda: [r for r in self.remote()["removed"] if r["id"] == self.vm.lid][0]["overlay"]
                                 == "removed", timeout=30, step=1))
        self.assertFalse([n for n in self.nodes() if self.ip["vm"] in n.get("ip_addresses", [])])  # gone on the coordinator
        self.assertNotIn(self.vm.lid, self.links())
        time.sleep(6)
        self.assertNotIn(self.vm.lid, self.links())
        self.assertIn("remote.removed", [e["do"] for e in self.activity()])


if __name__ == "__main__":
    unittest.main()
