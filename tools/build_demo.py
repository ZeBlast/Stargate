"""Build the website preview from a Stargate checkout.

    py tools/build_demo.py APP_CHECKOUT [--smart-from HUB_FOLDER] [--reuse]

Starts the demo hub (demo_hub.py), records it (record.js), stops it, then
copies the app's web files into demo/ with root paths made relative, adds the
preview shim, and checks that every picture a listing mentions is there and
that nothing private made it in. --reuse skips the hub and recording and uses
tools/out/rec from the last run."""
import argparse
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
DEMO = os.path.join(SITE, "demo")
OUT = os.path.join(HERE, "out")
# Hand-written preview files that live in demo/ and survive a rebuild
OWN = {"demo-key.js", "demo-shim.js", "demo-ui.js", "demo.css"}
APP_FILES = ["app.js", "style.css", "theme.js", "starmap.js", "wormmap.js", "icon.svg", "icon-tile.svg"]
APP_DIRS = ["fonts", "vendor"]
PICTURE_KINDS = ("image", "photo")  # lists say image; search and the timeline say photo
SIZE_LIMIT = 15 * 1024 * 1024

ROOTS = ["t/", "p/", "f/", "vendor/", "fonts/", "starmap.", "wormmap.", "theme.js", "style.css", "app.js",
         "icon.svg", "icon-tile.svg", "manifest.webmanifest", "ca.crt", "sw.js"]
_ROOT_RE = re.compile(r'(["\'`]|src=["\']|href=["\']|url\()/(' + "|".join(re.escape(r) for r in ROOTS) + ")")


def rewrite_paths(text, alias=None):
    """Root asset paths become relative to the demo folder; /api/ stays for the shim.
    alias maps one root to another (previews to originals when they're the same bytes)."""
    alias = alias or {}
    return _ROOT_RE.sub(lambda m: m.group(1) + "./" + alias.get(m.group(2), m.group(2)), text)


NEUTRAL_HOME = "C:\\Users\\you\\Stargate"
_GPU = re.compile(r"(AMD Radeon|NVIDIA GeForce|NVIDIA RTX|Intel\(R\) (Arc|Iris|UHD))[^\"·\\]*?(?=\s*[\"·\\]|$)")


USUAL_PLACES = {"Home", "Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"}
DISK = {"total": 1000000000000, "used": 400000000000, "free": 600000000000}


def scrub_data(v):
    """In parsed answers: the PC's real disk sizes become made-up ones, and the
    This PC list keeps only the usual folders and drives (no OneDrive and such)."""
    if isinstance(v, list):
        return [scrub_data(x) for x in v]
    if not isinstance(v, dict):
        return v
    out = {k: scrub_data(x) for k, x in v.items()}
    if all(isinstance(out.get(k), (int, float)) for k in DISK) and out["total"] > 1e9:
        out.update(DISK)
    for key in ("places", "pc_places"):
        if isinstance(out.get(key), list):
            out[key] = [p for p in out[key] if not isinstance(p, dict) or p.get("kind") != "place" or p.get("name") in USUAL_PLACES]
    return out


def pick_suggested(responses, queries, minimum=3):
    """Only the suggested searches whose recorded answer finds enough to show."""
    keep = []
    for q in queries:
        for k, rec in responses.items():
            if k.startswith("POST /api/search#") and f'"q":"{q}"' in k:
                b = rec.get("body") or {}
                n = len(((b.get("smart") or {}).get("results")) or []) + len(b.get("results") or [])
                if n >= minimum:
                    keep.append(q)
                break
    return keep


def _spellings(path, neutral):
    """The same Windows path as plain text, JSON-escaped and with forward slashes."""
    return ((path.replace("\\", "\\\\"), neutral.replace("\\", "\\\\")), (path, neutral),
            (path.replace("\\", "/"), neutral.replace("\\", "/")))


def scrub(text, home, user_dir=None):
    """The demo hub's temporary folder, the PC's user folder, home-network addresses and
    the graphics card's model never reach the site."""
    user_dir = user_dir if user_dir is not None else os.path.expanduser("~")
    pairs = list(_spellings(home, NEUTRAL_HOME))
    if user_dir and len(user_dir) > 3:
        pairs += _spellings(user_dir, "C:\\Users\\you")
    for form, neutral in pairs:
        text = text.replace(form, neutral)
    text = _IP.sub(lambda m: "192.0.2.10" if _private_ip(m.group(1)) else m.group(1), text)
    return _GPU.sub("graphics card", text)


def insert_shim(html):
    """Load the request key and shim before any app script, the preview UI right after,
    and the preview styles after the app's."""
    tags = '<script src="demo-key.js"></script><script src="demo-shim.js"></script><script src="demo-ui.js"></script>'
    i = html.index("<script")
    html = html[:i] + tags + html[i:]
    m = re.search(r'<link[^>]+style\.css[^>]*>', html)
    if m:
        html = html[:m.end()] + '<link rel="stylesheet" href="demo.css">' + html[m.end():]
    # no install-as-app manifest: its start address would point outside the preview
    return re.sub(r'<link rel="manifest"[^>]*>\s*', "", html)


def _items(v):
    if isinstance(v, list):
        for x in v:
            yield from _items(x)
    elif isinstance(v, dict):
        if isinstance(v.get("id"), str) and isinstance(v.get("kind"), str) and not v.get("dir"):
            yield v
        for x in v.values():
            yield from _items(x)


def missing_files(responses, demo_dir, alias=None):
    """Every picture or file a recorded answer lists must exist as t/, p/ and f/ files
    (thumbnail and preview only for pictures and videos)."""
    need = set()
    for rec in responses.values():
        if rec.get("type") != "json":
            continue
        for it in _items(rec.get("body")):
            need.add(f"f/{it['id']}")
            if it["kind"] in PICTURE_KINDS:  # videos get a poster the app draws itself
                need.add(f"t/{it['id']}")
                need.add(f"p/{it['id']}")
    alias = alias or {}
    need = {alias.get(n[:2], n[:2]) + n[2:] for n in need}
    return sorted(n for n in need if not os.path.exists(os.path.join(demo_dir, *n.split("/"))))


_ALLOWED_NETS = [ipaddress.ip_network(n) for n in
                 ("127.0.0.0/8", "0.0.0.0/32", "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "255.255.255.255/32")]
_PATTERNS = [
    (re.compile(r"[\w.+-]+@gmail\.com", re.I), {"alex@gmail.com"}),
    (re.compile(r"C:[\\/]+Users[\\/]+(\w+)", re.I), {"you", "public"}),
    (re.compile(r"/home/(\w+)"), {"user", "web_user"}),  # web_user: inside pdf.js
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\"(client_secret|refresh_token)\"\s*:\s*\"[^\"]{8,}"), None),
]
_IP = re.compile(r"(?<![\d.])(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?![\d.])")


def _private_ip(s):
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return False
    return (ip.is_private and not any(ip in n for n in _ALLOWED_NETS)) or ip in ipaddress.ip_network("100.64.0.0/10")


_TEXT = (".js", ".mjs", ".css", ".html", ".json", ".md", ".txt", ".svg", ".webmanifest", ".py")
_SKIP_FILES = {"build_demo.py", "test_build.py", "private-words.txt"}  # the scanner's own patterns and test cases
_SKIP_DIRS = {".git", "node_modules", "out", ".superpowers", "__pycache__"}


PRIVATE_WORDS = os.path.join(HERE, "private-words.txt")  # never committed: one word or name per line


def private_words():
    """Names and words that must never appear, kept out of the repository on purpose."""
    try:
        with open(PRIVATE_WORDS, encoding="utf-8") as f:
            return [w.strip() for w in f if w.strip() and not w.startswith("#")]
    except OSError:
        return []


def privacy_problems(root, extra=()):
    """Lines in text files under root that look like real people, places or secrets.
    extra: more exact strings to flag (the demo hub's folder, the private word list)."""
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for name in files:
            p = os.path.join(dirpath, name)
            if name in _SKIP_FILES:
                continue
            if not name.endswith(_TEXT) and "." in name:
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    lines = f.read().splitlines()
            except (UnicodeDecodeError, OSError):
                continue  # pictures and other binary files
            rel = os.path.relpath(p, root)
            for n, line in enumerate(lines, 1):
                hits = []
                for rx, allowed in _PATTERNS:
                    for m in rx.finditer(line):
                        word = m.group(m.lastindex or 0) if allowed else m.group(0)
                        if allowed is None or word.lower() not in allowed:
                            hits.append(m.group(0))
                for m in _IP.finditer(line):
                    try:
                        ip = ipaddress.ip_address(m.group(1))
                    except ValueError:
                        continue
                    if not any(ip in net for net in _ALLOWED_NETS) and ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10"):
                        hits.append(m.group(1))
                low = line.lower()
                hits += [e for e in extra if e and e.lower() in low]
                found += [f"{rel}:{n}: {h[:80]}" for h in hits]
    return found


def site_size(root):
    total, files = 0, []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not (d == "tools" and dirpath == root)]
        for n in names:
            s = os.path.getsize(os.path.join(dirpath, n))
            total += s
            files.append((s, os.path.relpath(os.path.join(dirpath, n), root)))
    return total, sorted(files, reverse=True)


def kill_tree(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()
    proc.wait(timeout=30)


def record(app, smart_from):
    info = os.path.join(OUT, "info.json")
    if os.path.exists(info):
        os.remove(info)
    cmd = [sys.executable, os.path.join(HERE, "demo_hub.py"), app, info] + (["--smart-from", smart_from] if smart_from else [])
    os.makedirs(OUT, exist_ok=True)
    log = open(os.path.join(OUT, "hub.log"), "w")
    hub = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(180):
            if os.path.exists(info) and os.path.getsize(info):
                break
            if hub.poll() is not None:
                sys.exit("the demo hub stopped; see tools/out/hub.log")
            time.sleep(1)
        else:
            sys.exit("the demo hub didn't start in time")
        rec = os.path.join(OUT, "rec")
        shutil.rmtree(rec, ignore_errors=True)
        subprocess.run(["node", os.path.join(HERE, "record.js"), info, rec], check=True)
    finally:
        kill_tree(hub)
        log.close()


def same_previews(rec):
    """True when every preview the hub gave is byte-for-byte the original."""
    pdir, fdir = os.path.join(rec, "files", "p"), os.path.join(rec, "files", "f")
    if not os.path.isdir(pdir):
        return True
    for name in os.listdir(pdir):
        with open(os.path.join(pdir, name), "rb") as a:
            fp = os.path.join(fdir, name)
            if not os.path.exists(fp):
                return False
            with open(fp, "rb") as b:
                if a.read() != b.read():
                    return False
    return True


def build(app, home):
    rec = os.path.join(OUT, "rec")
    with open(os.path.join(rec, "responses.json"), encoding="utf-8") as f:
        responses = scrub_data(json.loads(scrub(f.read(), home)))
    raw = json.dumps(responses, ensure_ascii=False, separators=(",", ":"))
    alias = {"p/": "f/"} if same_previews(rec) else {}
    os.makedirs(DEMO, exist_ok=True)
    for name in os.listdir(DEMO):
        if name not in OWN:
            p = os.path.join(DEMO, name)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    static = os.path.join(app, "static")
    for name in APP_FILES:
        with open(os.path.join(static, name), encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(DEMO, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(rewrite_paths(text, alias) if name.endswith((".js", ".css")) else text)
    for d in APP_DIRS:
        shutil.copytree(os.path.join(static, d), os.path.join(DEMO, d))
    with open(os.path.join(static, "index.html"), encoding="utf-8") as f:
        html = insert_shim(rewrite_paths(f.read(), alias))
    with open(os.path.join(DEMO, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    os.makedirs(os.path.join(DEMO, "data"))
    with open(os.path.join(DEMO, "data", "responses.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(raw)
    with open(os.path.join(rec, "suggested.json"), encoding="utf-8") as f:
        offered = pick_suggested(responses, json.load(f))
    print("suggested searches:", ", ".join(offered))
    with open(os.path.join(DEMO, "data", "suggested.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(offered, f)
    for k in ("tf" if alias else "tpf"):
        src = os.path.join(rec, "files", k)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(DEMO, k))
    return responses, alias


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("app")
    ap.add_argument("--smart-from")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    if not a.reuse:
        record(a.app, a.smart_from)
    with open(os.path.join(OUT, "info.json"), encoding="utf-8") as f:
        home = json.load(f)["home"]
    responses, alias = build(a.app, home)
    print("previews:", "same as originals, served from f/" if alias else "their own files")
    missing = missing_files(responses, DEMO, alias)
    words = private_words()
    if not words:
        print("note: tools/private-words.txt is missing or empty; names are only caught inside user-folder paths")
    problems = privacy_problems(SITE, [home, home.replace("\\", "/"), home.replace("\\", "\\\\"), os.path.basename(home), socket.gethostname()] + words)
    total, biggest = site_size(SITE)
    print(f"missing files: {len(missing)}", *missing[:20], sep="\n  ")
    print(f"privacy problems: {len(problems)}", *problems[:40], sep="\n  ")
    print(f"site size: {total / 1e6:.1f} MB")
    ok = not missing and not problems and total <= SIZE_LIMIT
    if total > SIZE_LIMIT:
        print("too big; largest files:", *[f"{s / 1e6:.2f} MB {p}" for s, p in biggest[:15]], sep="\n  ")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
