"""Check the "nothing leaves your network" claim yourself.

Starts a throwaway hub (its own temporary folder, a free port) with every
outgoing connection and name lookup it makes written to a log, runs a
session against it (sign in, list, upload, view, thumbnails, search, the
network drive), then lists everything the hub tried to reach. Anything that
isn't this computer or a private home-network address is flagged.

    python tools/trace_egress.py

It exits with status 1 if anything outside your network was contacted.

Cloud mode, for a hub with Google Drive turned on:

    python tools/trace_egress.py --cloud --home "C:\\path\\to\\Stargate"

Stop Stargate first. The hub's data folder is copied to a temporary folder
(the original isn't touched), started on a free port, paired with the tool,
and every Drive folder you picked is listed and its first small file read.
Most Google traffic goes through rclone (the hub itself asks Google
only for a new account's email), so rclone is pointed at a small
recording proxy inside this tool: every host it asks for is written down,
and anything that isn't Google is refused and fails the run. The hub's own
Python code is traced as above; an outside address counts as Google only if
it came from looking up a Google name. Without --home there's no signed-in
account, so cloud mode only shows that nothing else is contacted.
"""
import argparse
import ipaddress
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(APP, "tests"))

GOOGLE = re.compile(r"(^|\.)(googleapis\.com|google\.com|googleusercontent\.com|gstatic\.com)\.?$", re.I)


def is_google(host):
    return bool(GOOGLE.search(str(host or "")))


def is_local(host):
    try:
        a = ipaddress.ip_address(str(host).split("%")[0])
        return a.is_private or a.is_loopback or a.is_link_local
    except ValueError:
        return str(host) in ("localhost", "None", "")


class RecordingProxy:
    """An HTTPS (CONNECT) proxy for rclone: writes down each host, passes
    Google through, refuses everything else."""

    def __init__(self):
        self.seen, self.refused = [], []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(50)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        try:
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 65536:
                b = c.recv(4096)
                if not b:
                    return
                head += b
            line = head.split(b"\r\n", 1)[0].decode("latin-1")
            m = re.match(r"CONNECT ([^:\s]+):(\d+) ", line)
            if not m:
                c.sendall(b"HTTP/1.1 405 Only CONNECT\r\n\r\n")
                return
            host, port = m.group(1), int(m.group(2))
            self.seen.append(f"{host}:{port}")
            if not is_google(host):
                self.refused.append(f"{host}:{port}")
                c.sendall(b"HTTP/1.1 403 Not Google\r\n\r\n")
                return
            u = socket.create_connection((host, port), timeout=30)
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            self._pipe(c, u)
        except OSError:
            pass
        finally:
            c.close()

    @staticmethod
    def _pipe(a, b):
        socks = [a, b]
        while True:
            r, _, _ = select.select(socks, [], [], 120)
            if not r:
                return
            for s in r:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)

    def close(self):
        self.sock.close()


def session(h):
    h.request("GET", "/")
    h.request("GET", "/api/shares")
    st, obj, _ = h.post("/api/list", {"share": "Pictures", "path": ""})
    for e in obj.get("entries", []):
        if e.get("id"):
            h.request("GET", "/f/" + e["id"], raw=True)
            h.request("GET", "/t/" + e["id"], raw=True)
    h.request("PUT", "/api/upload", body=b"x" * 100000,
              headers={"X-Share": "Phone uploads", "X-Path": "", "X-Name": "up.bin"})
    h.post("/api/search", {"q": "photo"})
    h.post("/api/drive/password")
    h.request("GET", "/api/storage")


def cloud_session(h):
    """List every Drive folder the hub has and read its first small file."""
    links = h.request("GET", "/api/shares")[1].get("links") or []
    n = 0
    for l in links:
        if not l.get("cloud"):
            continue
        for share in l.get("shares", []):
            st, obj, _ = h.post("/api/list", {"share": f"@link:{l['id']}:{share}", "path": ""}, timeout=120)
            for e in (obj.get("entries") or [])[:50]:
                if e.get("id") and (e.get("size") or 0) < (2 << 20):
                    h.request("GET", "/f/" + e["id"], raw=True, timeout=120)
                    break
            n += 1
    return n


class HomeHub:
    """A copy of an existing Stargate folder, started on a free port."""

    def __init__(self, home, log, env):
        from hubtest import free_port
        self.home = tempfile.mkdtemp(prefix="stargate-trace-")
        shutil.copytree(home, self.home, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".cache", "transfers", "_uploads"))
        cfgp = os.path.join(self.home, "config.json")
        with open(cfgp, encoding="utf-8") as f:
            cfg = json.load(f)
        self.port = free_port()
        cfg.update(port=self.port, drive_port=free_port(), bind="127.0.0.1", network_drive=False)
        with open(cfgp, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        env = {**os.environ, **env, "STARGATE_HOME": self.home}
        script = os.path.join(APP, "stargate.py")
        out = subprocess.run([sys.executable, script, "--pair"], env=env, capture_output=True, text=True, timeout=60)
        tok = re.search(r"/#/pair/([\w-]+)", out.stdout)
        if not tok:
            raise SystemExit("Couldn't make a pairing code for the copy: " + out.stdout[-400:] + out.stderr[-400:])
        self.proc = subprocess.Popen([sys.executable, script], env=env, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        from hubtest import Hub
        self.h = Hub.__new__(Hub)
        self.h.home, self.h.port, self.h.proc, self.h.cookie = self.home, self.port, self.proc, None
        for _ in range(100):
            try:
                st, obj, r = self.h.post("/api/pair/redeem", {"token": tok.group(1)}, cookie="")
                if st == 200:
                    self.h.cookie = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
                    break
            except OSError:
                time.sleep(0.3)

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.home, ignore_errors=True)


def classify(seen, cloud):
    """Which log entries went outside the network (and, in cloud mode, not to Google)."""
    google_ips = set()
    for ev in seen:
        if ev["kind"] == "answer" and is_google(ev["target"]):
            google_ips.update(ev.get("ips") or [])
    bad = []
    for ev in seen:
        if ev["kind"] == "answer":
            continue
        t = ev["target"]
        host = t[0] if isinstance(t, list) else t
        if is_local(host):
            continue
        if cloud and (is_google(host) or host in google_ips):
            continue
        if ev["kind"] == "lookup" and not cloud:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                bad.append(ev)  # looking up an outside name already tells a DNS server something
            continue
        bad.append(ev)
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cloud", action="store_true", help="Google Drive on: only Google may be contacted")
    ap.add_argument("--home", help="cloud mode: the Stargate data folder to copy (stop Stargate first)")
    a = ap.parse_args(argv)
    log = os.path.join(tempfile.mkdtemp(), "trace.jsonl")
    env = {"STARGATE_TRACE_LOG": log,
           "PYTHONPATH": os.path.join(HERE, "trace") + os.pathsep + os.environ.get("PYTHONPATH", "")}
    proxy = None
    if a.cloud:
        proxy = RecordingProxy()
        url = f"http://127.0.0.1:{proxy.port}"
        env.update(HTTPS_PROXY=url, HTTP_PROXY=url, https_proxy=url, http_proxy=url,
                   NO_PROXY="127.0.0.1,localhost,::1", no_proxy="127.0.0.1,localhost,::1")
    os.environ.update(env)
    drive_folders = 0
    if a.home:
        if not a.cloud:
            raise SystemExit("--home is for --cloud")
        hh = HomeHub(a.home, log, env)
        try:
            session_ok = hh.h.cookie is not None
            if session_ok:
                drive_folders = cloud_session(hh.h)
        finally:
            hh.stop()
    else:
        from hubtest import Hub
        h = Hub({"network_drive": True, **({"cloud_enabled": True} if a.cloud else {})},
                files={"Pictures/photo.txt": "hello"})
        try:
            h.login()
            session(h)
            if a.cloud:
                drive_folders = cloud_session(h)
        finally:
            h.stop()
    seen = []
    if os.path.exists(log):
        with open(log, encoding="utf-8") as f:
            seen = [json.loads(line) for line in f]
    bad = classify(seen, a.cloud)
    calls = [e for e in seen if e["kind"] != "answer"]
    print(f"{len(calls)} network calls by the hub during the session:")
    for ev in calls:
        print(f"  {ev['kind']:<12} {ev['target']}")
    if proxy:
        print(f"\nrclone asked the recording proxy for {len(proxy.seen)} connection(s):")
        for x in sorted(set(proxy.seen)):
            print(f"  {x}{'   REFUSED: not Google' if x in proxy.refused else ''}")
        print(f"Drive folders listed: {drive_folders}" + ("" if drive_folders else
              " (no Google account signed in here, so only the rest was checked; use --home)"))
        proxy.close()
    if bad or (proxy and proxy.refused):
        print("\nOUTSIDE YOUR NETWORK" + (" AND NOT GOOGLE:" if a.cloud else ":"))
        for ev in bad:
            print(f"  {ev['kind']:<12} {ev['target']}")
        for x in (proxy.refused if proxy else []):
            print(f"  rclone       {x}")
        return 1
    print("\nNothing outside this computer and your home network was contacted"
          + (", apart from Google for Drive." if a.cloud else "."))
    print("(The UDP 'connects' to x.x.255.255 port 9 only ask the operating system which local address\n"
          " it would use for each private range; no packet is sent.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
