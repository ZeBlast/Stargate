"""Build, sign and check a Stargate release.

    python tools/make_release.py KEY.pem [--ref REF] [--out DIR]

Makes DIR/stargate.zip (default DIR: ./release) from the git commit REF
(default HEAD), never from the working folder, so nothing untracked or
half-edited gets in; everything sits under one stargate/ folder. Then signs
it with KEY.pem (tools/release_sign.py) and checks the signature against the
release key every installed copy carries (deploy/vm-outbound/release-key.pub),
so a release signed with any other key is never handed out.

The file is always called stargate.zip: a GitHub release's
https://github.com/<owner>/<repo>/releases/latest/download/stargate.zip then
always points at the newest one, and the updater fetches the .sig beside it.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import release_sign  # noqa: E402
import verify_release  # noqa: E402

NAME = "stargate.zip"


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout


def version_at(repo, ref):
    """VERSION in stargate.py at that commit."""
    text = _git(repo, "show", f"{ref}:stargate.py").decode("utf-8")
    m = re.search(r'^VERSION = "([^"]+)"', text, re.M)
    if not m:
        raise ValueError("no VERSION line in stargate.py")
    return m.group(1)


def build_zip(repo, ref, out):
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, NAME)
    for p in (path, path + ".sig"):
        if os.path.exists(p):
            os.remove(p)
    _git(repo, "archive", "--format=zip", "--prefix=stargate/", "-o", os.path.abspath(path), ref)
    return path


def make(repo, ref, key, out, pub=verify_release.PINNED):
    """Returns the signed manifest; raises ValueError if the signature
    doesn't check out against `pub` (the zip and .sig are then removed)."""
    path = build_zip(repo, ref, out)
    release_sign.sign(key, path)
    try:
        m = verify_release.verify(path, pub)
    except ValueError:
        for p in (path, path + ".sig"):
            if os.path.exists(p):
                os.remove(p)
        raise
    if m.get("version") != version_at(repo, ref):
        raise ValueError("the zip's version isn't the commit's")
    return m


def main(argv):
    if not argv or argv[0].startswith("-"):
        sys.exit(__doc__)
    key, ref, out = argv[0], "HEAD", os.path.join(os.getcwd(), "release")
    rest = argv[1:]
    while rest:
        flag = rest.pop(0)
        if flag == "--ref" and rest:
            ref = rest.pop(0)
        elif flag == "--out" and rest:
            out = rest.pop(0)
        else:
            sys.exit(__doc__)
    repo = os.path.dirname(HERE)
    try:
        m = make(repo, ref, key, out)
    except ValueError as e:
        sys.exit(f"Not released: {e}")
    print(f"Release {m['version']}: {os.path.join(out, NAME)} ({m['size']:,} bytes, sha256 {m['sha256']})")


if __name__ == "__main__":
    main(sys.argv[1:])
