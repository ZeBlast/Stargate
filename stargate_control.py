""""This computer", in the browser.

Everything the old desktop window (stargate_app.py's Tk screens) did now
happens in a web page:

  * On the hub: the page Stargate > This computer, served by the hub itself,
    shown only in a browser on the hub computer to a Full device (the hub's
    owner). hub_route() answers its /api/local/* requests. Its big button is
    the connection switch: off = nothing on the network can reach the hub
    (only this computer's own browser can), on = as before.
  * On any other computer (and on a computer that hasn't chosen yet): a
    small control page served by the background service on 127.0.0.1 only
    (never on the network), at http://127.0.0.1:8764. MemberService runs it,
    together with the link to the hub, away mode and the clipboard sync.
    Its button turns sharing with the hub on and off.

Both are started from start-windows.bat / start.sh / start.command (which run
stargate_app.py, now a launcher with no window) or from the command line.
"""
import hmac
import http.server
import json
import os
import secrets
import socketserver
import subprocess
import stargate_proc  # every child program starts without a console window
import sys
import threading
import time
import urllib.parse

import stargate_local
import stargate_backup
import stargate_update

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONTROL_PORT = 8764


def _plural(n, w):
    return f"{n} {w}{'' if n == 1 else 's'}"


def _parse_size(text):
    import re
    m = re.fullmatch(r"([\d.,]+)\s*(b|kb|mb|gb|tb)?", str(text).strip(), re.I)
    if not m:
        return None
    unit = {"b": 0, "kb": 1, "mb": 2, "gb": 3, "tb": 4}[(m.group(2) or "gb").lower()]
    return int(float(m.group(1).replace(",", ".")) * 1024 ** unit)


# ================================================================ folders (both roles)

def share_rows(sg, cfg, role):
    rows = []
    for name, path in (cfg.get("shares") or {}).items():
        lims = [lim for lim in sg.storage.limits(cfg) if lim["share"] == name]
        top = next((lim for lim in lims if not lim["path"]), None)
        rw = name not in (cfg.get("readonly_shares") or []) if role == "hub" else name in (cfg.get("writable") or [])
        rows.append({"name": name, "path": path, "missing": name not in cfg.get("_shares", {}), "readonly": not rw,
                     "limit": top["bytes"] if top else None, "limits_inside": len([x for x in lims if x["path"]]),
                     "upload": role == "hub" and name == cfg.get("upload_share")})
    return rows


def change_shares(sg, cfg, role, data):
    """Add, rename, remove a shared folder; read only / read-write; a size limit."""
    op = str(data.get("op", ""))
    shares = cfg.setdefault("shares", {})
    name = str(data.get("name", "")).strip()

    def clean_name(n):
        n = str(n or "").strip().replace("/", "-").replace("\\", "-")[:60]
        if not n or n.startswith(("@", ".")):
            raise ValueError("Give it a name (not starting with @ or .).")
        return n

    if op == "add":
        path = os.path.abspath(os.path.expanduser(str(data.get("path", ""))))
        if not os.path.isdir(path):
            raise ValueError("That folder doesn't exist.")
        sec = os.path.abspath(sg.SECRETS_DIR)
        if path == sec or path.startswith(sec + os.sep) or sec.startswith(path.rstrip(os.sep) + os.sep):
            raise ValueError("That folder holds Stargate's own keys, so it can't be shared.")
        for n, p in shares.items():
            if os.path.abspath(os.path.expanduser(p)) == path:
                raise ValueError(f"That folder is already shared as “{n}”.")
        new = clean_name(data.get("as") or os.path.basename(path.rstrip("/\\")) or path)
        if new in shares:
            raise ValueError("Another folder already has that name.")
        shares[new] = path
    elif name not in shares:
        raise ValueError("Unknown folder")
    elif op == "rename":
        new = clean_name(data.get("new_name"))
        if new in shares and new != name:
            raise ValueError("Another folder already has that name.")
        ren = lambda k: new if k == name else k  # noqa: E731
        cfg["shares"] = {ren(k): v for k, v in shares.items()}
        cfg["writable"] = [ren(k) for k in cfg.get("writable") or []]
        cfg["readonly_shares"] = [ren(k) for k in cfg.get("readonly_shares") or []]
        if cfg.get("upload_share") == name:
            cfg["upload_share"] = new
        cfg["limits"] = [{**lim, "share": ren(lim["share"])} for lim in sg.storage.limits(cfg)]
    elif op == "remove":
        if role == "hub" and name == cfg.get("upload_share"):
            raise ValueError(f"“{name}” is where phones upload to, so it stays shared. Rename it if you like.")
        shares.pop(name, None)
        cfg["writable"] = [k for k in cfg.get("writable") or [] if k != name]
        cfg["readonly_shares"] = [k for k in cfg.get("readonly_shares") or [] if k != name]
        cfg["limits"] = [lim for lim in sg.storage.limits(cfg) if lim["share"] != name]
    elif op == "access":
        ro = bool(data.get("readonly"))
        if role == "hub":
            lst = [k for k in cfg.get("readonly_shares") or [] if k != name]
            cfg["readonly_shares"] = lst + ([name] if ro else [])
        else:
            lst = [k for k in cfg.get("writable") or [] if k != name]
            cfg["writable"] = lst + ([] if ro else [name])
    elif op == "limit":
        text = str(data.get("limit") or "").strip()
        nbytes = 0
        if text:
            nbytes = _parse_size(text)
            if nbytes is None:
                raise ValueError("Type a size like 500 MB or 20 GB.")
            if nbytes < (1 << 20):
                raise ValueError("A limit must be at least 1 MB.")
        sg.storage.set_limit(cfg, name, str(data.get("path", "")).strip("/"), nbytes)
    else:
        raise ValueError("Unknown change")
    sg.save_cfg()
    cfg["_shares"] = sg.compute_shares(cfg)
    if role == "hub":
        cfg["_readonly"] = sg.readonly_of(cfg)


def list_folders(rel):
    """Folders (only) at This PC's rel path, for the folder chooser."""
    full = stargate_local.pc_path(rel)
    if full is None:
        return [{"name": d, "rel": d} for d in stargate_local.windows_drives()]
    out = []
    try:
        with os.scandir(full) as it:
            for e in it:
                if stargate_local.pc_hidden(e.name):
                    continue
                try:
                    if e.is_dir():
                        out.append({"name": e.name, "rel": stargate_local.pc_rel(e.path)})
                except OSError:
                    pass
    except OSError as e:
        raise ValueError(f"Can't open that folder: {e.strerror}") from None
    out.sort(key=lambda x: x["name"].lower())
    return out


def trust(sg, cert):
    if not os.path.exists(cert):
        raise ValueError("Start the hub once first, so its certificate exists.")
    cmd = sg.trust_ca_command(cert)
    if not cmd:
        return {"ok": False, "manual": cert,
                "msg": "This system has no command for it: add the certificate file to your browser's trusted certificates."}
    kw = {"capture_output": True, "text": True}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # no console window; Windows' own question still shows
    r = stargate_proc.run(cmd, **kw)
    if r.returncode == 0:
        return {"ok": True, "msg": "Done. Close your browser completely (every window) and open it again; "
                                   "“Not secure” is then gone."}
    return {"ok": False, "msg": "That didn't work (did Windows' question get No?). " + (r.stderr or r.stdout or "").strip()[:400]}


# ================================================================ the hub's "This computer" page

def hub_status(sg, h):
    cfg = sg.CFG
    st = sg.STATE
    devs = st.devices()
    links = sg.LINKS.summary(include_cloud=False) if sg.LINKS else []
    comps = [x for x in links if not x.get("phone")]  # a phone's folders count with the phone
    drives = sg.drive_conf() if hasattr(sg, "drive_conf") else {}
    pipes = cfg.get("pipelines") or []
    return {
        "here": True, "role": "hub", "name": cfg.get("name"), "version": sg.VERSION,
        "online": not sg.offline(), "port": cfg["_port"], "urls": sg.base_urls(),
        "local_url": f"https://localhost:{cfg['_port']}",
        "autostart": stargate_local.autostart_on(),
        "sendto": stargate_local.sendto_on(), "sendto_ok": stargate_local.sendto_available(),
        "clipboard_sync": bool(cfg.get("clipboard_sync")), "clipboard_ok": stargate_local.clipboard_available(),
        "network_drive": bool(cfg.get("network_drive")), "drive_running": sg.DRIVE is not None,
        "drive_port": cfg.get("_drive_port"),
        "index_contents": bool(cfg.get("index_contents")),
        "keep_medium": cfg.get("keep_medium", True) is not False,
        "keep_awake": bool(cfg.get("keep_awake")),
        "places": bool(cfg.get("places")),
        "versions": cfg.get("versions", True) is not False,
        "versions_usage": sg.VERSIONS.usage() if getattr(sg, "VERSIONS", None) else None,
        "versions_days": cfg.get("versions_days") or 30,
        "guard": cfg.get("guard", True) is not False,
        "guard_files": cfg.get("guard_files") or 200, "guard_minutes": cfg.get("guard_minutes") or 5,
        "keep_awake_now": sg.keep_awake().status() if hasattr(sg, "keep_awake") else None,
        "smart": sg.SMART.status() if getattr(sg, "SMART", None) else {"state": "off"},
        "ocr": sg.OCR.status() if getattr(sg, "OCR", None) else {"state": "off"},
        "client_certs": cfg.get("client_certs", True) is not False,
        "pc_view": cfg.get("pc_view", True) is not False,
        "shares": share_rows(sg, cfg, "hub"),
        "counts": {"devices": len(devs), "links": len(comps), "online_links": sum(1 for x in comps if x["online"]),
                   "here": sum(1 for d in devs.values() if d.get("host") == "hub"),
                   "shuttles": sum(1 for d in devs.values() if not d.get("host")),
                   "no_cert": sum(1 for d in devs.values() if not d.get("certs")),
                   "held": sg.LANDING.held_count() if sg.LANDING else 0,
                   "drives": len(drives), "new_drives": sum(1 for d in drives.values() if not d.get("approved") and not d.get("ignored")),
                   "pipelines": len(pipes), "paused": sum(1 for p in pipes if p.get("paused"))},
        "secrets_warning": cfg.get("_secrets_warning"),
        "trust_auto": bool(sg.trust_ca_command(sg.CA_CERT)),
        "scanner": sg.LANDING.scanner.name if sg.LANDING and sg.LANDING.scanner else None,
        "places": stargate_local.pc_places(),
        "update": {"source": cfg.get("update_source") or "",
                   "previous": (stargate_update.previous_info(sg.DATA_DIR) or {}).get("version")},
    }


_HUB_CLIP = {"sync": None}


def hub_clip_call(sg):
    """The hub's own clipboard sync talks to its shared clipboard over
    loopback with the app token, like the old window did."""
    import http.client
    import ssl

    def call(op, body):
        ctx = ssl.create_default_context(cafile=sg.CA_CERT)
        port = sg.CFG["_port"]
        c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=body.get("wait", 0) + 15)
        try:
            hd = {"Authorization": f"App {sg.APP_TOKEN}", "X-Stargate": "1", "Content-Type": "application/json",
                  "Host": f"127.0.0.1:{port}"}
            if op == "get":
                c.request("GET", f"/api/clip?after={int(body.get('after', 0))}&wait={int(body.get('wait', 0))}", headers=hd)
            else:
                c.request("POST", "/api/clip/put", body=json.dumps(body).encode(), headers=hd)
            r = c.getresponse()
            data = json.loads(r.read() or b"{}")
            if r.status != 200:
                raise OSError(data.get("error") or f"hub answered {r.status}")
            return data
        finally:
            c.close()
    return call


def hub_clip_apply(sg):
    on = bool(sg.CFG.get("clipboard_sync")) and sg.CLIP is not None and sg.APP_TOKEN
    cur = _HUB_CLIP["sync"]
    if on and not cur:
        import stargate_clip
        _HUB_CLIP["sync"] = stargate_local.ClipboardSync(
            hub_clip_call(sg), lambda t: (os.name == "nt" and stargate_clip.windows_clipboard_private()) or stargate_clip.looks_secret(t),
            stargate_clip.MAX_TEXT).start()
    elif not on and cur:
        cur.stop()
        _HUB_CLIP["sync"] = None


def hub_route(h, path, method):
    """/api/local/* on the hub. Only the hub's owner, in a browser on the hub
    computer (h.local_owner()); anyone else learns only that they aren't."""
    sg = sys.modules[type(h).__module__]
    if not h.local_owner():
        h.drain()
        if path == "/api/local/status":
            return h.send_json({"here": False})
        return h.error_json(403, "Only a browser on the hub computer itself can do this.")
    cfg = sg.CFG
    if method == "GET" and path == "/api/local/status":
        return h.send_json(hub_status(sg, h))
    if method == "GET" and path == "/api/local/folders":
        q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
        rel = (q.get("rel") or [""])[0]
        try:
            return h.send_json({"folders": list_folders(rel), "rel": rel, "path": stargate_local.pc_path(rel) or "",
                                "places": stargate_local.pc_places()})
        except ValueError as e:
            return h.error_json(400, str(e))
    if method == "GET" and path.startswith("/api/local/backup/"):
        rec = _BACKUPS.get(path.rsplit("/", 1)[1])
        if not rec or rec["exp"] < time.time() or rec["who"] != h.dev_id or not os.path.exists(rec["path"]):
            return h.error_json(404, "That backup has expired. Make a new one.")
        return h.send_file(rec["path"], "application/octet-stream", download=True, name=rec["name"])
    if method != "POST":
        h.drain()
        return h.error_json(404, "Not found")
    data = h.read_json()
    # Turning things that open the hub up (or stopping it), and taking its
    # keys away in a backup, ask for the PIN.
    widen = (path in ("/api/local/stop", "/api/local/pin", "/api/local/backup")
             or (path == "/api/local/update" and data.get("op") in ("apply", "rollback"))
             or (path == "/api/local/connection" and data.get("on"))
             or (path == "/api/local/shares" and (data.get("op") == "add" or (data.get("op") == "access" and not data.get("readonly"))))
             or (path == "/api/local/settings" and (data.get("network_drive") or data.get("client_certs") is False
                                                     or data.get("versions") is False or data.get("guard") is False
                                                     or data.get("clipboard_sync") or data.get("pc_view"))))
    if widen and not sg.STEPUP.ok(h.dev_id):
        return h.send_json({"error": "Type your PIN to confirm this.", "stepup": True}, 403)
    try:
        if path == "/api/local/connection":
            sg.set_connection(bool(data.get("on")))
            return h.send_json(hub_status(sg, h))
        if path == "/api/local/shares":
            if data.get("op") == "add" and data.get("rel") is not None and not data.get("path"):
                data["path"] = stargate_local.pc_path(str(data["rel"])) or ""
            change_shares(sg, cfg, "hub", data)
            sg.log_event(h.dev_id, "folders.changed", str(data.get("name") or data.get("as") or "")[:60], op=data.get("op"))
            return h.send_json(hub_status(sg, h))
        if path == "/api/local/settings":
            if "network_drive" in data:
                cfg["network_drive"] = bool(data["network_drive"])
                sg.save_cfg()
                if cfg["network_drive"]:
                    msg = sg.start_network_drive()
                    if sg.DRIVE is None and msg:
                        return h.error_json(500, msg)
                else:
                    sg.stop_network_drive()
            if "index_contents" in data:
                was = cfg.get("index_contents")
                cfg["index_contents"] = bool(data["index_contents"])
                sg.save_cfg()
                if was and not cfg["index_contents"] and sg.SEARCH:
                    sg.SEARCH.clear_text()
            if "client_certs" in data:
                on = bool(data["client_certs"])
                cfg["client_certs"] = on
                if on and not cfg.get("client_certs_since"):
                    cfg["client_certs_since"] = int(time.time())
                sg.save_cfg()
            if "pc_view" in data:
                cfg["pc_view"] = bool(data["pc_view"])
                sg.save_cfg()
            if "keep_awake" in data:  # optional; off by default
                cfg["keep_awake"] = bool(data["keep_awake"])
                sg.save_cfg()
                sg.keep_awake().set_enabled(cfg["keep_awake"])
                sg.log_event(h.dev_id, "settings.keep_awake", "on" if cfg["keep_awake"] else "off")
            if "places" in data:  # on reads every photo's position again; off forgets them all
                was = bool(cfg.get("places"))
                cfg["places"] = bool(data["places"])
                sg.save_cfg()
                if sg.SEARCH and cfg["places"] and not was:
                    sg.SEARCH.reread_photos()
                elif sg.SEARCH and was and not cfg["places"]:
                    sg.SEARCH.clear_places()
                sg.log_event(h.dev_id, "settings.places", "on" if cfg["places"] else "off")
            for key in ("versions", "guard"):  # both on by default
                if key in data:
                    cfg[key] = bool(data[key])
                    sg.save_cfg()
                    sg.log_event(h.dev_id, f"settings.{key}", "on" if cfg[key] else "off")
            if "keep_medium" in data:  # off deletes the ones already made
                cfg["keep_medium"] = bool(data["keep_medium"])
                sg.save_cfg()
                if not cfg["keep_medium"]:
                    sg.viewcache().clear("medium")
            if "smart" in data:  # on gets it ready; off deletes everything it added
                cfg["smart"] = bool(data["smart"])
                sg.save_cfg()
                if cfg["smart"]:
                    sg.start_smart()
                else:
                    sg.stop_smart()
            if "ocr" in data:  # on gets it ready; off deletes its downloads and every word it found
                cfg["ocr"] = bool(data["ocr"])
                sg.save_cfg()
                if cfg["ocr"]:
                    sg.start_ocr()
                else:
                    sg.stop_ocr()
                sg.log_event(h.dev_id, "settings.ocr", "on" if cfg["ocr"] else "off")
            if "autostart" in data:
                stargate_local.set_autostart(bool(data["autostart"]))
            if "sendto" in data:
                try:
                    stargate_local.set_sendto(bool(data["sendto"]))
                except ValueError as e:  # Send to is Windows-only
                    return h.error_json(400, str(e))
            if "clipboard_sync" in data:
                cfg["clipboard_sync"] = bool(data["clipboard_sync"])
                sg.save_cfg()
                hub_clip_apply(sg)
            if "name" in data:
                n = str(data["name"]).strip()[:40]
                if n:
                    cfg["name"] = n
                    sg.save_cfg()
            return h.send_json(hub_status(sg, h))
        if path == "/api/local/trust":
            return h.send_json(trust(sg, sg.CA_CERT))
        if path == "/api/local/update":
            return h.send_json(update_op(sg, h, data))
        if path == "/api/local/backup":
            return h.send_json(make_backup(sg, h.dev_id, str(data.get("passphrase") or ""), bool(data.get("include_index"))))
        if path == "/api/local/pin":
            pin = str(data.get("pin", "")).strip()
            if len(pin) < 6:
                return h.error_json(400, "Use at least 6 characters.")
            sg.STATE.set_pin(pin)
            sg.log_event(h.dev_id, "pin.changed")
            return h.send_json({"ok": True})
        if path == "/api/local/stop":
            sg.log_event(h.dev_id, "hub.stopped")
            h.send_json({"ok": True})
            threading.Timer(0.5, sg.LISTEN.stop).start()
            return None
    except ValueError as e:
        return h.error_json(400, str(e))
    h.drain()
    return h.error_json(404, "Not found")


# ================================================================ backup

_BACKUPS = {}
BACKUP_KEEP = 15 * 60


def backup_dir(sg):
    return os.path.join(sg.SECRETS_DIR, "backup-out")


def clear_backups(sg):
    """Made backups wait in .secrets/backup-out for their download for 15
    minutes; anything older (or left from before a restart) goes."""
    d = backup_dir(sg)
    now = time.time()
    for tok, rec in list(_BACKUPS.items()):
        if rec["exp"] < now:
            _BACKUPS.pop(tok, None)
    keep = {os.path.basename(r["path"]) for r in _BACKUPS.values()}
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        if n not in keep:
            try:
                os.remove(os.path.join(d, n))
            except OSError:
                pass


def make_backup(sg, who, passphrase, include_index):
    """Menu > This computer > Back up this hub. Encrypted, always."""
    if len(passphrase) < stargate_backup.MIN_PASSPHRASE:
        raise ValueError(f"Use a passphrase of at least {stargate_backup.MIN_PASSPHRASE} characters.")
    clear_backups(sg)
    d = backup_dir(sg)
    os.makedirs(d, mode=0o700, exist_ok=True)
    tok = secrets.token_urlsafe(18)
    dst = os.path.join(d, tok + ".sgb")
    try:
        counts = stargate_backup.export(sg.DATA_DIR, sg.SECRETS_DIR, dst, passphrase, include_index, sg.VERSION)
    except stargate_backup.BackupError as e:
        raise ValueError(str(e)) from None
    name = stargate_backup.file_name()
    _BACKUPS[tok] = {"path": dst, "name": name, "exp": time.time() + BACKUP_KEEP, "who": who}
    t = threading.Timer(BACKUP_KEEP + 5, lambda: clear_backups(sg))
    t.daemon = True
    t.start()
    sg.log_event(who, "backup.made", "", index=counts["index"])
    try:
        sg.autobackup().made("manual")  # the Health page: when the last backup was made
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "token": tok, "name": name, "size": counts["size"], "files": counts["files"],
            "index": counts["index"], "url": f"/api/local/backup/{tok}"}


def restore_here(sg, src, passphrase, confirm=""):
    """Restore a backup into this computer's settings folder (the hub must
    not be running here). Returns the plan, with "saved" if something was
    replaced."""
    import stargate_secure
    return stargate_backup.restore(sg.DATA_DIR, sg.SECRETS_DIR, src, passphrase, confirm, sg.VERSION,
                                   lock=lambda: stargate_secure.lock_secrets(sg.SECRETS_DIR))


# ================================================================ updates

_UPDATE = {"checked": None}


def update_op(sg, h, data):
    """Menu > This computer > Updates. Nothing here runs unless the owner
    presses a button; see stargate_update for what is checked."""
    op = str(data.get("op") or "")
    try:
        if op == "check":
            src = str(data.get("source") or "").strip()[:1000]
            sg.CFG["update_source"] = src
            sg.save_cfg()
            _UPDATE["checked"] = None
            r = stargate_update.check(src, sg.APP_DIR, sg.DATA_DIR, sg.VERSION)
            _UPDATE["checked"] = r
            sg.log_event(h.dev_id, "update.checked", r["version"])
            return {k: v for k, v in r.items() if k != "path"}
        if op == "apply":
            r = _UPDATE.get("checked")
            if not r or not r.get("newer"):
                raise stargate_update.UpdateError("Check for updates first.")
            v = stargate_update.apply(r["path"], sg.APP_DIR, sg.DATA_DIR, sg.VERSION)
            _UPDATE["checked"] = None
            sg.log_event(h.dev_id, "update.installed", v, previous=sg.VERSION)
            return {"ok": True, "version": v, "restarting": restart_hub(sg)}
        if op == "rollback":
            v = stargate_update.rollback(sg.APP_DIR, sg.DATA_DIR)
            sg.log_event(h.dev_id, "update.rolled_back", v, previous=sg.VERSION)
            return {"ok": True, "version": v, "restarting": restart_hub(sg)}
    except stargate_update.UpdateError as e:
        raise ValueError(str(e)) from None
    raise ValueError("Unknown request")


def _start_again(app_dir, argv):
    """Start this same program again, detached, then end this process. The
    new one runs the files now on disk. (os.execv on Windows is a spawn with
    broken quoting, so Windows always takes the Popen road.)"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    stargate_proc.Popen([sys.executable, os.path.join(app_dir, "stargate.py")] + argv, cwd=app_dir,
                     env=os.environ.copy(), stdin=subprocess.DEVNULL, creationflags=flags,
                     start_new_session=os.name != "nt")
    try:
        sys.stdout.flush()
    except (OSError, ValueError, AttributeError):
        pass
    os._exit(0)


def restart_hub(sg):
    """Start the hub again, running the files now on disk (after an update
    or a roll back). False when tests ask it not to.

    The listening socket is closed first and the new hub is started before
    this one ends; the main loop isn't told to stop, because the program
    would then finish before this thread got to start the new one (on
    Windows it did)."""
    if os.environ.get("STARGATE_NO_RESTART"):
        return False

    def go():
        time.sleep(0.8)  # let the answer to the browser go out first
        try:
            sg.stop_network_drive()
        except Exception:  # noqa: BLE001
            pass
        try:
            with sg.LISTEN.lock:
                srv = sg.LISTEN.srv
                if srv is not None:
                    srv.shutdown()
                    srv.server_close()
        except Exception:  # noqa: BLE001 - the new hub retries the port anyway
            pass
        print("Restarting with the files now on disk...")
        _start_again(sg.APP_DIR, sys.argv[1:])
    threading.Thread(target=go, daemon=True).start()
    return True


# ================================================================ the launcher's sign-in link

def app_signin(sg, page=""):
    """The launcher (stargate_app.py) on the hub computer opens the browser
    already signed in: a one-time code, good for 2 minutes, filed under "this
    computer" (so the same browser is the same device every time)."""
    tok = sg.STATE.new_pairing(host="hub", ttl=120)
    page = page if page in ("", "computer", "pc") else ""
    return f"https://localhost:{sg.CFG['_port']}/#/pair/{tok}" + (f"/{page}" if page else "")


# ================================================================ the service on other computers

class _Quiet(http.server.BaseHTTPRequestHandler):
    server_version = "Stargate"
    sys_version = ""

    def log_message(self, *a):
        pass


class MemberService:
    """A computer that isn't the hub (or hasn't chosen yet), started by the
    launcher: the link to the hub, away mode, the clipboard sync, and the
    control page on 127.0.0.1 only."""

    def __init__(self, sg, port=None):
        self.sg = sg
        self.cfg = sg.CFG
        self.port = int(port or os.environ.get("STARGATE_CONTROL_PORT") or self.cfg.get("control_port") or CONTROL_PORT)
        self.agent = None
        self.away_proc = None
        self.clip = None
        self.link = sg.load_link()
        self.role = sg.computer_role(self.cfg, self.link)
        self.sessions = {}
        self.token = None
        self.handover = None
        self.next_exec = None
        self.lock = threading.Lock()

    # ----- the parts
    def start_agent(self):
        sg = self.sg
        if self.agent:
            self.agent.shutdown()
        self.agent = sg.LinkAgent(sg.link_namespace(), self.link)
        self.agent.log = lambda msg: None
        self.agent.start()

    def stop_agent(self):
        a, self.agent = self.agent, None
        if a:
            a.shutdown()

    def away_running(self):
        return bool(self.away_proc and self.away_proc.poll() is None)

    def start_away(self):
        sg = self.sg
        if self.agent and self.agent.status == "online":
            try:
                sg.request_away_cert(self.agent, self.cfg.get("name") or sg.HOSTNAME)
            except Exception:
                pass
            try:
                sg.away_sync_client_certs(self.agent)
            except Exception:
                pass
        self.stop_away()
        os.makedirs(sg.away_dir(), exist_ok=True)
        log = open(os.path.join(sg.away_dir(), "away.log"), "a", encoding="utf-8")
        flags = {"creationflags": 0x08000000} if os.name == "nt" else {}
        self.away_proc = stargate_proc.Popen([sys.executable, os.path.join(APP_DIR, "stargate.py"), "--away"],
                                          cwd=APP_DIR, stdout=log, stderr=subprocess.STDOUT,
                                          env=dict(os.environ, PYTHONIOENCODING="utf-8"), stdin=subprocess.DEVNULL, **flags)

    def stop_away(self):
        p, self.away_proc = self.away_proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()

    def clip_apply(self):
        on = bool(self.cfg.get("clipboard_sync")) and bool(self.link)
        if on and not self.clip:
            import stargate_clip

            def call(op, body):
                if not self.agent or self.agent.status != "online":
                    raise OSError("not connected to the hub")
                return self.agent.post_json("/link/clip" if op == "get" else "/link/clip/put", body,
                                            timeout=body.get("wait", 0) + 15)
            self.clip = stargate_local.ClipboardSync(
                call, lambda t: (os.name == "nt" and stargate_clip.windows_clipboard_private()) or stargate_clip.looks_secret(t),
                stargate_clip.MAX_TEXT).start()
        elif not on and self.clip:
            self.clip.stop()
            self.clip = None

    # ----- what the page shows
    def status(self):
        sg, cfg = self.sg, self.cfg
        link = self.link or {}
        a = self.agent
        if self.role is None:
            conn = "none"
        elif not self.link:
            conn = "unlinked"
        elif not a:
            conn = "paused"
        else:
            conn = a.status if a.status in ("online", "offline", "unlinked", "starting") else "starting"
        away = None
        if self.away_running():
            try:
                st = sg.away_status()
                away = {"ip": st["ip"], "port": cfg.get("away_port", 8765), "covered": st["covered"]}
            except Exception:
                away = {}
        return {"here": True, "role": self.role or "none", "name": cfg.get("name") or sg.HOSTNAME,
                "hostname": sg.HOSTNAME, "version": sg.VERSION, "hub": link.get("hub_name") or link.get("hub"),
                "hub_url": link.get("hub"), "linked": bool(self.link), "connection": conn,
                "sharing": bool(a), "version_warning": getattr(a, "version_warning", None) if a else None,
                "shares": share_rows(sg, cfg, "member"), "away_mode": bool(cfg.get("away_mode")), "away": away,
                "autostart": stargate_local.autostart_on(), "clipboard_sync": bool(cfg.get("clipboard_sync")),
                "sendto": stargate_local.sendto_on(), "sendto_ok": stargate_local.sendto_available(),
                "clipboard_ok": stargate_local.clipboard_available(), "places": stargate_local.pc_places(),
                "handover": self.handover, "trust_auto": bool(sg.trust_ca_command(link.get("ca_file") or sg.CA_CERT))}

    # ----- the page's requests
    def handle(self, req, path, method, data):
        sg, cfg = self.sg, self.cfg
        if path == "/api/m/status":
            return 200, self.status()
        if path == "/api/m/folders":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
            rel = (q.get("rel") or [""])[0]
            return 200, {"folders": list_folders(rel), "rel": rel, "path": stargate_local.pc_path(rel) or "",
                         "places": stargate_local.pc_places()}
        if method != "POST":
            return 404, {"error": "Not found"}
        if path == "/api/m/choose":
            return self.choose(str(data.get("role", "")), str(data.get("name") or ""))
        if path == "/api/m/link":
            return self.do_link(str(data.get("code", "")), str(data.get("name") or ""))
        if path == "/api/m/unlink":
            return self.unlink()
        if path == "/api/m/sharing":
            if data.get("on") and self.link:
                self.start_agent()
            else:
                self.stop_agent()
            return 200, self.status()
        if path == "/api/m/shares":
            if data.get("op") == "add" and data.get("rel") is not None and not data.get("path"):
                data["path"] = stargate_local.pc_path(str(data["rel"])) or ""
            change_shares(sg, cfg, "member", data)
            return 200, self.status()
        if path == "/api/m/away":
            on = bool(data.get("on"))
            cfg["away_mode"] = on
            if on:
                sg.away_prepare(cfg)
                sg.save_cfg()
                cfg["_shares"] = sg.compute_shares(cfg)
                self.start_away()
            else:
                sg.save_cfg()
                self.stop_away()
            return 200, self.status()
        if path == "/api/m/away-open":
            if not self.away_running():
                return 409, {"error": "Away mode isn't running."}
            url = sg.away_pairing_url()
            return 200, {"url": url + ("/" + data["page"] if data.get("page") == "add-device" else "")}
        if path == "/api/m/open-hub":
            if not self.agent or self.agent.status != "online":
                return 409, {"error": "Connect to the hub first."}
            return 200, {"url": self.agent.pairing_url()}
        if path == "/api/m/settings":
            if "autostart" in data:
                stargate_local.set_autostart(bool(data["autostart"]))
            if "sendto" in data:
                try:
                    stargate_local.set_sendto(bool(data["sendto"]))
                except ValueError as e:
                    return 400, {"error": str(e)}
            if "clipboard_sync" in data:
                cfg["clipboard_sync"] = bool(data["clipboard_sync"])
                sg.save_cfg()
                self.clip_apply()
            if "name" in data and str(data["name"]).strip():
                cfg["name"] = str(data["name"]).strip()[:40]
                sg.save_cfg()
            return 200, self.status()
        if path == "/api/m/trust":
            cert = (self.link or {}).get("ca_file")
            if not cert:
                return 409, {"error": "Link to the hub first."}
            return 200, trust(sg, cert)
        if path == "/api/m/make-hub":
            return self.make_hub(data)
        if path == "/api/m/restore":
            return self.restore(data)
        if path == "/api/m/stop":
            threading.Timer(0.5, lambda: os._exit(0)).start()
            return 200, {"ok": True}
        return 404, {"error": "Not found"}

    def choose(self, role, name):
        sg, cfg = self.sg, self.cfg
        if self.role is not None:
            return 409, {"error": "This computer has already chosen."}
        if name.strip():
            cfg["name"] = name.strip()[:40]
        if role == "member":
            cfg["role"] = "member"
            cfg["shares"], cfg["_shares"] = {}, {}  # a member shares nothing until you add folders
            sg.save_cfg()
            self.role = "member"
            return 200, self.status()
        if role != "hub":
            return 400, {"error": "Choose hub or member."}
        cfg["role"], cfg["mode"] = "hub", "hub"
        up = cfg.get("upload_share") or "Phone uploads"
        cfg["upload_share"] = up
        cfg.setdefault("shares", {})
        cfg["shares"].setdefault(up, os.path.join(os.path.expanduser("~"), "Stargate Uploads"))
        os.makedirs(cfg["shares"][up], exist_ok=True)
        sg.save_cfg()
        pin = "".join(secrets.choice("0123456789") for _ in range(6))
        sg.State().set_pin(pin)
        tok = sg.State().new_pairing(host="hub", ttl=600)
        port = int(os.environ.get("STARGATE_PORT") or cfg.get("port", 8765))
        self.restart_soon()
        return 200, {"ok": True, "pin": pin, "next": f"https://localhost:{port}/#/pair/{tok}/computer"}

    # ----- restore a hub from a backup
    MAX_BACKUP = 8 << 30

    def upload_path(self):
        return os.path.join(self.sg.SECRETS_DIR, "restore-in", "upload.sgb")

    def receive_backup(self, rfile, n):
        """The chosen backup file, straight from the browser (it can be bigger
        than a page request may be). Kept in .secrets until it's used."""
        if n <= 0 or n > self.MAX_BACKUP:
            raise ValueError("Choose a Stargate backup file (.sgb).")
        dst = self.upload_path()
        os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
        left = n
        with open(dst + ".part", "wb") as f:
            head = rfile.read(min(4, left))
            left -= len(head)
            if head != stargate_backup.MAGIC:
                f.close()
                os.remove(dst + ".part")
                raise ValueError("That isn't a Stargate backup file.")
            f.write(head)
            while left > 0:
                chunk = rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            os.remove(dst + ".part")
            raise ValueError("The file didn't arrive completely. Try again.")
        os.replace(dst + ".part", dst)
        return {"ok": True, "size": n}

    def drop_upload(self):
        try:
            os.remove(self.upload_path())
        except OSError:
            pass

    def restore(self, data):
        """Check the uploaded backup with its passphrase ("check": what it
        would do), then put it in place and start again as that hub."""
        sg = self.sg
        src = self.upload_path()
        if data.get("cancel"):
            self.drop_upload()
            return 200, {"ok": True}
        if not os.path.exists(src):
            return 409, {"error": "Choose the backup file first."}
        p = str(data.get("passphrase") or "")
        try:
            if data.get("check"):
                plan = stargate_backup.inspect(sg.DATA_DIR, sg.SECRETS_DIR, src, p)
                plan["confirm"] = stargate_backup.CONFIRM
                return 200, plan
            if self.handover and self.handover.get("state") == "waiting":
                return 409, {"error": "This computer is becoming the hub. Wait for that first."}
            self.stop_agent()
            self.stop_away()
            if self.clip:
                self.clip.stop()
                self.clip = None
            plan = restore_here(sg, src, p, str(data.get("confirm") or ""))
        except stargate_backup.WrongPassphrase as e:
            time.sleep(0.5)
            return 403, {"error": str(e)}
        except stargate_backup.BackupError as e:
            if self.link and self.role == "member" and not self.agent:
                self.start_agent()
            return 400, {"error": str(e) + " Nothing was changed."}
        self.link, self.role = None, "hub"
        tok = sg.State().new_pairing(host="hub", ttl=600)
        port = int(os.environ.get("STARGATE_PORT") or self.cfg.get("port", 8765))
        try:
            with open(sg.CONFIG_PATH, encoding="utf-8") as f:
                port = int(os.environ.get("STARGATE_PORT") or json.load(f).get("port", 8765))
        except (OSError, ValueError):
            pass
        self.restart_soon()
        plan.update(ok=True, next=f"https://localhost:{port}/#/pair/{tok}/computer")
        return 200, plan

    def restart_soon(self):
        """Start again in the new role (the hub listens on its own port)."""
        def go():
            time.sleep(1.0)
            self.shutdown()
            if os.name == "nt":
                _start_again(self.sg.APP_DIR, sys.argv[1:])
            os.execv(sys.executable, [sys.executable] + sys.argv)
        threading.Thread(target=go, daemon=True).start()

    def do_link(self, code, name):
        sg, cfg = self.sg, self.cfg
        import stargate_link
        try:
            hub, c, fp = stargate_link.parse_link_code(code)
        except ValueError as e:
            return 400, {"error": str(e)}
        name = name.strip() or cfg.get("name") or sg.HOSTNAME
        try:
            rec = stargate_link.redeem(hub.rstrip("/"), c, fp, name, sg.SECRETS_DIR)
        except SystemExit as e:
            return 400, {"error": str(e) or "Couldn't link"}
        except OSError:
            return 502, {"error": f"Couldn't reach the hub at {hub}. Is it running, and is this computer on the same network?"}
        sg.write_json(sg.LINK_PATH, rec, private=True)
        cfg["mode"], cfg["role"], cfg["name"] = "linked", "member", name
        sg.save_cfg()
        self.link, self.role = sg.load_link(), "member"
        self.start_agent()
        self.clip_apply()
        return 200, self.status()

    def unlink(self):
        sg, cfg = self.sg, self.cfg
        a, self.agent = self.agent, None
        if a:
            try:
                a.leave()
            except Exception:
                pass
            a.shutdown()
        for p in (sg.LINK_PATH, os.path.join(sg.SECRETS_DIR, "link-cert.pem"), os.path.join(sg.SECRETS_DIR, "link-key.pem")):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        cfg["mode"], cfg["role"] = "unlinked", "member"
        sg.save_cfg()
        self.link = None
        self.clip_apply()
        return 200, self.status()

    def make_hub(self, data):
        sg = self.sg
        if data.get("cancel"):
            if self.handover:
                self.handover["cancel"] = True
            return 200, self.status()
        if self.handover and self.handover.get("state") == "waiting":
            return 200, self.status()
        if not self.agent or self.agent.status != "online":
            return 409, {"error": "Connect to the hub first: both computers need to be on."}
        ho = self.handover = {"state": "waiting", "code": None, "error": None}

        def on_code(code, exp):
            ho.update(code=code, exp=exp)

        def work():
            try:
                r = sg.become_hub(self.agent, self.link, on_code, lambda: not ho.get("cancel"))
            except BaseException as e:  # noqa: BLE001
                text = getattr(e, "strerror", None) or str(e) or type(e).__name__
                ho.update(state="failed", error=text)
                return
            port = int(os.environ.get("STARGATE_PORT") or self.cfg.get("port", 8765))
            self.agent = None
            self.stop_away()
            tok = sg.State().new_pairing(host="hub", ttl=600)
            ho.update(state="done", old=r.get("old"), next=f"https://localhost:{port}/#/pair/{tok}/computer")
            self.restart_soon()
        threading.Thread(target=work, daemon=True).start()
        return 200, self.status()

    # ----- the web server (127.0.0.1 only)
    def new_token(self):
        """The one-time key the launcher puts in the page's address (#k=...).
        Only this computer's account can read it from .secrets."""
        self.token = secrets.token_urlsafe(24)
        self.sg.write_durable(os.path.join(self.sg.SECRETS_DIR, "control-token"), self.token, 0o600)

    def serve(self):
        sg = self.sg
        os.makedirs(sg.SECRETS_DIR, exist_ok=True)
        self.new_token()
        svc = self
        static = os.path.join(APP_DIR, "static")
        files = {"/": "local.html", "/local.html": "local.html", "/local.js": "local.js", "/style.css": "style.css",
                 "/theme.js": "theme.js", "/icon.svg": "icon.svg",
                 "/fonts/Geist-Variable.woff2": "fonts/Geist-Variable.woff2",
                 "/fonts/GeistMono-Variable.woff2": "fonts/GeistMono-Variable.woff2"}
        csp = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
               "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

        class H(_Quiet):
            def send(self, code, obj, headers=()):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def ok_host(self):
                # Only this computer's own browser, by this computer's own
                # address (a web page elsewhere can't rebind a name to it).
                return self.headers.get("Host") in (f"127.0.0.1:{svc.port}", f"localhost:{svc.port}")

            def session(self):
                for part in self.headers.get("Cookie", "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "sgc" and v and v in svc.sessions:
                        return True
                return False

            def do_GET(self):
                if not self.ok_host() or self.client_address[0] not in ("127.0.0.1", "::1"):
                    return self.send(421, {"error": "Unknown host"})
                p = urllib.parse.urlparse(self.path).path
                if p in files:
                    with open(os.path.join(static, files[p]), "rb") as f:
                        data = f.read()
                    import mimetypes
                    ctype = mimetypes.guess_type(files[p])[0] or "application/octet-stream"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("javascript") else ""))
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Content-Security-Policy", csp)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    return self.wfile.write(data)
                if not p.startswith("/api/m/"):
                    return self.send(404, {"error": "Not found"})
                if not self.session():
                    return self.send(401, {"error": "Open Stargate from its shortcut (or start-windows.bat) on this computer."})
                return self.api(p, "GET", {})

            def do_POST(self):
                if not self.ok_host() or self.client_address[0] not in ("127.0.0.1", "::1"):
                    return self.send(421, {"error": "Unknown host"})
                if self.headers.get("X-Stargate") != "1":
                    return self.send(403, {"error": "Blocked cross-site request"})
                n = int(self.headers.get("Content-Length") or 0)
                if urllib.parse.urlparse(self.path).path == "/api/m/restore-upload":
                    if not self.session():
                        return self.send(401, {"error": "Open Stargate from its shortcut (or start-windows.bat) on this computer."})
                    try:
                        return self.send(200, svc.receive_backup(self.rfile, n))
                    except ValueError as e:
                        self.close_connection = True
                        return self.send(400, {"error": str(e)})
                if n > 64 * 1024:
                    return self.send(413, {"error": "Too large"})
                try:
                    data = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self.send(400, {"error": "Bad request"})
                p = urllib.parse.urlparse(self.path).path
                if p == "/api/m/login":
                    if hmac.compare_digest(str(data.get("k", "")), svc.token):
                        svc.new_token()  # works once: the link left in the browser's history is spent
                        sid = secrets.token_urlsafe(24)
                        svc.sessions[sid] = time.time()
                        return self.send(200, {"ok": True}, [("Set-Cookie", f"sgc={sid}; Path=/; HttpOnly; SameSite=Strict")])
                    time.sleep(0.5)
                    return self.send(403, {"error": "That link has expired. Open Stargate from its shortcut again."})
                if not self.session():
                    return self.send(401, {"error": "Open Stargate from its shortcut (or start-windows.bat) on this computer."})
                return self.api(p, "POST", data if isinstance(data, dict) else {})

            def api(self, p, method, data):
                try:
                    code, obj = svc.handle(self, p, method, data)
                except ValueError as e:
                    code, obj = 400, {"error": str(e)}
                except Exception as e:  # noqa: BLE001
                    code, obj = 500, {"error": f"{type(e).__name__}: {e}"}
                self.send(code, obj)

        class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = os.name != "nt"

            def server_bind(self):
                # Skip HTTPServer's socket.getfqdn lookup, which can hang on
                # a Mac with slow reverse DNS.
                socketserver.TCPServer.server_bind(self)
                self.server_name, self.server_port = self.server_address[:2]

        self.httpd = S(("127.0.0.1", self.port), H)
        threading.Thread(target=self.httpd.serve_forever, name="stargate-control", daemon=True).start()

    def url(self):
        return f"http://127.0.0.1:{self.port}/#k={self.token}"

    def shutdown(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        if self.clip:
            self.clip.stop()
        self.stop_away()
        if self.agent:
            self.agent.shutdown()

    def run(self):
        sg = self.sg
        self.serve()
        if self.link and self.role == "member":
            self.start_agent()
            self.clip_apply()
            if self.cfg.get("away_mode"):
                threading.Thread(target=lambda: (time.sleep(3), self.start_away()), daemon=True).start()
        print()
        print(f"  Stargate is running in the background on '{self.cfg.get('name') or sg.HOSTNAME}'.")
        print(f"  Its page (this computer only): http://127.0.0.1:{self.port}  (open it with the Stargate shortcut)")
        if self.link:
            print(f"  Linked to the hub at {self.link.get('hub')}; it opens no network ports here.")
        print("  Press Ctrl+C to stop.\n")
        try:
            while True:
                time.sleep(1)
                if self.cfg.get("away_mode") and self.away_proc and self.away_proc.poll() is not None:
                    pass  # shown on the page as stopped
        except KeyboardInterrupt:
            self.shutdown()
            print("Stopped.")
