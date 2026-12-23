"""stargate.py --send FILE_OR_FOLDER... (and File Explorer's Send to > Stargate, which runs it).

Each file goes to the running hub in one request, with its SHA-256: from a linked computer over its
link (/link/send), or on the hub PC itself with the app token in .secrets (/api/app/send). The hub
checks the fingerprint, virus-checks the file in the landing zone and puts it in
<upload folder>/From <computer>/<the folders it was in>. `sg` is the stargate module.
"""
import argparse
import http.client
import json
import os
import ssl
import sys
import urllib.parse

import stargate_storage as storage
from stargate_jobs import sha256_file


def send_plan(paths):
    """[(full path, [folders it's in], name)] for `--send`: files as they are,
    folders with everything inside them (hidden files and folders left out)."""
    out = []
    for p in paths:
        p = os.path.abspath(os.path.expanduser(p))
        if os.path.isdir(p):
            base = os.path.dirname(p.rstrip("/\\")) or p
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                rel = os.path.relpath(root, base).replace("\\", "/").split("/")
                for f in sorted(files):
                    if not f.startswith("."):
                        out.append((os.path.join(root, f), rel, f))
        elif os.path.isfile(p):
            out.append((p, [], os.path.basename(p)))
        else:
            raise SystemExit(f"Not found: {p}")
    return out


def cmd_send(sg, paths):
    """stargate.py --send FILE...: one request per file to the running hub."""
    plan = send_plan(paths)
    if not plan:
        sys.exit("Nothing to send (empty folders and hidden files are left out).")
    link = sg.load_link()
    if link:
        if link.get("remote_profile"):
            sys.exit("This is a remote computer: it can't send files to the hub this way.")
        agent = sg.LinkAgent(argparse.Namespace(cfg=sg.CFG), link)
        where, path = link.get("hub_name") or link["hub"], "/link/send"
        connect, headers = (lambda: agent.conn(timeout=600)), agent.headers
    else:
        try:
            with open(os.path.join(sg.SECRETS_DIR, "app-token"), encoding="ascii") as f:
                tok = f.read().strip()
        except OSError:
            sys.exit("Stargate isn't running on this computer. Start it, then send again.")
        port = int(os.environ.get("STARGATE_PORT") or sg.CFG.get("port", 8765))
        ctx = ssl.create_default_context(cafile=sg.CA_CERT)
        ctx.check_hostname = False  # loopback, pinned to this hub's own CA
        where, path = "this PC's upload folder", "/api/app/send"
        connect = lambda: http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=600)  # noqa: E731
        headers = lambda extra: {"Authorization": f"App {tok}", "X-Stargate": "1", "Host": f"127.0.0.1:{port}",  # noqa: E731
                                 "Origin": f"https://127.0.0.1:{port}", **extra}
    print(f"Sending {len(plan)} file{'' if len(plan) == 1 else 's'} to {where}...")
    failed = 0
    for full, rel, name in plan:
        size = os.path.getsize(full)
        try:
            if not size:
                raise OSError("it's empty")
            digest = sha256_file(full)
            c = connect()
            try:
                with open(full, "rb") as f:
                    c.request("POST", path, body=f, headers=headers({
                        "Content-Type": "application/octet-stream", "Content-Length": str(size),
                        "X-Name": urllib.parse.quote(name), "X-Path": "/".join(urllib.parse.quote(x) for x in rel),
                        "X-Sha256": digest}))
                r = c.getresponse()
                data = json.loads(r.read() or b"{}")
            finally:
                c.close()
            if r.status != 200:
                raise OSError(data.get("error") or f"the hub answered {r.status}")
            print(f"  sent  {'/'.join(rel + [name])}  ({storage.fmt(size)}) -> {data.get('folder')}")
        except (OSError, ValueError, ssl.SSLError) as e:
            failed += 1
            print(f"  NOT sent  {'/'.join(rel + [name])}: {e}")
    print("Done. The hub virus-checks each file before it goes into the folder." if not failed
          else f"{failed} of {len(plan)} weren't sent.")
    # Not zero when anything wasn't sent, so the Send to window stays open
    # (its script pauses on errorlevel 1) and the person can read why.
    return 1 if failed else 0
