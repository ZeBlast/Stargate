"""Beyond the LAN, over a WireGuard overlay.

Stargate never opens a port to the internet. Beyond the home network the
hub is reached only over a tailnet (a WireGuard overlay every machine joins
by dialling out), coordinated by hosted Tailscale (the owner's choice; a
self-hosted Headscale works too and is then named as such in Settings).
A remote computer that can only dial out (a cloud VM) connects to the hub's
channel over it (stargate_remote, Handler.channel_route). This module only
*reads* the hub's local tailnet client (`tailscale status --json`,
`tailscale debug prefs`); Stargate never talks to the coordination server
itself, so it can't hammer it.

What lives here:
  in_overlay(ip)        is an address on the overlay (100.64.0.0/10, fd7a:115c:a1e0::/48)?
  overlay_addresses()   this machine's own overlay addresses
  status()              the overlay client's view: up?, coordinator, key expiry, peers
  Watch                 checks status with exponential backoff while it's down
  check_policy(text)    the ACL policy must be deny-by-default and one-way
"""
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import stargate_proc  # every child program starts without a console window
import threading
import time

OVERLAY_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
HOSTED = ("controlplane.tailscale.com", "login.tailscale.com")
MAX_KEY_DAYS = 90
BACKOFF_MIN, BACKOFF_MAX = 5, 15 * 60


def in_overlay(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a in n for n in OVERLAY_NETS if n.version == a.version)


def overlay_addresses():
    """This machine's overlay addresses: from the overlay client if it's
    installed, else from the network interfaces."""
    st = status()
    ips = [ip for ip in (st.get("self") or {}).get("ips") or [] if in_overlay(ip)]
    if ips:
        return ips
    found = set()
    try:
        out = stargate_proc.run(["ip", "-o", "addr", "show"], capture_output=True, text=True, timeout=5).stdout
        for m in re.finditer(r"inet6?\s+([0-9a-f.:]+)/", out):
            if in_overlay(m.group(1)):
                found.add(m.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            if in_overlay(info[4][0]):
                found.add(info[4][0])
    except OSError:
        pass
    return sorted(found)


def address_is_mine(addr):
    """Can we bind to it right now (the overlay interface carries it)?"""
    fam = socket.AF_INET6 if ":" in addr else socket.AF_INET
    s = socket.socket(fam, socket.SOCK_STREAM)
    try:
        s.bind((addr, 0))
        return True
    except OSError:
        return False
    finally:
        s.close()


def find_client():
    exe = os.environ.get("STARGATE_TAILSCALE") or shutil.which("tailscale")
    if not exe and os.name == "nt":
        p = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
        exe = p if os.path.isfile(p) else None
    return exe


def _run(args, timeout=8):
    exe = find_client()
    if not exe:
        return None
    try:
        r = stargate_proc.run([exe, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 and not r.stdout.strip().startswith("{"):
        return None
    try:
        return json.loads(r.stdout or "null")
    except ValueError:
        return None


def _ts(s):
    if not s or str(s).startswith("0001-"):
        return None
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", str(s))
    if not m:
        return None
    import calendar
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0))


def coordinator_of(control_url):
    u = str(control_url or "").lower()
    if not u:
        return {"kind": "unknown", "url": ""}
    host = re.sub(r"^https?://", "", u).split("/")[0].split(":")[0]
    if host in HOSTED:
        return {"kind": "tailscale", "url": control_url, "label": "Tailscale (hosted by Tailscale Inc.)"}
    return {"kind": "headscale", "url": control_url, "label": f"Self-hosted coordinator at {host}"}


def status():
    """The overlay client's view of things, or {"installed": False}."""
    if not find_client():
        return {"installed": False, "up": False}
    st = _run(["status", "--json"])
    if not isinstance(st, dict):
        return {"installed": True, "up": False, "backend": "unreachable"}
    prefs = _run(["debug", "prefs"]) or {}
    me = st.get("Self") or {}
    exp = _ts(me.get("KeyExpiry"))
    peers = []
    now = time.time()
    for p in (st.get("Peer") or {}).values():
        kx = _ts(p.get("KeyExpiry"))
        if p.get("Expired") or (kx is not None and kx <= now):
            continue  # an expired node key is as good as removed: it can't send us anything
        peers.append({"name": p.get("HostName") or p.get("DNSName") or "", "ips": p.get("TailscaleIPs") or [],
                      "online": bool(p.get("Online")), "key_expiry": kx,
                      "tags": p.get("Tags") or [], "id": str(p.get("ID") or "")})
    return {
        "installed": True, "up": st.get("BackendState") == "Running", "backend": st.get("BackendState"),
        "coordinator": coordinator_of(prefs.get("ControlURL") or ""),
        "shields_up": bool(prefs.get("ShieldsUp")),
        "self": {"name": me.get("HostName") or "", "ips": me.get("TailscaleIPs") or [], "key_expiry": exp,
                 "tags": me.get("Tags") or [],
                 "key_days_left": None if exp is None else round((exp - time.time()) / 86400, 1)},
        "peers": peers,
    }


def key_problem(st):
    """A node key must expire, within 90 days."""
    me = (st or {}).get("self") or {}
    if not st or not st.get("up"):
        return None
    if me.get("key_expiry") is None:
        return "This machine's overlay key never expires. Set an expiry of 90 days or less on the coordinator."
    if me["key_days_left"] is not None and me["key_days_left"] > MAX_KEY_DAYS + 1:
        return f"This machine's overlay key expires in {int(me['key_days_left'])} days; the limit is {MAX_KEY_DAYS}."
    return None


def peer_with_ip(st, ip):
    for p in (st or {}).get("peers") or []:
        if ip in p.get("ips", []):
            return p
    return None


class Watch:
    """Keeps an eye on the overlay: every minute while it's up, and with
    exponential backoff (5 s, 10 s, 20 s ... at most 15 minutes) while it's
    down, so a broken overlay never turns into a tight loop. Only the local
    client is asked; the coordination server is never contacted from here."""

    def __init__(self, on_change=None, every=60):
        self.on_change, self.every = on_change, every
        self.state = {"up": None, "checked": 0}
        self.delay = BACKOFF_MIN
        self.stop = False

    def check(self):
        st = status()
        was = self.state.get("up")
        st["checked"] = int(time.time())
        self.state = st
        if st.get("up"):
            self.delay = BACKOFF_MIN
        else:
            self.delay = min(BACKOFF_MAX, self.delay * 2) if was is False else BACKOFF_MIN
        if was is not None and was != st.get("up") and self.on_change:
            try:
                self.on_change(st)
            except Exception:
                pass
        return st

    def run(self):
        while not self.stop:
            self.check()
            # Wait in short steps: a check made meanwhile by someone else (the
            # channel asks when a node it doesn't know connects) counts too,
            # so a recovery isn't left waiting out a long down-time backoff.
            while not self.stop:
                wait = self.every if self.state.get("up") else self.delay
                if time.time() - self.state.get("checked", 0) >= wait:
                    break
                time.sleep(1)

    def start(self):
        threading.Thread(target=self.run, name="stargate-overlay", daemon=True).start()
        return self


# ---------------------------------------------------------------- the ACL policy

def parse_hujson(text):
    """Tailscale/Headscale policy files are HuJSON: JSON with comments and
    trailing commas."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    s = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    return json.loads(s)


def check_policy(text, port, vm_tag="tag:stargate-vm", hub_tag="tag:stargate-hub"):
    """The one-way shape of the access policy, or a list of what's wrong:
    - only "accept" rules (deny by default: anything not listed is refused),
    - every rule: the VM node -> the hub node's channel port, nothing else
      (the VM can reach exactly one destination on the tailnet),
    - the hub is never a source, and nothing may reach the VM at all
      (owner devices never connect to it: it dials out),
    - no wildcards, no SSH, no exit nodes or subnet routes approved."""
    try:
        pol = parse_hujson(text)
    except ValueError as e:
        return [f"not valid HuJSON: {e}"]
    bad = []
    rules = pol.get("acls")
    if not isinstance(rules, list) or not rules:
        bad.append("no acls list")
        rules = []
    for k in ("ssh", "autoApprovers", "nodeAttrs", "grants"):
        if pol.get(k):
            bad.append(f"{k} must be empty")
    for r in rules:
        if r.get("action") != "accept":
            bad.append(f"rule with action {r.get('action')!r}")
        src, dst = r.get("src") or [], r.get("dst") or []
        if src != [vm_tag]:
            bad.append(f"rule source must be only {vm_tag}, not {src}")
        if hub_tag in src:
            bad.append("the hub may not start connections over the tailnet")
        if dst != [f"{hub_tag}:{port}"]:
            bad.append(f"rule destination must be only {hub_tag}:{port}, not {dst}")
        if any(str(d).startswith(vm_tag) for d in dst):
            bad.append("nothing may connect to the VM")
        if r.get("proto") not in (None, "tcp"):
            bad.append("only TCP")
    if "*" in json.dumps(rules):
        bad.append("no wildcards")
    owners = (pol.get("tagOwners") or {})
    for t in (vm_tag, hub_tag):
        if t not in owners:
            bad.append(f"{t} needs an owner in tagOwners")
    return bad
