"""Search for Stargate: one index of every file on every device.

The hub keeps a small SQLite database (.secrets/search.db) with the name,
folder, type, size and date of every file in its own shared folders and in
the folders linked computers share. Names, folders and (optionally) the text
inside documents go into a full-text index (SQLite FTS5, trigram tokenizer),
so any part of a name matches: "4103" finds "DSC_4103.jpg".

Searches can be typed in plain words. "photos from last july on laptop" is
read as: type photo, taken in July of last year, on the computer called
"...Laptop". Every part that was understood comes back as a chip the person
can remove, so it's always clear how a search was read. The same filters can
be typed exactly: type:pdf ext:docx on:laptop in:Projects size:>100mb
after:2024-01-01 before:2024-07 sort:big is:folder -draft "exact words".

Nothing leaves the hub: the index lives on the PC, and linked computers send
their file lists (and, only if allowed, the text of their documents) over
the existing encrypted link.
"""
import calendar
import datetime
import os
import re
import sqlite3
import threading
import time
import zipfile

KIND_EXT = {
    "photo": "jpg jpeg png gif webp bmp avif heic heif tif tiff dng cr2 cr3 nef arw raf orf rw2 svg",
    "video": "mp4 mov webm m4v mkv avi wmv mts m2ts 3gp",
    "audio": "mp3 wav flac m4a aac ogg opus wma aiff",
    "pdf": "pdf",
    "doc": "doc docx odt rtf txt md pages tex",
    "sheet": "xls xlsx ods csv numbers tsv",
    "slides": "ppt pptx odp key",
    "archive": "zip 7z rar tar gz tgz bz2 xz iso dmg",
    "code": "py js ts tsx jsx html htm css json xml c cpp h hpp java cs go rs rb php sh bat ps1 sql yml yaml toml ini cfg log",
}
EXT_KIND = {e: k for k, exts in KIND_EXT.items() for e in exts.split()}
KIND_LABEL = {"photo": "Photos", "video": "Videos", "audio": "Audio", "pdf": "PDFs", "doc": "Documents",
              "sheet": "Spreadsheets", "slides": "Presentations", "archive": "Archives", "code": "Code and text",
              "folder": "Folders", "other": "Other files"}
DOCS = ("doc", "pdf", "sheet", "slides")

# Files whose text can be read for searching inside them.
TEXT_EXT = set("txt md csv tsv log json xml html htm rtf tex py js ts tsx jsx css c cpp h hpp java cs go rs rb php "
               "sh bat ps1 sql yml yaml toml ini cfg".split())
OFFICE_EXT = {"docx", "xlsx", "pptx", "odt", "ods", "odp"}
EXIF_EXT = {"jpg", "jpeg", "tif", "tiff", "heic", "heif", "webp", "png", "dng"}
MAX_TEXT_BYTES = 30 << 20
MAX_TEXT_CHARS = 200_000
# An Office file is a zip; each part we read is checked
# BEFORE it's decompressed. 5 MB of XML is far more text than any real
# document.xml / sharedStrings.xml / slide, and at most 40 MB is read in all.
MAX_PART_BYTES = 5 << 20
MAX_PARTS_TOTAL = 40 << 20
MAX_PDF_PAGES = 60

try:
    import pypdf  # type: ignore
    HAVE_PDF = True
except Exception:
    HAVE_PDF = False


def kind_for(name, is_dir=False):
    if is_dir:
        return "folder"
    return EXT_KIND.get(os.path.splitext(name)[1][1:].lower(), "other")


def extractable(name):
    ext = os.path.splitext(name)[1][1:].lower()
    return ext in TEXT_EXT or ext in OFFICE_EXT or (ext == "pdf" and HAVE_PDF) or ext in EXIF_EXT


# ================================================================ reading files

def _strip_xml(data):
    text = re.sub(rb"<(w:p|a:p|text:p|row|si)([ >/])", rb"\n<\1\2", data)  # a new line per paragraph/row
    text = re.sub(rb"<[^>]+>", b" ", text)
    text = text.decode("utf-8", "replace")
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(a, b)
    return re.sub(r"[ \t]+", " ", text)


def extract(full, pil=None):
    """{"text": words inside the file, "taken": unix time a photo was taken}.
    Only reads what's needed and gives up quietly on anything unusual."""
    out = {"text": "", "taken": None}
    name = os.path.basename(full)
    ext = os.path.splitext(name)[1][1:].lower()
    try:
        size = os.path.getsize(full)
    except OSError:
        return out
    try:
        if ext in EXIF_EXT and pil is not None:
            out["taken"], out["gps"] = photo_info(full, pil)
        elif size > MAX_TEXT_BYTES:
            pass
        elif ext in TEXT_EXT:
            with open(full, "rb") as f:
                raw = f.read(MAX_TEXT_CHARS * 2)
            if b"\0" not in raw[:4096]:
                text = raw.decode("utf-8", "replace")
                if ext in ("html", "htm", "xml"):
                    text = _strip_xml(raw)
                out["text"] = text
        elif ext in OFFICE_EXT:
            out["text"] = office_text(full)
        elif ext == "pdf" and HAVE_PDF:
            reader = pypdf.PdfReader(full)
            parts, chars = [], 0
            for i, page in enumerate(reader.pages):
                if i >= MAX_PDF_PAGES or chars >= MAX_TEXT_CHARS:  # checked before reading the next page
                    break
                t = (page.extract_text() or "")[:MAX_TEXT_CHARS - chars]
                parts.append(t)
                chars += len(t)
            out["text"] = "\n".join(parts)
    except Exception:
        pass
    out["text"] = re.sub(r"\s+", " ", out["text"])[:MAX_TEXT_CHARS].strip()
    return out


def office_text(full):
    """Words in a .docx/.xlsx/.pptx/.odt... Every limit is checked before a
    part is read: parts whose stated size is over
    MAX_PART_BYTES are skipped, reading stops once MAX_PARTS_TOTAL bytes or
    MAX_TEXT_CHARS characters are reached, and each part is read through a
    capped stream, so a part that lies about its size can't make us
    decompress more than MAX_PART_BYTES of it."""
    parts, chars, total = [], 0, 0
    with zipfile.ZipFile(full) as z:
        want = [i for i in z.infolist() if i.filename in ("word/document.xml", "content.xml")
                or re.fullmatch(r"ppt/slides/slide\d+\.xml", i.filename) or i.filename == "xl/sharedStrings.xml"]
        want.sort(key=lambda i: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", i.filename)])
        for info in want:
            if chars >= MAX_TEXT_CHARS or total >= MAX_PARTS_TOTAL:
                break
            if info.file_size > MAX_PART_BYTES:
                continue
            with z.open(info) as f:
                data = f.read(MAX_PART_BYTES + 1)
            if len(data) > MAX_PART_BYTES:
                continue  # bigger than it said: skip it
            total += len(data)
            t = _strip_xml(data)[:MAX_TEXT_CHARS - chars]
            parts.append(t)
            chars += len(t)
    return "\n".join(parts)


def photo_taken(full, pil):
    """When a photo was taken, from its EXIF date (local time on the camera)."""
    return photo_info(full, pil)[0]


def photo_info(full, pil):
    """(when a photo was taken, (lat, lon) where, or None) from its EXIF."""
    import stargate_places
    with pil.open(full) as im:
        exif = im.getexif()
        gps = stargate_places.photo_gps(exif)
        val = None
        try:
            val = exif.get_ifd(0x8769).get(36867)  # DateTimeOriginal
        except Exception:
            pass
        val = val or exif.get(306)  # DateTime
    if not val:
        return None, gps
    m = re.match(r"(\d{4}):(\d\d):(\d\d)[ T](\d\d):(\d\d):(\d\d)", str(val))
    if not m:
        return None, gps
    y, mo, d, h, mi, s = map(int, m.groups())
    if not (1980 <= y <= 2100):
        return None, gps
    return int(time.mktime((y, mo, d, h, mi, s, 0, 0, -1))), gps


# ================================================================ understanding a search

TYPE_WORDS = {
    "photo": "photo", "photos": "photo", "image": "photo", "images": "photo", "picture": "photo", "pictures": "photo",
    "pic": "photo", "pics": "photo", "screenshot": "photo", "screenshots": "photo",
    "video": "video", "videos": "video", "movie": "video", "movies": "video", "clip": "video", "clips": "video",
    "audio": "audio", "music": "audio", "song": "audio", "songs": "audio", "recording": "audio", "recordings": "audio",
    "pdf": "pdf", "pdfs": "pdf",
    "doc": DOCS, "docs": DOCS, "document": DOCS, "documents": DOCS,
    "spreadsheet": "sheet", "spreadsheets": "sheet", "sheet": "sheet", "sheets": "sheet", "excel": "sheet",
    "presentation": "slides", "presentations": "slides", "slides": "slides", "powerpoint": "slides", "deck": "slides", "decks": "slides",
    "archive": "archive", "archives": "archive", "zip": "archive", "zips": "archive",
    "code": "code",
    "folder": "folder", "folders": "folder",
}
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS.pop("may", None)  # "may" is too common a word on its own; "may 2024" still works below
UNITS = {"b": 1, "kb": 1 << 10, "k": 1 << 10, "mb": 1 << 20, "m": 1 << 20, "gb": 1 << 30, "g": 1 << 30, "tb": 1 << 40}
GLUE = {"the", "my", "all", "a", "an", "of", "files", "file", "from", "on", "in", "with", "taken", "that", "are",
        "were", "any", "show", "me", "find", "and", "made", "modified", "changed", "added", "saved", "named", "called"}
SORTS = {"relevance", "new", "old", "big", "small", "name"}


def _day(d):
    return int(time.mktime(d.timetuple()))


def _month_range(y, m):
    start = datetime.date(y, m, 1)
    end = datetime.date(y + (m == 12), m % 12 + 1, 1)
    return _day(start), _day(end)


def _parse_date(s, end=False):
    """2024, 2024-07, 2024-07-15 -> unix time (start, or end when end=True)."""
    m = re.fullmatch(r"(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?", s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), m.group(2), m.group(3)
    try:
        if d:
            day = datetime.date(y, int(mo), int(d))
            return _day(day + datetime.timedelta(days=1)) if end else _day(day)
        if mo:
            a, b = _month_range(y, int(mo))
            return b if end else a
        return _day(datetime.date(y + 1, 1, 1)) if end else _day(datetime.date(y, 1, 1))
    except ValueError:
        return None


def _size(num, unit):
    try:
        return int(float(num) * UNITS.get((unit or "mb").lower(), 1 << 20))
    except ValueError:
        return None


def _fmt_size(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:g} {u}" if u == "B" else f"{n:.0f} {u}" if n >= 10 else f"{n:.1f} {u}".replace(".0 ", " ")
        n /= 1024
    return str(n)


def parse(q, devices=(), now=None):
    """Read a search the way a person means it. devices: [(id, name)].
    Returns a dict of filters plus `chips` (what was understood, with the
    character span it came from, so the page can offer to remove it)."""
    now = now or time.time()
    today = datetime.date.fromtimestamp(now)
    out = {"terms": [], "neg": [], "kinds": set(), "devs": set(), "size_min": None, "size_max": None,
           "after": None, "before": None, "in": [], "ext": [], "sort": None, "chips": [], "year_or_text": [],
           "dir": None}
    toks = [(m.group(0), m.start(), m.end()) for m in re.finditer(r'-?"[^"]*"?|\S+', q)]
    used = [False] * len(toks)
    natural = False

    def chip(label, i, j, key):
        out["chips"].append({"label": label, "start": toks[i][1], "end": toks[j][2], "key": key})
        for k in range(i, j + 1):
            used[k] = True

    def low(i):
        return toks[i][0].lower().strip(",.;!?") if 0 <= i < len(toks) else ""

    def dev_match(word):
        word = word.lower()
        hits = set()
        hits.update(d for d, _ in devices if d.lower() == word)  # an exact device id (from the filter buttons)
        if word in ("pc", "hub", "desktop", "computer"):
            hits.update(d for d, _ in devices if d == "hub")
        for d, name in devices:
            n = (name or "").lower()
            if word and (word == n or (len(word) >= 3 and (word in n.split() or word in re.split(r"[\s'’_-]+", n) or n.startswith(word)))):
                hits.add(d)
        return hits

    def dev_label(ids):
        names = [n for d, n in devices if d in ids]
        return "On " + " or ".join(names) if names else "On that device"

    i = 0
    while i < len(toks):
        raw = toks[i][0]
        w = low(i)
        # exact filters: key:value
        m = re.fullmatch(r"(type|kind|ext|on|device|in|folder|size|after|before|date|sort|is):(.+)", w)
        if m:
            k, v = m.groups()
            if k in ("type", "kind"):
                # kind:<exact kind> (used by the filter buttons); type:<any word people use>
                ks = (v if k == "kind" and v in KIND_LABEL else None) or TYPE_WORDS.get(v) or TYPE_WORDS.get(v + "s") or (v if v in KIND_LABEL else None)
                if ks:
                    ks = set(ks) if isinstance(ks, tuple) else {ks}
                    out["kinds"] |= ks
                    chip(" or ".join(KIND_LABEL[x] for x in sorted(ks)) if ks != set(DOCS) else "Documents", i, i, "type")
            elif k == "ext":
                out["ext"].append(v.lstrip("."))
                chip("." + v.lstrip(".") + " files", i, i, "ext")
            elif k in ("on", "device"):
                hits = dev_match(v)
                if hits:
                    out["devs"] |= hits
                    chip(dev_label(hits), i, i, "dev")
            elif k in ("in", "folder"):
                out["in"].append(raw.split(":", 1)[1].strip('"'))
                chip("In “" + out["in"][-1] + "”", i, i, "in")
            elif k == "size":
                sm = re.fullmatch(r"([<>]=?)?(\d+(?:\.\d+)?)([kmgt]?b?)", v)
                if sm:
                    n = _size(sm.group(2), sm.group(3) or "mb")
                    if (sm.group(1) or ">").startswith("<"):
                        out["size_max"] = n
                        chip("Under " + _fmt_size(n), i, i, "size")
                    else:
                        out["size_min"] = n
                        chip("Over " + _fmt_size(n), i, i, "size")
            elif k in ("after", "before", "date"):
                a, b = _parse_date(v), _parse_date(v, end=True)
                if a is not None:
                    if k == "after":
                        out["after"] = b if len(v) <= 4 else a
                        chip("After " + v, i, i, "date")
                    elif k == "before":
                        out["before"] = a
                        chip("Before " + v, i, i, "date")
                    else:
                        out["after"], out["before"] = a, b
                        chip(v, i, i, "date")
            elif k == "sort" and v in SORTS:
                out["sort"] = v
                chip({"new": "Newest first", "old": "Oldest first", "big": "Largest first", "small": "Smallest first",
                      "name": "By name", "relevance": "Best match"}[v], i, i, "sort")
            elif k == "is" and v in ("folder", "dir", "file"):
                out["dir"] = v != "file"
                chip("Folders only" if out["dir"] else "Files only", i, i, "type")
            i += 1
            continue
        # plain words a person would type
        if w in TYPE_WORDS and not raw.startswith('"'):
            ks = TYPE_WORDS[w]
            ks = set(ks) if isinstance(ks, tuple) else {ks}
            out["kinds"] |= ks
            chip("Documents" if ks == set(DOCS) else KIND_LABEL[next(iter(ks))], i, i, "type")
            natural = True
            i += 1
            continue
        if w in ("on", "from") and i + 1 < len(toks):
            for span in (3, 2, 1):
                if i + span >= len(toks):
                    continue
                words = " ".join(low(i + 1 + k) for k in range(span))
                hits = dev_match(words)
                if hits:
                    out["devs"] |= hits
                    chip(dev_label(hits), i, i + span, "dev")
                    natural = True
                    break
            if used[i]:
                while i < len(toks) and used[i]:
                    i += 1
                continue
        if w in ("today", "yesterday"):
            d = today if w == "today" else today - datetime.timedelta(days=1)
            out["after"], out["before"] = _day(d), _day(d + datetime.timedelta(days=1))
            chip(w.capitalize(), i, i, "date")
            natural = True
            i += 1
            continue
        if w in ("this", "last", "past") and low(i + 1) in ("week", "month", "year"):
            unit, this = low(i + 1), w == "this"
            if unit == "week":
                start = today - datetime.timedelta(days=today.weekday())
                a = start if this else start - datetime.timedelta(days=7)
                b = today + datetime.timedelta(days=1) if this else start
            elif unit == "month":
                a = today.replace(day=1)
                if not this:
                    a = (a - datetime.timedelta(days=1)).replace(day=1)
                b = today + datetime.timedelta(days=1) if this else today.replace(day=1)
            else:
                a = datetime.date(today.year - (not this), 1, 1)
                b = today + datetime.timedelta(days=1) if this else datetime.date(today.year, 1, 1)
            out["after"], out["before"] = _day(a), _day(b)
            chip(("This " if this else "Last ") + unit, i, i + 1, "date")
            natural = True
            i += 2
            continue
        if w in ("last", "past") and re.fullmatch(r"\d+", low(i + 1)) and re.fullmatch(r"(day|week|month|year)s?", low(i + 2)):
            n, unit = int(low(i + 1)), low(i + 2).rstrip("s")
            days = n * {"day": 1, "week": 7, "month": 30, "year": 365}[unit]
            out["after"], out["before"] = int(now - days * 86400), None
            chip(f"Last {n} {unit}{'s' if n != 1 else ''}", i, i + 2, "date")
            natural = True
            i += 3
            continue
        if w in ("before", "after", "since") and i + 1 < len(toks):
            nxt = low(i + 1)
            y = _parse_date(nxt)
            mo = MONTHS.get(nxt) or (5 if nxt == "may" else None)
            if y is not None:
                if w == "before":
                    out["before"] = y
                else:
                    out["after"] = _parse_date(nxt, end=True) if w == "after" and len(nxt) == 4 else y
                chip(f"{w.capitalize()} {nxt}", i, i + 1, "date")
                natural = True
                i += 2
                continue
            if mo:
                yr = int(low(i + 2)) if re.fullmatch(r"(19|20)\d\d", low(i + 2)) else today.year
                a, b = _month_range(yr, mo)
                if w == "before":
                    out["before"] = a
                else:
                    out["after"] = b if w == "after" else a
                last = i + 2 if re.fullmatch(r"(19|20)\d\d", low(i + 2)) else i + 1
                chip(f"{w.capitalize()} {calendar.month_name[mo]}" + (f" {yr}" if last == i + 2 else ""), i, last, "date")
                natural = True
                i = last + 1
                continue
        if w in ("last", "past") and (MONTHS.get(low(i + 1)) or low(i + 1) == "may"):
            used[i] = True  # "last july" = the most recent July
            natural = True
            i += 1
            w, raw = low(i), toks[i][0]
            if w == "may":
                w = "may!"
        mo = MONTHS.get(w) or (5 if w == "may!" or (w == "may" and re.fullmatch(r"(19|20)\d\d", low(i + 1))) else None)
        if mo and not raw.startswith('"'):
            has_year = bool(re.fullmatch(r"(19|20)\d\d", low(i + 1)))
            yr = int(low(i + 1)) if has_year else (today.year if mo <= today.month else today.year - 1)
            out["after"], out["before"] = _month_range(yr, mo)
            chip(f"{calendar.month_name[mo]} {yr}", i - (i > 0 and used[i - 1] and low(i - 1) in ("last", "past")), i + has_year, "date")
            natural = True
            i += 1 + has_year
            continue
        if re.fullmatch(r"(19|20)\d\d", w):
            # A year might be a date or part of a name ("tax 2024"): match either.
            out["year_or_text"].append(int(w))
            chip(f"{w} (date or name)", i, i, "year")
            i += 1
            continue
        sm = None
        if w in ("over", "above", "bigger", "larger", "more", "under", "below", "smaller", "less") and i + 1 < len(toks):
            j = i + 1
            if low(j) == "than":
                j += 1
            sm = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmgt]?b)?", low(j))
            unit_tok = None
            if sm and not sm.group(2) and low(j + 1) in UNITS:
                unit_tok = j + 1
            if sm and (sm.group(2) or unit_tok):
                n = _size(sm.group(1), sm.group(2) or low(unit_tok))
                last = unit_tok or j
                if w in ("over", "above", "bigger", "larger", "more"):
                    out["size_min"] = n
                    chip("Over " + _fmt_size(n), i, last, "size")
                else:
                    out["size_max"] = n
                    chip("Under " + _fmt_size(n), i, last, "size")
                natural = True
                i = last + 1
                continue
        if raw.startswith('-') and len(raw) > 1:
            out["neg"].append(raw[1:].strip('"'))
            used[i] = True
            i += 1
            continue
        i += 1
    # Whatever wasn't understood is text to look for in names and contents.
    for k, (raw, _, _) in enumerate(toks):
        if used[k] or (raw.startswith("-") and len(raw) > 1):
            continue
        w = raw.strip('"')
        if not w:
            continue
        if natural and raw.lower().strip(",.;!?") in GLUE and not raw.startswith('"'):
            continue
        out["terms"].append(w)
    if out["year_or_text"] and (out["after"] or out["before"]):
        # Another date was given, so the year is just text.
        out["terms"] += [str(y) for y in out["year_or_text"]]
        out["chips"] = [c for c in out["chips"] if c["key"] != "year"]
        out["year_or_text"] = []
    return out


# ================================================================ the index

class SearchIndex:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA secure_delete=ON")  # deleted words are overwritten, not left behind
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS files (
              id INTEGER PRIMARY KEY, dev TEXT NOT NULL, share TEXT NOT NULL, path TEXT NOT NULL,
              name TEXT NOT NULL, dir INTEGER NOT NULL, ext TEXT, kind TEXT, size INTEGER, mtime INTEGER,
              taken INTEGER, extracted INTEGER DEFAULT 0, UNIQUE(dev, share, path));
            CREATE INDEX IF NOT EXISTS files_dev ON files(dev);
            CREATE INDEX IF NOT EXISTS files_kind ON files(kind);
            CREATE INDEX IF NOT EXISTS files_mtime ON files(mtime);
            CREATE INDEX IF NOT EXISTS files_size ON files(size);
            CREATE INDEX IF NOT EXISTS files_todo ON files(extracted) WHERE extracted = 0;
            CREATE TABLE IF NOT EXISTS devs (dev TEXT PRIMARY KEY, name TEXT, updated INTEGER, count INTEGER);
        """)
        # The Timeline's date (taken, else modified), stored so ordering
        # 100k+ files newest first is an index walk, not a sort.
        if "date" not in {r[1] for r in self.db.execute("PRAGMA table_info(files)")}:
            self.db.execute("ALTER TABLE files ADD COLUMN date INTEGER")
            self.db.execute("UPDATE files SET date = COALESCE(taken, mtime)")
        self.db.execute("CREATE INDEX IF NOT EXISTS files_date ON files(date, id)")
        # Where a photo was taken (only while Places is on) and its place name.
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(files)")}
        for col, typ in (("lat", "REAL"), ("lon", "REAL"), ("place", "TEXT")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE files ADD COLUMN {col} {typ}")
        self.db.execute("CREATE INDEX IF NOT EXISTS files_place ON files(place) WHERE place IS NOT NULL")
        # Text in photos and scans: 0 not read yet, 1 read and no words found,
        # 2 its words are in the body (a scanned PDF's after its own text).
        if "ocr" not in cols:
            self.db.execute("ALTER TABLE files ADD COLUMN ocr INTEGER DEFAULT 0")
        self.db.execute("CREATE INDEX IF NOT EXISTS files_ocr ON files(ocr, date) WHERE ocr = 0")
        self.fts = None
        for tok in ("trigram", "unicode61"):
            try:
                self.db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(name, path, body, tokenize='{tok}')")
                self.fts = tok
                break
            except sqlite3.OperationalError:
                continue
        self.db.commit()

    # ---------------------------------------------------------------- filling
    def sync(self, dev, name, entries):
        """entries: [(share, path, is_dir, size, mtime)] = everything on `dev` now."""
        now = int(time.time())
        with self.lock:
            have = {(s, p): (i, sz, mt) for i, s, p, sz, mt in
                    self.db.execute("SELECT id, share, path, size, mtime FROM files WHERE dev=?", (dev,))}
            seen = set()
            cur = self.db.cursor()
            for share, path, is_dir, size, mtime in entries:
                key = (share, path)
                if key in seen:
                    continue
                seen.add(key)
                fname = path.rsplit("/", 1)[-1]
                old = have.get(key)
                if old and old[1] == size and old[2] == mtime:
                    continue
                ext = "" if is_dir else os.path.splitext(fname)[1][1:].lower()
                kind = kind_for(fname, is_dir)
                todo = 0 if (not is_dir and extractable(fname)) else 1
                if old:
                    cur.execute("UPDATE files SET size=?, mtime=?, kind=?, ext=?, extracted=?, taken=NULL, date=?, lat=NULL, lon=NULL, place=NULL, ocr=0 WHERE id=?",
                                (size, mtime, kind, ext, todo, mtime, old[0]))
                    if self.fts:
                        cur.execute("UPDATE fts SET body='' WHERE rowid=?", (old[0],))
                else:
                    cur.execute("INSERT INTO files (dev, share, path, name, dir, ext, kind, size, mtime, extracted, date) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (dev, share, path, fname, int(bool(is_dir)), ext, kind,
                                                                   size, mtime, todo, mtime))
                    if self.fts:
                        folder = share + "/" + (path.rsplit("/", 1)[0] if "/" in path else "")
                        cur.execute("INSERT INTO fts (rowid, name, path, body) VALUES (?,?,?,'')",
                                    (cur.lastrowid, fname, folder))
            gone = [v[0] for k, v in have.items() if k not in seen]
            for i in range(0, len(gone), 500):
                part = gone[i:i + 500]
                q = ",".join("?" * len(part))
                cur.execute(f"DELETE FROM files WHERE id IN ({q})", part)
                if self.fts:
                    cur.execute(f"DELETE FROM fts WHERE rowid IN ({q})", part)
            cur.execute("INSERT OR REPLACE INTO devs VALUES (?,?,?,?)", (dev, name, now, len(seen)))
            self.db.commit()

    def forget(self, dev):
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT id FROM files WHERE dev=?", (dev,))]
            self.db.execute("DELETE FROM files WHERE dev=?", (dev,))
            if self.fts:
                for i in range(0, len(ids), 500):
                    part = ids[i:i + 500]
                    self.db.execute(f"DELETE FROM fts WHERE rowid IN ({','.join('?' * len(part))})", part)
            self.db.execute("DELETE FROM devs WHERE dev=?", (dev,))
            self.db.commit()

    def todo(self, devs, limit=50):
        """Files whose text or photo date hasn't been read yet."""
        if not devs:
            return []
        with self.lock:
            q = ",".join("?" * len(devs))
            return self.db.execute(f"SELECT id, dev, share, path, size, mtime FROM files WHERE extracted=0 AND dev IN ({q}) "
                                   f"ORDER BY mtime DESC LIMIT ?", (*devs, limit)).fetchall()

    # The words Text in photos found in a photo belong to that setting, not to
    # Search inside documents: they stay when content search is turned off.
    _PHOTO_WORDS = "SELECT id FROM files WHERE ocr=2 AND kind='photo'"

    def clear_text(self):
        """Forget every document's words (content search turned off). Rows
        are marked unread so the words come back if it's turned on again.
        A scanned PDF's words go too, and it's read for them again later."""
        with self.lock:
            if self.fts:
                self.db.execute(f"UPDATE fts SET body='' WHERE body != '' AND rowid NOT IN ({self._PHOTO_WORDS})")
            self.db.execute("UPDATE files SET extracted=0 WHERE kind IN ('doc','pdf','sheet','slides','code','text')")
            self.db.execute("UPDATE files SET ocr=0 WHERE ocr != 0 AND kind != 'photo'")
            self.db.commit()
            self.db.execute("VACUUM")  # so the words aren't left in free pages of search.db

    def has_text(self):
        """Are any documents' words stored (not counting words in photos)?"""
        if not self.fts:
            return False
        with self.lock:
            return self.db.execute(f"SELECT 1 FROM fts WHERE body != '' AND rowid NOT IN ({self._PHOTO_WORDS}) "
                                   "LIMIT 1").fetchone() is not None

    # ---------------------------------------------------------------- text in photos and scans
    def ocr_todo(self, devs, exts, pdf_devs=(), limit=32, skip=()):
        """Files Text in photos hasn't read yet, newest first: photos (by
        extension) on `devs`, and PDFs on `pdf_devs`, once their own details
        are read. `skip`: devices and (device, folder) pairs to leave out."""
        devs = [d for d in devs if d not in skip]
        pdf_devs = [d for d in pdf_devs if d not in skip]
        if not devs and not pdf_devs:
            return []
        where, args = [], []
        if devs:
            where.append(f"(dev IN ({','.join('?' * len(devs))}) AND ext IN ({','.join('?' * len(exts))}))")
            args += [*devs, *exts]
        if pdf_devs:
            where.append(f"(dev IN ({','.join('?' * len(pdf_devs))}) AND ext = 'pdf')")
            args += pdf_devs
        pairs = [p for p in skip if isinstance(p, tuple)]
        sql = (f"SELECT id, dev, share, path, size, mtime, ext FROM files WHERE ocr=0 AND dir=0 AND extracted=1 "
               f"AND ({' OR '.join(where)})")
        for d, sh in pairs:
            sql += " AND NOT (dev=? AND share=?)"
            args += [d, sh]
        with self.lock:
            rows = self.db.execute(sql + " ORDER BY date DESC LIMIT ?", (*args, int(limit))).fetchall()
        return [{"id": i, "dev": d, "share": sh, "path": p, "size": z, "mtime": m, "ext": e}
                for i, d, sh, p, z, m, e in rows]

    def ocr_counts(self, devs, exts, pdf_devs=()):
        """(read, all) of the files Text in photos reads."""
        where, args = [], []
        if devs:
            where.append(f"(dev IN ({','.join('?' * len(devs))}) AND ext IN ({','.join('?' * len(exts))}))")
            args += [*devs, *exts]
        if pdf_devs:
            where.append(f"(dev IN ({','.join('?' * len(pdf_devs))}) AND ext = 'pdf')")
            args += list(pdf_devs)
        if not where:
            return 0, 0
        with self.lock:
            n, done = self.db.execute(f"SELECT COUNT(*), SUM(ocr != 0) FROM files WHERE dir=0 AND ({' OR '.join(where)})",
                                      args).fetchone()
        return int(done or 0), int(n or 0)

    def set_ocr(self, fid, size, mtime, text):
        """The words found in one file (only if it hasn't changed since it
        was picked). A PDF's go after the text it has of its own."""
        text = re.sub(r"[ \t]+", " ", text or "").strip()
        with self.lock:
            cur = self.db.execute("UPDATE files SET ocr=? WHERE id=? AND size=? AND mtime=? AND ocr=0",
                                  (2 if text and self.fts else 1, fid, size, mtime))
            if cur.rowcount and text and self.fts:
                self.db.execute("UPDATE fts SET body=CASE WHEN body='' THEN ? ELSE body || char(10) || ? END WHERE rowid=?",
                                (text, text, fid))
            self.db.commit()
            return bool(cur.rowcount)

    def clear_ocr(self):
        """Text in photos turned off: every word it found goes. Scanned PDFs
        are read again for their own text (the words were stored together)."""
        with self.lock:
            if self.fts:
                self.db.execute("UPDATE fts SET body='' WHERE rowid IN (SELECT id FROM files WHERE ocr=2)")
            self.db.execute("UPDATE files SET extracted=0 WHERE ocr=2 AND kind != 'photo'")
            self.db.execute("UPDATE files SET ocr=0 WHERE ocr != 0")
            self.db.commit()
            self.db.execute("VACUUM")

    def has_ocr(self):
        with self.lock:
            return self.db.execute("SELECT 1 FROM files WHERE ocr != 0 LIMIT 1").fetchone() is not None

    def ocr_text(self, dev, share, path):
        """The words Text in photos found in one file, or None."""
        if not self.fts:
            return None
        with self.lock:
            r = self.db.execute("SELECT f.kind, fts.body FROM files f JOIN fts ON fts.rowid = f.id "
                                "WHERE f.dev=? AND f.share=? AND f.path=? AND f.ocr=2", (dev, share, path)).fetchone()
        return r[1] if r and r[0] == "photo" else None

    def set_extracted(self, fid, text, taken, gps=None, place=None):
        lat, lon = (gps[0], gps[1]) if gps else (None, None)
        with self.lock:
            # A document's own text replaces the body, so the words Text in photos
            # found in its scanned pages (if any) are read again after it.
            self.db.execute("UPDATE files SET extracted=1, taken=?, date=COALESCE(?, mtime), lat=?, lon=?, place=?, "
                            "ocr=CASE WHEN ? THEN 0 ELSE ocr END WHERE id=?",
                            (taken, taken, lat, lon, place, 1 if text else 0, fid))
            if self.fts and text:
                self.db.execute("UPDATE fts SET body=? WHERE rowid=?", (text, fid))
            self.db.commit()

    # ---------------------------------------------------------------- memories and places
    def on_this_day(self, month, day, before_year, limit=500):
        """Photos and videos taken on this day of the year in earlier years:
        {year: [rows]} (at most `limit` a year, so a busy year never pushes
        out the older ones), newest year first. Local time."""
        md = f"{int(month):02d}-{int(day):02d}"
        with self.lock:
            rows = self.db.execute(
                "SELECT id, dev, share, path, name, kind, size, mtime, taken FROM ("
                " SELECT *, ROW_NUMBER() OVER (PARTITION BY strftime('%Y', taken, 'unixepoch', 'localtime')"
                " ORDER BY taken DESC) AS n FROM files "
                " WHERE dir=0 AND kind IN ('photo', 'video') AND taken IS NOT NULL "
                " AND strftime('%m-%d', taken, 'unixepoch', 'localtime') = ? "
                " AND CAST(strftime('%Y', taken, 'unixepoch', 'localtime') AS INTEGER) < ?) "
                "WHERE n <= ? ORDER BY taken DESC", (md, int(before_year), int(limit))).fetchall()
        out = {}
        for i, dev, share, path, name, kind, size, mtime, taken in rows:
            y = int(time.strftime("%Y", time.localtime(taken)))
            out.setdefault(y, []).append({"id": i, "dev": dev, "share": share, "path": path,
                                          "parent": path.rsplit("/", 1)[0] if "/" in path else "", "name": name,
                                          "dir": False, "kind": kind, "size": size or 0, "mtime": mtime, "taken": taken})
        return dict(sorted(((y, v) for y, v in out.items()), reverse=True))

    def places(self):
        """[(place, count, newest photo row)] for every place, most photos first."""
        with self.lock:
            rows = self.db.execute(
                "SELECT place, COUNT(*) FROM files WHERE place IS NOT NULL AND dir=0 GROUP BY place ORDER BY COUNT(*) DESC, place").fetchall()
        return rows

    def place_summary(self, visible, most=300):
        """[(place, count, newest row)] for the places that have photos
        `visible(row)` lets through, most photos first: one query for all of
        them, so the Places page doesn't hold the index once per place."""
        with self.lock:
            rows = self.db.execute(
                "SELECT place, id, dev, share, path, name, kind, size, mtime, taken FROM files "
                "WHERE place IS NOT NULL AND dir=0 ORDER BY place, COALESCE(taken, mtime) DESC").fetchall()
        out = {}
        for place, i, dev, share, path, name, kind, size, mtime, taken in rows:
            e = {"id": i, "dev": dev, "share": share, "path": path, "parent": path.rsplit("/", 1)[0] if "/" in path else "",
                 "name": name, "dir": False, "kind": kind, "size": size or 0, "mtime": mtime, "taken": taken}
            if not visible(e):
                continue
            if place in out:
                out[place][1] += 1
            else:
                out[place] = [place, 1, e]
        got = sorted(out.values(), key=lambda p: (-p[1], p[0]))[:most]
        return [tuple(p) for p in got]

    def place_photos(self, place, limit=5000):
        with self.lock:
            rows = self.db.execute(
                "SELECT id, dev, share, path, name, kind, size, mtime, taken FROM files WHERE place = ? AND dir=0 "
                "ORDER BY COALESCE(taken, mtime) DESC LIMIT ?", (place, int(limit))).fetchall()
        return [{"id": i, "dev": dev, "share": share, "path": path, "parent": path.rsplit("/", 1)[0] if "/" in path else "",
                 "name": name, "dir": False, "kind": kind, "size": size or 0, "mtime": mtime, "taken": taken}
                for i, dev, share, path, name, kind, size, mtime, taken in rows]

    def clear_places(self):
        """Places turned off: every photo's position and place name go."""
        with self.lock:
            self.db.execute("UPDATE files SET lat=NULL, lon=NULL, place=NULL WHERE lat IS NOT NULL OR place IS NOT NULL")
            self.db.commit()

    def reread_photos(self):
        """Places turned on: read the photos again (only their details) for where they were taken."""
        with self.lock:
            n = self.db.execute("UPDATE files SET extracted=0 WHERE kind='photo' AND dir=0 AND extracted=1 AND lat IS NULL").rowcount
            self.db.commit()
        return n

    def status(self):
        with self.lock:
            devs = [{"dev": d, "name": n, "updated": u, "count": c} for d, n, u, c in self.db.execute("SELECT * FROM devs")]
            todo = self.db.execute("SELECT COUNT(*) FROM files WHERE extracted=0").fetchone()[0]
        return {"devices": devs, "reading": todo, "fulltext": bool(self.fts)}

    def has(self, dev):
        with self.lock:
            return bool(self.db.execute("SELECT 1 FROM devs WHERE dev=?", (dev,)).fetchone())

    def same_size(self, dev, size, limit=12):
        """(share, path) of files on `dev` of exactly this size, newest
        first: the few worth fingerprinting to see if a phone's photo is there."""
        with self.lock:
            return [(s, p) for s, p in self.db.execute(
                "SELECT share, path FROM files WHERE dev=? AND dir=0 AND size=? ORDER BY mtime DESC LIMIT ?",
                (dev, size, limit))]

    # ---------------------------------------------------------------- searching
    def _where(self, p, skip=()):
        sql, args = [], []
        terms = [t for t in p["terms"] if t]
        fts_terms = [t for t in terms if self.fts and (self.fts != "trigram" or len(t) >= 3)]
        like_terms = [t for t in terms if t not in fts_terms]
        if fts_terms:
            match = " AND ".join('"' + t.replace('"', '""') + '"' + ("" if self.fts == "trigram" else "*") for t in fts_terms)
            negs = [n for n in p["neg"] if self.fts != "trigram" or len(n) >= 3]
            if negs:
                match += "".join(' NOT "' + n.replace('"', '""') + '"' for n in negs)
            sql.append("f.id IN (SELECT rowid FROM fts WHERE fts MATCH ?)")
            args.append(match)
        else:
            for n in p["neg"]:
                sql.append("f.name NOT LIKE ? ESCAPE '\\'")
                args.append("%" + _like(n) + "%")
        for t in like_terms:
            sql.append("(f.name LIKE ? ESCAPE '\\' OR f.path LIKE ? ESCAPE '\\')")
            args += ["%" + _like(t) + "%"] * 2
        if p["kinds"] and "kind" not in skip:
            sql.append(f"f.kind IN ({','.join('?' * len(p['kinds']))})")
            args += sorted(p["kinds"])
        if p.get("dir") is not None and "kind" not in skip:
            sql.append("f.dir = ?")
            args.append(int(p["dir"]))
        if p["devs"] and "dev" not in skip:
            sql.append(f"f.dev IN ({','.join('?' * len(p['devs']))})")
            args += sorted(p["devs"])
        if p["ext"]:
            sql.append(f"f.ext IN ({','.join('?' * len(p['ext']))})")
            args += [e.lower() for e in p["ext"]]
        for folder in p["in"]:
            sql.append("(f.share LIKE ? ESCAPE '\\' OR f.path LIKE ? ESCAPE '\\')")
            args += [_like(folder) + "%", "%" + _like(folder) + "/%"]
        if p["size_min"] is not None:
            sql.append("f.size >= ?")
            args.append(p["size_min"])
        if p["size_max"] is not None:
            sql.append("f.size < ?")
            args.append(p["size_max"])
        when = "COALESCE(f.taken, f.mtime)"
        if p["after"] is not None:
            sql.append(f"{when} >= ?")
            args.append(p["after"])
        if p["before"] is not None:
            sql.append(f"{when} < ?")
            args.append(p["before"])
        for y in p["year_or_text"]:
            a, b = _parse_date(str(y)), _parse_date(str(y), end=True)
            sql.append(f"(({when} >= ? AND {when} < ?) OR f.name LIKE ?)")
            args += [a, b, f"%{y}%"]
        return (" AND ".join(sql) or "1"), args

    def search(self, p, sort=None, limit=200, offset=0):
        sort = sort or p.get("sort") or ("relevance" if p["terms"] else "new")
        where, args = self._where(p)
        has_fts = self.fts and any(self.fts != "trigram" or len(t) >= 3 for t in p["terms"])
        order = {
            "new": "COALESCE(f.taken, f.mtime) DESC",
            "old": "COALESCE(f.taken, f.mtime) ASC",
            "big": "f.size DESC",
            "small": "f.size ASC",
            "name": "f.name COLLATE NOCASE ASC",
        }.get(sort)
        with self.lock:
            total = self.db.execute(f"SELECT COUNT(*) FROM files f WHERE {where}", args).fetchone()[0]
            if has_fts:
                # Best match: names count far more than folders, folders more than contents.
                rank_sql = ("SELECT f.id, f.dev, f.share, f.path, f.name, f.dir, f.kind, f.size, f.mtime, f.taken, "
                            "CASE WHEN instr(lower(fts.body), ?) > 0 THEN substr(fts.body, max(instr(lower(fts.body), ?) - 70, 1), 190) "
                            "ELSE '' END || CASE WHEN instr(lower(fts.body), ?) > 71 THEN char(57346) ELSE '' END, "
                            "bm25(fts, 12.0, 4.0, 1.0) AS r "
                            f"FROM fts JOIN files f ON f.id = fts.rowid WHERE fts MATCH ? AND {where} "
                            f"ORDER BY {order or 'f.dir DESC, r, f.mtime DESC'} LIMIT ? OFFSET ?")
                key = max(p["terms"], key=len).lower()
                rows = self.db.execute(rank_sql, [key, key, key, args[0]] + args + [limit, offset]).fetchall()
            else:
                rows = self.db.execute(
                    "SELECT f.id, f.dev, f.share, f.path, f.name, f.dir, f.kind, f.size, f.mtime, f.taken, '', 0 "
                    f"FROM files f WHERE {where} ORDER BY {order or 'f.dir DESC, f.mtime DESC'} LIMIT ? OFFSET ?",
                    args + [limit, offset]).fetchall()
            facets = {}
            for col, skip in (("kind", ("kind",)), ("dev", ("dev",))):
                w2, a2 = self._where(p, skip=skip)
                facets[col] = dict(self.db.execute(f"SELECT f.{col}, COUNT(*) FROM files f WHERE {w2} GROUP BY f.{col}", a2).fetchall())
        results = []
        for fid, dev, share, path, name, is_dir, kind, size, mtime, taken, snip, _ in rows:
            folder = path.rsplit("/", 1)[0] if "/" in path else ""
            r = {"dev": dev, "share": share, "parent": folder, "name": name, "dir": bool(is_dir), "kind": kind,
                 "size": size or 0, "mtime": mtime, "taken": taken}
            low = name.lower()
            # Only show a bit of the text when the match was inside the file, not in its name.
            if snip and not all(t.lower() in low for t in p["terms"]):
                r["snippet"] = _mark(snip, p["terms"])
            results.append(r)
        return {"results": results, "total": total, "facets": facets, "sort": sort}

    def photo_candidates(self, p):
        """The photos smart search may score for this query: every
        filter in it applies (type, computer, folder, size, dates), but not its
        words, which are what the model looks for. A bare year counts as a date."""
        q = {**p, "terms": [], "neg": [], "year_or_text": []}
        where, args = self._where(q)
        when = "COALESCE(taken, mtime)"
        for y in p["year_or_text"]:
            where += f" AND {when} >= ? AND {when} < ?"
            args += [_parse_date(str(y)), _parse_date(str(y), end=True)]
        if p.get("within"):  # a folder's filter: that folder and the ones in it
            dev, share, path = p["within"]
            where += " AND f.dev = ? AND f.share = ?"
            args += [dev, share]
            if path:
                where += " AND f.path LIKE ? ESCAPE '\\'"
                args.append(_like(path) + "/%")
        with self.lock:
            rows = self.db.execute(
                "SELECT f.id, f.dev, f.share, f.path, f.name, f.size, f.mtime, f.taken FROM files f "
                f"WHERE f.kind = 'photo' AND f.dir = 0 AND {where}", args).fetchall()
        return [{"id": i, "dev": dev, "share": share, "path": path, "parent": path.rsplit("/", 1)[0] if "/" in path else "",
                 "name": name, "dir": False, "kind": "photo", "size": size or 0, "mtime": mtime, "taken": taken}
                for i, dev, share, path, name, size, mtime, taken in rows]

    # ---------------------------------------------------------------- timeline
    # The Timeline's chips, as index kinds. "other" is everything not in the
    # first two; None means no filter.
    timeline_kinds = {"media": {"photo", "video"}, "docs": set(DOCS), "other": {"other"}}

    def _timeline_where(self, kinds, devs):
        sql, args = ["dir = 0"], []
        if kinds == self.timeline_kinds["other"]:
            shown = sorted(self.timeline_kinds["media"] | self.timeline_kinds["docs"])
            sql.append(f"kind NOT IN ({','.join('?' * len(shown))})")
            args += shown
        elif kinds:
            sql.append(f"kind IN ({','.join('?' * len(kinds))})")
            args += sorted(kinds)
        if devs:
            sql.append(f"dev IN ({','.join('?' * len(devs))})")
            args += sorted(devs)
        return " AND ".join(sql), args

    def timeline_visible(self, kinds, devs, keep, chunk=5000):
        """Every timeline row `keep(row)` accepts, newest first: paged through
        to the end, so rows a device may not see never crowd out the ones it may."""
        out, before = [], None
        while True:
            rows = self.timeline(kinds, devs, before, chunk)
            out += [e for e in rows if keep(e)]
            if len(rows) < chunk:
                return out
            before = (rows[-1]["date"], rows[-1]["id"])

    def timeline(self, kinds, devs, before, limit):
        """Files newest first by (date, id). `before` = (date, id) of the last
        row already seen (exclusive), so pages don't shift as files arrive."""
        where, args = self._timeline_where(kinds, devs)
        if before:
            where += " AND (date, id) < (?, ?)"
            args += [int(before[0]), int(before[1])]
        with self.lock:
            rows = self.db.execute(
                "SELECT id, dev, share, path, name, kind, size, mtime, taken, date FROM files "
                f"WHERE {where} ORDER BY date DESC, id DESC LIMIT ?", args + [int(limit)]).fetchall()
        return [{"id": i, "dev": dev, "share": share, "path": path,
                 "parent": path.rsplit("/", 1)[0] if "/" in path else "", "name": name, "kind": kind,
                 "size": size or 0, "mtime": mtime, "taken": taken, "date": date}
                for i, dev, share, path, name, kind, size, mtime, taken, date in rows]

    def timeline_days(self, kinds, devs):
        """[("YYYY-MM-DD", count)], newest day first, in this computer's local time."""
        where, args = self._timeline_where(kinds, devs)
        with self.lock:
            rows = self.db.execute(
                f"SELECT date(date, 'unixepoch', 'localtime') AS d, COUNT(*) FROM files WHERE {where} "
                "GROUP BY d ORDER BY d DESC", args).fetchall()
        return [(d, n) for d, n in rows if d]

    # ---------------------------------------------------------------- storage
    def usage(self, dev, largest=12):
        """Space on one device by shared folder and by kind of file, the
        biggest files there, and how much the likely copies take."""
        with self.lock:
            shares = {s: {"size": sz or 0, "files": n} for s, sz, n in self.db.execute(
                "SELECT share, SUM(size), COUNT(*) FROM files WHERE dev=? AND dir=0 GROUP BY share", (dev,))}
            kinds = {k: {"size": sz or 0, "files": n} for k, sz, n in self.db.execute(
                "SELECT kind, SUM(size), COUNT(*) FROM files WHERE dev=? AND dir=0 GROUP BY kind", (dev,))}
            big = self.db.execute("SELECT share, path, name, kind, size, mtime, taken FROM files WHERE dev=? AND dir=0 "
                                  "ORDER BY size DESC LIMIT ?", (dev, largest)).fetchall()
            wasted = self.db.execute(
                "SELECT COALESCE(SUM(f.size), 0) FROM files f JOIN (SELECT lower(name) AS ln, size, MIN(id) AS keep FROM files "
                "WHERE dir=0 AND size >= 10240 GROUP BY lower(name), size HAVING COUNT(*) > 1) g "
                "ON lower(f.name) = g.ln AND f.size = g.size AND f.id != g.keep WHERE f.dev=? AND f.dir=0", (dev,)).fetchone()[0]
            row = self.db.execute("SELECT updated FROM devs WHERE dev=?", (dev,)).fetchone()
        return {"shares": shares, "kinds": kinds, "largest": [self._row(r) for r in big], "dup_bytes": wasted,
                "indexed": row[0] if row else None}

    def folder_usage(self, dev, share, path, largest=15):
        """The folders inside share/path with their sizes, and its biggest files."""
        path = path.strip("/")
        pre = (path + "/") if path else ""
        like = _like(pre) + "%"
        kids, loose, loose_n = {}, 0, 0
        with self.lock:
            for p, sz in self.db.execute("SELECT path, size FROM files WHERE dev=? AND share=? AND dir=0 AND path LIKE ? ESCAPE '\\'",
                                         (dev, share, like)):
                rest = p[len(pre):]
                if "/" in rest:
                    k = kids.setdefault(rest.split("/", 1)[0], [0, 0])
                    k[0] += sz or 0
                    k[1] += 1
                else:
                    loose += sz or 0
                    loose_n += 1
            for p in self.db.execute("SELECT path FROM files WHERE dev=? AND share=? AND dir=1 AND path LIKE ? ESCAPE '\\'",
                                     (dev, share, like)):
                rest = p[0][len(pre):]
                if rest and "/" not in rest:
                    kids.setdefault(rest, [0, 0])
            big = self.db.execute("SELECT share, path, name, kind, size, mtime, taken FROM files WHERE dev=? AND share=? AND dir=0 "
                                  "AND path LIKE ? ESCAPE '\\' ORDER BY size DESC LIMIT ?", (dev, share, like, largest)).fetchall()
        folders = sorted(({"name": k, "path": pre + k, "size": v[0], "files": v[1]} for k, v in kids.items()),
                         key=lambda x: -x["size"])
        return {"folders": folders, "loose": {"size": loose, "files": loose_n}, "largest": [self._row(r) for r in big]}

    @staticmethod
    def _row(r):
        s, p, nm, k, sz, mt, tk = r
        return {"share": s, "parent": p.rsplit("/", 1)[0] if "/" in p else "", "name": nm, "kind": k, "size": sz,
                "mtime": mt, "taken": tk, "dir": False}

    def duplicates(self, devs_names, limit=60, min_size=10 << 10):
        """Files with the same name and size in more than one place (likely copies)."""
        with self.lock:
            groups = self.db.execute(
                "SELECT lower(name), size, COUNT(*) AS n FROM files WHERE dir=0 AND size >= ? "
                "GROUP BY lower(name), size HAVING n > 1 ORDER BY size * (n - 1) DESC LIMIT ?", (min_size, limit)).fetchall()
            out = []
            for lname, size, n in groups:
                rows = self.db.execute("SELECT dev, share, path, name, kind, size, mtime, taken FROM files "
                                       "WHERE dir=0 AND lower(name)=? AND size=? LIMIT 20", (lname, size)).fetchall()
                out.append({"size": size, "count": n, "wasted": size * (n - 1), "files": [
                    {"dev": d, "device": devs_names.get(d, "Computer"), "share": s, "parent": p.rsplit("/", 1)[0] if "/" in p else "",
                     "name": nm, "kind": k, "size": sz, "mtime": mt, "taken": tk, "dir": False}
                    for d, s, p, nm, k, sz, mt, tk in rows]})
        return out


def _mark(snip, terms):
    """Cut the text at word edges and wrap each searched word in U+E000...U+E001."""
    cut_start = snip.endswith("\ue002")
    snip = snip.rstrip("\ue002")
    cut_end = len(snip) >= 190
    snip = snip.strip()
    if cut_start and " " in snip[:20]:
        snip = "\u2026" + snip[snip.index(" ") + 1:]
    if cut_end and " " in snip[-20:]:
        snip = snip[:snip.rindex(" ")] + "\u2026"
    pat = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True) if t), re.I)
    return pat.sub(lambda m: "\ue000" + m.group(0) + "\ue001", snip)


def _like(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
