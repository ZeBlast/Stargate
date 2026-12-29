"""Network-drive mode for Stargate.

Lets a laptop open the hub's shared folders in File Explorer or Finder, as
a mapped drive, so you can search, open and edit files with any program.

The WebDAV protocol itself is handled by WsgiDAV, a mature open-source
WebDAV server (https://github.com/mar10/wsgidav). This file only adds the
Stargate parts around it:
  * the same encryption (TLS certificate) as the web app
  * per-device drive passwords, so any device can be cut off on its own
  * the same "home network only" and host-name checks
  * hidden files stay hidden; deleting sends files to the Recycle Bin
  * no request logging, no software version in responses
"""
import hashlib
import hmac
import logging
import os
import secrets
import ssl
import threading
import time

from cheroot import errors as cheroot_errors  # type: ignore
from cheroot import wsgi  # type: ignore
from cheroot.ssl.builtin import BuiltinSSLAdapter  # type: ignore
from wsgidav import util  # type: ignore
from wsgidav.dav_error import HTTP_FORBIDDEN, HTTP_NOT_FOUND, DAVError  # type: ignore
from wsgidav.dav_provider import DAVCollection  # type: ignore
from wsgidav.dc.base_dc import BaseDomainController  # type: ignore
from wsgidav.error_printer import ErrorPrinter  # type: ignore
from wsgidav.fs_dav_provider import FileResource, FilesystemProvider, FolderResource  # type: ignore
from wsgidav.http_authenticator import HTTPAuthenticator  # type: ignore
from wsgidav.request_resolver import RequestResolver  # type: ignore
from wsgidav.wsgidav_app import WsgiDAVApp  # type: ignore

# Keep WsgiDAV quiet: its log lines can contain file paths.
_log = logging.getLogger("wsgidav")
_log.addHandler(logging.NullHandler())
_log.propagate = False
_log.setLevel(logging.CRITICAL)

HUB = None  # set by start(): gives access to the hub's config, devices and helpers

# macOS writes these on every network drive. They're allowed so Finder
# doesn't show errors, and hidden like every other dot-file.
MAC_JUNK = (".DS_Store", "._")


def hidden(name):
    return name.startswith(".") or name.lower() in ("desktop.ini", "thumbs.db") or name.endswith(".part")


def mac_junk(name):
    return name == ".DS_Store" or name.startswith("._")


# ---------------------------------------------------------------- passwords

def new_password(dev_id):
    """Create (or replace) the drive password for one paired device."""
    abc = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no look-alike characters
    pw = "-".join("".join(secrets.choice(abc) for _ in range(6)) for _ in range(4))  # ~140 bits
    with HUB.state.lock:
        HUB.state.reload()
        dev = HUB.state.data["devices"].get(dev_id)
        if not dev:
            raise KeyError(dev_id)
        dev["drive_hash"] = hashlib.sha256(pw.encode()).hexdigest()
        HUB.state.save()
    return pw


def drive_user(dev_id):
    return f"device-{dev_id}"


# ---------------------------------------------------------------- auth

class HubDomainController(BaseDomainController):
    """Username is 'device-<id>', password is that device's drive password.
    Passwords are random and long, so a fast hash is enough; only the hash
    is stored."""

    def __init__(self, wsgidav_app, config):
        super().__init__(wsgidav_app, config)

    def __str__(self):
        return "StargateDevices"

    def get_domain_realm(self, path_info, environ):
        return "Stargate"

    def require_authentication(self, realm, environ):
        return True

    def supports_http_digest_auth(self):
        return False

    def basic_auth_user(self, realm, user_name, password, environ):
        ip = environ.get("REMOTE_ADDR", "")
        if not HUB.limiter.allowed(ip):
            return False
        dev_id = user_name[len("device-"):] if user_name.startswith("device-") else ""
        HUB.state.reload()
        with HUB.state.lock:
            dev = HUB.state.data["devices"].get(dev_id)
            good = dev.get("drive_hash") if dev else None
            ok = bool(good) and hmac.compare_digest(good, hashlib.sha256(password.encode()).hexdigest())
            if ok:
                now = int(time.time())
                if now - dev.get("last_seen", 0) > 300:
                    dev["last_seen"], dev["ip"] = now, ip
                    HUB.state.save()
        if ok:
            HUB.limiter.ok(ip)
        else:
            HUB.limiter.failed(ip)
        return ok


# ---------------------------------------------------------------- files

def _trash(path, environ=None):
    """Into Stargate's Trash, so it can be restored from the Trash page."""
    if getattr(HUB, "trash", None):
        user = (environ or {}).get("wsgidav.auth.user_name") or ""
        if HUB.trash(path, user):
            return True
    if HUB.send2trash:
        HUB.send2trash(path)
        return True
    return False


def _guard(environ):
    """A device paused for changing lots of files can still read, not change."""
    check = getattr(HUB, "guard", None)
    msg = check((environ or {}).get("wsgidav.auth.user_name") or "") if check else None
    if msg:
        raise DAVError(HTTP_FORBIDDEN, msg)


class HubFile(FileResource):
    """What a program saves over the drive is written to a
    hidden temporary file next to it (names starting with "." can't be
    opened over the drive or seen in the app or search), virus-checked, and
    only then renamed into place. Until then other devices see the previous
    version (or nothing). A file that fails the check isn't saved: the
    program shows a save error and the file waits in the landing zone."""

    _tmp = None

    def begin_write(self, *, content_type=None):
        if self.provider.readonly:
            raise DAVError(HTTP_FORBIDDEN)
        _guard(self.environ)
        if mac_junk(self.name) or not getattr(HUB, "landing", None):
            return super().begin_write(content_type=content_type)
        folder = os.path.dirname(self._file_path)
        self._tmp = os.path.join(folder, f".{self.name[:80]}.{secrets.token_hex(4)}.stargate-part")
        return open(self._tmp, "wb", 8192)

    def end_write(self, *, with_errors):
        tmp, self._tmp = self._tmp, None
        if not tmp:
            return
        if with_errors:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return
        parts = self.path.strip("/").split("/")
        user = self.environ.get("wsgidav.auth.user_name") or ""
        try:
            problem = HUB.landing.check_then_place(tmp, self._file_path, {"share": parts[0], "path": "/".join(parts[1:-1])},
                                                   from_dev=user[len("device-"):] if user.startswith("device-") else None)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        if problem:
            try:
                if os.path.getsize(self._file_path) == 0:
                    os.remove(self._file_path)  # the empty placeholder this save created
            except OSError:
                pass
            raise DAVError(HTTP_FORBIDDEN, problem)
        try:
            self.file_stat = os.stat(self._file_path)
        except OSError:
            pass

    def delete(self):
        _guard(self.environ)
        if mac_junk(self.name):  # Finder's helper files: not worth keeping
            os.unlink(self._file_path)
        elif not _trash(self._file_path, self.environ):
            if not HUB.cfg.get("allow_delete"):
                raise DAVError(HTTP_FORBIDDEN)
            os.unlink(self._file_path)
        self.remove_all_properties(recursive=True)
        self.remove_all_locks(recursive=True)


class HubFolder(FolderResource):
    def get_display_name(self):
        # A shared folder shows the name you gave it, not the PC's folder name.
        if self.path.strip("/").count("/") == 0:
            return self.path.strip("/")
        return super().get_display_name()

    def create_empty_resource(self, name):
        _guard(self.environ)
        return super().create_empty_resource(name)

    def create_collection(self, name):
        _guard(self.environ)
        return super().create_collection(name)

    def get_member_names(self):
        base = self.path.rstrip("/")
        return [n for n in super().get_member_names()
                if not hidden(n) and _level(self.environ, f"{base}/{n}") != "none"]

    def delete(self):
        _guard(self.environ)
        if not _trash(self._file_path, self.environ):
            if not HUB.cfg.get("allow_delete"):
                raise DAVError(HTTP_FORBIDDEN)
            import shutil
            shutil.rmtree(self._file_path)
        self.remove_all_properties(recursive=True)
        self.remove_all_locks(recursive=True)


class SharesRoot(DAVCollection):
    """The top level of the drive: one folder per shared folder."""

    def get_member_names(self):
        return [n for n in HUB.cfg["_shares"].keys() if _level(self.environ, "/" + n) != "none"]

    def get_member(self, name):
        return self.provider.get_resource_inst(util.join_uri("/", name), self.environ)

    def get_display_name(self):
        return HUB.cfg["name"]

    def get_creation_date(self):
        return None

    def get_last_modified(self):
        return None

    def get_etag(self):
        return None

    def support_etag(self):
        return False

    def create_empty_resource(self, name):
        raise DAVError(HTTP_FORBIDDEN)

    def create_collection(self, name):
        raise DAVError(HTTP_FORBIDDEN)


class HubProvider(FilesystemProvider):
    """Maps /<shared folder name>/... to that folder on the PC, with the
    same rules as the web app: nothing outside the shared folders, no
    hidden files, no following links out of a folder."""

    def __init__(self):
        super().__init__(HUB.app_dir, readonly=False, fs_opts={"follow_symlinks": False})

    def _loc_to_file_path(self, path, environ=None):
        parts = [p for p in path.strip("/").split("/") if p not in ("", ".")]
        if not parts:
            raise DAVError(HTTP_FORBIDDEN)
        root = HUB.cfg["_shares"].get(parts[0])
        if root is None:
            raise DAVError(HTTP_NOT_FOUND)
        rest = parts[1:]
        if any(p == ".." for p in rest) or any(p.startswith(".") and not mac_junk(p) for p in rest):
            raise DAVError(HTTP_NOT_FOUND)
        full = os.path.abspath(os.path.join(root, *rest))
        root_real = os.path.realpath(root)
        real = os.path.realpath(full)
        if real != root_real and not real.startswith(root_real + os.sep):
            raise DAVError(HTTP_FORBIDDEN)
        return util.to_unicode_safe(full)

    def get_resource_inst(self, path, environ):
        self._count_get_resource_inst += 1
        if path.strip("/") == "":
            return SharesRoot("/", environ)
        fp = self._loc_to_file_path(path, environ)
        if not os.path.exists(fp):
            return None
        if os.path.islink(fp):
            raise DAVError(HTTP_FORBIDDEN)
        if os.path.isdir(fp):
            return HubFolder(path, environ, fp)
        return HubFile(path, environ, fp)

    def is_readonly(self):
        return False


# ---------------------------------------------------------------- wrapper checks

WRITE_METHODS = {"PUT", "DELETE", "MKCOL", "MOVE", "COPY", "PROPPATCH"}


def _decoded(path):
    """PATH_INFO as text (WSGI hands it over as latin-1)."""
    try:
        return path.encode("latin-1").decode("utf-8")
    except (UnicodeError, AttributeError):
        return path or ""


def _share_of(path, raw=False):
    """The shared folder a drive path is in (its first part)."""
    if raw:  # WSGI PATH_INFO: the URL's bytes, decoded as latin-1
        try:
            path = path.encode("latin-1").decode("utf-8")
        except (UnicodeError, AttributeError):
            pass
    return (path or "").strip("/").split("/", 1)[0]


def _device_of(environ):
    """The device a drive request names (its user name, device-<id>). Its
    password is checked by the drive itself; this only picks whose folder
    rules apply."""
    import base64
    auth = environ.get("HTTP_AUTHORIZATION") or ""
    if not auth.lower().startswith("basic "):
        return None
    try:
        user = base64.b64decode(auth.split(None, 1)[1]).decode("utf-8", "replace").split(":", 1)[0]
    except (ValueError, IndexError):
        return None
    return user[len("device-"):] if user.startswith("device-") else None


def _level(environ, path):
    """"none", "read" or "write" for this request's device at a drive path."""
    access = getattr(HUB, "access", None)
    dev = _device_of(environ)
    if access is None or not dev:
        return "write"
    parts = [p for p in (path or "").strip("/").split("/") if p]
    if not parts:
        return "read"
    return access(dev, parts[0], "/".join(parts[1:]), base="write")


def _view_only(environ):
    """A View-only device's drive password reads only. The user name
    in the request picks the device; the password is still checked after."""
    import base64
    auth = environ.get("HTTP_AUTHORIZATION") or ""
    if not auth.lower().startswith("basic "):
        return False
    try:
        user = base64.b64decode(auth.split(None, 1)[1]).decode("utf-8", "replace").split(":", 1)[0]
    except (ValueError, IndexError):
        return True
    if not user.startswith("device-"):
        return True
    HUB.state.reload()
    dev = HUB.state.data["devices"].get(user[len("device-"):]) or {}
    return dev.get("role", "full") != "full"


def guard(app):
    """Same network rules as the web app, plus headers that stop a file
    opened from the drive address in a browser from running as a page."""

    def wrapped(environ, start_response):
        ip = environ.get("REMOTE_ADDR", "")
        if HUB.cfg.get("lan_only", True) and not HUB.is_lan(ip):
            start_response("403 Forbidden", [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return [b""]
        if not HUB.host_allowed(environ.get("HTTP_HOST"), environ.get("STARGATE_LOCAL_ADDR")):
            start_response("421 Misdirected Request", [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return [b""]
        if certs_required(ip) and not (environ.get("STARGATE_CERT") and HUB.cert_owner(environ["STARGATE_CERT"])):
            # Device certificates (mutual TLS) are on: no certificate, or a
            # revoked one, gets nothing, not even the password prompt.
            start_response("403 Forbidden", [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return [b""]

        method = environ.get("REQUEST_METHOD", "")
        # This device's folder rules (hidden folders answer like missing ones).
        import urllib.parse
        here = _decoded(environ.get("PATH_INFO", ""))
        lv = _level(environ, here)
        if lv == "none" or (method in WRITE_METHODS and lv != "write"):
            start_response("404 Not Found" if lv == "none" else "403 Forbidden",
                           [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return [b""]
        if method in ("MOVE", "COPY"):
            dest = urllib.parse.unquote(urllib.parse.urlsplit(environ.get("HTTP_DESTINATION", "")).path)
            if _level(environ, dest) != "write":
                start_response("403 Forbidden", [("Content-Type", "text/plain"), ("Content-Length", "0")])
                return [b""]
        user = "device-" + (_device_of(environ) or "")
        if method in WRITE_METHODS:
            # A device paused for changing lots of files reads, never changes:
            # moves, copies and property changes included.
            check = getattr(HUB, "guard", None)
            if check and check(user):
                start_response("403 Forbidden", [("Content-Type", "text/plain"), ("Content-Length", "0")])
                return [b""]
            touched = [_share_of(environ.get("PATH_INFO", ""), raw=True)]
            if method in ("MOVE", "COPY"):
                import urllib.parse
                dest = urllib.parse.unquote(urllib.parse.urlsplit(environ.get("HTTP_DESTINATION", "")).path)
                touched = ([touched[0]] if method == "MOVE" else []) + [_share_of(dest)]
            ro = HUB.cfg.get("_readonly") or set()
            if any(t in ro for t in touched) or _view_only(environ):
                start_response("403 Forbidden", [("Content-Type", "text/plain"), ("Content-Length", "0")])
                return [b""]

        def sr(status, headers, exc_info=None):
            # A rename or move counts towards the guard like a save or a
            # delete (renaming every file is what ransomware does).
            note = getattr(HUB, "guard_note", None)
            if method == "MOVE" and note and str(status)[:1] == "2":
                note(user, "renamed")
            headers = [(k, v) for k, v in headers if k.lower() not in ("server", "x-powered-by")]
            headers += [("Content-Security-Policy", "sandbox; default-src 'none'"),
                        ("X-Content-Type-Options", "nosniff"),
                        ("Referrer-Policy", "no-referrer"),
                        ("Server", "")]  # present but empty, so the server software isn't named
            return start_response(status, headers, exc_info)

        return app(environ, sr)

    return wrapped


# ---------------------------------------------------------------- TLS

def certs_required(ip):
    """Does the drive need a device certificate from this address? Yes when
    the hub requires them, unless "drive_client_cert" is off (for a drive
    client that can't send one), the request comes from this computer, or
    the 14-day changeover for older devices is running."""
    if not getattr(HUB, "contexts", None) or not HUB.cfg.get("drive_client_cert", True):
        return False
    return HUB.handshake_mode(ip) != "none" and not HUB.transition()


class HubSSLAdapter(BuiltinSSLAdapter):
    """cheroot's TLS adapter, plus what the hub's checks need to know about
    each connection: which of this computer's addresses it arrived on, and
    the device certificate it presented (mutual TLS)."""

    def wrap(self, sock):
        if not getattr(HUB, "contexts", None) or not HUB.cfg.get("drive_client_cert", True):
            return super().wrap(sock)
        try:
            ip = sock.getpeername()[0]
        except OSError as e:
            raise cheroot_errors.FatalSSLAlert(*e.args) from e
        mode = HUB.handshake_mode(ip)
        ctx = HUB.contexts.get(mode, HUB.contexts["none"])
        try:
            s = ctx.wrap_socket(sock, do_handshake_on_connect=True, server_side=True)
        except (ssl.SSLError, OSError) as e:
            raise cheroot_errors.FatalSSLAlert(*e.args) from e
        env = self.get_environ(s)
        if mode != "none":
            from stargate_mtls import peer_fp
            fp = peer_fp(s)
            if fp and not HUB.cert_owner(fp):
                s.close()
                raise cheroot_errors.FatalSSLAlert("revoked certificate")
            if fp:
                env["STARGATE_CERT"] = fp
        return s, env

    def get_environ(self, sock):
        env = super().get_environ(sock)
        try:
            env["STARGATE_LOCAL_ADDR"] = sock.getsockname()[0]
        except (OSError, IndexError):
            pass
        return env


# ---------------------------------------------------------------- start

def start(hub):
    """Start the drive server in a background thread. `hub` carries the
    hub's config, device store and helper functions."""
    global HUB
    HUB = hub
    config = {
        "provider_mapping": {"/": HubProvider()},
        "http_authenticator": {
            "domain_controller": HubDomainController,
            "accept_basic": True,   # safe here: the connection is always encrypted
            "accept_digest": False,
            "default_to_digest": False,
            "trusted_auth_header": None,
        },
        "middleware_stack": [ErrorPrinter, HTTPAuthenticator, RequestResolver],
        "dir_browser": {"enable": False},
        "property_manager": True,   # Windows and macOS store small file attributes
        "lock_storage": True,       # Windows and Office lock files while editing
        "hotfixes": {"emulate_win32_lastmod": True, "re_encode_path_info": True, "unquote_path_info": False},
        "suppress_version_info": True,
        "add_header_MS_Author_Via": True,
        "verbose": 0,
        "logging": {"enable": False},
    }
    app = WsgiDAVApp(config)
    _log.setLevel(logging.CRITICAL)
    server = wsgi.Server((hub.cfg.get("bind", "0.0.0.0"), hub.drive_port), guard(app),
                         server_name="", numthreads=16, timeout=60)
    adapter = HubSSLAdapter(hub.cert, hub.key)
    adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
    server.ssl_adapter = adapter
    t = threading.Thread(target=server.start, name="stargate-drive", daemon=True)
    t.start()
    return server
