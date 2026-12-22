"""Save as ZIP: a streamed ZIP built on the fly.

Nothing is written to disk and nothing is held whole in memory: each file is
read in pieces and passed straight to the browser inside the ZIP. Photos,
videos, music and archives are stored as they are (they don't shrink);
everything else is compressed. Folder structure and file names are kept,
and ZIP64 is used where a file or the ZIP is over 4 GB.
"""
import os
import secrets
import threading
import time
import zipfile

# Already compressed: storing them is as small and much faster.
STORE_EXT = {
    "jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "avif", "jxl", "mp4", "m4v", "mov", "mkv", "avi", "webm",
    "wmv", "3gp", "mp3", "m4a", "aac", "ogg", "opus", "flac", "wma", "zip", "7z", "rar", "gz", "tgz", "bz2", "xz",
    "zst", "docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "apk", "jar", "dng", "cr2", "cr3", "nef", "arw",
}
PIECE = 1 << 20
TOKEN_TTL = 10 * 60


def compress_type(name):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return zipfile.ZIP_STORED if ext in STORE_EXT else zipfile.ZIP_DEFLATED


class Chunked:
    """A write-only stream for zipfile that sends HTTP/1.1 chunks."""

    def __init__(self, wfile, deadline=None):
        self.w = wfile
        self.buf = bytearray()
        self.deadline = deadline
        self.sent = 0

    def write(self, b):
        self.buf += b
        if len(self.buf) >= 256 * 1024:
            self._send()
        return len(b)

    def _send(self):
        if self.deadline and time.time() > self.deadline:
            raise TimeoutError("This link has expired")
        if self.buf:
            self.w.write(b"%x\r\n" % len(self.buf) + bytes(self.buf) + b"\r\n")
            self.sent += len(self.buf)
            self.buf = bytearray()

    def flush(self):
        self._send()

    def close(self):
        self._send()
        self.w.write(b"0\r\n\r\n")


def arc_unique(name, used):
    base, ext = os.path.splitext(name)
    n, cand = 2, name
    while cand.lower() in used:
        cand = f"{base} ({n}){ext}"
        n += 1
    used.add(cand.lower())
    return cand


def write_zip(out, entries, deadline=None, should_stop=None):
    """entries: (arcname, size, mtime, opener) with opener() -> (read, close,
    mtime), or (arcname + "/", 0, mtime, None) for a folder. A file that can't
    be opened any more is left out and named in a note at the end.
    Returns bytes of file data."""
    total, skipped = 0, []
    with zipfile.ZipFile(out, "w", allowZip64=True, compresslevel=6) as zf:
        for arc, size, mtime, opener in entries:
            if should_stop and should_stop():
                raise TimeoutError("Stopped")
            if opener is None:
                zi = zipfile.ZipInfo(arc if arc.endswith("/") else arc + "/", _dt(mtime))
                zi.external_attr = 0o40755 << 16 | 0x10
                zf.writestr(zi, b"")
                continue
            try:
                read, close, real_mtime = opener()
            except OSError:
                skipped.append(arc)
                continue
            zi = zipfile.ZipInfo(arc, _dt(real_mtime or mtime))
            zi.compress_type = compress_type(arc)
            zi.file_size = size or 0
            zi.external_attr = 0o644 << 16
            try:
                with zf.open(zi, "w", force_zip64=(size or 0) > 0x7FFF0000) as w:
                    while True:
                        if deadline and time.time() > deadline:
                            raise TimeoutError("This link has expired")
                        if should_stop and should_stop():
                            raise TimeoutError("Stopped")
                        chunk = read(PIECE)
                        if not chunk:
                            break
                        w.write(chunk)
                        total += len(chunk)
            finally:
                close()
        if skipped:
            zf.writestr("Stargate - not included.txt",
                        "These couldn't be read when the ZIP was made (moved, deleted, or the computer went offline):\r\n"
                        + "\r\n".join(skipped) + "\r\n")
    return total


def _dt(mtime):
    """ZIP stores local time and nothing before 1980. Clamp after converting:
    1980-01-01 UTC is still 1979 west of Greenwich, which zipfile refuses
   ."""
    try:
        t = time.localtime(mtime or 0)[:6]
    except (OverflowError, OSError, ValueError):
        t = (1980, 1, 1, 0, 0, 0)
    if t[0] < 1980:
        return (1980, 1, 1, 0, 0, 0)
    if t[0] > 2107:
        return (2107, 12, 31, 23, 59, 58)
    return t


class Tokens:
    """Prepared downloads: who asked, what's in them, for a few minutes."""

    def __init__(self):
        self.items = {}
        self.lock = threading.Lock()

    def put(self, owner, plan, name):
        tok = secrets.token_urlsafe(18)
        with self.lock:
            now = time.time()
            self.items = {k: v for k, v in self.items.items() if v["exp"] > now}
            self.items[tok] = {"owner": owner, "plan": plan, "name": name, "exp": now + TOKEN_TTL}
        return tok

    def take(self, tok, owner):
        with self.lock:
            v = self.items.get(tok)
            if not v or v["exp"] < time.time() or v["owner"] != owner:
                return None
            return self.items.pop(tok)
