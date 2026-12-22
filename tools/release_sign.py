"""Sign a Stargate release (the remote VM updates only
from signed releases).

    python tools/release_sign.py --keygen KEY.pem        make the release key (once; keep it OFF the VM)
    python tools/release_sign.py KEY.pem stargate.zip    write stargate.zip.sig next to it

The signature is Ed25519 over a small manifest (file name, size, SHA-256,
version), so a signature can't be moved to another file. The public half
goes in deploy/vm-outbound/release-key.pub, which every installed copy carries:
the VM checks each new release against the key it already has, never
against one that came with the download.
"""
import base64
import hashlib
import json
import os
import re
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def manifest(path):
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            n += len(chunk)
    version = None
    try:
        import zipfile
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.endswith("stargate.py") and name.count("/") <= 1:
                    m = re.search(rb'^VERSION = "([^"]+)"', z.read(name), re.M)
                    version = m.group(1).decode() if m else None
                    break
    except Exception:
        pass
    return {"file": os.path.basename(path), "size": n, "sha256": h.hexdigest(), "version": version}


def canonical(m):
    return json.dumps(m, sort_keys=True, separators=(",", ":")).encode()


def keygen(path):
    if os.path.exists(path):
        sys.exit(f"{path} already exists")
    key = Ed25519PrivateKey.generate()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print("Public key (put this line in deploy/vm-outbound/release-key.pub):")
    print("stargate-release-ed25519 " + base64.b64encode(pub).decode())


def sign(key_path, path):
    with open(key_path, "rb") as f:
        key = serialization.load_pem_private_key(f.read(), None)
    if not isinstance(key, Ed25519PrivateKey):
        sys.exit("not an Ed25519 key")
    m = manifest(path)
    sig = key.sign(canonical(m))
    out = {"manifest": m, "signature": base64.b64encode(sig).decode()}
    with open(path + ".sig", "w") as f:
        json.dump(out, f, indent=1)
    print(f"Signed {m['file']} ({m['size']} bytes, version {m['version']}) -> {path}.sig")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "--keygen":
        keygen(a[1])
    elif len(a) == 2:
        sign(a[0], a[1])
    else:
        sys.exit(__doc__)
