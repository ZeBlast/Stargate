"""Rotate a photo left or right, on the computer that holds it.

  * JPEG: lossless. Only the EXIF rotation flag changes; the picture data
    and every other detail (date, camera, location, colour profile) stay
    byte for byte as they were.
  * PNG, WebP, TIFF, BMP: turned and saved again with Pillow, keeping their
    metadata (EXIF, colour profile, XMP and PNG text) as the copy rules do.
    PNG, TIFF, BMP and lossless WebP lose nothing; lossy WebP is saved at
    quality 95.
  * Anything else (HEIC, RAW, GIF, video) isn't changed.

The file keeps its date to the second (the photo stays where it was in
date order); the hash cache, thumbnails and browsers notice the change
because the sub-second part moves on.
"""
import io
import os
import shutil

RIGHT = {1: 6, 2: 7, 3: 8, 4: 5, 5: 2, 6: 3, 7: 4, 8: 1}
LEFT = {1: 8, 2: 5, 3: 6, 4: 7, 5: 4, 6: 1, 7: 2, 8: 3}
REENCODE = {".png": "PNG", ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF", ".bmp": "BMP"}


class CantRotate(Exception):
    pass


def can_rotate(name):
    ext = os.path.splitext(name)[1].lower()
    return ext in (".jpg", ".jpeg", ".jpe") or ext in REENCODE


def _segments(data):
    """(marker, start, end) of each JPEG segment before the image data."""
    if data[:2] != b"\xff\xd8":
        raise CantRotate("This isn't a JPEG file")
    i, n = 2, len(data)
    while i < n - 3:
        if data[i] != 0xFF:
            raise CantRotate("This JPEG file looks damaged")
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xDA, 0xD9):
            return
        seglen = int.from_bytes(data[i + 2:i + 4], "big")
        yield m, i, i + 2 + seglen
        i += 2 + seglen


def _orientation_entry(tiff):
    """Offset (in tiff) of the orientation value in IFD0, and its value."""
    bo = "little" if tiff[:2] == b"II" else "big"
    off = int.from_bytes(tiff[4:8], bo)
    count = int.from_bytes(tiff[off:off + 2], bo)
    for k in range(count):
        e = off + 2 + 12 * k
        if int.from_bytes(tiff[e:e + 2], bo) == 0x0112:
            v = int.from_bytes(tiff[e + 8:e + 10], bo)
            return e + 8, (v if 1 <= v <= 8 else 1), bo
    return None, 1, bo


def _new_exif_segment(o):
    tiff = (b"MM\x00\x2a" + (8).to_bytes(4, "big") + (1).to_bytes(2, "big")
            + (0x0112).to_bytes(2, "big") + (3).to_bytes(2, "big") + (1).to_bytes(4, "big")
            + o.to_bytes(2, "big") + b"\x00\x00" + (0).to_bytes(4, "big"))
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body


def rotate_jpeg(data, turn):
    """New JPEG bytes with the rotation flag turned; the image data is untouched."""
    segs = list(_segments(data))
    for m, a, b in segs:
        body = data[a + 4:b]
        if m == 0xE1 and body.startswith(b"Exif\x00\x00"):
            tiff = body[6:]
            pos, o, bo = _orientation_entry(tiff)
            if pos is not None:
                at = a + 4 + 6 + pos
                return data[:at] + turn[o].to_bytes(2, bo) + data[at + 2:]
            # EXIF without a rotation flag: add the flag through Pillow's EXIF
            # writer (the picture data is still copied as it is)
            from PIL import Image
            ex = Image.Exif()
            ex.load(body)
            ex[0x0112] = turn[1]
            nb = ex.tobytes()
            if not nb.startswith(b"Exif"):
                nb = b"Exif\x00\x00" + nb
            if len(nb) + 2 > 0xFFFF:
                raise CantRotate("This photo's details are too large to change safely")
            return data[:a] + b"\xff\xe1" + (len(nb) + 2).to_bytes(2, "big") + nb + data[b:]
    # no EXIF at all: add a small one after JFIF (if any)
    at = segs[0][2] if segs and segs[0][0] == 0xE0 else 2
    return data[:at] + _new_exif_segment(turn[1]) + data[at:]


def rotate_other(full, fmt, clockwise):
    from PIL import Image, ImageOps
    with Image.open(full) as im:
        if getattr(im, "n_frames", 1) > 1:
            raise CantRotate("Animated images can't be rotated here")
        info = dict(im.info)
        exif = im.getexif()
        upright = ImageOps.exif_transpose(im)
        if upright is None:
            upright = im.copy()
        out = upright.transpose(Image.Transpose.ROTATE_270 if clockwise else Image.Transpose.ROTATE_90)
    if 0x0112 in exif:
        exif[0x0112] = 1  # the pixels are upright now
    kw = {}
    if info.get("icc_profile"):
        kw["icc_profile"] = info["icc_profile"]
    if len(exif):
        kw["exif"] = exif.tobytes()
    if fmt == "PNG":
        from PIL import PngImagePlugin
        meta = PngImagePlugin.PngInfo()
        for k, v in info.items():
            if isinstance(k, str) and isinstance(v, str) and k not in ("icc_profile", "exif"):
                meta.add_text(k, v)
        kw["pnginfo"] = meta
        if info.get("dpi"):
            kw["dpi"] = info["dpi"]
    elif fmt == "WEBP":
        kw["lossless"] = bool(info.get("lossless"))  # Pillow notes it for VP8L files
        kw["quality"] = 100 if kw["lossless"] else 95
        if info.get("xmp"):
            kw["xmp"] = info["xmp"]
    elif fmt == "TIFF":
        kw["compression"] = info.get("compression") or "raw"
        if info.get("dpi"):
            kw["dpi"] = info["dpi"]
    buf = io.BytesIO()
    out.save(buf, fmt, **kw)
    return buf.getvalue()


def rotate_file(full, direction):
    """Rotate full ("left" or "right") in place. Returns {"lossless": bool}."""
    if direction not in ("left", "right"):
        raise CantRotate("Choose left or right")
    ext = os.path.splitext(full)[1].lower()
    st = os.stat(full)
    if ext in (".jpg", ".jpeg", ".jpe"):
        with open(full, "rb") as f:
            data = rotate_jpeg(f.read(), RIGHT if direction == "right" else LEFT)
        lossless = True
    elif ext in REENCODE:
        data = rotate_other(full, REENCODE[ext], direction == "right")
        lossless = ext != ".webp"
    else:
        raise CantRotate("This kind of file can't be rotated here")
    tmp = os.path.join(os.path.dirname(full), f".{os.path.basename(full)}.rotating")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(full, tmp)
        # the same date to the second; the sub-second part moves on so that
        # caches keyed on the date (thumbnails, hashes, browsers) refresh
        ns = (st.st_mtime_ns // 1_000_000_000) * 1_000_000_000 + ((st.st_mtime_ns % 1_000_000_000) + 10_000_000) % 1_000_000_000
        os.utime(tmp, ns=(st.st_atime_ns, ns))
        os.replace(tmp, full)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return {"lossless": lossless}
