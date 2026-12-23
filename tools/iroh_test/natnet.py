"""Build: inet <-> natA <-> hostA, inet <-> natB <-> hostB. natA/natB masquerade like home routers."""
import subprocess, sys
from pyroute2 import netns, NetNS, IPRoute
NS = ["inet", "natA", "natB", "hostA", "hostB"]
def down():
    for n in NS:
        try: netns.remove(n)
        except Exception: pass
if sys.argv[1:] == ["down"]:
    down(); sys.exit()
down()
for n in NS: netns.create(n)
def link(a, ifa, ipa, b, ifb, ipb, plen):
    with IPRoute() as ip:
        ip.link("add", ifname=ifa, kind="veth", peer=ifb)
        ip.link("set", index=ip.link_lookup(ifname=ifa)[0], net_ns_fd=a)
        ip.link("set", index=ip.link_lookup(ifname=ifb)[0], net_ns_fd=b)
    for ns, ifn, addr in ((a, ifa, ipa), (b, ifb, ipb)):
        with NetNS(ns) as n:
            i = n.link_lookup(ifname=ifn)[0]
            n.addr("add", index=i, address=addr, prefixlen=plen)
            n.link("set", index=i, state="up")
            n.link("set", index=n.link_lookup(ifname="lo")[0], state="up")
link("inet", "i-a", "198.51.100.1", "natA", "wan", "198.51.100.2", 30)
link("inet", "i-b", "198.51.100.5", "natB", "wan", "198.51.100.6", 30)
link("natA", "lanA", "192.168.1.1", "hostA", "hA", "192.168.1.2", 24)
link("natB", "lanB", "192.168.2.1", "hostB", "hB", "192.168.2.2", 24)
for ns, gw in (("natA", "198.51.100.1"), ("natB", "198.51.100.5"), ("hostA", "192.168.1.1"), ("hostB", "192.168.2.1")):
    with NetNS(ns) as n: n.route("add", dst="0.0.0.0/0", gateway=gw)
def sh(ns, cmd): subprocess.run(["nsenter", f"--net=/var/run/netns/{ns}"] + cmd, check=True)
for ns in ("inet", "natA", "natB"):
    sh(ns, ["sysctl", "-qw", "net.ipv4.ip_forward=1"])
for ns in ("natA", "natB"):
    sh(ns, ["iptables", "-t", "nat", "-A", "POSTROUTING", "-o", "wan", "-j", "MASQUERADE"])
    # like a home router: nothing comes in from the internet unless it answers something sent out
    sh(ns, ["iptables", "-A", "FORWARD", "-i", "wan", "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"])
    sh(ns, ["iptables", "-A", "FORWARD", "-i", "wan", "-j", "DROP"])
    sh(ns, ["iptables", "-A", "INPUT", "-i", "wan", "-m", "conntrack", "--ctstate", "NEW", "-j", "DROP"])
print("up")
