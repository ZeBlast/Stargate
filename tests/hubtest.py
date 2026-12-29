"""Helpers for the tests: run a throwaway Stargate in its own temporary
folder (STARGATE_HOME), on a free port, and talk to it over HTTPS the way a
phone's browser does."""
import atexit
import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

# In a virtual environment on Windows, python.exe is a launcher that starts
# the real Python as a child process: stopping it would leave the real hub
# running, holding its files and ports. Tests start the real one directly,
# with the environment's packages on its path.
if os.name == "nt" and sys.prefix != sys.base_prefix and getattr(sys, "_base_executable", None):
    import site
    os.environ["PYTHONPATH"] = os.pathsep.join(
        [*site.getsitepackages(), *([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])])
    sys.executable = sys._base_executable

PIN = "482913"


def page_scripts():
    """The page script's files, in the order index.html loads them (app.js first)."""
    import re
    with open(os.path.join(APP, "static", "index.html"), encoding="utf-8") as f:
        html = f.read()
    return [n for n in re.findall(r'<script src="/([\w.-]+\.js)"></script>', html) if n.startswith("app")]


def page_script():
    """All of the page script, as one text (app.js and the files that continue it)."""
    out = []
    for n in page_scripts():
        with open(os.path.join(APP, "static", n), encoding="utf-8") as f:
            out.append(f.read())
    return "\n".join(out)

# A stand-in virus scanner (config "scanner" accepts any command): exit 1 =
# threat if the file contains the marker, 2 = "couldn't scan" if it contains
# the other marker, 0 = clean.
FAKE_SCANNER = r'''
import sys
data = open(sys.argv[1], "rb").read()
if b"FAKE-VIRUS" in data:
    print("Test.FakeVirus"); sys.exit(1)
if b"FAKE-SCAN-ERROR" in data:
    sys.exit(2)
sys.exit(0)
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# Every hub or laptop process a test starts, so none can outlive the run: a
# class whose setUpClass fails never gets its tearDownClass, and an orphaned
# hub holding a port then makes later runs fail in misleading ways.
_LIVE = set()


def _end(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(5)
    _LIVE.discard(proc)


@atexit.register
def _reap_all():
    for proc in list(_LIVE):
        try:
            _end(proc)
        except Exception:  # noqa: BLE001 - best effort at exit
            pass


class Hub:
    def __init__(self, cfg=None, scanner=True, pin=PIN, files=None, env=None):
        self.home = tempfile.mkdtemp(prefix="stargate-test-")
        self.port = free_port()
        self.drive_port = free_port()
        self.shares = {}
        for n in ("Pictures", "Phone uploads", "Locked"):
            p = os.path.join(self.home, "shares", n)
            os.makedirs(p)
            self.shares[n] = p
        for rel, data in (files or {}).items():  # files in place before the hub starts (and indexes)
            share, _, rest = rel.partition("/")
            os.makedirs(os.path.dirname(os.path.join(self.shares[share], rest)), exist_ok=True)
            with open(os.path.join(self.shares[share], rest), "wb") as f:
                f.write(data if isinstance(data, bytes) else data.encode())
        conf = {
            "name": "Test hub", "pin": pin, "port": self.port, "drive_port": self.drive_port,
            "shares": dict(self.shares), "upload_share": "Phone uploads", "readonly_shares": ["Locked"],
            "landing_dir": os.path.join(self.home, "landing"), "transfers_dir": os.path.join(self.home, "transfers"),
            "require_scan": True, "network_drive": False, "bind": "127.0.0.1", "min_free_mb": 0,
        }
        if scanner:
            sc = os.path.join(self.home, "scanner.py")
            with open(sc, "w") as f:
                f.write(FAKE_SCANNER)
            conf["scanner"] = [sys.executable, sc, "{file}"]
        else:
            conf["scanner"] = "none"
        conf.update(cfg or {})
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump(conf, f)
        self.env = dict(os.environ, STARGATE_HOME=self.home, STARGATE_PORT=str(self.port),
                        STARGATE_DRIVE_PORT=str(self.drive_port), PYTHONUNBUFFERED="1", STARGATE_TEST_IGNORE_FULLSCREEN="1", **(env or {}))
        self.log = open(os.path.join(self.home, "hub.log"), "w")
        self.ca = os.path.join(self.home, ".secrets", "ca.pem")
        self._spawn()
        self.cookie = None

    def crash_restart(self):
        """Kill the hub without warning (as a crash or power cut would) and start it again."""
        self.proc.kill()
        self.proc.wait(10)
        self._spawn()

    def _spawn(self):
        self.proc = subprocess.Popen([sys.executable, os.path.join(APP, "stargate.py")], cwd=APP, env=self.env,
                                     stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        _LIVE.add(self.proc)
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                _LIVE.discard(self.proc)
                raise RuntimeError("hub exited:\n" + self.read_log())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    if os.path.exists(self.ca):
                        break
            except OSError:
                time.sleep(0.2)
        else:
            _end(self.proc)  # don't leave a half-started hub behind
            raise RuntimeError("hub didn't start:\n" + self.read_log())

    def read_log(self):
        self.log.flush()
        with open(os.path.join(self.home, "hub.log"), encoding="utf-8", errors="replace") as f:
            return f.read()  # the hub writes UTF-8 whatever the system's code page

    def ctx(self, cert=None, key=None, check_hostname=True):
        c = ssl.create_default_context(cafile=self.ca)
        c.check_hostname = check_hostname  # off only for the test machine's non-private "LAN" address
        if cert:
            c.load_cert_chain(cert, key)
        return c

    def request(self, method, path, body=None, cookie=None, headers=None, host=None, ctx=None, raw=False, timeout=20,
                addr="127.0.0.1", conn=None):
        c = conn or http.client.HTTPSConnection(addr, self.port, context=ctx or self.ctx(), timeout=timeout)
        h = {"Host": host or f"{addr}:{self.port}"}
        if method != "GET":
            h["X-Stargate"] = "1"
        if body is not None and not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        ck = cookie if cookie is not None else self.cookie
        if ck:
            h["Cookie"] = f"stargate_session={ck}"
        h.update(headers or {})
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
        except ConnectionRefusedError as e:
            # The hub is gone or stopped listening: say which, with its last words.
            code = self.proc.poll()
            raise ConnectionRefusedError(
                e.errno, f"{e.strerror} -- the test hub {'exited with code %s' % code if code is not None else 'is running but not listening'}"
                f"; the end of its log:\n{self.read_log()[-2500:]}") from e
        if conn is None:
            c.close()
        if raw:
            return r, data
        try:
            obj = json.loads(data or b"{}")
        except ValueError:
            obj = {"_raw": data}
        return r.status, obj, r

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)

    def login(self, pin=PIN):
        st, obj, r = self.post("/api/login", {"pin": pin}, cookie="")
        if st != 200:
            raise AssertionError(f"login failed: {st} {obj}")
        self.cookie = r.getheader("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
        return self.cookie

    def state(self):
        return self.state_json("state.json")

    def state_json(self, name):
        try:
            with open(os.path.join(self.home, ".secrets", name)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def stop(self):
        _end(self.proc)
        self.log.close()
        shutil.rmtree(self.home, ignore_errors=True)


def wait_for(fn, timeout=20, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


class Laptop:
    """A linked computer for tests: its own STARGATE_HOME, linked to `hub`
    over loopback, sharing the given folders (name -> writable?), running
    `python stargate.py` as its agent."""

    def __init__(self, hub, shares=None, name="Laptop", files=None, env=None):
        import base64
        self.home = tempfile.mkdtemp(prefix="stargate-laptop-")
        self.shares = {}
        st, obj, _ = hub.post("/api/links/new")
        if st != 200:
            raise AssertionError(f"links/new: {st} {obj}")
        raw = obj["code"][4:]
        d = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        d["h"] = f"https://127.0.0.1:{hub.port}"  # the test hub listens on loopback only
        code = "FH1-" + base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"name": name, "shares": {}, "scanner": "none", "require_scan": False, "min_free_mb": 0}, f)
        self.env = dict(os.environ, STARGATE_HOME=self.home, PYTHONUNBUFFERED="1", STARGATE_TEST_IGNORE_FULLSCREEN="1", **(env or {}))
        self.run("--link", code, "--as", name)
        for n, writable in (shares or {"Docs": True}).items():
            p = os.path.join(self.home, "shares", n)
            os.makedirs(p)
            self.shares[n] = p
            self.run("--share", p, "--as", n, *(["--writable"] if writable else []))
        for rel, data in (files or {}).items():
            share, _, rest = rel.partition("/")
            full = os.path.join(self.shares[share], rest)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(data if isinstance(data, bytes) else data.encode())
        self.log = open(os.path.join(self.home, "agent.log"), "w")
        self.proc = subprocess.Popen([sys.executable, os.path.join(APP, "stargate.py")], cwd=APP, env=self.env,
                                     stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        _LIVE.add(self.proc)
        with open(os.path.join(self.home, ".secrets", "link.json")) as f:
            self.id = json.load(f)["id"]
        self.hub = hub
        if not wait_for(lambda: any(l["id"] == self.id and l["online"] and l["shares"]
                                    for l in hub.request("GET", "/api/links")[1].get("links", [])), timeout=30):
            _end(self.proc)
            raise RuntimeError("laptop didn't come online:\n" + self.read_log())

    def share(self, name):
        return f"@link:{self.id}:{name}"

    def run(self, *args):
        r = subprocess.run([sys.executable, os.path.join(APP, "stargate.py"), *args], cwd=APP, env=self.env,
                           capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise RuntimeError(f"stargate.py {args[0]} failed:\n{r.stdout}\n{r.stderr}")
        return r.stdout

    def read_log(self):
        self.log.flush()
        with open(os.path.join(self.home, "agent.log"), encoding="utf-8", errors="replace") as f:
            return f.read()

    def stop(self):
        _end(self.proc)
        self.log.close()
        shutil.rmtree(self.home, ignore_errors=True)
