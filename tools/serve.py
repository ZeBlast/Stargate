"""Serve the site the way GitHub Pages does, for the checks:

    py tools/serve.py [PORT]   ->  http://127.0.0.1:8099/Stargate/

Under /Stargate/ only; a folder serves its index.html; an address with no
extension falls back to the same name plus .html; byte ranges work (video)."""
import http.server
import os
import re
import sys

SITE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFIX = "/Stargate/"
HIDDEN = (".git", ".superpowers", "tools/node_modules", "tools/out")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=SITE, **kw)

    def log_message(self, *a):
        pass

    def resolve(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if not path.startswith(PREFIX) and path != PREFIX.rstrip("/"):
            return None
        rel = http.server.urllib.parse.unquote(path[len(PREFIX):]) if path.startswith(PREFIX) else ""
        if any(rel == h or rel.startswith(h + "/") for h in HIDDEN):
            return None
        full = os.path.normpath(os.path.join(SITE, rel))
        if not full.startswith(SITE):
            return None
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        elif not os.path.exists(full) and os.path.exists(full + ".html"):
            full += ".html"
        return full if os.path.isfile(full) else None

    def do_GET(self):
        full = self.resolve()
        if not full:
            self.send_error(404)
            return
        size = os.path.getsize(full)
        ctype = self.guess_type(full) if "." in os.path.basename(full) else "application/octet-stream"
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else end
            else:
                start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        with open(full, "rb") as f:
            f.seek(start)
            self.wfile.write(f.read(end - start + 1))

    def do_POST(self):
        self.send_error(405)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    print(f"serving http://127.0.0.1:{port}{PREFIX}", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
