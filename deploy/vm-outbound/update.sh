#!/bin/sh
# Update Stargate on the VM from a SIGNED release only.
#
#   sudo deploy/vm-outbound/update.sh /path/to/stargate.zip
#
# The zip and its .sig are fetched by you (there is no auto-update and no
# update channel on the internet). The signature is checked with the verify
# tool and release key of the copy ALREADY INSTALLED, so a tampered download
# can't vouch for itself. Anything wrong: nothing is changed.
set -eu
ZIP=${1:?usage: update.sh stargate.zip}
DEST=${STARGATE_INSTALL_DIR:-/opt/stargate}
VENV=${VENV:-/opt/stargate-venv}
# The venv's Python (setup-vm.sh makes it), which has the
# packages the verify tool needs.
if [ -z "${PYTHON:-}" ]; then
    if [ -x "$VENV/bin/python3" ]; then PYTHON="$VENV/bin/python3"; else PYTHON=/usr/bin/python3; fi
fi
PY=$PYTHON

[ -f "$ZIP.sig" ] || { echo "REFUSED: no signature ($ZIP.sig)"; exit 1; }
"$PY" -I "$DEST/tools/verify_release.py" "$ZIP" --key "$DEST/deploy/vm-outbound/release-key.pub"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$PY" -I - "$ZIP" "$work" <<'PYEOF'
import os, sys, zipfile
src, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(src) as z:
    for n in z.namelist():
        p = os.path.normpath(n)
        if p.startswith(("/", "..")) or os.path.isabs(p):
            sys.exit(f"REFUSED: unsafe path in release: {n}")
    z.extractall(out)
PYEOF
new="$work/stargate"
[ -f "$new/stargate.py" ] || { echo "REFUSED: no stargate/ folder in the release"; exit 1; }

# A release with different packages installs them (pinned and
# hash-checked) before anything is swapped; if that fails, nothing changes.
if [ -x "$VENV/bin/python3" ] && ! cmp -s "$new/requirements.txt" "$VENV/stargate-requirements.txt"; then
    echo "This release needs different Python packages; installing them into $VENV..."
    "$VENV/bin/python3" -m pip install -q --disable-pip-version-check --require-hashes -r "$new/requirements.txt" \
        || { echo "REFUSED: its packages didn't install; nothing changed."; exit 1; }
    cp "$new/requirements.txt" "$VENV/stargate-requirements.txt"
    chown -R root:root "$VENV" && chmod -R a+rX,go-w "$VENV"
fi

# Readable by the service's user, writable by root only (the
# release unpacks 0640 under a tight umask, which the service can't read).
chown -R root:root "$new" 2>/dev/null || true
chmod -R a+rX,go-w "$new"

# Swap in one step; keep the previous copy to roll back to.
rm -rf "$DEST.previous"
[ -d "$DEST" ] && mv "$DEST" "$DEST.previous"
mv "$new" "$DEST"
echo "Installed $(grep -m1 '^VERSION = ' "$DEST/stargate.py" | cut -d'"' -f2) in $DEST (previous copy in $DEST.previous)."
# Say so when the release's service unit differs from the installed
# one. It's not replaced here (an installed unit may have local changes);
# setup-vm.sh installs it, keeping the settings and the link.
if [ -f /etc/systemd/system/stargate-vm.service ] && ! sed "s#/opt/stargate-venv#$VENV#g" \
        "$DEST/deploy/vm-outbound/stargate-vm.service" | cmp -s - /etc/systemd/system/stargate-vm.service; then
    echo "Note: this release's service unit differs from the installed one. Compare them with"
    echo "  diff /etc/systemd/system/stargate-vm.service $DEST/deploy/vm-outbound/stargate-vm.service"
    echo "and run deploy/vm-outbound/setup-vm.sh again to install it (it keeps your settings and link)."
fi
if [ -z "${SKIP_RESTART:-}" ]; then
    systemctl restart stargate-vm 2>/dev/null || echo "Restart Stargate on the VM now (see README.md)."
fi
