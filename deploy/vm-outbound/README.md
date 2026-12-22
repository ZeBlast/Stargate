# Stargate on a cloud VM: a remote computer that dials out

Some cloud VMs **can't accept a connection at all**: the platform's built-in Tailscale client joins the
tailnet as a client only, reaches it only through an HTTP CONNECT proxy, and
the platform doesn't allow another client or `tailscale serve`/`funnel`. So
the connection runs the other way round from a server:

- **the VM dials out** to the hub (your PC) and keeps a few TLS connections
  open to it (the *channel*). The hub sends its requests (list a folder, read
  a file, a thumbnail, put a file in the Inbox) down those connections and
  the VM answers them. Data goes both ways over connections the VM opened.
- On the hub, the VM is a **linked computer** in Devices, like a laptop at
  home, shown as **Remote (outbound channel)** and usable only while its
  channel is open.
- The VM shares exactly two folders: **Published, read-only**, and an
  **Inbox that takes files and never shows them** (no list, read, rename,
  delete or overwrite, not even of files just sent; a name already there
  with different content gets " (2)" on the VM, and the very same file sent
  again is kept once).
- Stargate on the VM **listens on nothing**. It checks that at start and
  every minute, and stops (exit status 3) if a listening socket ever appears.

This is the `vm-outbound` profile (`"remote_profile": "vm-outbound"` in the
VM's config.json). A laptop on the home network keeps working as before:
it also dials out to the hub, on the home-network listener.

| Connection | Who connects to whom | Where |
|---|---|---|
| Phone or browser at home | device → hub | the hub's home-network listener (port 8765) |
| Linked laptop at home | laptop → hub (long polls), hub's requests go back down them | home-network listener |
| The cloud VM (vm-outbound) | VM → hub, through the VM's CONNECT proxy and the tailnet | the hub's **channel** listener: its tailnet address only, port 8767 |

## The pieces

| Where | What | File |
|---|---|---|
| Tailscale's admin console (hosted by Tailscale Inc.) | The tailnet's coordinator: device list and the access policy | `acl-policy.hujson` |
| Your PC (the hub) | Tailscale's client, signed in to the tailnet, tagged `tag:stargate-hub`; Stargate with `"remote_channel"` turned on | config.json (below) |
| The cloud VM | The platform's own Tailscale connector (not installed by us), ClamAV, Stargate as its own user | `setup-vm.sh`, `stargate-vm.service`, `update.sh` |

**What Tailscale Inc. sees.** It coordinates the tailnet, so it sees device
metadata: device names, tailnet and public IP addresses, operating systems,
and **when each device is online and connects**. With the channel that now
includes that the VM holds a connection to the hub most of the time
(presence and timing, a heartbeat every 20 seconds inside the tunnel, which
Tailscale can't read but can see as traffic). It never sees file names or
contents: WireGuard traffic is end-to-end encrypted, also through its relays,
and inside it Stargate's own TLS (with device certificates) runs end to end
between the VM and the hub. The VM platform's proxy sees that the VM
connects to the hub's tailnet address, and how much data flows, not what.

## Locks, all required

1. **The tailnet policy** (`acl-policy.hujson`, deny by default): the VM
   (`tag:stargate-vm`) may open TCP to exactly one destination, the hub
   (`tag:stargate-hub`) on port 8767. The hub is in no rule's source; owner
   devices need no route to the VM and get none; nothing may connect to the VM.
2. **The VM platform's approval**: the first request from the VM to each
   exact tailnet address needs the VM owner's approval. Approve **only the
   hub's address** (`100.x.y.z`, port 8767). Stargate is configured with that
   exact address (never a name) and never asks for any other.
3. **The channel listener on the hub**: bound to the hub's tailnet address
   only (never 0.0.0.0, never the home network, no router forwarding). Before
   TLS it drops anything that isn't from a tailnet node the hub's own
   Tailscale client knows, and everything while that client says the tailnet
   is down. It speaks the link protocol and nothing else (no web app, no API).
4. **Certificates both ways**: the hub requires the VM's own certificate
   (issued at pairing, refused the moment it's revoked); the VM pins the
   hub's certificate authority from pairing and talks to no other server at
   that address. A tailnet node without a certificate gets nothing but the
   hub's public CA certificate, and only while a link code is open.
5. **The hub's home-network listener never answers over the tailnet**
   (unless `allow_vpn` is on, which it isn't by default).
6. **On the VM**: the published folder is a read-only bind mount; the Inbox
   and its landing zone are their own fixed-size file system (noexec; on a
   VM without loop devices, a noexec folder limited by the app's quota, see
   below); the
   service runs as `stargate-vm` and may reach the proxy and localhost only
   (systemd `IPAddressDeny=any`), so even a bug can't reach anything else.

## Set up

**1. Tailscale admin console** (once, the tailnet owner's account):

1. **Access controls**: add `acl-policy.hujson` (if the tailnet has nothing
   else, replace the policy with it; Tailscale's default policy lets every
   device reach every other).
2. **Settings > Device management > Key expiry: 90 days.**
3. Tag the hub PC `tag:stargate-hub` (Machines > the PC > Edit ACL tags), and
   *Enable key expiry* on it (tagged devices don't expire by default).
4. Keep **Send Files (Taildrop) off** for the tailnet, and don't make the hub
   PC an exit node, subnet router or app connector (see "Tailscale's own
   PeerAPI" below).
5. For the VM: generate an auth key (Settings > Keys): not reusable,
   **ephemeral**, pre-approved, tag `tag:stargate-vm`, expiring in a day.
   Ephemeral means the VM's node is removed from the tailnet by itself once
   it's disconnected, which is what "Remove remote access" checks for.
   If the VM platform joins another way (for example a sign-in), tag the VM
   afterwards (Machines > the VM > Edit ACL tags) and enable its key expiry.

**2. The hub PC**, Tailscale running and signed in. In config.json:

```json
"remote_channel": {
  "enabled": true,
  "address": "100.x.y.z",
  "port": 8767
}
```

`address` is the PC's own tailnet address (`tailscale ip -4`). Restart
Stargate. It waits (with backoff) until that address exists, then listens on
it and nothing else; Devices > Remote computers shows "listening". It won't
start at all if the address isn't a tailnet address.

**3. The VM** (as root), with a release checked by `tools/verify_release.py`:

1. Join the tailnet with the platform's Tailscale connector (approve the
   join), using the auth key from step 1.5.
2. Run, with the proxy address the connector documents and the hub's address:
   ```sh
   sudo PROXY=http://127.0.0.1:1055 HUB=100.x.y.z deploy/vm-outbound/setup-vm.sh /home/user/Published
   ```
   The proxy must be a plain `http://host:port` with no user name or
   password (Stargate refuses a credentialed proxy URL). If the platform
   offers a no-auth tunnel port, use that one. The script resolves the
   proxy's name to its addresses for the service's firewall (systemd takes
   addresses only); **if the proxy's address changes, run the script again**.

   The script refreshes the package lists, installs ClamAV and checks that
   it really scans (a virus database is there, the daemon runs, and it
   catches the EICAR test file). It also puts the app's Python packages,
   pinned and hash-checked from `requirements.txt`, in a venv at
   `/opt/stargate-venv`, which updates keep. It stops with a message if any
   of that fails. Running it again is safe: it keeps the settings and the link.
3. On the hub, Devices > Remote computers > **Link a remote computer** (PIN).
   Copy the command it shows and run it on the VM as the script says:
   `runuser -u stargate-vm -- env STARGATE_HOME=/var/lib/stargate-vm /opt/stargate-venv/bin/python3 -I /opt/stargate/stargate.py --link FH1-...`.
   The VM platform asks to approve an outbound request to the hub's address:
   approve that one.
4. On the hub, click **Approve** next to the VM (PIN). Until then the hub
   asks it for nothing and shows "waiting for your approval".
5. Start it: `systemctl enable --now stargate-vm` (or the command the
   script printed, without systemd). The service starts only once the
   Published and Inbox mounts (from `/etc/fstab`) are there.
6. **Back up** `/var/lib/stargate-vm/config.json` together with
   `/var/lib/stargate-vm/.secrets`, somewhere that survives the VM being
   rebuilt. With both, a rebuilt VM reconnects without a new link code.
   With the secrets but not config.json, Stargate refuses to start (it
   won't come up as a listening hub) until config.json is back.

### Inbox without loop devices

The Inbox is normally a file system image of its own (`INBOX_IMG`, default
`/var/lib/stargate-inbox.img`, `INBOX_GB` in size), so deposits can never
fill the VM. Some VMs have no loop devices at all, and the script then stops
and says so. On those, run it with `INBOX_PLAIN=1` (and an `INBOX_GB` that
fits the disk): the Inbox is then a folder (`INBOX_DIR`, default
`/var/lib/stargate-inbox.d`) bind-mounted on `/srv/stargate-inbox` with
`noexec,nosuid,nodev`, as the image was. What it loses is the hard size
limit: only the app's quota (95 % of `INBOX_GB`, checked before a byte of a
deposit is fetched) and `min_free_mb` keep it from filling the disk.
Deposits are still scanned before delivery, and nothing on the VM ever runs
what's in the Inbox.

## Tailscale's own PeerAPI (one port no policy can close)

Every Tailscale client, including the one on the hub PC, runs a small HTTP
service of its own on its tailnet address (PeerAPI, used by Taildrop and a
few other features), and Tailscale lets connections to it through every
node's packet filter by design: it checks each request itself. So the VM can
reach that one port on the hub whatever the access policy says, and the hub
can reach the VM's, if the VM's connector runs one. In the pilot (real
Tailscale 1.90.9 clients), every request the VM tried there was refused by
Tailscale (403: no files, DNS or debug pages). It stays that way as long as:
the policy has no `grants` (it has none; the test fails if one is added),
Send Files is off, and the PC isn't an exit node, subnet router or app
connector. Stargate itself opens no port on the VM.

## First run on the real VM (pilot checklist)

From the hub PC, once the VM is linked and approved:

1. Port scan the VM's tailnet address (`nmap -Pn -p- 100.a.b.c`, or any
   scanner): expect nothing open. If one port answers, check whether it's
   the platform connector's PeerAPI (`tailscale status --json`, the VM's
   `PeerAPIURL`); anything else is a failure. Stargate itself holds no
   listening socket (`ss -ltnup` on the VM shows none for `stargate-vm`).
2. Browse Published; try to send a file into Published (refused).
3. Send the same file into the Inbox twice: both say delivered, and the VM
   keeps one copy (same name and content). Then send a *different* file with
   the same name: it arrives as "name (2)". The Inbox can't be listed.
4. Send the EICAR test file: quarantined on the VM.

Each deposit leaves one line in the VM's journal (`journalctl -u
stargate-vm`): delivered, already there, quarantined, refused or failed, with
its size and the start of its SHA-256, never its name. The VM's activity log,
`/var/lib/stargate-vm/.secrets/activity.jsonl`, has the same events.
5. Stop the VM's connector mid-transfer: the VM shows offline, the transfer
   says interrupted, and once the connector is back the VM comes back by
   itself within 5 minutes.
6. Remove remote access: both halves confirmed (or the tailnet half shown
   pending until the VM is disconnected).

## Using it

On the hub, the VM shows up like a linked computer: open **Published** to
browse and view, open **Inbox** to send files ("Choose files to send"). The
hub virus-checks what you send in its own landing zone first; then the VM
fetches it, checks its SHA-256, scans it with ClamAV and only then puts it
in the Inbox. You see one word back: delivered, quarantined, interrupted or
failed. Never the name it got on the VM.

- **Quarantined**: the VM's scanner flagged it or couldn't scan it. It stays
  in `/srv/stargate-inbox/landing/quarantine` on the VM, never opened, never
  delivered by itself.
- **Interrupted**: the channel dropped before the VM confirmed it. It is
  **not** sent again by itself. Send it again once the VM is back; if a copy
  did arrive after all, the VM keeps just that one (same name and content;
  nothing is ever replaced).
- Files up to 2 GB each, 95 % of the Inbox's size in all (both checked
  before a byte moves). Copies only: a file can't be *moved* into the Inbox,
  and folders can't be sent.

## The channel (how it behaves)

- The VM keeps 3 connections for requests plus 1 for presence. The presence
  connection's poll is answered every **20 s** (the heartbeat) and never
  carries a request, so a big transfer can't hold up "it's still there".
  Each request is answered on its own connection, so one large read or
  deposit can't starve the others; TCP's own flow control is the
  backpressure, and file data moves in 256 KB pieces. Request bodies are
  capped (64 KB for a poll or a reply's header, 16 MB for any reply that
  isn't a file stream).
- The hub treats the VM as gone after **45 s** without a heartbeat (two
  heartbeats and a margin); the VM gives up on a silent connection after
  **40 s**.
- Reconnects back off **5 s, 10 s, 20 s ... at most 5 minutes**, each with
  random jitter (50-100 % of the step), and every reconnect is a fresh TLS
  handshake with both certificates checked again.
- Tailnet down on the VM's side: the hub shows "Remote computer offline",
  never a sign-in problem, and never asks you to relax anything. The VM never
  tries any other route (no direct IP, no public internet: overlay or nothing).
- Tailnet down on the hub's side: the channel drops every connection and
  answers nothing until it's back; the home network is unaffected.

## Remove remote access (both halves)

Devices > Remote computers > **Remove remote access** (PIN), or on the hub
`python stargate.py --remote-remove <id>`. It:

1. revokes the VM's certificate on the hub and closes its channel at once
   (every reconnect is refused from then on);
2. removes the VM's node from the tailnet if `remote_channel.revoke_cmd` is
   set (a command run on the hub with `{node}`, `{ip}`, `{name}` filled in,
   for example a script that calls Tailscale's API with a key you keep for
   that; leave it unset if you'd rather not keep such a key);
3. checks both: the certificate no longer works, and the hub's Tailscale
   client no longer lists the VM. Each half is reported; a half that isn't
   confirmed is said plainly, and the page checks it again each time it's
   opened.

To finish a tailnet half that isn't confirmed: **disconnect the
VM from the tailnet** on the VM platform (that erases its tailnet identity;
with an ephemeral key the node then disappears by itself), or remove it in
the admin console (Machines > the VM > Remove).

## Keys and expiry

- Tailnet node keys expire within 90 days (tailnet setting, plus *Enable key
  expiry* on tagged devices). Devices > Remote computers warns when the
  hub's own key never expires or is more than 90 days away.
- The VM's certificate and its pinned copy of the hub's CA live in
  `/var/lib/stargate-vm/.secrets` (0700, the stargate-vm user only). The
  certificate is renewed over the channel before it runs out.

## Updates (signed only)

No auto-update. Fetch the release zip and its `.sig`, then on the VM:

```sh
sudo /opt/stargate/deploy/vm-outbound/update.sh stargate.zip
```

It checks the signature with the verify tool and release key **already
installed** (a tampered download can't vouch for itself), refuses anything
unsigned or altered, swaps the new copy in and keeps the old one (in
`/opt/stargate.previous`). The new copy is made readable by the service's
user and writable by root only, whatever modes the zip carried. If the
release needs different Python packages, they're installed into the venv
first (pinned and hash-checked), and if that fails nothing changes. If the
release's service unit differs from the installed one, it says so; run
`setup-vm.sh` again to install it.

## What it won't do

No listener on the VM of any kind: no relay or tunnel service that would
hand the VM inbound connections, no other VPN client, no `serve`/`funnel`.
No access from the VM to anything but the hub's channel; no route from the
hub or the owner's devices to the VM.
