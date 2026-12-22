"""In-browser viewing for Stargate: turns everyday files into something the
page can show safely, on the computer that holds the file.

Nothing here runs or renders a file. Text is read as text, spreadsheets and
documents are read as data (their XML), ZIPs are listed without unpacking,
and photos the browser can't show (iPhone HEIC, camera RAW) become a JPEG.
The page then draws plain text, tables and images; it never loads the file
as a web page.
"""
import csv
import io
import os
import re
import zipfile
import xml.etree.ElementTree as ET

try:
    from PIL import Image  # type: ignore
    HAVE_PIL = True
except Exception:
    HAVE_PIL = False

try:  # iPhone photos (HEIC/HEIF), optional
    import pillow_heif  # type: ignore
    pillow_heif.register_heif_opener()
    HAVE_HEIF = True
except Exception:
    HAVE_HEIF = False

TEXT_EXT = {"txt", "md", "markdown", "log", "ini", "cfg", "conf", "toml", "yml", "yaml", "json", "xml", "html", "htm",
            "css", "js", "mjs", "ts", "tsx", "jsx", "py", "rb", "go", "rs", "java", "kt", "c", "h", "cpp", "hpp", "cs",
            "php", "sh", "bash", "zsh", "bat", "cmd", "ps1", "sql", "svg", "tex", "srt", "vtt", "env", "gitignore", "rtf"}
TABLE_EXT = {"csv", "tsv", "xlsx", "xlsm", "ods"}
DOC_EXT = {"docx", "pptx", "odt", "odp"}
ZIP_EXT = {"zip"}
HEIF_EXT = {"heic", "heif"}
RAW_EXT = {"dng", "cr2", "cr3", "nef", "nrw", "arw", "srf", "sr2", "raf", "orf", "rw2", "pef", "srw", "3fr", "erf", "kdc"}
PDF_EXT = {"pdf"}
AUDIO_EXT = {"mp3", "m4a", "aac", "wav", "flac", "ogg", "oga", "opus", "weba"}
# Other video files: shown as videos; if the browser can't play one, the viewer says so and offers Save.
OTHER_VIDEO_EXT = {"mkv", "avi", "wmv", "flv", "mpg", "mpeg", "mts", "m2ts", "3gp", "ts", "vob", "mov"}

TEXT_MAX = 512 * 1024        # first 512 KB of a text file
ROWS_MAX = 5000              # rows per sheet
COLS_MAX = 60
SHEETS_MAX = 20
BLOCKS_MAX = 4000            # paragraphs, headings and tables in a document
ZIP_MAX = 2000               # entries listed
PART_MAX = 25 << 20          # an embedded picture
XML_MAX = 40 << 20           # an XML part inside a document, uncompressed
IMG_PART = re.compile(r"\.(png|jpe?g|gif|webp|bmp)$", re.I)


class Mem:
    """A file decrypted into memory: the viewers read it from
    here, and it never touches the disk."""

    def __init__(self, name, data):
        self.name, self.data = name, data


def _open(full):
    return io.BytesIO(full.data) if isinstance(full, Mem) else open(full, "rb")


def _size(full):
    return len(full.data) if isinstance(full, Mem) else os.path.getsize(full)


def _src(full):
    return io.BytesIO(full.data) if isinstance(full, Mem) else full


def _base(full):
    return full.name if isinstance(full, Mem) else os.path.basename(full)


def ext_of(name):
    if isinstance(name, Mem):
        name = name.name
    return os.path.splitext(name)[1][1:].lower()


def kind(name):
    """How the viewer shows this file: image, video, audio, pdf, text,
    table, doc, zip, or file (nothing to show; offer Save)."""
    e = ext_of(name)
    if e in {"jpg", "jpeg", "png", "gif", "webp", "bmp", "avif"} or e in HEIF_EXT or e in RAW_EXT:
        return "image"
    if e in {"mp4", "m4v", "webm"} or e in OTHER_VIDEO_EXT:
        return "video"
    if e in AUDIO_EXT:
        return "audio"
    if e in PDF_EXT:
        return "pdf"
    if e in TABLE_EXT:
        return "table"
    if e in DOC_EXT:
        return "doc"
    if e in ZIP_EXT:
        return "zip"
    if e in TEXT_EXT:
        return "text"
    return "file"


# ---------------------------------------------------------------- photos

def raw_preview(full):
    """The largest JPEG a camera stored inside its RAW file (every RAW format
    keeps one for the camera's own screen). Read, never decoded as RAW."""
    with _open(full) as f:
        data = f.read(min(_size(full), 120 << 20))
    best, pos = b"", 0
    while True:
        a = data.find(b"\xff\xd8\xff", pos)
        if a < 0:
            break
        b = data.find(b"\xff\xd9", a + 3)
        while b >= 0:
            seg = data[a:b + 2]
            if len(seg) > len(best) and _is_jpeg(seg):
                best = seg
                break
            b = data.find(b"\xff\xd9", b + 2)
            if b - a > 40 << 20:
                break
        pos = a + 3
        if len(best) > 2 << 20 and pos > len(data) // 2:
            break
    if not best:
        raise ValueError("No preview inside this RAW file")
    return best


def _is_jpeg(seg):
    if len(seg) < 4096 or not HAVE_PIL:
        return False
    try:
        with Image.open(io.BytesIO(seg)) as im:
            im.verify()
        return True
    except Exception:
        return False


def open_image(full):
    """Image.open that also understands RAW and,
    when pillow-heif is installed, HEIC."""
    if ext_of(full) in RAW_EXT:
        return Image.open(io.BytesIO(raw_preview(full)))
    return Image.open(_src(full))


# ---------------------------------------------------------------- reading files

def _decode(raw):
    for enc in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("cp1252", errors="replace")


def _xml(z, name):
    info = z.getinfo(name)
    if info.file_size > XML_MAX:
        raise ValueError("Too big to preview")
    return ET.fromstring(z.read(info))


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def view_text(full):
    size = _size(full)
    with _open(full) as f:
        raw = f.read(TEXT_MAX)
    if b"\x00" in raw[:8192] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return {"kind": "file", "why": "This looks like a binary file, not text."}
    text = _decode(raw)
    if ext_of(full) == "rtf":
        text = _rtf_text(text)
    return {"kind": "text", "text": text, "truncated": size > TEXT_MAX, "size": size,
            "markdown": ext_of(full) in ("md", "markdown"), "lang": ext_of(full)}


def _rtf_text(s):
    s = re.sub(r"\\par[d]?\b ?", "\n", s)
    s = re.sub(r"\\'[0-9a-f]{2}", "", s)
    s = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", s)
    return s.strip()


def view_csv(full):
    with _open(full) as f:
        text = _decode(f.read(20 << 20))
    delim = "\t" if ext_of(full) == "tsv" else None
    if not delim:
        try:
            delim = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
        except csv.Error:
            delim = ","
    rows, truncated = [], False
    for i, row in enumerate(csv.reader(io.StringIO(text), delimiter=delim)):
        if i >= ROWS_MAX:
            truncated = True
            break
        rows.append([c[:500] for c in row[:COLS_MAX]])
    return {"kind": "table", "sheets": [{"name": _base(full), "rows": rows, "truncated": truncated}]}


def view_xlsx(full):
    try:
        import openpyxl  # type: ignore
    except Exception:
        return {"kind": "file", "why": "Install openpyxl on that computer to preview Excel files."}
    wb = openpyxl.load_workbook(full, read_only=True, data_only=True)
    sheets = []
    try:
        for ws in wb.worksheets[:SHEETS_MAX]:
            rows, truncated = [], False
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= ROWS_MAX:
                    truncated = True
                    break
                rows.append(["" if v is None else _cell(v) for v in row[:COLS_MAX]])
            while rows and not any(rows[-1]):
                rows.pop()
            width = max((max((k + 1 for k, v in enumerate(r) if v != ""), default=0) for r in rows), default=0)
            sheets.append({"name": ws.title, "rows": [r[:width] for r in rows], "truncated": truncated})
    finally:
        wb.close()
    return {"kind": "table", "sheets": sheets}


def _cell(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if hasattr(v, "isoformat"):
        s = v.isoformat(sep=" ") if hasattr(v, "hour") else v.isoformat()
        return s[:-9] if s.endswith(" 00:00:00") else s
    return str(v)[:500]


def view_ods(full):
    ns_t = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
    with zipfile.ZipFile(_src(full)) as z:
        root = _xml(z, "content.xml")
    sheets = []
    for tbl in root.iter(ns_t + "table"):
        rows, truncated = [], False
        for tr in tbl.iter(ns_t + "table-row"):
            rep = min(int(tr.get(ns_t + "number-rows-repeated", "1")), 50)
            cells = []
            for tc in tr:
                if _local(tc.tag) not in ("table-cell", "covered-table-cell"):
                    continue
                crep = min(int(tc.get(ns_t + "number-columns-repeated", "1")), COLS_MAX)
                txt = "\n".join("".join(p.itertext()) for p in tc if _local(p.tag) == "p")
                cells.extend([txt[:500]] * crep)
                if len(cells) >= COLS_MAX:
                    break
            while cells and cells[-1] == "":
                cells.pop()
            for _ in range(rep):
                rows.append(cells[:COLS_MAX])
            if len(rows) >= ROWS_MAX:
                truncated = True
                break
        while rows and not rows[-1]:
            rows.pop()
        sheets.append({"name": tbl.get(ns_t + "name", "Sheet"), "rows": rows, "truncated": truncated})
        if len(sheets) >= SHEETS_MAX:
            break
    return {"kind": "table", "sheets": sheets}


# Word, PowerPoint and OpenDocument text/slides become a list of simple
# blocks: headings, paragraphs, list items, tables and pictures. The layout
# isn't copied; the words and pictures are.
def _docx_parts(z):
    rels = {}
    try:
        for r in _xml(z, "word/_rels/document.xml.rels"):
            if r.get("Target") and IMG_PART.search(r.get("Target")):
                rels[r.get("Id")] = "word/" + r.get("Target").lstrip("/").replace("word/", "", 1) \
                    if not r.get("Target").startswith("/") else r.get("Target").lstrip("/")
    except KeyError:
        pass
    return rels


def view_docx(full):
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    with zipfile.ZipFile(_src(full)) as z:
        root = _xml(z, "word/document.xml")
        rels = _docx_parts(z)
        names = set(z.namelist())
    parts, blocks = [], []

    def para(p):
        style = p.find(f"{W}pPr/{W}pStyle")
        sname = (style.get(W + "val") if style is not None else "") or ""
        out, pics = [], []
        for el in p.iter():
            t = _local(el.tag)
            if t == "t" and el.text:
                out.append(el.text)
            elif t == "tab":
                out.append("\t")
            elif t in ("br", "cr"):
                out.append("\n")
            elif t == "blip":
                rid = el.get(R + "embed")
                if rid in rels and rels[rid] in names:
                    pics.append(rels[rid])
        text = "".join(out).strip()
        m = re.match(r"(?i)heading\s*(\d)|title", sname)
        if text:
            if m:
                blocks.append({"t": "h", "l": int(m.group(1) or 1) if m.group(1) else 1, "x": text})
            elif p.find(f"{W}pPr/{W}numPr") is not None or "List" in sname:
                blocks.append({"t": "li", "x": text})
            else:
                blocks.append({"t": "p", "x": text})
        for pic in pics:
            parts.append(pic)
            blocks.append({"t": "img", "n": len(parts) - 1})

    body = root.find(W + "body")
    for el in list(body if body is not None else []):
        if len(blocks) >= BLOCKS_MAX:
            break
        t = _local(el.tag)
        if t == "p":
            para(el)
        elif t == "tbl":
            rows = []
            for tr in el.iter(W + "tr"):
                rows.append(["\n".join("".join(x.text or "" for x in p.iter(W + "t")) for p in tc.iter(W + "p")).strip()[:500]
                             for tc in tr.iter(W + "tc")][:COLS_MAX])
                if len(rows) >= ROWS_MAX:
                    break
            blocks.append({"t": "table", "rows": rows})
    return {"kind": "doc", "blocks": blocks, "parts": parts}


def view_pptx(full):
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    with zipfile.ZipFile(_src(full)) as z:
        names = set(z.namelist())
        slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                        key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
        parts, blocks = [], []
        for i, s in enumerate(slides, 1):
            root = _xml(z, s)
            rels = {}
            rel_name = s.replace("slides/", "slides/_rels/") + ".rels"
            if rel_name in names:
                for r in _xml(z, rel_name):
                    tgt = r.get("Target") or ""
                    if IMG_PART.search(tgt):
                        rels[r.get("Id")] = os.path.normpath(os.path.join("ppt/slides", tgt)).replace("\\", "/")
            blocks.append({"t": "h", "l": 2, "x": f"Slide {i}"})
            for p in root.iter(A + "p"):
                text = "".join(t.text or "" for t in p.iter(A + "t")).strip()
                if text:
                    blocks.append({"t": "p", "x": text})
            for blip in root.iter(A + "blip"):
                part = rels.get(blip.get(R + "embed"))
                if part in names:
                    parts.append(part)
                    blocks.append({"t": "img", "n": len(parts) - 1})
            if len(blocks) >= BLOCKS_MAX:
                break
    return {"kind": "doc", "blocks": blocks, "parts": parts}


def view_odf(full):
    TX = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    XL = "{http://www.w3.org/1999/xlink}"
    with zipfile.ZipFile(_src(full)) as z:
        root = _xml(z, "content.xml")
        names = set(z.namelist())
    parts, blocks = [], []
    slide = 0
    for el in root.iter():
        if len(blocks) >= BLOCKS_MAX:
            break
        t = _local(el.tag)
        if t == "page":  # a slide in a presentation
            slide += 1
            blocks.append({"t": "h", "l": 2, "x": f"Slide {slide}"})
        elif t == "h":
            text = "".join(el.itertext()).strip()
            if text:
                blocks.append({"t": "h", "l": min(int(el.get(TX + "outline-level", "1")), 4), "x": text})
        elif t == "p":
            text = "".join(el.itertext()).strip()
            if text:
                blocks.append({"t": "p", "x": text})
        elif t == "image":
            href = el.get(XL + "href") or ""
            if href in names and IMG_PART.search(href):
                parts.append(href)
                blocks.append({"t": "img", "n": len(parts) - 1})
    return {"kind": "doc", "blocks": blocks, "parts": parts}


def view_zip(full):
    entries, total = [], 0
    with zipfile.ZipFile(_src(full)) as z:
        infos = z.infolist()
        for i in infos[:ZIP_MAX]:
            total += i.file_size
            entries.append({"name": i.filename, "size": i.file_size, "packed": i.compress_size,
                            "dir": i.is_dir(), "date": "%04d-%02d-%02d %02d:%02d" % i.date_time[:5],
                            "locked": bool(i.flag_bits & 0x1)})
    return {"kind": "zip", "entries": entries, "count": len(infos), "truncated": len(infos) > ZIP_MAX,
            "unpacked": total}


def view(full):
    """What the viewer should draw for this file (a small dict, sent as JSON)."""
    if not isinstance(full, Mem) and not os.path.isfile(full):
        raise FileNotFoundError
    e = ext_of(full)
    try:
        if e in ("csv", "tsv"):
            return view_csv(full)
        if e in ("xlsx", "xlsm"):
            return view_xlsx(full)
        if e == "ods":
            return view_ods(full)
        if e == "docx":
            return view_docx(full)
        if e == "pptx":
            return view_pptx(full)
        if e in ("odt", "odp"):
            return view_odf(full)
        if e in ZIP_EXT:
            return view_zip(full)
        if e in TEXT_EXT:
            return view_text(full)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError, UnicodeError) as ex:
        return {"kind": "file", "why": f"This file couldn't be read for a preview ({type(ex).__name__})."}
    return {"kind": "file"}


def view_part(full, n):
    """The n-th picture inside a document (as listed by view())."""
    v = view(full)
    parts = v.get("parts") or []
    if not (0 <= n < len(parts)):
        raise FileNotFoundError
    try:
        with zipfile.ZipFile(_src(full)) as z:
            info = z.getinfo(parts[n])
            if info.file_size > PART_MAX:
                raise ValueError("Picture too big")
            data = z.read(info)
    except (KeyError, ValueError, zipfile.BadZipFile):
        raise FileNotFoundError from None
    ext = ext_of(parts[n])
    ctype = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
             "webp": "image/webp", "bmp": "image/bmp"}.get(ext, "application/octet-stream")
    return data, ctype


# ---------------------------------------------------------------- videos
