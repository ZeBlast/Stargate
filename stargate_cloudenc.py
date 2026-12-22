"""Encrypted Drive folders, on top of stargate_cloud.

A Drive folder marked "Encrypted" in Stargate holds only what
stargate_vault makes: data objects and thumbnail sidecars under
AES-SIV-encrypted names, and one sealed record per folder (_stargate.sgm)
with the real names, sizes, dates, fingerprints and wrapped file keys.
rclone is handed ciphertext through a pipe (rcat) and returns ciphertext
(cat, with byte ranges for seeking); decryption happens in the hub's memory.
Nothing decrypted is written to disk: previews, documents and thumbnails are
made from memory, and videos are decrypted chunk by chunk as they play.

The same requests a linked laptop answers (stargate_link LINK_OPS) are
answered here for encrypted folders; CloudAccount.call sends them here.
"""
import errno
import hashlib
import io
import json
import os
import secrets
import subprocess
import stargate_proc  # every child program starts without a console window
import threading
import time

import stargate_vault as V

LIST_TTL = 30
IN_MEMORY_MAX = 128 << 20   # biggest file decrypted whole into memory
THUMB_SOURCE_MAX = 40 << 20


def _join(spec, name):
    return spec + name if spec.endswith(":") else spec.rstrip("/") + "/" + name


class DecryptReader:
    """Reads ciphertext chunks from rclone and hands out plaintext for bytes
    start..end. Any authentication failure raises (the transfer is cut off:
    nothing partial passes as complete), and is reported once."""

    def __init__(self, raw, fk, header, first, start, end, on_corrupt=None):
        self.raw, self.fk, self.header = raw, fk, header
        self.i = first
        self.skip = start - first * V.CHUNK
        self.left = end - start + 1
        self.size = V.parse_header(header)["size"]
        self.buf = b""
        self.on_corrupt = on_corrupt

    def _next(self):
        plain = min(V.CHUNK, self.size - self.i * V.CHUNK)
        want = plain + V.TAG
        piece = b""
        while len(piece) < want:
            b = self.raw.read(want - len(piece))
            if not b:
                break
            piece += b
        try:
            out = V.decrypt_chunks(self.fk, self.header, piece, self.i)
        except V.Corrupt:
            if self.on_corrupt:
                self.on_corrupt()
            raise OSError(errno.EIO, "This file is damaged or was changed outside Stargate; it can't be opened") from None
        self.i += 1
        if self.skip:
            out, self.skip = out[self.skip:], 0
        return out

    def read(self, n=-1):
        if self.left <= 0:
            return b""
        n = self.left if n is None or n < 0 else min(n, self.left)
        while len(self.buf) < n:
            self.buf += self._next()
        out, self.buf = self.buf[:n], self.buf[n:]
        self.left -= len(out)
        return out


class Encrypted:
    def __init__(self, acct):
        self.a = acct
        self.recs = {}               # folder spec -> (time, folder id, record)
        self.lock = threading.RLock()
        self.wlocks = {}

    # ------------------------------------------------------------ plumbing
    @property
    def vault(self):
        return self.a.mgr.vault

    def keys(self, gen=None):
        if not self.vault.exists():
            raise PermissionError("This folder is encrypted, but this hub has no encryption key. "
                                  "Restore it with your recovery key under Cloud accounts.")
        try:
            return self.vault.keys(gen)
        except V.Locked as e:
            raise PermissionError(str(e)) from None

    def env(self):
        return self.a.env()

    def run(self, args, timeout=180):
        return self.a._run(self.a.rc.run, self.env(), args, timeout)

    def rcat(self, dest, size, pieces, timeout=6 * 3600):
        """rclone rcat: the only way data reaches Drive, through a pipe, so it's
        ciphertext by construction."""
        p = stargate_proc.Popen([self.a.rc.exe, "rcat", "--size", str(size), dest, *self.a.rc.COMMON], env=self.env(),
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             creationflags=getattr(self.a.rc, "flags", 0) or (0x08000000 if os.name == "nt" else 0))
        err = []
        t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
        t.start()
        sent = 0
        try:
            for b in pieces:
                p.stdin.write(b)
                sent += len(b)
            p.stdin.close()
        except BrokenPipeError:
            pass
        except BaseException:
            p.kill()
            raise
        try:
            rc = p.wait(timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            raise OSError(errno.ETIMEDOUT, "Google Drive took too long") from None
        t.join(5)
        if rc != 0:
            raise self.a.rc.fail((err[0] if err else b"").decode(errors="replace"))
        if sent != size:
            raise OSError(errno.EIO, "The upload was cut short")

    def folder_cfg(self, share):
        return self.a.folder(str(share))

    def root(self, share):
        return self.a.spec(share, "")

    def wlock(self, spec):
        with self.lock:
            return self.wlocks.setdefault(spec, threading.Lock())

    # ------------------------------------------------------------ records
    def read_rec(self, dspec, expect=None, fresh=False):
        with self.lock:
            hit = self.recs.get(dspec)
        if hit and not fresh and time.time() - hit[0] < LIST_TTL:
            return hit[1], hit[2]
        try:
            blob = self.run(["cat", _join(dspec, V.RECORD)])
        except FileNotFoundError:
            raise PermissionError("This folder's encryption record is missing in Drive, so its contents can't be read") from None
        gen = V.record_gen(blob)
        if gen is None:
            self.corrupt()
            raise PermissionError("This folder's encryption record is damaged")
        try:
            fid, rec = self.keys(gen).open_record(blob, expect)
        except V.Corrupt:
            self.corrupt()
            raise PermissionError("This folder's encryption record is damaged or was changed outside Stargate") from None
        with self.lock:
            if len(self.recs) > 300:
                self.recs.clear()
            self.recs[dspec] = (time.time(), fid, rec)
        return fid, rec

    def write_rec(self, dspec, fid, rec, keys=None):
        blob = (keys or self.keys()).seal_record(fid, rec)
        self.rcat(_join(dspec, V.RECORD), len(blob), [blob])
        with self.lock:
            self.recs[dspec] = (time.time(), fid, rec)

    def corrupt(self):
        cb = getattr(self.a.mgr, "on_corrupt", None)
        if cb:
            try:
                cb(self.a.name)
            except Exception:
                pass

    # ------------------------------------------------------------ making a folder encrypted
    def init_root(self, share):
        """An empty Drive folder becomes encrypted: its root record, which
        also carries the name key (sealed), so the recovery key alone can
        open everything later."""
        k = self.keys()
        if not self.vault.confirmed():
            raise PermissionError("Confirm that you saved the recovery key first")
        dspec = self.root(share)
        fid = secrets.token_bytes(16)
        rec = {"v": 1, "root": True, "vault": {"nk": V.b64(k.nk)}, "entries": {}}
        self.run(["mkdir", dspec])
        self.write_rec(dspec, fid, rec, k)
        return fid.hex()

    def expect_root(self, share):
        f = self.folder_cfg(share)
        return bytes.fromhex(f["enc_id"]) if f.get("enc_id") else None

    # ------------------------------------------------------------ paths
    def walk(self, share, rel):
        """Folder rel -> (its spec, folder id, record)."""
        dspec = self.root(share)
        fid, rec = self.read_rec(dspec, self.expect_root(share))
        for part in [p for p in str(rel or "").strip("/").split("/") if p]:
            enc = next((k for k, e in rec["entries"].items() if e.get("d") and e["n"] == part), None)
            if not enc:
                raise FileNotFoundError
            dspec = _join(dspec, enc)
            fid, rec = self.read_rec(dspec, bytes.fromhex(rec["entries"][enc]["id"]))
        return dspec, fid, rec

    def locate(self, share, rel):
        """File rel -> (folder spec, folder id, record, object name, entry)."""
        parent, _, name = str(rel or "").strip("/").rpartition("/")
        dspec, fid, rec = self.walk(share, parent)
        for enc, e in rec["entries"].items():
            if e["n"] == name:
                return dspec, fid, rec, enc, e
        raise FileNotFoundError

    def file_key(self, e, gen=None):
        header = V.unb64(e["h"])
        k = self.keys(e.get("g"))
        try:
            return k.unwrap_key(V.unb64(e["k"]), header), header
        except V.Corrupt:
            self.corrupt()
            raise PermissionError("This file's key is damaged; it can't be opened") from None

    # ------------------------------------------------------------ reading
    def read_whole(self, share, rel, limit=IN_MEMORY_MAX):
        dspec, _, _, enc, e = self.locate(share, rel)
        if e.get("d"):
            raise FileNotFoundError
        if e["s"] > limit:
            raise PermissionError("Too big to open from an encrypted folder in the viewer. Save it instead.")
        fk, header = self.file_key(e)
        blob = self.run(["cat", _join(dspec, enc)], 3600)
        try:
            if blob[:V.HEADER] != header:
                raise V.Corrupt("header")
            data = V.decrypt_all(fk, blob)
        except V.Corrupt:
            self.corrupt()
            raise PermissionError("This file is damaged or was changed outside Stargate; it can't be opened") from None
        return self.a.h.Mem(e["n"], data), e

    def op_list(self, args):
        _, _, rec = self.walk(args.get("share"), args.get("path"))
        out = []
        for e in rec["entries"].values():
            d = bool(e.get("d"))
            out.append({"name": e["n"], "dir": d, "size": 0 if d else e["s"], "mtime": int(e.get("t") or 0),
                        "kind": "dir" if d else self.a.h.kind_of(e["n"])})
        return self.a.ok({"entries": out, "encrypted": True})

    def op_file(self, args):
        dspec, _, _, enc, e = self.locate(args.get("share"), args.get("path"))
        name, size = e["n"], e["s"]
        ctype = self.a.h.mimetypes.guess_type(name)[0] or "application/octet-stream"
        if args.get("clean") and self.a.h.cfg.get("strip_metadata", True) and size <= IN_MEMORY_MAX:
            mem, _ = self.read_whole(args.get("share"), args.get("path"))
            data = self.a.h.clean_image(mem, ctype)
            if data is not None:
                return {"status": 200, "ctype": ctype, "size": len(data), "name": name, "cleaned": True}, data
        from stargate_cloud import Stream, parse_range
        try:
            status, start, end = parse_range(args.get("range"), size)
        except ValueError:
            return {"status": 416, "size": size}, b""
        meta = {"status": status, "ctype": ctype, "size": size, "start": start, "end": end, "name": name}
        length = 0 if args.get("head") else (end - start + 1 if size else 0)
        if not length:
            return meta, b""
        fk, header = self.file_key(e)
        a, b, off, count = V.span(size, start, end)
        proc = self.a.rc.stream(self.env(), ["cat", _join(dspec, enc), "--offset", str(off), "--count", str(count)])
        reader = DecryptReader(proc.stdout, fk, header, a, start, end, self.corrupt)
        if length <= 16 << 20:
            # a viewer's piece (players ask for 8 MB at a time): decrypted and checked
            # before anything is sent, so a damaged file gets a proper error
            try:
                data = reader.read(length)
            except OSError:
                raise PermissionError("This file is damaged or was changed outside Stargate; it can't be opened") from None
            finally:
                try:
                    proc.kill()
                    proc.stdout.close()
                    proc.wait(5)
                except (OSError, subprocess.SubprocessError):
                    pass
            return meta, data

        def close():
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.stdout.close()
                proc.wait(5)
            except (OSError, subprocess.SubprocessError):
                pass
        return meta, Stream(reader, length), close

    def op_thumb(self, args):
        dspec, _, _, enc, e = self.locate(args.get("share"), args.get("path"))
        if not e.get("th"):
            raise FileNotFoundError
        fk, header = self.file_key(e)
        blob = self.run(["cat", _join(dspec, enc + V.THUMB_SUFFIX)])
        try:
            jpeg = V.open_thumb(fk, header, blob)
        except V.Corrupt:
            self.corrupt()
            raise FileNotFoundError from None
        # no "thumbnail": True: the browser mustn't keep a plaintext copy
        return {"status": 200, "ctype": "image/jpeg", "size": len(jpeg)}, jpeg

    def op_preview(self, args):
        mem, e = self.read_whole(args.get("share"), args.get("path"))
        h = self.a.h
        ext = os.path.splitext(e["n"])[1].lower()
        if h.have_pil and ext in h.thumbable:
            try:
                data = h.image_bytes(mem)
                return {"status": 200, "ctype": "image/jpeg", "size": len(data), "name": e["n"]}, data
            except Exception:
                pass
        ctype = h.mimetypes.guess_type(e["n"])[0] or "application/octet-stream"
        return {"status": 200, "ctype": ctype, "size": len(mem.data), "name": e["n"]}, mem.data

    def op_view(self, args):
        mem, _ = self.read_whole(args.get("share"), args.get("path"))
        return self.a.ok(self.a.h.view.view(mem))

    def op_viewpart(self, args):
        mem, e = self.read_whole(args.get("share"), args.get("path"))
        data, ctype = self.a.h.view.view_part(mem, int(args.get("part", 0)))
        return {"status": 200, "ctype": ctype, "size": len(data), "name": e["n"]}, data

    def op_meta(self, args):
        _, _, _, _, e = self.locate(args.get("share"), args.get("path"))
        f = self.folder_cfg(args.get("share"))
        rows = [("Name", e["n"]), ("Size", f"{e['s']:,} bytes"),
                ("Modified", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.get("t") or 0)))]
        if e.get("m"):
            rows.append(("Dimensions", f"{e['m'].get('w')} × {e['m'].get('h')}"))
        return self.a.ok({"groups": [{"title": "File", "rows": rows}, {"title": "Google Drive", "rows": [
            ("Account", self.a.name), ("Folder in Stargate", f["name"]),
            ("Encryption", "Encrypted on the hub before upload (AES-256-GCM, a key for each file). "
                           "Google only stores ciphertext and an encrypted name.")]}],
            "has_private": None, "purgeable": False})

    def op_hash(self, args):
        _, _, _, _, e = self.locate(args.get("share"), args.get("path"))
        return self.a.ok({"sha256": e.get("x"), "size": e["s"]})

    def op_index(self, share):
        out = []

        def walk(dspec, fid, rec, prefix, depth):
            for enc, e in rec["entries"].items():
                p = (prefix + "/" + e["n"]).strip("/")
                if e.get("d"):
                    if depth < 40:
                        try:
                            c_fid, c_rec = self.read_rec(_join(dspec, enc), bytes.fromhex(e["id"]))
                            walk(_join(dspec, enc), c_fid, c_rec, p, depth + 1)
                        except (PermissionError, FileNotFoundError, OSError):
                            pass
                else:
                    out.append([share, p, e["s"], int(e.get("t") or 0)])
        fid, rec = self.read_rec(self.root(share), self.expect_root(share), fresh=True)
        walk(self.root(share), fid, rec, "", 0)
        return out

    # ------------------------------------------------------------ writing
    def _unique(self, names, n):
        base, ext = os.path.splitext(n)
        i = 2
        while f"{base} ({i}){ext}" in names:
            i += 1
        return f"{base} ({i}){ext}"

    def upload(self, dspec, fid, rec, name, size, read, mtime=None, thumb_src=None, keys=None):
        """Encrypt and send one file into folder dspec; the caller holds its lock."""
        k = keys or self.keys()
        fk, header = V.new_file(size)
        enc = k.enc_name(name)
        h = hashlib.sha256()

        def reading(n):
            b = read(n)
            h.update(b)
            return b
        self.rcat(_join(dspec, enc), V.cipher_size(size), V.encrypt_stream(fk, header, reading))
        entry = {"n": name, "s": size, "t": int(mtime or time.time()), "h": V.b64(header),
                 "k": V.b64(k.wrap_key(fk, header)), "g": k.gen, "x": h.hexdigest()}
        if thumb_src is not None:
            jpeg, dims = thumb_src
            if jpeg:
                blob = V.seal_thumb(fk, header, jpeg)
                self.rcat(_join(dspec, enc + V.THUMB_SUFFIX), len(blob), [blob])
                entry["th"] = 1
            if dims:
                entry["m"] = {"w": dims[0], "h": dims[1]}
        old = rec["entries"].get(enc)
        rec["entries"][enc] = entry
        self.write_rec(dspec, fid, rec, k)
        if old and old.get("th") and not entry.get("th"):
            self._delete_objects(dspec, [enc + V.THUMB_SUFFIX])
        return enc, entry

    def thumb_for(self, name, data):
        h = self.a.h
        if not (h.have_pil and os.path.splitext(name)[1].lower() in h.thumbable) or data is None:
            return None, None
        try:
            mem = h.Mem(name, data)
            jpeg = h.image_bytes(mem, 400, 78)
            with h.view.open_image(h.Mem(name, data)) as im:
                dims = im.size
            return jpeg, dims
        except Exception:
            return None, None

    def op_put(self, args):
        share, rel = str(args.get("share")), str(args.get("path") or "").strip("/")
        src = self.a.mgr.take_offer(self.a.lid, str(args.get("data", "")))
        if not src or not os.path.isfile(src):
            raise OSError(errno.EIO, "The file to send wasn't there any more")
        h = self.a.h
        if not self.vault.confirmed():
            raise PermissionError("Confirm that you saved the recovery key (Cloud accounts) before copying to an encrypted folder")
        name = h.safe_filename(args.get("name"))
        policy, new = args.get("policy") or "keep_both", args.get("new_name") and h.safe_filename(args.get("new_name"))
        size = os.path.getsize(src)
        dspec, fid, rec = self.walk(share, rel)
        with self.wlock(dspec):
            fid, rec = self.read_rec(dspec, fid, fresh=True)
            names = {e["n"]: e for e in rec["entries"].values()}
            target, outcome = name, "placed"
            if policy == "rename" and new:
                target, outcome = (self._unique(names, new) if new in names else new), "renamed"
            elif name in names:
                have = names[name]
                if have.get("x") and have.get("s") == size:
                    d = hashlib.sha256()
                    with open(src, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            d.update(chunk)
                    if d.hexdigest() == have["x"]:
                        return self.a.ok({"name": name, "outcome": "identical"})
                if policy == "skip":
                    return self.a.ok({"name": name, "outcome": "skipped"})
                if policy == "replace":
                    outcome = "replaced"
                else:
                    target, outcome = self._unique(names, name), "kept_both"
            data = None
            if size <= THUMB_SOURCE_MAX and h.have_pil and os.path.splitext(target)[1].lower() in h.thumbable:
                with open(src, "rb") as fh:
                    data = fh.read()
            with open(src, "rb") as fh:
                mtime = float(args["mtime"]) if args.get("mtime") else os.path.getmtime(src)
                self.upload(dspec, fid, rec, target, size, fh.read, mtime, self.thumb_for(target, data))
        self.a.about_cache = (0, None)
        return self.a.ok({"name": target, "outcome": outcome})

    def op_mkdir(self, args):
        dspec, fid, rec = self.walk(args.get("share"), args.get("path"))
        name = self.a.h.safe_filename(args.get("name"))
        k = self.keys()
        with self.wlock(dspec):
            fid, rec = self.read_rec(dspec, fid, fresh=True)
            if any(e["n"] == name for e in rec["entries"].values()):
                raise FileExistsError
            enc = k.enc_name(name)
            cid = secrets.token_bytes(16)
            cspec = _join(dspec, enc)
            self.run(["mkdir", cspec])
            self.write_rec(cspec, cid, {"v": 1, "entries": {}}, k)
            rec["entries"][enc] = {"n": name, "d": 1, "id": cid.hex(), "t": int(time.time())}
            self.write_rec(dspec, fid, rec, k)
        return self.a.ok({"ok": True})

    def op_rename(self, args):
        rel = str(args.get("path") or "").strip("/")
        if not rel:
            raise PermissionError("Can't rename a shared folder itself")
        dspec, fid, rec, enc, e = self.locate(args.get("share"), rel)
        name = self.a.h.safe_filename(args.get("name"))
        k = self.keys()
        with self.wlock(dspec):
            fid, rec = self.read_rec(dspec, fid, fresh=True)
            if any(x["n"] == name for x in rec["entries"].values()):
                raise FileExistsError
            new = k.enc_name(name)
            if e.get("d"):
                self.run(["move", _join(dspec, enc), _join(dspec, new)])
            else:
                self.run(["moveto", _join(dspec, enc), _join(dspec, new)])
                if e.get("th"):
                    self.run(["moveto", _join(dspec, enc + V.THUMB_SUFFIX), _join(dspec, new + V.THUMB_SUFFIX)])
            rec["entries"].pop(enc, None)
            rec["entries"][new] = {**e, "n": name}
            self.write_rec(dspec, fid, rec, k)
        with self.lock:
            for s in [s for s in self.recs if s.startswith(_join(dspec, enc))]:
                self.recs.pop(s, None)
        return self.a.ok({"name": name})

    def _delete_objects(self, dspec, names, trash=True):
        env = self.env()
        env["RCLONE_CONFIG_" + self.a.remote + "_USE_TRASH"] = "true" if trash else "false"
        for n in names:
            try:
                self.a._run(self.a.rc.run, env, ["deletefile", _join(dspec, n)])
            except FileNotFoundError:
                pass

    def remove(self, args, trash):
        rel = str(args.get("path") or "").strip("/")
        if not rel:
            raise PermissionError("Can't delete a shared folder itself")
        dspec, fid, rec, enc, e = self.locate(args.get("share"), rel)
        if e.get("d") and not trash:
            raise PermissionError("Folders are never deleted straight away")
        k = self.keys()
        with self.wlock(dspec):
            fid, rec = self.read_rec(dspec, fid, fresh=True)
            if e.get("d"):
                env = self.env()
                env["RCLONE_CONFIG_" + self.a.remote + "_USE_TRASH"] = "true"
                self.a._run(self.a.rc.run, env, ["purge", _join(dspec, enc)])
            else:
                self._delete_objects(dspec, [enc] + ([enc + V.THUMB_SUFFIX] if e.get("th") else []), trash)
            rec["entries"].pop(enc, None)
            self.write_rec(dspec, fid, rec, k)
        self.a.about_cache = (0, None)
        return self.a.ok({"ok": True})

    def op_trash(self, args):
        return self.remove(args, True)    # Drive's own trash: recoverable for 30 days

    def op_delete(self, args):
        return self.remove(args, False)

    # ------------------------------------------------------------ key rotation
    def rewrap(self, share, old, new):
        """Every record under this folder: re-wrap file keys under the new
        generation and re-seal. File data and names are not touched."""
        done = [0]

        def walk(dspec, expect):
            blob = self.run(["cat", _join(dspec, V.RECORD)])
            gen = V.record_gen(blob)
            src = new if gen == new.gen else old
            fid, rec = src.open_record(blob, expect)
            if gen != new.gen:
                for e in rec["entries"].values():
                    if not e.get("d"):
                        header = V.unb64(e["h"])
                        fk = (new if e.get("g") == new.gen else old).unwrap_key(V.unb64(e["k"]), header)
                        e["k"], e["g"] = V.b64(new.wrap_key(fk, header)), new.gen
                if rec.get("root"):
                    rec["vault"] = {"nk": V.b64(new.nk)}
                self.write_rec(dspec, fid, rec, new)
                done[0] += 1
            for enc, e in list(rec["entries"].items()):
                if e.get("d"):
                    walk(_join(dspec, enc), bytes.fromhex(e["id"]))
        walk(self.root(share), self.expect_root(share))
        with self.lock:
            self.recs.clear()
        return done[0]

    # ------------------------------------------------------------ migrating plain files
    def migrate(self, share, progress):
        """Encrypt every plain file already in this Drive folder: each is
        read from Drive, encrypted in memory as it streams, uploaded under
        its encrypted name, checked, and only then the plain one goes to
        Drive's trash. Returns (done, failed names)."""
        f = self.folder_cfg(share)
        root = self.root(share)
        rows = json.loads(self.run(["lsjson", "-R", "--files-only", "--no-mimetype", root], 900) or b"[]")
        k = self.keys()
        enc_names = set()
        plain = []
        for r in rows:
            p = r.get("Path") or ""
            base = p.rsplit("/", 1)[-1]
            if base == V.RECORD or base.endswith(V.THUMB_SUFFIX) and k.dec_name(base[:-len(V.THUMB_SUFFIX)]):
                continue
            if all(k.dec_name(part) is not None or len(part) == 53 and part.startswith("z") for part in p.split("/")):
                enc_names.add(p)
                continue
            plain.append(r)
        progress(0, len(plain), [])
        done, failed = 0, []
        for r in plain:
            p = r["Path"]
            try:
                parts = p.split("/")
                dspec, fid, rec = self._ensure_dirs(share, parts[:-1], k)
                size = int(r.get("Size") or 0)
                src = _join(root, p)
                data = None
                if size <= THUMB_SOURCE_MAX and self.a.h.have_pil and os.path.splitext(parts[-1])[1].lower() in self.a.h.thumbable:
                    data = self.run(["cat", src], 3600)
                    read = io.BytesIO(data).read
                    proc = None
                else:
                    proc = self.a.rc.stream(self.env(), ["cat", src])
                    read = proc.stdout.read
                try:
                    with self.wlock(dspec):
                        fid, rec = self.read_rec(dspec, fid, fresh=True)
                        name = parts[-1]
                        if any(e["n"] == name for e in rec["entries"].values()):
                            name = self._unique({e["n"] for e in rec["entries"].values()}, name)
                        from stargate_cloud import parse_time
                        enc, entry = self.upload(dspec, fid, rec, name, size, read, parse_time(r.get("ModTime")),
                                                 self.thumb_for(name, data), k)
                finally:
                    if proc:
                        proc.kill()
                        proc.wait(5)
                # checked: the object is there, at the size the format says
                got = json.loads(self.run(["lsjson", _join(dspec, enc)]) or b"[]")
                if not got or int(got[0].get("Size") or -1) != V.cipher_size(size):
                    raise OSError(errno.EIO, "upload check failed")
                env = self.env()
                env["RCLONE_CONFIG_" + self.a.remote + "_USE_TRASH"] = "true"
                self.a._run(self.a.rc.run, env, ["deletefile", src])
                done += 1
            except Exception as e:  # noqa: BLE001 - reported per file, the rest carry on
                failed.append(p.rsplit("/", 1)[-1])
                print(f"  ! Encrypting a Drive file failed: {type(e).__name__}")
            progress(done, len(plain), failed)
        try:  # plain folders left empty
            self.run(["rmdirs", "--leave-root", root], 600)
        except (OSError, PermissionError, FileNotFoundError):
            pass
        return done, failed

    def _ensure_dirs(self, share, parts, k):
        dspec = self.root(share)
        fid, rec = self.read_rec(dspec, self.expect_root(share), fresh=True)
        for part in parts:
            with self.wlock(dspec):
                fid, rec = self.read_rec(dspec, fid, fresh=True)
                enc = next((x for x, e in rec["entries"].items() if e.get("d") and e["n"] == part), None)
                if not enc:
                    enc = k.enc_name(part)
                    cid = secrets.token_bytes(16)
                    self.run(["mkdir", _join(dspec, enc)])
                    self.write_rec(_join(dspec, enc), cid, {"v": 1, "entries": {}}, k)
                    rec["entries"][enc] = {"n": part, "d": 1, "id": cid.hex(), "t": int(time.time())}
                    self.write_rec(dspec, fid, rec, k)
            dspec = _join(dspec, enc)
            fid, rec = self.read_rec(dspec, bytes.fromhex(rec["entries"][enc]["id"]))
        return dspec, fid, rec
