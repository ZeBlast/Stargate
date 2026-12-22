#!/bin/sh
# Set up Stargate on a VM that can only dial out: the "vm-outbound" profile. Run once, as root, on the VM, from an
# unpacked, signature-checked release:
#
#   sudo PROXY=http://127.0.0.1:1055 HUB=100.101.102.103 \
#        deploy/vm-outbound/setup-vm.sh /home/user/Published
#
# Needed:
#   PROXY   the HTTP CONNECT proxy the VM platform's Tailscale connector gives
#           you (the only way this VM reaches the tailnet). No credentials in it:
#           use the platform's no-auth tunnel port if it has one.
#   HUB     the hub's exact tailnet IPv4 address (100.x.y.z). Not a name: the
#           platform approves outbound requests per exact address, and the
#           hub's certificate names its address.
# Optional:
#   PORT=8767        the hub's channel port (remote_channel.port on the hub)
#   INBOX_GB=10      size of the Inbox: the file system's size, or with
#                    INBOX_PLAIN the quota the app keeps to
#   INBOX_IMG=/var/lib/stargate-inbox.img   where the Inbox's file system image goes
#   INBOX_PLAIN=1    no image: the Inbox is a folder (INBOX_DIR) bind-mounted
#                    noexec,nosuid,nodev, and only the app's quota limits its
#                    size. For VMs without loop devices; see README.md
#   INBOX_DIR=/var/lib/stargate-inbox.d     that folder, with INBOX_PLAIN
#   VENV=/opt/stargate-venv                 where the Python packages go
#
# What it does, and nothing else:
#  1. a system user "stargate-vm" with no shell and no home folder of its own
#  2. the published folder bind-mounted READ-ONLY at /srv/stargate/published
#  3. the Inbox and its landing zone at /srv/stargate-inbox (noexec, nosuid,
#     nodev): a fixed-size file system, so deposits can never fill the VM
#  4. ClamAV, so deposits are scanned before they land, and a check that
#     it really scans (a test file it must catch)
#  5. the app's Python packages in a venv, pinned and hash-checked
#  6. config.json for the vm-outbound profile, and the hardened service, which
#     may reach the proxy and nothing else
# It does NOT install or run a Tailscale client: the VM's own (platform)
# client is used, and installing another one is not allowed there. It opens
# no port: Stargate on this VM listens on nothing.
set -eu
SRC=${1:?usage: setup-vm.sh /path/to/folder-to-publish}
: "${PROXY:?set PROXY=http://host:port (the VM platform's CONNECT proxy)}"
: "${HUB:?set HUB=100.x.y.z (the hub's tailnet address)}"
PORT=${PORT:-8767}
INBOX_GB=${INBOX_GB:-10}
INBOX_PLAIN=${INBOX_PLAIN:-}
IMG=${INBOX_IMG:-/var/lib/stargate-inbox.img}
INBOX_DIR=${INBOX_DIR:-/var/lib/stargate-inbox.d}
VENV=${VENV:-/opt/stargate-venv}
APPDIR=$(cd "$(dirname "$0")/../.." && pwd)
USER_=stargate-vm
STATE=/var/lib/stargate-vm
PUB=/srv/stargate/published
INBOX_FS=/srv/stargate-inbox

[ "$(id -u)" = 0 ] || { echo "Run as root."; exit 1; }
[ -d "$SRC" ] || { echo "No such folder: $SRC"; exit 1; }
case "$HUB" in 100.*) ;; *) echo "HUB must be the hub's tailnet IPv4 address (100.x.y.z)."; exit 1;; esac
case "$INBOX_GB" in ''|*[!0-9]*) echo "INBOX_GB must be a whole number of GB."; exit 1;; esac
case "$VENV" in /opt/stargate|/opt/stargate/*) echo "VENV must be outside /opt/stargate (updates replace that folder)."; exit 1;; esac
PROXY_HOST=$(echo "$PROXY" | sed -E 's#^http://##; s#/$##; s#:[0-9]+$##; s#^\[##; s#\]$##')
PROXY_PORT=$(echo "$PROXY" | sed -E 's#.*:([0-9]+)/?$#\1#')

# Refresh the package lists once, before the first install.
APT_FRESH=
apt_install() {
    [ -n "$APT_FRESH" ] || { apt-get update; APT_FRESH=1; }
    DEBIAN_FRONTEND=noninteractive apt-get install -y "$@"
}

# systemd's IPAddressAllow takes addresses, not names (a name
# is ignored with a warning, which left the service with no network at all).
# Resolve the proxy now. If its address ever changes, run this setup again.
case "$PROXY_HOST" in
    *[!0-9.]*) case "$PROXY_HOST" in *:*) PROXY_IPS=$PROXY_HOST ;;   # an IPv6 address
               *) PROXY_IPS=$(getent ahosts "$PROXY_HOST" | awk '{print $1}' | sort -u | tr '\n' ' ') ;; esac ;;
    *) PROXY_IPS=$PROXY_HOST ;;                                       # an IPv4 address
esac
PROXY_IPS=$(echo $PROXY_IPS)
[ -n "$PROXY_IPS" ] || { echo "Couldn't resolve the proxy host '$PROXY_HOST' to an address."; exit 1; }

echo "1. User"
id "$USER_" >/dev/null 2>&1 || useradd --system --user-group --home-dir "$STATE" --no-create-home --shell /usr/sbin/nologin "$USER_"
install -d -m 0700 -o "$USER_" -g "$USER_" "$STATE"

echo "2. Published folder, read-only"
install -d -m 0755 /srv/stargate "$PUB"
command -v setfacl >/dev/null || apt_install acl
setfacl -R -m "u:$USER_:rX" "$SRC"
setfacl -R -d -m "u:$USER_:rX" "$SRC"
d=$(dirname "$SRC"); while [ "$d" != "/" ]; do setfacl -m "u:$USER_:x" "$d"; d=$(dirname "$d"); done
grep -q " $PUB " /etc/fstab || echo "$SRC $PUB none bind,ro,nosuid,nodev,noexec 0 0" >> /etc/fstab
mountpoint -q "$PUB" || mount "$PUB"
mount -o remount,bind,ro,nosuid,nodev,noexec "$PUB"
touch "$PUB/.stargate-rw-test" 2>/dev/null && { rm -f "$PUB/.stargate-rw-test"; echo "The published mount is writable!"; exit 1; } || true

echo "3. Inbox"
install -d -m 0700 "$INBOX_FS"
if [ -z "$INBOX_PLAIN" ] && ! grep -q " $INBOX_FS none bind" /etc/fstab; then
    # Say clearly when this VM can't have the image, instead
    # of failing halfway through.
    if ! mountpoint -q "$INBOX_FS" && ! losetup -f >/dev/null 2>&1; then
        echo "This VM has no loop devices, so the Inbox can't be a file system of its own."
        echo "Run again with INBOX_PLAIN=1 to use a folder instead (see README.md, 'Inbox without loop devices')."
        exit 1
    fi
    if [ ! -f "$IMG" ]; then
        install -d -m 0755 "$(dirname "$IMG")"
        free_gb=$(df -P -k "$(dirname "$IMG")" | awk 'NR==2 {print int($4 / 1048576)}')
        if [ "$free_gb" -le "$INBOX_GB" ]; then
            echo "Not enough space for a ${INBOX_GB} GB Inbox in $(dirname "$IMG") (${free_gb} GB free)."
            echo "Set a smaller INBOX_GB, or INBOX_IMG=/a/folder/with/room/stargate-inbox.img."
            exit 1
        fi
        fallocate -l "${INBOX_GB}G" "$IMG"     # the space is set aside now, all of it
        chmod 0600 "$IMG"
        mkfs.ext4 -q -E nodiscard -m 0 "$IMG"
    fi
    echo "   its own ${INBOX_GB} GB file system ($IMG)"
    grep -q " $INBOX_FS " /etc/fstab || echo "$IMG $INBOX_FS ext4 loop,noexec,nosuid,nodev 0 2" >> /etc/fstab
    mountpoint -q "$INBOX_FS" || mount "$INBOX_FS"
else
    # A folder bind-mounted onto itself keeps noexec, nosuid and nodev without
    # a loop device. What it loses is the hard size: the app's inbox_quota_gb
    # (below) and min_free_mb are then the only limits.
    if grep -q " $INBOX_FS ext4 loop" /etc/fstab; then
        echo "The Inbox is already set up as a file system image (/etc/fstab); not changing it to a folder."
        exit 1
    fi
    echo "   a folder ($INBOX_DIR), up to ${INBOX_GB} GB by the app's quota (no loop devices)"
    install -d -m 0700 "$INBOX_DIR"
    free_gb=$(df -P -k "$INBOX_DIR" | awk 'NR==2 {print int($4 / 1048576)}')
    if [ "$free_gb" -le "$INBOX_GB" ]; then
        echo "INBOX_GB=${INBOX_GB} is more than the ${free_gb} GB free where $INBOX_DIR is: deposits could"
        echo "fill this VM's disk. Set a smaller INBOX_GB, or INBOX_DIR=/a/folder/with/room."
        exit 1
    fi
    grep -q " $INBOX_FS " /etc/fstab || echo "$INBOX_DIR $INBOX_FS none bind,noexec,nosuid,nodev 0 0" >> /etc/fstab
    mountpoint -q "$INBOX_FS" || mount "$INBOX_FS"
    mount -o remount,bind,noexec,nosuid,nodev "$INBOX_FS"
fi
findmnt -n -o OPTIONS "$INBOX_FS" | grep -q noexec || { echo "The Inbox isn't mounted noexec!"; exit 1; }
install -d -m 0700 -o "$USER_" -g "$USER_" "$INBOX_FS/inbox" "$INBOX_FS/landing"
chown "$USER_:$USER_" "$INBOX_FS"
# Mount units for the fstab entries, which the service needs.
systemctl daemon-reload 2>/dev/null || true

echo "4. Virus scanner"
command -v clamdscan >/dev/null || apt_install clamav-daemon clamav-freshclam
systemctl enable --now clamav-freshclam 2>/dev/null || true
setfacl -m u:clamav:rx "$INBOX_FS" "$INBOX_FS/landing" 2>/dev/null || true
setfacl -d -m u:clamav:rX "$INBOX_FS/landing" 2>/dev/null || true
# An installed scanner isn't a working one. Wait for a virus
# database, then for the daemon, then make it catch a test file the way the
# app scans (clamdscan --fdpass, as the service's user, in the landing zone).
# With require_scan on, a scanner that doesn't work refuses every deposit.
n=0
until ls /var/lib/clamav/*.cvd /var/lib/clamav/*.cld >/dev/null 2>&1; do
    n=$((n + 1))
    if [ "$n" -gt 60 ]; then
        echo "ClamAV has no virus database after 10 minutes (nothing in /var/lib/clamav)."
        echo "Check /etc/clamav/freshclam.conf (proxy lines) and 'journalctl -u clamav-freshclam', run"
        echo "'freshclam' by hand until it downloads, then run this setup again."
        exit 1
    fi
    [ "$n" = 1 ] && echo "   waiting for freshclam to download the virus database..."
    sleep 10
done
systemctl enable clamav-daemon 2>/dev/null || true
systemctl restart clamav-daemon 2>/dev/null || service clamav-daemon restart 2>/dev/null || true
TEST="$INBOX_FS/landing/.stargate-scan-test"
# The standard EICAR test string, in two halves so this script isn't itself flagged.
printf '%s%s' 'X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR' '-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*' > "$TEST"
chown "$USER_:$USER_" "$TEST"
chmod 0600 "$TEST"
n=0; rc=2
while [ "$n" -lt 30 ]; do
    rc=0; runuser -u "$USER_" -- clamdscan --no-summary --fdpass "$TEST" >/dev/null 2>&1 || rc=$?
    [ "$rc" = 1 ] && break
    n=$((n + 1)); sleep 5               # clamd takes a while to load the database
done
rm -f "$TEST"
if [ "$rc" != 1 ]; then
    echo "ClamAV is installed but doesn't scan: clamdscan didn't catch the EICAR test file (exit $rc)."
    echo "Check 'systemctl status clamav-daemon' and 'journalctl -u clamav-daemon', then run this setup again."
    exit 1
fi
echo "   ClamAV is running and caught the test file."

echo "5. Python packages"
# The app's packages, each pinned to a version and checked
# against its SHA-256 in requirements.txt, in a venv outside /opt/stargate
# (so an update, which replaces /opt/stargate, keeps it).
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Stargate needs Python 3.11 or newer."; exit 1; }
python3 -c 'import ensurepip, venv' 2>/dev/null || apt_install python3-venv
[ -x "$VENV/bin/python3" ] || python3 -m venv "$VENV"
"$VENV/bin/python3" -m pip install -q --disable-pip-version-check --require-hashes -r "$APPDIR/requirements.txt"
cp "$APPDIR/requirements.txt" "$VENV/stargate-requirements.txt"
"$VENV/bin/python3" -I -c 'import cryptography' || { echo "The packages didn't install into $VENV."; exit 1; }
chown -R root:root "$VENV" && chmod -R a+rX,go-w "$VENV"

echo "6. Settings and service"
if [ ! -f "$STATE/config.json" ]; then
    cat > "$STATE/config.json" <<JSON
{
  "name": "Cloud VM",
  "mode": "linked",
  "remote_profile": "vm-outbound",
  "shares": {"Published": "$PUB", "Inbox": "$INBOX_FS/inbox"},
  "landing_dir": "$INBOX_FS/landing",
  "transfers_dir": "$STATE/transfers",
  "scanner": "clamav",
  "require_scan": true,
  "min_free_mb": 64,
  "away_mode": false, "clipboard": false, "network_drive": false,
  "remote": {
    "published": "Published",
    "inbox": "Inbox",
    "proxy": "$PROXY",
    "inbox_quota_gb": $(echo "$INBOX_GB" | awk '{print $1 * 0.95}'),
    "deposit_max_gb": 2
  }
}
JSON
    chown "$USER_:$USER_" "$STATE/config.json"
    chmod 0600 "$STATE/config.json"
fi
if [ "$APPDIR" != /opt/stargate ]; then
    rm -rf /opt/stargate.new && cp -a "$APPDIR" /opt/stargate.new
    rm -rf /opt/stargate && mv /opt/stargate.new /opt/stargate
fi
# Readable by everyone, writable by root only. A release
# unpacked with a tight umask is 0640, which the service's user can't read.
chown -R root:root /opt/stargate && chmod -R a+rX,go-w /opt/stargate
RUN="runuser -u $USER_ -- env STARGATE_HOME=$STATE $VENV/bin/python3 -I /opt/stargate/stargate.py"
if command -v systemctl >/dev/null && [ -d /run/systemd/system ]; then
    sed "s#/opt/stargate-venv#$VENV#g" "$APPDIR/deploy/vm-outbound/stargate-vm.service" > /etc/systemd/system/stargate-vm.service
    chmod 0644 /etc/systemd/system/stargate-vm.service
    install -d /etc/systemd/system/stargate-vm.service.d
    # The one address it may reach besides localhost: the CONNECT proxy, by
    # address (resolved above).
    printf '[Service]\nIPAddressAllow=%s\n' "$PROXY_IPS" > /etc/systemd/system/stargate-vm.service.d/proxy.conf
    systemctl daemon-reload
    START="systemctl enable --now stargate-vm"
else
    START="$RUN    (no systemd here: run it under your own service manager, as $USER_)"
fi
echo
echo "Done. Next:"
echo "  a) On the hub (Devices > Remote computers > Link a remote computer) make a link code, then here:"
echo "       $RUN --link FH1-..."
echo "     The first time, the VM platform asks you to approve an outbound request to $HUB:$PORT."
echo "     Approve that address and no other: Stargate never asks for any other."
echo "  b) On the hub, click Approve next to this VM (it asks for the hub's PIN)."
echo "  c) Start it:  $START"
echo "  d) Keep a copy of $STATE/config.json with your backup of $STATE/.secrets:"
echo "     a VM rebuilt with the secrets but not the settings won't start (it refuses rather than listen)."
echo "Proxy: $PROXY_HOST ($PROXY_IPS) port $PROXY_PORT. Stargate on this VM listens on nothing; it stops if it ever finds it does."
