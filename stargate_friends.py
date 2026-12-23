"""Friend hubs: send files and folders straight to someone else's Stargate (see ARCHITECTURE.md, "Friend hubs").

Off by default. Two hubs that are friends talk directly over the internet with iroh (QUIC, each hub
known by its own key), hole-punching through home routers. To find each other they need one
relay: a small program (iroh-relay) that one friend's hub runs with "Relay for friends" on. Both
hubs connect out to it; it introduces them and, when a direct path can't be made, passes their
encrypted traffic along. Nothing else outside is involved: no iroh lookup service, no public
relays (the iroh library is told to use only the relays in friend codes, and to trust only those
relays' own certificates; see tools/iroh_build/).

  * A friend code is made on one hub (PIN) and pasted into the other. It carries the first hub's
    key, its relay's address, certificate and password, and a one-time secret. It works once,
    for 24 hours. Redeeming it makes the two hubs friends, both ways.
  * Sending: pick files or folders, Send to a friend. The friend sees the list (names, sizes)
    and presses Accept (PIN) or Decline. Nothing is copied before Accept.
  * Receiving: the receiving hub fetches each file itself, in pieces, so a transfer that stops
    (a router, a restart, a laptop lid) picks up where it stopped. Each file is checked against
    the fingerprint the sender gave, then goes through the landing zone's virus check like any
    other arrival, into <upload folder>/From friends/<name> <date>/.
  * The sending hub serves only the files of offers it made to that friend, and only while they
    are unchanged since it sent the offer.

The records (friends, codes, offers) live in state.json under "friends"; the hub's key and the
relay's certificate authority and password are in .secrets. The network side runs on one
asyncio loop in its own thread (Node); the hub's request threads call into it.
"""
import asyncio
import base64
import datetime
import atexit
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import struct
import threading
import time

sg = None  # the stargate module (bind)


def bind(module):
    global sg
    if sg is None or module.__name__ == "__main__":
        sg = module


ALPN = b"stargate/friend/1"
CODE_PREFIX = "SGF1-"
CODE_TTL = 86400
MAX_FRIENDS = 50
MAX_FILES = 5000           # per offer
MAX_DEPTH = 32
PIECE = 1024 * 1024
HEADER_MAX = 8 * 1024 * 1024  # an offer's list of names can be big; file data isn't in headers
DEFAULT_PORT = 3443
DEFAULT_QUIC = 7842
DEFAULT_HUB_PORT = 7843   # the relay hub's own endpoint, forwarded too so friends reach it directly
CONNECT_TIMEOUT = 30
RETRY_MAX = 300


def iroh_ok():
    """True if the iroh library that can trust a relay's own certificate is installed
    (Stargate's build, tools/iroh_build/; the one on PyPI can't)."""
    try:
        import iroh  # type: ignore  # noqa: F401
    except Exception:  # noqa: BLE001 - missing, or built for another Python
        return False
    return hasattr(iroh.EndpointBuilder, "relay_trust_roots")


def cfg():
    c = sg.CFG.get("friends")
    return c if isinstance(c, dict) else {}


def enabled():
    return bool(cfg().get("enabled"))


def relay_cfg():
    r = cfg().get("relay")
    return r if isinstance(r, dict) else {}


# ------------------------------------------------------------------ records

def records():
    sg.STATE.reload()
    return json.loads(json.dumps(sg.STATE.data.get("friends") or {}))


def update(fn):
    """Change the friends records under the state lock; fn(records) may return a value."""
    with sg.STATE.lock:
        sg.STATE.reload(force=True)
        d = sg.STATE.data.setdefault("friends", {})
        for k in ("peers", "codes", "in", "out"):
            d.setdefault(k, {})
        out = fn(d)
        sg.STATE.save()
        return out


def peer(pid):
    return (records().get("peers") or {}).get(pid)


def short(pid):
    return (pid or "")[:10]


# ------------------------------------------------------------------ friend codes

def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_code(name, eid, relay, secret, exp):
    body = {"v": 1, "n": name, "id": eid, "r": relay, "s": secret, "e": int(exp)}
    return CODE_PREFIX + _b64(json.dumps(body, separators=(",", ":")).encode())


def check_relay(r):
    """A relay description from a friend code: {u: https address, q: QUIC port, c: CA (PEM), t: password}."""
    if not isinstance(r, dict):
        raise sg.PathError("That friend code has no relay")
    u, q, c, t = r.get("u"), r.get("q"), r.get("c"), r.get("t")
    if not (isinstance(u, str) and re.fullmatch(r"https://[A-Za-z0-9.\-\[\]:]{1,300}/?", u)):
        raise sg.PathError("That friend code's relay address isn't right")
    if not (isinstance(q, int) and 0 < q < 65536):
        raise sg.PathError("That friend code's relay port isn't right")
    if not (isinstance(c, str) and c.startswith("-----BEGIN CERTIFICATE-----") and len(c) < 8000):
        raise sg.PathError("That friend code's relay certificate isn't right")
    if not (isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9_\-]{16,128}", t)):
        raise sg.PathError("That friend code's relay password isn't right")
    return {"u": u.rstrip("/") + "/", "q": q, "c": c, "t": t}


def read_code(text, now=None):
    text = re.sub(r"\s+", "", str(text or ""))
    if not text.startswith(CODE_PREFIX):
        raise sg.PathError("That isn't a Stargate friend code. It starts with " + CODE_PREFIX)
    try:
        body = json.loads(_unb64(text[len(CODE_PREFIX):]))
    except (ValueError, TypeError):
        raise sg.PathError("That friend code is damaged. Copy it again, all of it.") from None
    if not isinstance(body, dict) or body.get("v") != 1:
        raise sg.PathError("That friend code is from a newer Stargate. Update this hub first.")
    eid, sec, exp = body.get("id"), body.get("s"), body.get("e")
    if not (isinstance(eid, str) and re.fullmatch(r"[0-9a-f]{64}", eid)):
        raise sg.PathError("That friend code is damaged. Copy it again, all of it.")
    if not (isinstance(sec, str) and re.fullmatch(r"[A-Za-z0-9_\-]{20,64}", sec)):
        raise sg.PathError("That friend code is damaged. Copy it again, all of it.")
    if not isinstance(exp, int) or exp < (now or time.time()):
        raise sg.PathError("That friend code has expired. Ask your friend for a new one.")
    name = clean_name(body.get("n"))
    return {"id": eid, "name": name, "relay": check_relay(body.get("r")), "secret": sec, "exp": exp}


def clean_name(n):
    n = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", str(n or ""))
    n = re.sub(r"\s+", " ", n).strip()[:60]
    return n or "A friend"


# ------------------------------------------------------------------ paths

def clean_rel(rel):
    """A path inside an offer (folder/sub/file.txt), as the receiver will write it. Raises if it
    tries to leave its folder, is hidden, or names nothing."""
    if not isinstance(rel, str) or not rel or len(rel) > 4000:
        raise ValueError("bad path")
    parts = rel.replace("\\", "/").split("/")
    if len(parts) > MAX_DEPTH:
        raise ValueError("too deep")
    out = []
    for p in parts:
        if p in ("", ".", "..") or p.startswith("."):
            raise ValueError("bad path")
        s = sg.safe_filename(p)
        if not s or s.startswith("."):
            raise ValueError("bad path")
        out.append(s)
    return "/".join(out)


def manifest(items):
    """The files an offer sends: [{"rel", "full", "size", "mtime"}] from the page's
    [{share, path}]. Folders are walked (hidden files and links left out). Only the
    hub's own shared folders: not an Inbox, a linked computer or Drive."""
    files, seen = [], set()
    for it in items or []:
        share = str(it.get("share") or "")
        rel = str(it.get("path") or "").strip("/")
        if share.startswith("@") or sg.link_share(share) or share == getattr(sg, "PC_SHARE", None):
            raise sg.PathError("Friends can be sent files from this hub's own folders only")
        full = sg.resolve(share, rel)
        base = os.path.basename(full) if rel else str(share)
        if os.path.islink(full):
            continue
        if os.path.isfile(full):
            add_file(files, seen, full, base)
        elif os.path.isdir(full):
            for root, dirs, names in os.walk(full):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(root, d)))
                sub = os.path.relpath(root, full).replace(os.sep, "/")
                for n in sorted(names):
                    p = os.path.join(root, n)
                    if n.startswith(".") or os.path.islink(p) or n.endswith(".stargate-part"):
                        continue
                    add_file(files, seen, p, "/".join(x for x in (base, "" if sub == "." else sub, n) if x))
                    if len(files) > MAX_FILES:
                        raise sg.PathError(f"That's more than {MAX_FILES} files. Send fewer at a time.")
        else:
            raise FileNotFoundError
    if not files:
        raise sg.PathError("There's nothing to send in that")
    if len(files) > MAX_FILES:
        raise sg.PathError(f"That's more than {MAX_FILES} files. Send fewer at a time.")
    return files


def add_file(files, seen, full, rel):
    try:
        rel = clean_rel(rel)
    except ValueError:
        return
    if rel.lower() in seen:
        return
    seen.add(rel.lower())
    st = os.stat(full)
    files.append({"rel": rel, "full": full, "size": st.st_size, "mtime": st.st_mtime_ns})


def hold_dir(oid):
    if not re.fullmatch(r"[0-9a-f]{12}", oid or ""):
        raise sg.PathError("Unknown transfer")
    return os.path.join(os.path.abspath(os.path.expanduser(sg.CFG["landing_dir"])), "_friends", oid)


# ------------------------------------------------------------------ the relay (Relay for friends)

def _relay_dir():
    return os.path.join(sg.SECRETS_DIR, "relay")


def relay_binary():
    b = str(relay_cfg().get("binary") or "").strip()
    if b:
        return b if os.path.isfile(b) else None
    exe = "iroh-relay.exe" if os.name == "nt" else "iroh-relay"
    local = os.path.join(os.path.dirname(os.path.abspath(sg.__file__)), "tools", "bin", exe)
    return local if os.path.isfile(local) else shutil.which("iroh-relay")


def relay_host():
    h = str(relay_cfg().get("public_host") or "").strip()
    if not h:
        return ""
    try:
        return str(ipaddress.ip_address(h.strip("[]")))
    except ValueError:
        pass
    if not re.fullmatch(r"(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}", h):
        raise sg.PathError("Type the public address as an IP address or a name like home.example.org")
    return h.lower()


def relay_url(host, port):
    try:
        if ipaddress.ip_address(host).version == 6:
            host = f"[{host}]"
    except ValueError:
        pass
    return f"https://{host}:{port}/"


def _write_private(path, data):
    with open(path, "wb") as f:
        f.write(data)
    if os.name == "posix":
        os.chmod(path, 0o600)


def relay_ca():
    """The relay's own certificate authority (.secrets/relay/ca.pem): separate from the CA your
    phones trust, which may only vouch for home-network addresses. Friends pin this one."""
    from cryptography import x509  # type: ignore
    from cryptography.hazmat.primitives import hashes, serialization  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import ec  # type: ignore
    from cryptography.x509.oid import NameOID  # type: ignore
    d = _relay_dir()
    os.makedirs(d, exist_ok=True)
    cp, kp = os.path.join(d, "ca.pem"), os.path.join(d, "ca-key.pem")
    if not (os.path.exists(cp) and os.path.exists(kp)):
        now = datetime.datetime.now(datetime.timezone.utc)
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Stargate relay CA {secrets.token_hex(3)}")])
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
              .not_valid_after(now + datetime.timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
              .sign(key, hashes.SHA256()))
        _write_private(kp, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
        with open(cp, "wb") as f:
            f.write(ca.public_bytes(serialization.Encoding.PEM))
    with open(cp, encoding="ascii") as f:
        return f.read()


def relay_leaf(host):
    """The relay's server certificate for its public address, from the relay CA. Made again when
    the address changes or it has under 30 days left."""
    from cryptography import x509  # type: ignore
    from cryptography.hazmat.primitives import hashes, serialization  # type: ignore
    from cryptography.hazmat.primitives.asymmetric import ec  # type: ignore
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # type: ignore
    relay_ca()
    d = _relay_dir()
    cp, kp = os.path.join(d, "relay.pem"), os.path.join(d, "relay-key.pem")
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        san_value = x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        san_value = x509.DNSName(host)
    if os.path.exists(cp) and os.path.exists(kp):
        with open(cp, "rb") as f:
            cur = x509.load_pem_x509_certificate(f.read())
        try:
            have = cur.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            if san_value in list(have) and cur.not_valid_after_utc - now > datetime.timedelta(days=30):
                return cp, kp
        except x509.ExtensionNotFound:
            pass
    with open(os.path.join(d, "ca-key.pem"), "rb") as f:
        ca_key = serialization.load_pem_private_key(f.read(), None)
    with open(os.path.join(d, "ca.pem"), "rb") as f:
        ca = x509.load_pem_x509_certificate(f.read())
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Stargate relay")]))
            .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=397))
            .add_extension(x509.SubjectAlternativeName([san_value]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    _write_private(kp, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    with open(cp, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    return cp, kp


def relay_token():
    d = _relay_dir()
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "password")
    if not os.path.exists(p):
        _write_private(p, secrets.token_urlsafe(24).encode())
    with open(p, encoding="ascii") as f:
        return f.read().strip()


def own_relay():
    """This hub's relay as friends see it, or None if Relay for friends is off."""
    rc = relay_cfg()
    if not rc.get("run"):
        return None
    host = relay_host()
    if not host:
        return None
    port, quic = int(rc.get("port") or DEFAULT_PORT), int(rc.get("quic_port") or DEFAULT_QUIC)
    return {"u": relay_url(host, port), "q": quic, "c": relay_ca(), "t": relay_token()}


def _tie_to_hub():
    """Linux: the relay gets SIGTERM if the hub dies, however it dies."""
    try:
        import ctypes
        import signal
        ctypes.CDLL(None, use_errno=True).prctl(1, int(signal.SIGTERM))  # PR_SET_PDEATHSIG
    except Exception:  # noqa: BLE001
        pass


def _windows_job(pid):
    """Windows: put the relay in a job that's closed (and the relay ended) when the hub exits."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class LIMIT(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                        ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

        class EXT(ctypes.Structure):
            _fields_ = [("Basic", LIMIT), ("Io", ctypes.c_uint64 * 6), ("p", ctypes.c_size_t), ("j", ctypes.c_size_t),
                        ("pu", ctypes.c_size_t), ("ju", ctypes.c_size_t)]
        job = k32.CreateJobObjectW(None, None)
        info = EXT()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        h = k32.OpenProcess(0x0001 | 0x0100, False, pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
        k32.AssignProcessToJobObject(job, h)
        k32.CloseHandle(h)
        return job  # kept open for the hub's lifetime
    except Exception:  # noqa: BLE001
        return None


def _stale_relay():
    """A relay left running by a hub that was killed (macOS has no way to tie it to the hub):
    end it if its pid file still names an iroh-relay."""
    pf = os.path.join(_relay_dir(), "relay.pid")
    try:
        with open(pf) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return
    try:
        if os.name == "nt":
            return  # the job object already ended it
        out = sg.stargate_proc.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
        if "iroh-relay" in out and "relay.toml" in out:
            import signal
            os.kill(pid, signal.SIGTERM)
            time.sleep(0.5)
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            os.remove(pf)
        except OSError:
            pass


class RelayRunner:
    """Runs iroh-relay as a child process while Relay for friends is on. It accepts only
    clients that send this hub's relay password (friend codes carry it)."""

    def __init__(self):
        self.proc = None
        self.error = ""
        self.lock = threading.Lock()
        self.job = None

    def running(self):
        return bool(self.proc and self.proc.poll() is None)

    def stop(self):
        with self.lock:
            p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(10)
            except Exception:  # noqa: BLE001
                p.kill()

    def apply(self):
        """Start, restart or stop to match the settings."""
        self.stop()
        self.error = ""
        rc = relay_cfg()
        if not (enabled() and rc.get("run")):
            return
        binary = relay_binary()
        if not binary:
            self.error = "The relay program (iroh-relay) isn't installed on this PC"
            return
        try:
            host = relay_host()
        except sg.PathError as e:
            self.error = str(e)
            return
        if not host:
            self.error = "Type this hub's public address first"
            return
        bind = str(rc.get("bind") or "0.0.0.0")
        port, quic = int(rc.get("port") or DEFAULT_PORT), int(rc.get("quic_port") or DEFAULT_QUIC)
        cert, key = relay_leaf(host)

        def a(h, p):
            return f"[{h}]:{p}" if ":" in h else f"{h}:{p}"
        conf = "\n".join([
            "enable_relay = true",
            f'http_bind_addr = "{a("127.0.0.1", 0)}"',  # the plain-HTTP side only answers captive-portal checks
            "enable_quic_addr_discovery = true",
            "enable_metrics = false",
            f"access.shared_token = [{json.dumps(relay_token())}]",
            "[tls]",
            f'https_bind_addr = "{a(bind, port)}"',
            f'quic_bind_addr = "{a(bind, quic)}"',
            'cert_mode = "Manual"',
            f"manual_cert_path = {json.dumps(cert)}",
            f"manual_key_path = {json.dumps(key)}",
            ""])
        cp = os.path.join(_relay_dir(), "relay.toml")
        _write_private(cp, conf.encode())
        _stale_relay()
        log = open(os.path.join(_relay_dir(), "relay.log"), "ab")
        try:
            with self.lock:
                kw = {"preexec_fn": _tie_to_hub} if sg.sys.platform.startswith("linux") else {}
                # Linux sends the "parent died" signal when the *thread* that started the child
                # ends, so start it from the friends loop's thread, which lives as long as the hub.
                self.proc = NODE.in_thread(lambda: sg.stargate_proc.Popen(
                    [binary, "--config-path", cp], stdout=log, stderr=log, stdin=sg.subprocess.DEVNULL, **kw))
                if os.name == "nt":
                    self.job = _windows_job(self.proc.pid)
                with open(os.path.join(_relay_dir(), "relay.pid"), "w") as f:
                    f.write(str(self.proc.pid))
        except OSError as e:
            self.error = f"The relay didn't start: {e}"
            return
        finally:
            log.close()
        time.sleep(0.5)
        if not self.running():
            self.error = "The relay stopped as it started. Its log is in .secrets/relay/relay.log"


RELAY = RelayRunner()


# ------------------------------------------------------------------ the network side

def home_relay():
    """The relay this hub uses to be found: its own, or the one it took from a friend's code."""
    own = own_relay()
    if own:
        return own
    h = records().get("home_relay")
    return h if isinstance(h, dict) and h.get("u") else None


def key_bytes():
    p = os.path.join(sg.SECRETS_DIR, "friends.key")
    if not os.path.exists(p):
        sg.ensure_secrets_dir()
        _write_private(p, secrets.token_bytes(32))
    with open(p, "rb") as f:
        k = f.read()
    if len(k) != 32:
        raise RuntimeError("friends.key is damaged")
    return k


async def _send_msg(stream, obj, body=b""):
    data = json.dumps(obj, separators=(",", ":")).encode()
    await stream.write_all(struct.pack(">I", len(data)) + data + body)


async def _read_msg(stream):
    n = struct.unpack(">I", bytes(await stream.read_exact(4)))[0]
    if n > HEADER_MAX:
        raise ValueError("message too big")
    return json.loads(bytes(await stream.read_exact(n)))


class Node:
    """This hub's iroh endpoint, on an asyncio loop in its own thread."""

    def __init__(self):
        self.loop = None
        self.thread = None
        self.ep = None
        self.eid = ""
        self.conns = {}
        self.error = ""
        self.lock = threading.Lock()
        self.relay_urls = None  # the relays the endpoint was built with

    # -- life ------------------------------------------------------------
    def _ensure_loop(self):
        with self.lock:
            if self.loop and self.thread and self.thread.is_alive():
                return
            self.loop = asyncio.new_event_loop()
            self.thread = threading.Thread(target=self.loop.run_forever, name="stargate-friends", daemon=True)
            self.thread.start()

    def run(self, coro, timeout=60):
        self._ensure_loop()
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def in_thread(self, fn, timeout=30):
        """Run a plain function on the friends loop's own thread and return its result."""
        self._ensure_loop()
        import concurrent.futures
        fut = concurrent.futures.Future()

        def go():
            try:
                fut.set_result(fn())
            except BaseException as e:  # noqa: BLE001
                fut.set_exception(e)
        self.loop.call_soon_threadsafe(go)
        return fut.result(timeout)

    def spawn(self, coro):
        self._ensure_loop()
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def running(self):
        return self.ep is not None

    def restart(self):
        """(Re)build the endpoint for the current settings and friends. Safe to call any time."""
        self.error = ""
        try:
            self.run(self._restart(), timeout=60)
        except Exception as e:  # noqa: BLE001 - shown on the Friends page
            self.error = f"Friends couldn't start: {e}"
            print("  ! " + self.error)

    def stop(self):
        if self.loop:
            try:
                self.run(self._close(), timeout=15)
            except Exception:  # noqa: BLE001
                pass

    async def _close(self):
        ep, self.ep = self.ep, None
        self.conns.clear()
        if ep:
            try:
                await ep.close()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def wanted_relays():
        relays = {}
        hr = home_relay()
        if hr:
            relays[hr["u"]] = hr
        for p in (records().get("peers") or {}).values():
            r = p.get("relay")
            if r and r.get("u"):
                relays.setdefault(r["u"], r)
        return relays

    def refresh(self):
        """Rebuild the endpoint only if a friend brought a relay it doesn't know yet."""
        want = {(r["u"], r["q"], r["t"], r["c"]) for r in self.wanted_relays().values()}
        if self.ep is None or want != self.relay_urls:
            self.restart()

    async def _restart(self):
        import iroh  # type: ignore
        await self._close()
        if not enabled():
            return
        relays = self.wanted_relays()
        self.relay_urls = {(r["u"], r["q"], r["t"], r["c"]) for r in relays.values()}
        b = iroh.EndpointBuilder()
        b.apply_minimal()           # no iroh lookup service, no public relays
        b.secret_key(key_bytes())
        b.alpns([ALPN])
        rmap = iroh.RelayMap.empty()
        for r in relays.values():
            rmap.insert(iroh.RelayConfig(url=r["u"], quic_port=r["q"], auth_token=r["t"]))
        b.relay_mode(iroh.RelayMode.custom(rmap) if relays else iroh.RelayMode.disabled())
        if relays:
            b.relay_trust_roots("".join(sorted({r["c"] for r in relays.values()})))
        own = own_relay()
        port = int(relay_cfg().get("hub_port") or DEFAULT_HUB_PORT) if own else int(cfg().get("port") or 0)
        b.bind_addr(f"0.0.0.0:{port}")
        self.ep = await b.bind()
        self.eid = str(self.ep.id())
        if own:
            # A hub that runs the relay reaches it through its own router (hairpin), so the relay
            # can't tell it its public address. It knows it anyway: friends reach this port directly.
            try:
                ip = ipaddress.ip_address(relay_host())
                await self.ep.add_external_addr(f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}")
            except ValueError:
                pass  # a name, not an address: friends still find it through the relay
        asyncio.ensure_future(self._accept_loop(self.ep))
        if relays:
            try:
                await asyncio.wait_for(self.ep.online(), 15)
            except asyncio.TimeoutError:
                self.error = "Can't reach the relay right now"

    # -- incoming ----------------------------------------------------------
    async def _accept_loop(self, ep):
        while ep is self.ep:
            try:
                inc = await ep.accept_next()
            except Exception:  # noqa: BLE001 - closed
                return
            if inc is None:
                return
            asyncio.ensure_future(self._serve_conn(inc))

    async def _serve_conn(self, inc):
        try:
            conn = await (await inc.accept()).connect()
        except Exception:  # noqa: BLE001 - a failed handshake
            return
        rid = str(conn.remote_id())
        while True:
            try:
                bi = await conn.accept_bi()
            except Exception:  # noqa: BLE001 - the connection ended
                return
            asyncio.ensure_future(self._serve_stream(rid, bi))

    async def _serve_stream(self, rid, bi):
        send, recv = bi.send(), bi.recv()
        try:
            msg = await _read_msg(recv)
            t = msg.get("t")
            if t == "join":
                ans = on_join(rid, msg)
            elif (peer(rid) or {"pending": True}).get("pending"):
                ans = {"ok": False, "error": "not a friend"}
            elif t == "get":
                return await self._serve_get(rid, msg, send)
            elif t == "offer":
                ans = on_offer(rid, msg)
            elif t == "result":
                ans = on_result(rid, msg)
            elif t == "cancel":
                ans = on_cancel(rid, msg)
            elif t == "ping":
                ans = {"ok": True, "name": sg.CFG.get("name")}
            else:
                ans = {"ok": False, "error": "unknown request"}
            await _send_msg(send, ans)
            await send.finish()
        except Exception as e:  # noqa: BLE001 - one bad request never stops the hub
            try:
                await _send_msg(send, {"ok": False, "error": "failed"})
                await send.finish()
            except Exception:  # noqa: BLE001
                pass
            print(f"  ! Friend {short(rid)}: {type(e).__name__}: {e}")

    async def _serve_get(self, rid, msg, send):
        oid, i, off = str(msg.get("id", "")), msg.get("i"), msg.get("o", 0)
        o = (records().get("out") or {}).get(oid)
        ok = (o and o.get("to") == rid and o.get("state") in ("sent", "receiving") and isinstance(i, int)
              and 0 <= i < len(o.get("files") or []) and isinstance(off, int) and off >= 0)
        if not ok:
            await _send_msg(send, {"ok": False, "error": "gone" if o and o.get("state") == "cancelled" else "unknown"})
            return await send.finish()
        f = o["files"][i]
        try:
            st = os.stat(f["full"])
            unchanged = st.st_size == f["size"] and st.st_mtime_ns == f["mtime"]
        except OSError:
            unchanged = False
        if not unchanged:
            await _send_msg(send, {"ok": False, "error": "changed"})
            return await send.finish()
        off = min(off, f["size"])
        await _send_msg(send, {"ok": True, "z": f["size"] - off})
        with open(f["full"], "rb") as fh:
            fh.seek(off)
            left = f["size"] - off
            while left > 0:
                chunk = fh.read(min(PIECE, left))
                if not chunk:
                    break
                await send.write_all(chunk)
                left -= len(chunk)
        await send.finish()
        if off == 0 or left == 0:
            update(lambda d: d["out"].get(oid, {}).__setitem__("state", "receiving")
                   if d["out"].get(oid, {}).get("state") == "sent" else None)

    # -- outgoing -----------------------------------------------------------
    async def _conn(self, pid, relay=None):
        import iroh  # type: ignore
        c = self.conns.get(pid)
        if c is not None and c.close_reason() is None:
            return c
        if self.ep is None:
            raise ConnectionError("Friends isn't running")
        p = peer(pid) or {}
        r = relay or p.get("relay") or home_relay()
        addr = iroh.EndpointAddr(iroh.EndpointId.from_string(pid), r["u"] if r else None, list(p.get("addrs") or []))
        c = await asyncio.wait_for(self.ep.connect(addr, ALPN), CONNECT_TIMEOUT)
        self.conns[pid] = c
        return c

    async def request(self, pid, msg, relay=None):
        c = await self._conn(pid, relay)
        bi = await c.open_bi()
        send, recv = bi.send(), bi.recv()
        await _send_msg(send, msg)
        await send.finish()
        return await asyncio.wait_for(_read_msg(recv), CONNECT_TIMEOUT)

    async def fetch(self, pid, oid, i, path, size, progress):
        """Fetch file i of offer oid into path, resuming from what path already holds."""
        c = await self._conn(pid)
        off = os.path.getsize(path) if os.path.exists(path) else 0
        if off > size:
            os.remove(path)
            off = 0
        if off == size:
            return off
        bi = await c.open_bi()
        send, recv = bi.send(), bi.recv()
        await _send_msg(send, {"t": "get", "id": oid, "i": i, "o": off})
        await send.finish()
        head = await asyncio.wait_for(_read_msg(recv), CONNECT_TIMEOUT)
        if not head.get("ok"):
            raise RefusedError(head.get("error") or "refused")
        want = int(head.get("z", 0))
        if off + want != size:
            raise RefusedError("size")
        got = 0
        with open(path, "ab") as fh:
            while got < want:
                chunk = await asyncio.wait_for(recv.read(min(PIECE, want - got)), 120)
                if not chunk:
                    break
                fh.write(chunk)
                got += len(chunk)
                progress(len(chunk))
        if got < want:
            raise ConnectionError("the transfer stopped partway")
        return off

    def paths_to(self, pid):
        """'direct' or 'relay' for an open connection to pid, else ''."""
        c = self.conns.get(pid)
        try:
            for p in c.paths() if c else []:
                if p.is_selected:
                    return "relay" if p.is_relay else "direct"
        except Exception:  # noqa: BLE001
            pass
        return ""


class RefusedError(Exception):
    pass


NODE = Node()


# ------------------------------------------------------------------ handling requests from friends

def on_join(rid, msg):
    """Someone redeems one of this hub's friend codes."""
    sec = str(msg.get("s") or "")
    h = hashlib.sha256(sec.encode()).hexdigest()
    now = time.time()
    try:
        relay = check_relay(msg.get("relay")) if msg.get("relay") else None
    except sg.PathError:
        return {"ok": False, "error": "bad relay"}
    name = clean_name(msg.get("name"))

    def go(d):
        code = d["codes"].get(h)
        if not code or code.get("exp", 0) < now:
            return {"ok": False, "error": "That friend code has expired or was already used. Ask for a new one."}
        if rid not in d["peers"] and len(d["peers"]) >= MAX_FRIENDS:
            return {"ok": False, "error": "That hub has too many friends"}
        del d["codes"][h]
        d["peers"][rid] = {"name": name, "relay": relay, "added": int(now), "by": code.get("by")}
        return {"ok": True, "name": sg.CFG.get("name")}
    ans = update(go)
    if ans.get("ok"):
        sg.log_event(None, "friend.added", name, id=short(rid), how="their code")
        threading.Timer(2, NODE.refresh).start()  # trust their relay too, once this answer is sent
    return ans


def on_offer(rid, msg):
    oid = str(msg.get("id", ""))
    files = msg.get("files")
    if not re.fullmatch(r"[0-9a-f]{12}", oid) or not isinstance(files, list) or not 0 < len(files) <= MAX_FILES:
        return {"ok": False, "error": "bad offer"}
    clean = []
    for f in files:
        try:
            rel = clean_rel(f.get("p"))
            size, sha = f.get("z"), f.get("h")
            if not (isinstance(size, int) and size >= 0 and isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
                raise ValueError
        except (ValueError, AttributeError):
            return {"ok": False, "error": "bad offer"}
        clean.append({"p": rel, "z": size, "h": sha, "state": "waiting", "got": 0})
    note = re.sub(r"[\x00-\x1f\x7f]", " ", str(msg.get("note") or ""))[:300]

    def go(d):
        if oid in d["in"]:
            return {"ok": True}
        pending = sum(1 for o in d["in"].values() if o.get("state") == "waiting")
        if pending >= 50:
            return {"ok": False, "error": "too many offers waiting"}
        d["in"][oid] = {"from": rid, "files": clean, "total": sum(f["z"] for f in clean), "note": note,
                        "received": int(time.time()), "state": "waiting", "got": 0}
        return {"ok": True}
    ans = update(go)
    if ans.get("ok"):
        sg.log_event(None, "friend.offer", (peer(rid) or {}).get("name", ""), id=oid, files=len(clean))
    return ans


def on_result(rid, msg):
    oid, st = str(msg.get("id", "")), msg.get("state")
    if st not in ("delivered", "declined", "partly"):
        return {"ok": False}

    def go(d):
        o = d["out"].get(oid)
        if o and o.get("to") == rid and o.get("state") not in ("cancelled",):
            o["state"], o["ended"] = st, int(time.time())
            o["result"] = {k: msg.get(k) for k in ("done", "failed") if isinstance(msg.get(k), int)}
            return True
        return False
    return {"ok": update(go)}


def on_cancel(rid, msg):
    oid = str(msg.get("id", ""))

    def go(d):
        o = d["in"].get(oid)
        if o and o.get("from") == rid and o.get("state") in ("waiting", "receiving"):
            o["state"], o["ended"] = "cancelled", int(time.time())
            return True
        return False
    if update(go):
        shutil.rmtree(hold_dir(oid), ignore_errors=True)
    return {"ok": True}


# ------------------------------------------------------------------ actions from this hub's owner

def make_friend_code(by):
    if not NODE.running():
        raise sg.PathError("Turn on Friends first")
    relay = home_relay()
    if not relay:
        raise sg.PathError("To make a friend code, turn on Relay for friends, or add a friend who runs a relay first")
    sec = secrets.token_urlsafe(24)
    exp = int(time.time() + CODE_TTL)

    def go(d):
        now = time.time()
        d["codes"] = {k: v for k, v in d["codes"].items() if v.get("exp", 0) > now}
        if len(d["codes"]) >= 20:
            raise sg.PathError("There are 20 unused friend codes already. Wait for some to expire.")
        d["codes"][hashlib.sha256(sec.encode()).hexdigest()] = {"exp": exp, "by": by, "created": int(now)}
    update(go)
    sg.log_event(by, "friend.code", "", until=exp)
    return make_code(sg.CFG.get("name"), NODE.eid, relay, sec, exp), exp


def add_friend(text, by):
    if not NODE.running():
        raise sg.PathError("Turn on Friends first")
    c = read_code(text)
    if c["id"] == NODE.eid:
        raise sg.PathError("That's this hub's own friend code. Paste it on your friend's hub.")
    mine = home_relay()
    if not mine:  # no relay yet: use theirs to be found too
        update(lambda d: d.__setitem__("home_relay", c["relay"]))
        NODE.restart()
        mine = c["relay"]
    elif c["relay"]["u"] != mine["u"]:
        # Trust their relay before dialling through it.
        update(lambda d: d["peers"].setdefault(c["id"], {"name": c["name"], "relay": c["relay"], "added": int(time.time()),
                                                        "pending": True}))
        NODE.refresh()
    try:
        ans = NODE.run(NODE.request(c["id"], {"t": "join", "s": c["secret"], "name": sg.CFG.get("name"), "relay": mine},
                                    relay=c["relay"]), timeout=CONNECT_TIMEOUT + 15)
    except Exception as e:  # noqa: BLE001
        update(lambda d: d["peers"].pop(c["id"], None) if (d["peers"].get(c["id"]) or {}).get("pending") else None)
        raise sg.PathError(f"Couldn't reach your friend's hub ({type(e).__name__}). Is it on, with Friends turned on?") from None
    if not ans.get("ok"):
        update(lambda d: d["peers"].pop(c["id"], None) if (d["peers"].get(c["id"]) or {}).get("pending") else None)
        raise sg.PathError(ans.get("error") or "Your friend's hub said no")
    name = clean_name(ans.get("name") or c["name"])
    update(lambda d: d["peers"].__setitem__(c["id"], {"name": name, "relay": c["relay"], "added": int(time.time()), "by": by}))
    sg.log_event(by, "friend.added", name, id=short(c["id"]), how="my code")
    NODE.refresh()
    return {"id": c["id"], "name": name}


def remove_friend(pid, by):
    p = peer(pid)
    if not p:
        raise FileNotFoundError

    def go(d):
        d["peers"].pop(pid, None)
        for o in d["out"].values():
            if o.get("to") == pid and o.get("state") in ("preparing", "sent", "receiving"):
                o["state"] = "cancelled"
        for oid, o in d["in"].items():
            if o.get("from") == pid and o.get("state") in ("waiting", "receiving"):
                o["state"] = "cancelled"
        if (d.get("home_relay") or {}).get("u") and (p.get("relay") or {}).get("u") == d["home_relay"]["u"]:
            pass  # keep using their relay to be found; other friends may know us by it
    update(go)
    sg.log_event(by, "friend.removed", p.get("name", ""), id=short(pid))
    NODE.conns.pop(pid, None)
    NODE.refresh()


def send_offer(pid, items, note, by):
    p = peer(pid)
    if not p or p.get("pending"):
        raise sg.PathError("That friend isn't on this hub's list")
    files = manifest(items)
    oid = secrets.token_hex(6)
    rec = {"to": pid, "files": files, "total": sum(f["size"] for f in files), "note": str(note or "")[:300],
           "created": int(time.time()), "by": by, "state": "preparing"}
    update(lambda d: d["out"].__setitem__(oid, rec))
    threading.Thread(target=_prepare_and_send, args=(oid,), name="stargate-friend-offer", daemon=True).start()
    sg.log_event(by, "friend.send", p.get("name", ""), id=oid, files=len(files), bytes=rec["total"])
    return oid, len(files), rec["total"]


def _prepare_and_send(oid):
    o = (records().get("out") or {}).get(oid)
    if not o:
        return
    hashes = sg.get_hashes()
    try:
        for f in o["files"]:
            f["sha"] = hashes.get(f["full"])
            st = os.stat(f["full"])
            f["size"], f["mtime"] = st.st_size, st.st_mtime_ns
    except OSError as e:
        update(lambda d: d["out"][oid].update(state="error", error=f"Couldn't read a file: {e.strerror or e}"))
        return
    update(lambda d: d["out"][oid].update(files=o["files"], total=sum(f["size"] for f in o["files"])))
    msg = {"t": "offer", "id": oid, "note": o.get("note", ""),
           "files": [{"p": f["rel"], "z": f["size"], "h": f["sha"]} for f in o["files"]]}
    delay = 5
    while True:
        cur = (records().get("out") or {}).get(oid)
        if not cur or cur.get("state") != "preparing":
            return
        try:
            ans = NODE.run(NODE.request(o["to"], msg), timeout=CONNECT_TIMEOUT + 30)
            if ans.get("ok"):
                update(lambda d: d["out"][oid].update(state="sent", sent=int(time.time())))
                return
            update(lambda d: d["out"][oid].update(state="error", error=str(ans.get("error") or "refused")))
            return
        except Exception as e:  # noqa: BLE001 - offline: keep trying, more slowly
            update(lambda d: d["out"][oid].update(note_err=f"Waiting for your friend's hub ({type(e).__name__})"))
            time.sleep(delay)
            delay = min(delay * 2, RETRY_MAX)


def cancel_offer(oid, by):
    """Stop sending an offer of ours (the friend is told), or drop one sent to us that's waiting."""
    r = records()
    if oid in (r.get("out") or {}):
        o = r["out"][oid]
        update(lambda d: d["out"][oid].update(state="cancelled", ended=int(time.time())))
        try:
            NODE.run(NODE.request(o["to"], {"t": "cancel", "id": oid}), timeout=20)
        except Exception:  # noqa: BLE001 - they find out when they next ask for a file
            pass
        sg.log_event(by, "friend.cancel", "", id=oid)
        return True
    raise FileNotFoundError


def answer_offer(oid, accept, by):
    o = (records().get("in") or {}).get(oid)
    if not o or o.get("state") != "waiting":
        raise sg.PathError("That transfer isn't waiting any more")
    if accept:
        up = sg.CFG.get("upload_share")
        if not up or up not in (sg.CFG.get("_shares") or {}) or up in (sg.CFG.get("_readonly") or ()):
            raise sg.PathError("Receiving needs the hub's upload folder, and it isn't available")
        if sg.LANDING is None:
            raise sg.PathError("The landing zone isn't running")
        landing = os.path.abspath(os.path.expanduser(sg.CFG["landing_dir"]))
        need = o["total"] + int(sg.CFG.get("min_free_mb") or 0) * 1024 * 1024
        if shutil.disk_usage(landing).free < need:
            raise sg.PathError(f"There isn't room for {o['total'] // (1024 * 1024)} MB on this PC's landing zone disk")
        name = sg.safe_filename(f"{(peer(o['from']) or {}).get('name') or 'A friend'} {time.strftime('%Y-%m-%d')}")
        update(lambda d: d["in"][oid].update(state="receiving", folder="From friends/" + name, accepted=int(time.time()), by=by))
        start_receiving(oid)
    else:
        update(lambda d: d["in"][oid].update(state="declined", ended=int(time.time()), by=by))
        threading.Thread(target=_tell, args=(o["from"], {"t": "result", "id": oid, "state": "declined"}), daemon=True).start()
    sg.log_event(by, "friend.accepted" if accept else "friend.declined", (peer(o["from"]) or {}).get("name", ""), id=oid)


def _tell(pid, msg):
    for delay in (0, 5, 30, 120):
        time.sleep(delay)
        try:
            NODE.run(NODE.request(pid, msg), timeout=CONNECT_TIMEOUT + 15)
            return
        except Exception:  # noqa: BLE001
            continue


RECEIVING = {}  # offer id -> thread


def start_receiving(oid):
    t = RECEIVING.get(oid)
    if t and t.is_alive():
        return
    t = RECEIVING[oid] = threading.Thread(target=_receive, args=(oid,), name="stargate-friend-recv", daemon=True)
    t.start()


def _receive(oid):
    """Fetch every file of an accepted offer, resuming each from where it stopped, then hand it
    to the landing zone. Keeps trying (more slowly) while the friend's hub is unreachable."""
    hold = hold_dir(oid)
    os.makedirs(hold, exist_ok=True)
    delay = 5
    while True:
        o = (records().get("in") or {}).get(oid)
        if not o or o.get("state") != "receiving":
            return
        pid = o["from"]
        try:
            for i, f in enumerate(o["files"]):
                if f.get("state") in ("done", "failed"):
                    continue
                part = os.path.join(hold, f"{i}.part")

                def progress(n, i=i):
                    _progress(oid, i, n)
                off = NODE.run(NODE.fetch(pid, oid, i, part, f["z"], progress), timeout=None)
                if off:
                    print(f"  Friends: resumed file {i + 1} of transfer {oid} at {off} bytes")
                sha = sg.sha256_file(part)
                if sha != f["h"]:
                    os.remove(part)
                    retries = f.get("retries", 0) + 1
                    _file_state(oid, i, "failed" if retries > 1 else "waiting", retries=retries,
                                error="It arrived different from what was sent" if retries > 1 else "")
                    continue
                parent, _, nm = f["p"].rpartition("/")
                item_id, slot = sg.LANDING.new_slot(nm)
                os.replace(part, slot)
                sg.LANDING.submit(item_id, nm, {"share": sg.CFG["upload_share"],
                                                "path": "/".join(x for x in (o["folder"], parent) if x)},
                                  from_dev="friend:" + short(pid), sha256=f["h"], kind="friend")
                _file_state(oid, i, "done", got=f["z"])
                delay = 5
            break
        except RefusedError as e:
            # The sender stopped it, or the file changed there since it was offered.
            reason = str(e)
            if reason == "gone":
                update(lambda d: d["in"][oid].update(state="cancelled", ended=int(time.time())))
                shutil.rmtree(hold, ignore_errors=True)
                return
            cur = (records().get("in") or {}).get(oid) or {}
            nxt = next((j for j, f in enumerate(cur.get("files") or []) if f.get("state") not in ("done", "failed")), None)
            if nxt is not None:
                _file_state(oid, nxt, "failed", error="It changed on your friend's hub after they sent it"
                            if reason == "changed" else "Your friend's hub didn't send it")
                try:
                    os.remove(os.path.join(hold, f"{nxt}.part"))
                except OSError:
                    pass
            continue
        except Exception as e:  # noqa: BLE001 - offline or the connection dropped: try again
            update(lambda d: d["in"][oid].update(waiting_err=f"{type(e).__name__}"))
            NODE.conns.pop(pid, None)
            time.sleep(delay)
            delay = min(delay * 2, RETRY_MAX)
    o = (records().get("in") or {}).get(oid) or {}
    done = sum(1 for f in o.get("files") or [] if f.get("state") == "done")
    failed = sum(1 for f in o.get("files") or [] if f.get("state") == "failed")
    st = "delivered" if not failed else "partly"
    update(lambda d: d["in"][oid].update(state=st, ended=int(time.time())))
    shutil.rmtree(hold, ignore_errors=True)
    _tell(pid, {"t": "result", "id": oid, "state": st, "done": done, "failed": failed})


_PROG = {}


def _progress(oid, i, n):
    # Saved to state.json at most every 2 seconds, so the page shows how far it is.
    k = (oid, i)
    _PROG[k] = _PROG.get(k, 0) + n
    last = _PROG.get(("t", oid), 0)
    if time.time() - last > 2:
        _PROG[("t", oid)] = time.time()
        add = {kk[1]: v for kk, v in list(_PROG.items()) if kk[0] == oid and isinstance(kk[1], int)}
        for kk in list(_PROG):
            if kk[0] == oid and isinstance(kk[1], int):
                _PROG.pop(kk, None)

        def go(d):
            o = d["in"].get(oid)
            if o:
                for j, v in add.items():
                    o["files"][j]["got"] = o["files"][j].get("got", 0) + v
                o["got"] = sum(f.get("got", 0) for f in o["files"])
        update(go)


def _file_state(oid, i, state, **kw):
    def go(d):
        o = d["in"].get(oid)
        if o:
            o["files"][i].update(state=state, **kw)
            if state == "done":
                o["files"][i]["got"] = o["files"][i]["z"]
            o["got"] = sum(f.get("got", 0) for f in o["files"])
    update(go)


# ------------------------------------------------------------------ start and settings

def start():
    """Called once the hub is up: start the relay and the endpoint, and pick up transfers
    that were in progress."""
    if not enabled():
        return
    if not iroh_ok():
        NODE.error = "Friends needs Stargate's build of the iroh library (see tools/iroh_build/README.md)"
        print("  ! " + NODE.error)
        return
    atexit.register(RELAY.stop)
    RELAY.apply()
    NODE.restart()
    r = records()
    for oid, o in (r.get("in") or {}).items():
        if o.get("state") == "receiving":
            start_receiving(oid)
    for oid, o in (r.get("out") or {}).items():
        if o.get("state") == "preparing":
            threading.Thread(target=_prepare_and_send, args=(oid,), daemon=True).start()


def apply_settings(data, by):
    """Turn Friends on or off, and set up Relay for friends."""
    cur = dict(cfg())
    if "enabled" in data:
        cur["enabled"] = bool(data["enabled"])
        if cur["enabled"] and not iroh_ok():
            raise sg.PathError("Friends needs Stargate's build of the iroh library on this PC first")
    if isinstance(data.get("relay"), dict):
        rc = dict(cur.get("relay") or {})
        d = data["relay"]
        if "run" in d:
            rc["run"] = bool(d["run"])
        if "public_host" in d:
            rc["public_host"] = str(d["public_host"] or "").strip()[:253]
        for k in ("port", "quic_port", "hub_port"):
            if k in d:
                v = int(d[k] or 0)
                if not 1024 <= v <= 65535:
                    raise sg.PathError("Ports must be between 1024 and 65535")
                rc[k] = v
        cur["relay"] = rc
    sg.CFG["friends"] = cur
    if (cur.get("relay") or {}).get("run"):
        relay_host()  # check the address before saving
    sg.save_cfg()
    sg.log_event(by, "friend.settings", "", enabled=bool(cur.get("enabled")), relay=bool((cur.get("relay") or {}).get("run")))
    if cur.get("enabled"):
        RELAY.apply()
        NODE.restart()
        for oid, o in (records().get("in") or {}).items():
            if o.get("state") == "receiving":
                start_receiving(oid)
    else:
        RELAY.stop()
        NODE.stop()


def public(now=None):
    r = records()
    now = now or time.time()
    peers = r.get("peers") or {}
    rc = relay_cfg()
    hr = home_relay() if enabled() else None

    def name_of(pid):
        return (peers.get(pid) or {}).get("name") or "A former friend"
    return {
        "available": iroh_ok(), "enabled": enabled(), "running": NODE.running(), "error": NODE.error,
        "me": short(NODE.eid),
        "relay": {"run": bool(rc.get("run")), "public_host": rc.get("public_host", ""),
                  "port": int(rc.get("port") or DEFAULT_PORT), "quic_port": int(rc.get("quic_port") or DEFAULT_QUIC),
                  "hub_port": int(rc.get("hub_port") or DEFAULT_HUB_PORT),
                  "running": RELAY.running(), "error": RELAY.error, "installed": bool(relay_binary())},
        "home_relay": hr["u"] if hr else "", "home_relay_own": bool(own_relay()) if enabled() else False,
        "codes": sum(1 for c in (r.get("codes") or {}).values() if c.get("exp", 0) > now),
        "friends": sorted(({"id": pid, "short": short(pid), "name": p.get("name"), "added": p.get("added"),
                            "relay": (p.get("relay") or {}).get("u", ""), "path": NODE.paths_to(pid)}
                           for pid, p in peers.items() if not p.get("pending")), key=lambda x: x["name"].lower()),
        "in": sorted(({"id": oid, "from": name_of(o["from"]), "files": len(o["files"]), "total": o["total"],
                       "got": o.get("got", 0), "state": o["state"], "note": o.get("note", ""), "received": o.get("received"),
                       "folder": o.get("folder", ""), "names": [f["p"] for f in o["files"][:8]],
                       "failed": [{"p": f["p"], "error": f.get("error", "")} for f in o["files"] if f.get("state") == "failed"][:20],
                       "done": sum(1 for f in o["files"] if f.get("state") == "done")}
                      for oid, o in (r.get("in") or {}).items()), key=lambda x: -(x["received"] or 0))[:50],
        "out": sorted(({"id": oid, "to": name_of(o["to"]), "files": len(o["files"]), "total": o["total"], "state": o["state"],
                        "created": o.get("created"), "error": o.get("error", ""), "waiting": o.get("note_err", ""),
                        "result": o.get("result") or {}}
                       for oid, o in (r.get("out") or {}).items()), key=lambda x: -(x["created"] or 0))[:50],
    }


class FriendRoutes:
    """stargate.Handler's /api/friends routes."""

    def api_friends(self):
        return self.send_json(public())

    def api_friends_settings(self):
        apply_settings(self.read_json(), self.dev_id)
        return self.send_json(public())

    def api_friends_code(self):
        code, exp = make_friend_code(self.dev_id)
        return self.send_json({"code": code, "exp": exp})

    def api_friends_add(self):
        return self.send_json({"ok": True, **add_friend(self.read_json().get("code"), self.dev_id)})

    def api_friends_remove(self):
        remove_friend(str(self.read_json().get("id", "")), self.dev_id)
        return self.send_json({"ok": True})

    def api_friends_send(self):
        data = self.read_json()
        items = data.get("items")
        if not isinstance(items, list) or not items:
            raise sg.PathError("Choose what to send")
        oid, n, total = send_offer(str(data.get("to", "")), items[:200], data.get("note"), self.dev_id)
        return self.send_json({"ok": True, "id": oid, "files": n, "total": total})

    def api_friends_answer(self):
        data = self.read_json()
        op = str(data.get("op", ""))
        if op not in ("accept", "decline"):
            raise sg.PathError("Choose Accept or Decline")
        answer_offer(str(data.get("id", "")), op == "accept", self.dev_id)
        return self.send_json({"ok": True})

    def api_friends_cancel(self):
        return self.send_json({"ok": cancel_offer(str(self.read_json().get("id", "")), self.dev_id)})
