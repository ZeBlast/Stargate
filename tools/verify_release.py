"""Check a Stargate release against the pinned release key.

    python -I tools/verify_release.py stargate.zip [--key PATH]

Exit 0 only if stargate.zip.sig is a valid Ed25519 signature, by the key in
deploy/vm-outbound/release-key.pub of THIS installed copy (or --key), over this
exact file (name, size and SHA-256). Anything else exits 1 and says why.
"""
import base64
import hashlib
import json
import os
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PINNED = os.path.join(HERE, "deploy", "vm-outbound", "release-key.pub")


def load_key(path):
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("stargate-release-ed25519 "):
                return Ed25519PublicKey.from_public_bytes(base64.b64decode(line.split()[1]))
    raise ValueError("no stargate-release-ed25519 line in " + path)


def verify(path, key_path=PINNED):
    """Returns the manifest if good; raises ValueError saying why if not."""
    key = load_key(key_path)
    try:
        with open(path + ".sig") as f:
            sig = json.load(f)
        m, s = sig["manifest"], base64.b64decode(sig["signature"])
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("missing or unreadable signature file")
    try:
        key.verify(s, json.dumps(m, sort_keys=True, separators=(",", ":")).encode())
    except InvalidSignature:
        raise ValueError("the signature doesn't match the release key")
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            n += len(chunk)
    if m.get("file") != os.path.basename(path):
        raise ValueError("the signature is for a different file name")
    if m.get("size") != n or m.get("sha256") != h.hexdigest():
        raise ValueError("the file isn't the one that was signed")
    return m


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    key = PINNED
    if "--key" in a:
        i = a.index("--key")
        key = a[i + 1]
        del a[i:i + 2]
    try:
        m = verify(a[0], key)
    except (ValueError, OSError) as e:
        print(f"REFUSED: {a[0]}: {e}")
        sys.exit(1)
    print(f"OK: {m['file']} version {m.get('version')} is signed by the Stargate release key")
