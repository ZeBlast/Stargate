"""Guest links and drop links (see ARCHITECTURE.md, "Guest links").

A guest link opens one folder, one album or (one-time) one file for a visitor on the home network,
read-only; a drop link lets a visitor send files to the hub. Neither is a paired device. The
records live in state.json (guests); the visitor's page is static/guest.html.

This module holds the records and the /g/ routes. The routes are a mixin of stargate.Handler, and
everything else they need (state, settings, the landing zone, the activity log...) is reached
through `sg`, the stargate module, which binds itself here when it starts (bind()).
"""
import hashlib
import hmac
import os
import re
import secrets
import time
import urllib.parse

import stargate_storage as storage

sg = None  # the stargate module (bind)


def bind(module):
    """stargate.py calls this as it loads. The running hub's module wins
    (__main__ when started as a script), if stargate is ever imported again."""
    global sg
    if sg is None or module.__name__ == "__main__":
        sg = module


GUEST_CHOICES = {"1h": "1 hour", "tonight": "until tonight", "24h": "24 hours"}
MAX_GUESTS = 50


def guest_expiry(choice, now=None):
    now = now or time.time()
    if choice == "1h":
        return now + 3600
    if choice == "24h":
        return now + 86400
    if choice == "tonight":
        lt = time.localtime(now)
        end = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 23, 59, 59, 0, 0, -1))
        return max(end, now + 3600)  # made after 11 pm, "tonight" still gives an hour
    raise sg.PathError("Choose how long the link works")


def guests_all():
    sg.STATE.reload()
    return dict(sg.STATE.data.get("guests") or {})


def guests_live():
    now = time.time()
    return {g: v for g, v in guests_all().items() if guest_keep(v, now)}


def guest_keep(v, now):
    """A link is kept until it expires; a drop link also while files a
    visitor sent still wait for the owner to accept or decline them."""
    return v.get("exp", 0) > now or bool(drop_held(v))


def guest_update(gid, rec=None, drop=False, **fields):
    """Add (rec), change (fields) or remove (drop) a guest link; expired
    ones are cleared out on the way."""
    with sg.STATE.lock:
        sg.STATE.reload(force=True)
        now = time.time()
        old = sg.STATE.data.get("guests") or {}
        g = {k: v for k, v in old.items() if guest_keep(v, now)}
        for k in set(old) - set(g):
            if "drop" in old[k]:
                drop_clear_hold(k)
        if rec is not None:
            g[gid] = rec
        elif drop:
            found = g.pop(gid, None) is not None
        elif gid in g:
            g[gid].update(fields)
        sg.STATE.data["guests"] = g
        sg.STATE.save()
        return found if drop else True


def revoke_guest(gid, by=None):
    v = guests_all().get(gid)
    if v and drop_held(v):
        # Stopping a drop link ends it for the visitor; what they already
        # sent still waits for Accept or Decline.
        guest_update(gid, exp=min(v.get("exp", 0), time.time()), stopped=int(time.time()))
        sg.LIVE.close_owner(("guest", gid))
        sg.log_event(by, "guest.revoked", v.get("label", ""), id=gid)
        return True
    if guest_update(gid, drop=True) and v:
        sg.LIVE.close_owner(("guest", gid))
        sg.log_event(by, "guest.revoked", v.get("label", ""), id=gid)
        return True
    return False


def guest_claim(gid):
    """A one-time link is opened by one browser only. True if this
    call is the one that claimed it."""
    with sg.STATE.lock:
        sg.STATE.reload(force=True)
        v = (sg.STATE.data.get("guests") or {}).get(gid)
        if not v or v.get("claimed"):
            return False
        v["claimed"] = int(time.time())
        sg.STATE.save()
        return True


def guest_spent(gid, what):
    """A one-time link's download finished: it stops working."""
    v = guests_all().get(gid)
    if v and v.get("once") and guest_update(gid, drop=True):
        sg.log_event("guest:" + gid, "guest.spent", v.get("label", ""), what=what)


def guest_ok(gid):
    v = guests_all().get(gid)
    return bool(v) and v.get("exp", 0) > time.time()


def guest_allows(v, share, rel):
    """Is (share, rel) inside what this guest link opens?"""
    sc = v.get("scope") or {}
    if "drop" in v or sc.get("drop"):
        return False  # a drop link opens nothing on the hub: it only takes files in
    if any(p in ("", ".", "..") or p.startswith(".") for p in rel.split("/")) and rel:
        return False
    if "album" in sc:
        a = sg.COLL.album(sc["album"])
        return bool(a) and any((r.get("share"), r.get("path")) == (share, rel) for r in a["items"])
    base = sc.get("path", "")
    if sc.get("file"):  # a one-time link to one file opens that file only
        return share == sc.get("share") and rel == base
    return share == sc.get("share") and (not base or rel == base or rel.startswith(base + "/"))


def guest_target(v):
    sc = v.get("scope") or {}
    if "drop" in v:
        d = v["drop"]
        return {"kind": "drop", "name": v.get("label") or "Files for you", "share": sg.CFG.get("upload_share", ""),
                "path": d.get("folder", "")}
    if "album" in sc:
        a = sg.COLL.album(sc["album"])
        return {"kind": "album", "name": (a or {}).get("name") or "Deleted album"}
    ls = sg.link_share(sc.get("share", ""))
    folder = sc.get("path", "").rsplit("/", 1)[-1] or (ls[1] if ls else sc.get("share"))
    if sc.get("file"):
        return {"kind": "file", "name": folder, "share": ls[1] if ls else sc.get("share"), "path": sc.get("path", "")}
    return {"kind": "folder", "name": folder, "share": ls[1] if ls else sc.get("share"), "path": sc.get("path", "")}


# ---------------------------------------------------------------- drop links
# A drop link is the other way round: a visitor on the home network sends
# files TO the hub, without pairing or a PIN. One browser only (the first to
# open it), up to a size the owner chose, until it expires or the visitor
# presses Done. What they send waits, unopened, in the landing folder
# (_drops) until the owner accepts it (or the link was made to accept by
# itself); then each file goes through the landing zone's virus check like
# any other arrival, into <upload folder>/Drops/<name and date>.
DROP_SIZES = {"100m": 100 * 1024 ** 2, "1g": 1024 ** 3, "5g": 5 * 1024 ** 3}
DROP_MAX_FILES = 500


def drop_hold_dir(gid):
    if not re.fullmatch(r"[0-9a-f]{10}", gid or ""):
        raise sg.PathError("Unknown link")
    return os.path.join(os.path.abspath(os.path.expanduser(sg.CFG["landing_dir"])), "_drops", gid)


# A visitor's file still waits for the owner while it is held, or while an
# accept was cut short (the hub stopped part way: "accepting") or failed
# ("error"); Accept or Decline tries those again.
DROP_WAITING = ("held", "accepting", "error")


def drop_held(v):
    return [f for f in ((v.get("drop") or {}).get("files") or []) if f.get("state") in DROP_WAITING]


def drop_clear_hold(gid):
    """Remove an ended drop link's hold folder, but only when no file is
    left in it: a file there is one a visitor sent that was never accepted
    or declined, and it is never deleted unasked."""
    try:
        hold = drop_hold_dir(gid)
    except (sg.PathError, KeyError, TypeError):
        return
    try:
        left = os.listdir(hold)
    except FileNotFoundError:
        return
    except OSError:
        return
    if left:
        print(f"  ! Drop link {gid} ended with {len(left)} file(s) still in {hold}; they were kept.")
        return
    try:
        os.rmdir(hold)
    except OSError:
        pass


def drop_public(v):
    d = v.get("drop") or {}
    held = drop_held(v)
    return {"folder": d.get("folder", ""), "max": d.get("max", 0), "got": d.get("got", 0), "auto": bool(d.get("auto")),
            "done": bool(d.get("done")), "files": len(d.get("files") or []), "held": len(held),
            "held_bytes": sum(f["size"] for f in held),
            "accepted": sum(1 for f in d.get("files") or [] if f.get("state") == "accepted"),
            "declined": sum(1 for f in d.get("files") or [] if f.get("state") == "declined")}


def drop_release(gid, accept, by):
    """Accept (into the landing zone, then the drop folder) or decline
    (delete) every file of a drop link that is still waiting. Returns how many."""
    with sg.STATE.lock:
        sg.STATE.reload(force=True)
        v = (sg.STATE.data.get("guests") or {}).get(gid)
        if not v or "drop" not in v:
            raise FileNotFoundError
        held = drop_held(v)
        for f in held:
            f["state"] = "accepting" if accept else "declined"
        sg.STATE.save()
        folder, label = v["drop"]["folder"], v.get("label", "")
    hold = drop_hold_dir(gid)
    done = 0
    for f in held:
        src = os.path.join(hold, f["id"])
        state = "declined"
        if not os.path.exists(src):
            # Already moved on by an accept that was cut short, or removed by
            # hand: nothing is left here to accept or decline.
            f["state"] = "gone"
            print(f"  ! Drop link {gid}: {f.get('name', f['id'])} is no longer in the hold folder")
            continue
        try:
            if accept:
                item_id, slot = sg.LANDING.new_slot(f["name"])
                os.replace(src, slot)
                try:
                    sg.LANDING.submit(item_id, f["name"], {"share": sg.CFG["upload_share"], "path": folder},
                                   from_dev="guest:" + gid, sha256=f["sha"], kind="drop")
                except BaseException:
                    # Put the file back so a later Accept can try again.
                    try:
                        os.replace(slot, src)
                    except OSError:
                        pass
                    raise
                state = "accepted"
            else:
                os.remove(src)
            done += 1
        except Exception as e:  # noqa: BLE001  (the file stays waiting; Accept tries again)
            state = "error"
            print(f"  ! Drop link {gid}: {e}")
        f["state"] = state
    with sg.STATE.lock:
        sg.STATE.reload(force=True)
        v = (sg.STATE.data.get("guests") or {}).get(gid)
        if v and "drop" in v:
            by_id = {f["id"]: f["state"] for f in held}
            for f in v["drop"]["files"]:
                if f["id"] in by_id:
                    f["state"] = by_id[f["id"]]
            sg.STATE.save()
    sg.log_event(by, "guest.drop_accepted" if accept else "guest.drop_declined", label, id=gid, files=done)
    guest_update(gid)  # an ended link with nothing left waiting is cleared away
    return done


class GuestRoutes:
    """stargate.Handler's guest and drop link routes."""

    def api_guests(self):
        names = {k: v.get("name") for k, v in sg.STATE.devices().items()}
        out = [{"id": g, "label": v.get("label", ""), "exp": int(v["exp"]), "zip": bool(v.get("zip")),
                "once": bool(v.get("once")), "claimed": v.get("claimed"),
                "created": v.get("created"), "by": names.get(v.get("by"), ""), "opens": v.get("opens", 0),
                "last": v.get("last"), "ended": v.get("exp", 0) <= time.time(), **guest_target(v),
                **({"drop": drop_public(v)} if "drop" in v else {})} for g, v in guests_live().items()]
        out.sort(key=lambda g: g["exp"])
        return self.send_json({"guests": out, "choices": GUEST_CHOICES,
                               "drop_sizes": {k: n for k, n in DROP_SIZES.items()}})

    def api_guest_drop(self):
        """Owner: accept or decline what a visitor sent through a drop link."""
        data = self.read_json()
        gid, op = str(data.get("id", "")), str(data.get("op", ""))
        if op not in ("accept", "decline"):
            raise sg.PathError("Choose Accept or Decline")
        if sg.LANDING is None:
            raise sg.PathError("The landing zone isn't running")
        n = drop_release(gid, op == "accept", self.dev_id)
        return self.send_json({"ok": True, "files": n})

    def api_guest_new(self):
        """Owner: a guest link for one folder or one album (PIN)."""
        data = self.read_json()
        if len(guests_live()) >= MAX_GUESTS:
            raise sg.PathError(f"There are already {MAX_GUESTS} guest links. Stop some under Devices first.")
        exp = guest_expiry(str(data.get("for") or ""))
        if data.get("drop"):
            return self.guest_new_drop(data, exp)
        once = bool(data.get("once"))
        is_file = False
        if data.get("album") and once:
            raise sg.PathError("One-time links are for one file or one folder")
        if data.get("album"):
            aid = str(data["album"])
            if not sg.COLL.album(aid):
                return self.error_json(404, "That album was deleted")
            scope = {"album": aid}
        else:
            share = self.share_of(data.get("share"))
            if share.startswith("@inbox"):
                raise sg.PathError("Guest links can't open an Inbox")
            rel = str(data.get("path", "")).strip("/")
            ls = sg.link_share(share)
            if ls:
                if not sg.LINKS or sg.LINKS.is_cloud(ls[0]):
                    raise sg.PathError("Guest links work for folders on this hub and linked computers")
                parent, _, nm = rel.rpartition("/")
                if once and rel:
                    ents = sg.LINKS.call_json(ls[0], "list", {"share": ls[1], "path": parent}).get("entries", [])
                    e = next((e for e in ents if e["name"] == nm), None)
                    if not e:
                        raise FileNotFoundError
                    is_file = not e.get("dir")
                if not is_file:
                    sg.LINKS.call_json(ls[0], "list", {"share": ls[1], "path": rel})  # it exists and can be read
            else:
                full = sg.resolve(share, rel)
                is_file = once and os.path.isfile(full)
                if not is_file and not os.path.isdir(full):
                    raise sg.PathError("Choose a file or folder" if once else "Choose a folder")
            scope = {"share": share, "path": rel, **({"file": True} if is_file else {})}
        gid, tok = secrets.token_hex(5), secrets.token_urlsafe(24)
        label = re.sub(r"\s+", " ", str(data.get("label") or "")).strip()[:60]
        rec = {"hash": sg.sha(tok), "scope": scope, "exp": exp, "zip": bool(data.get("zip")) or (once and not is_file),
               "label": label, "by": self.dev_id, "created": int(time.time()), "opens": 0}
        if once:
            rec["once"] = True
        if not label:
            rec["label"] = label = guest_target(rec)["name"]
        guest_update(gid, rec)
        sg.log_event(self.dev_id, "guest.created", label, id=gid, until=int(exp), zip=rec["zip"], once=once,
                  **({"album": True} if "album" in scope else {}))
        # The same link on the hub's other addresses too, in case the
        # other device can't reach the first
        url, alts = self.guest_link_urls(gid, tok)
        return self.send_json({"id": gid, "url": url, "alts": alts, "svg": sg.qr_svg(url), "exp": int(exp), "label": label,
                               "once": once, "kind": "file" if is_file else "folder" if "share" in scope else "album"})

    def guest_link_urls(self, gid, tok):
        scheme = "https" if sg.CFG.get("https") else "http"
        host = self.headers.get("Host") or ""
        if host.startswith(("127.", "localhost", "[::1]")):
            host = sg.base_urls()[0].split("://", 1)[1]
        url = f"{scheme}://{host}/g/#t={gid}.{tok}"
        return url, [f"{b}/g/#t={gid}.{tok}" for b in sg.base_urls() if b.split("://", 1)[1] != host]

    def guest_new_drop(self, data, exp):
        """Owner: a drop link, so a visitor can send files to the hub (PIN)."""
        up = sg.CFG.get("upload_share")
        if not up or up not in (sg.CFG.get("_shares") or {}) or up in (sg.CFG.get("_readonly") or ()):
            raise sg.PathError("Drop links need the hub's upload folder, and it isn't available")
        size = DROP_SIZES.get(str(data.get("size") or "1g"))
        if not size:
            raise sg.PathError("Choose how much they may send")
        label = re.sub(r"\s+", " ", str(data.get("label") or "")).strip()[:60] or "Files for you"
        folder = "Drops/" + sg.safe_filename(f"{label} {time.strftime('%Y-%m-%d')}")
        gid, tok = secrets.token_hex(5), secrets.token_urlsafe(24)
        rec = {"hash": sg.sha(tok), "scope": {"drop": True}, "exp": exp, "zip": False, "label": label, "by": self.dev_id,
               "created": int(time.time()), "opens": 0,
               "drop": {"folder": folder, "max": size, "got": 0, "auto": bool(data.get("auto")), "files": []}}
        guest_update(gid, rec)
        sg.log_event(self.dev_id, "guest.created", label, id=gid, until=int(exp), drop=True, max=size, auto=rec["drop"]["auto"])
        url, alts = self.guest_link_urls(gid, tok)
        return self.send_json({"id": gid, "url": url, "alts": alts, "svg": sg.qr_svg(url), "exp": int(exp), "label": label,
                               "kind": "drop", "folder": folder, "max": size, "auto": rec["drop"]["auto"]})

    def guest_drop_upload(self, gid, v):
        """A visitor sends one file (the body is the file). It's held until the
        owner accepts it, then virus-checked in the landing zone."""
        d = v["drop"]
        n = int(self.headers.get("Content-Length") or 0)
        name = sg.safe_filename(urllib.parse.unquote(self.headers.get("X-Name") or ""))
        problem = None
        if d.get("done"):
            problem = (410, "You already pressed Done on this link. Ask for a new one to send more.")
        elif n <= 0:
            problem = (400, "That file is empty")
        elif len(d.get("files") or []) >= DROP_MAX_FILES:
            problem = (413, f"This link takes up to {DROP_MAX_FILES} files")
        elif d.get("got", 0) + n > d["max"]:
            problem = (413, f"That's more than this link takes: {storage.fmt(max(0, d['max'] - d.get('got', 0)))} left")
        if problem:
            self.drain()
            self.close_connection = True
            return self.error_json(*problem)
        try:
            sg.space_check(sg.CFG["upload_share"], d["folder"], n)
        except sg.NoSpace:
            self.drain()
            self.close_connection = True
            return self.error_json(507, "The hub hasn't room for that right now")
        hold = drop_hold_dir(gid)
        os.makedirs(hold, exist_ok=True)
        fid = secrets.token_hex(6)
        dst = os.path.join(hold, fid)
        h, left = hashlib.sha256(), n
        try:
            with open(dst, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(sg.CHUNK, left))
                    if not chunk:
                        raise ConnectionResetError
                    f.write(chunk)
                    h.update(chunk)
                    left -= len(chunk)
                    if not guest_ok(gid):
                        raise ConnectionResetError
        except BaseException:
            self.close_connection = True
            try:
                os.remove(dst)
            except OSError:
                pass
            raise
        entry = {"id": fid, "name": name, "size": n, "sha": h.hexdigest(), "at": int(time.time()), "state": "held"}
        with sg.STATE.lock:
            sg.STATE.reload(force=True)
            cur = (sg.STATE.data.get("guests") or {}).get(gid)
            cd = (cur or {}).get("drop")
            if not cd or cd.get("done") or cd.get("got", 0) + n > cd["max"] or len(cd["files"]) >= DROP_MAX_FILES:
                os.remove(dst)
                return self.error_json(413, "That's more than this link takes")
            cd["files"].append(entry)
            cd["got"] = cd.get("got", 0) + n
            auto = bool(cd.get("auto"))
            left_b, count = cd["max"] - cd["got"], len(cd["files"])
            sg.STATE.save()
        sg.log_event("guest:" + gid, "guest.dropped", v.get("label", ""), bytes=n)
        if auto and sg.LANDING is not None:
            # The visitor's file is stored and counted already; if passing it
            # on fails, it stays held for the owner to Accept, and the
            # visitor still hears that it arrived.
            try:
                drop_release(gid, True, "guest:" + gid)
            except Exception as e:  # noqa: BLE001
                print(f"  ! Drop link {gid}: couldn't pass the file on yet ({e}); it waits for Accept")
        return self.send_json({"ok": True, "name": name, "size": n, "left": left_b, "files": count})

    def guest(self):
        """(id, record) of the guest link behind this request, or (None, None)."""
        gid, _, tok = (self.cookie("stargate_guest") or "").partition(".")
        v = guests_all().get(gid) if gid else None
        if not v or v.get("exp", 0) <= time.time() or not hmac.compare_digest(v.get("hash", ""), sg.sha(tok)):
            return None, None
        return gid, v

    def guest_cookie(self, value, max_age):
        secure = "; Secure" if sg.CFG.get("https") else ""
        return {"Set-Cookie": f"stargate_guest={value}; Path=/g/; Max-Age={int(max_age)}; HttpOnly; "
                              f"SameSite=Strict{secure}"}

    def guest_info(self, gid, v):
        t = guest_target(v)
        out = {"name": v.get("label") or t["name"], "kind": t["kind"], "exp": int(v["exp"]), "zip": bool(v.get("zip")),
               "once": bool(v.get("once")), "from": sg.CFG["name"]}
        if "drop" in v:  # the visitor sees only what they sent themselves, never the folder
            d = v["drop"]
            out["drop"] = {"max": d["max"], "left": max(0, d["max"] - d.get("got", 0)), "done": bool(d.get("done")),
                           "max_files": DROP_MAX_FILES,
                           "sent": [{"name": f["name"], "size": f["size"]} for f in d.get("files") or []]}
        return out

    def guest_route(self, path, method, q):
        """Everything a guest can reach. A guest is never a device: the
        session cookie is ignored here and nothing outside the link's folder
        or album can be named."""
        if path == "/g/" and method in ("GET", "HEAD"):
            return self.serve_static("/guest.html", head=(method == "HEAD"))
        ip = self.client_ip()
        if path == "/g/api/open" and method == "POST":
            if not sg.LIMITER.allowed(ip):
                self.drain()
                return self.error_json(429, "Too many tries. Wait a minute.")
            gid, _, tok = str(self.read_json().get("t", "")).partition(".")
            v = guests_all().get(gid) if gid else None
            if not v or not hmac.compare_digest(v.get("hash", ""), sg.sha(tok)):
                sg.LIMITER.failed(ip)
                return self.error_json(404, "This link doesn't work. Ask for a new one.")
            if v.get("exp", 0) <= time.time():
                return self.error_json(410, "This link has expired. Ask for a new one.")
            if v.get("once") or "drop" in v:
                # Only the first browser to open it gets in; the same
                # browser opening it again (a reload) is let back in.
                mine, _ = self.guest()
                if mine != gid and not guest_claim(gid):
                    sg.log_event("guest:" + gid, "guest.refused", v.get("label", ""), ip=ip, why="already opened")
                    return self.error_json(410, "This one-time link was already opened on another device. Ask for a new one.")
                if mine == gid:
                    return self.send_json(self.guest_info(gid, v))
            guest_update(gid, opens=v.get("opens", 0) + 1, last=int(time.time()))
            sg.log_event("guest:" + gid, "guest.opened", v.get("label", ""), ip=ip)
            return self.send_json(self.guest_info(gid, v),
                                  extra_headers=self.guest_cookie(f"{gid}.{tok}", v["exp"] - time.time()))
        if path == "/g/api/leave" and method == "POST":
            self.drain()
            return self.send_json({"ok": True}, extra_headers=self.guest_cookie("", 0))
        gid, v = self.guest()
        if not v:
            self.drain()
            return self.error_json(401, "This link has expired or was stopped. Ask for a new one.")
        self.alive = lambda: guest_ok(gid)
        sc = v.get("scope") or {}
        if path == "/g/api/info" and method == "GET":
            return self.send_json(self.guest_info(gid, v))
        if "drop" in v:
            if path == "/g/api/drop" and method == "POST":
                return self.guest_drop_upload(gid, v)
            if path == "/g/api/drop/done" and method == "POST":
                self.drain()
                with sg.STATE.lock:
                    sg.STATE.reload(force=True)
                    cur = (sg.STATE.data.get("guests") or {}).get(gid)
                    if cur and "drop" in cur:
                        cur["drop"]["done"] = int(time.time())
                        sg.STATE.save()
                sg.log_event("guest:" + gid, "guest.drop_done", v.get("label", ""), files=len(v["drop"].get("files") or []))
                return self.send_json(self.guest_info(gid, guests_all().get(gid) or v))
            self.drain()
            return self.error_json(404, "Not found")
        if path == "/g/api/live" and method == "GET":
            # A folder link's page updates as files arrive (not albums or single files)
            if "album" in sc or sc.get("file"):
                return self.error_json(404, "Not found")
            return self.api_live(("guest", gid), still_ok=lambda: guest_ok(gid))
        if path == "/g/api/live/watch" and method == "POST":
            data = self.read_json()
            st = sg.LIVE.get(data.get("id"), ("guest", gid))
            if not st or "album" in sc or sc.get("file"):
                return self.error_json(404, "That live stream has ended")
            share = sc["share"]
            rel = "/".join(p for p in (sc.get("path", ""), str(data.get("path", "")).strip("/")) if p)
            if not guest_allows(v, share, rel):
                return self.error_json(404, "Not found")
            t = sg.live_target(share, rel)
            if t is None:
                sg.LIVE.watch(st, None)
                return self.send_json({"ok": True, "watching": False})
            sg.LIVE.watch(st, t, allowed=lambda: guest_ok(gid) and guest_allows(guests_all().get(gid) or {}, share, rel))
            return self.send_json({"ok": True, "watching": True})
        if path == "/g/api/list" and method == "POST":
            data = self.read_json()
            sub = str(data.get("path", "")).strip("/")
            if "album" in sc:
                a = sg.COLL.album(sc["album"])
                if not a:
                    return self.error_json(410, "This album was deleted")
                items = [{k: e.get(k) for k in ("name", "size", "mtime", "kind", "id", "online", "device")}
                         | {"dir": False} for e in sg.resolve_refs(a["items"]) if e.get("exists")]
                return self.send_json({"path": "", "entries": items})
            if sc.get("file"):
                parent, _, nm = sc.get("path", "").rpartition("/")
                ents = [e for e in sg.list_entries(sc["share"], parent) if e["name"] == nm and not e.get("dir")]
                return self.send_json({"path": "", "entries": ents})
            rel = "/".join(p for p in (sc.get("path", ""), sub) if p)
            if not guest_allows(v, sc["share"], rel):
                return self.error_json(404, "Not found")
            ents = [e for e in sg.list_entries(sc["share"], rel) if not e["name"].startswith(".")]
            return self.send_json({"path": sub, "entries": ents})
        if path[:5] in ("/g/f/", "/g/t/", "/g/p/") and method in ("GET", "HEAD"):
            share, rel = sg.HANDLES.key(path[5:])
            if not guest_allows(v, share, rel):
                raise FileNotFoundError
            saving = path[:5] == "/g/f/" and "dl" in q and method == "GET"
            if v.get("once") and saving and not sc.get("file"):
                self.drain()
                return self.error_json(403, "This one-time link saves everything as one ZIP")
            if saving and "Range" not in self.headers:
                sg.log_event("guest:" + gid, "guest.saved", rel.rsplit("/", 1)[-1])
            q = {k: x for k, x in q.items() if k in ("dl",)}
            was_closing = self.close_connection
            out = self.serve_handle(path[2:5], share, rel, q, head=(method == "HEAD"))
            # A one-time file link ends when its download reaches the
            # end of the file (a dropped download can be tried again until then)
            rng = self.headers.get("Range") or ""
            if v.get("once") and saving and (was_closing or not self.close_connection) and (not rng or re.fullmatch(r"bytes=\d+-", rng.strip())):
                guest_spent(gid, "file")
            return out
        if path == "/g/api/zip" and method == "POST":
            if not v.get("zip"):
                self.drain()
                return self.error_json(403, "The owner didn't allow saving everything as a ZIP")
            data = self.read_json(limit=256 * 1024)
            if "album" in sc:
                a = sg.COLL.album(sc["album"]) or {"items": []}
                items = [(r["share"], r["path"]) for r in a["items"]]
            else:
                subs = [str(p).strip("/") for p in (data.get("paths") or [""])[:5000]]
                items = [(sc["share"], "/".join(p for p in (sc.get("path", ""), s) if p)) for s in subs]
                if not all(guest_allows(v, *it) for it in items):
                    return self.error_json(404, "Not found")
            plan = sg.zip_plan(items)
            name = sg.safe_filename(f"{v.get('label') or 'Shared'}.zip") or "Shared.zip"
            tok = sg.ZIPS.put("guest:" + gid, plan, name)
            files = [p for p in plan if not p[4]]
            return self.send_json({"token": tok, "name": name, "files": len(files),
                                   "bytes": sum(p[3] for p in files)})
        if path.startswith("/g/z/") and method == "GET":
            return self.serve_zip(path[5:].split("/", 1)[0], "guest:" + gid, deadline=v["exp"], guest=gid)
        self.drain()
        return self.error_json(404, "Not found")
