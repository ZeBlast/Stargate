"""The Health page: one place that says what needs
a look.

The hub gathers plain facts (stargate.health_facts) and this module turns
them into checks. It is pure: no files, no network, no clock except the
`now` passed in, so every rule can be tested on its own.

Each check is {"id", "area", "level", "title", "detail", "go"}:
level "bad" (something is broken or about to be), "warn" (worth a look
soon), "info" (good to know) or "ok"; "go" is the page that fixes it. Every
area with nothing to say gets one "ok" row, so the page always shows what
was checked, not only what failed.

Nothing here is sent anywhere: the page reads it from the hub, and the
sidebar dot only carries the worst level and a count.
"""
DAY = 86400
RANK = {"ok": 0, "info": 1, "warn": 2, "bad": 3}

AREAS = [
    # id, title, page
    ("security", "Security", "#/computer"),
    ("certs", "Certificates", "#/devices"),
    ("backup", "Backup", "#/health"),
    ("storage", "Disk space", "#/storage"),
    ("drives", "External drives", "#/drives"),
    ("wormholes", "Wormholes", "#/pipelines"),
    ("transfers", "Transfers", "#/transfers"),
    ("arrivals", "Arrivals and virus check", "#/landing"),
    ("integrity", "Integrity check", "#/storage"),
    ("computers", "Linked computers", "#/devices"),
]
AREA_GO = {a: g for a, _, g in AREAS}

CERT_WARN_DAYS = 30
CERT_BAD_DAYS = 7
BACKUP_WARN_DAYS = 30
DRIVE_FREE_WARN = 0.10
DISK_FREE_WARN = 0.10
COMPUTER_AWAY_DAYS = 14
JOB_WINDOW_DAYS = 7
PIN_WARN = 5


def _plural(n, word, many=None):
    return f"{n} {word if n == 1 else (many or word + 's')}"


def _gb(n):
    n = float(n or 0)
    if n >= 1 << 40:
        return f"{n / (1 << 40):.1f} TB"
    if n >= 1 << 30:
        return f"{n / (1 << 30):.1f} GB"
    return f"{n / (1 << 20):.0f} MB"


def _days(sec):
    d = int(sec // DAY)
    return "today" if d <= 0 else _plural(d, "day")


def _check(out, area, level, title, detail="", go=None, cid=None):
    out.append({"id": cid or f"{area}.{len(out)}", "area": area, "level": level, "title": title,
                "detail": detail, "go": go or AREA_GO.get(area)})


# ------------------------------------------------------------------ areas

def check_security(f, out):
    s = f.get("security") or {}
    if not s.get("https", True):
        _check(out, "security", "bad", "The hub isn't using HTTPS",
               "Everything, including your PIN, crosses the network readable. Turn \"https\" back on in config.json.",
               cid="security.https")
    if s.get("lan_only") is False:
        _check(out, "security", "warn", "Devices outside your home network may connect",
               "\"lan_only\" is off in config.json. Turn it back on unless you meant this.", cid="security.lan")
    if s.get("remote"):
        _check(out, "security", "info", "Remote access is on",
               "The remote channel answers over your tailnet. Turn it off under This computer when you don't need it.",
               cid="security.remote")
    if s.get("allow_vpn"):
        _check(out, "security", "warn", "The home-network listener answers over the VPN too",
               "\"allow_vpn\" is on in config.json, so tailnet devices skip the remote channel's checks.",
               cid="security.vpn")
    if s.get("https", True) and s.get("mtls") is False and s.get("devices", 0):
        _check(out, "security", "info", "Device certificates are off",
               "Any paired device can connect with just its sign-in. With certificates on, a stolen sign-in "
               "isn't enough on its own.", go="#/devices", cid="security.mtls")
    if s.get("pin_default"):
        _check(out, "security", "bad", "The hub still has no PIN", "Set a PIN under This computer.",
               cid="security.pin")
    pin = s.get("pin") or {}
    if pin.get("locked_now"):
        _check(out, "security", "bad", "PIN sign-in is paused: too many wrong PINs",
               "Someone typed 20 wrong PINs in 10 minutes. It opens again by itself; if it wasn't you, change the PIN "
               "under This computer and check Devices for anything you don't know.", go="#/activity", cid="security.pin_lock")
    elif pin.get("failed_24h", 0) >= PIN_WARN:
        n, ips = pin["failed_24h"], pin.get("addresses") or 1
        _check(out, "security", "warn", f"{_plural(n, 'wrong PIN')} in the last day",
               f"From {_plural(ips, 'address', 'addresses')} on your network. If that wasn't you, change the PIN under "
               "This computer.", go="#/activity", cid="security.pin")
    for g in f.get("guard") or []:
        _check(out, "security", "bad", f"{g.get('name') or 'A device'}'s network drive is paused",
               f"It saved over or deleted {_plural(g.get('count') or 0, 'file')} in a few minutes, so Stargate stopped it "
               "changing anything more. Check that computer (an unexpected program, files you can't open), then allow "
               "it again under Devices. Deleted files are in the Trash; files it saved over are in their versions (Info).",
               go="#/devices", cid=f"security.guard.{g.get('at')}")
    v = f.get("vault")
    if v and v.get("exists") and v.get("locked"):
        _check(out, "security", "warn", "The encryption key is locked",
               "Encrypted Drive folders can't be opened or copied to until you type its password under Stars.",
               go="#/cloud", cid="security.vault")
    if v and v.get("exists") and not v.get("confirmed"):
        _check(out, "security", "warn", "Recovery key not confirmed yet",
               "Encrypted Drive folders stay read-only until you save and confirm the recovery key under Stars.",
               go="#/cloud", cid="security.vault_confirm")


def check_certs(f, out):
    now = f["now"]
    c = f.get("certs") or {}
    for key, name in (("server", "The hub's own certificate"), ("ca", "The hub's certificate authority")):
        exp = c.get(key)
        if not exp:
            continue
        left = exp - now
        if left <= 0:
            _check(out, "certs", "bad", f"{name} has expired",
                   "Restart Stargate to issue a new one." if key == "server" else
                   "Every device has to trust a new certificate authority. Make one under This computer.",
                   go="#/computer", cid=f"certs.{key}")
        elif left < CERT_BAD_DAYS * DAY:
            _check(out, "certs", "bad", f"{name} expires in {_days(left)}",
                   "It renews by itself once a day; if this stays, restart Stargate.", go="#/computer",
                   cid=f"certs.{key}")
        elif left < CERT_WARN_DAYS * DAY:
            _check(out, "certs", "warn" if key == "ca" else "info", f"{name} expires in {_days(left)}",
                   "The hub renews its own certificate by itself." if key == "server" else
                   "Plan a new certificate authority: every device will have to trust it again.",
                   go="#/computer", cid=f"certs.{key}")
    soon, gone = [], []
    for d in c.get("devices") or []:
        exp = d.get("exp") or 0
        if not exp:
            continue
        if exp <= now:
            gone.append(d["name"])
        elif exp - now < CERT_WARN_DAYS * DAY:
            soon.append(f"{d['name']} ({_days(exp - now)})")
    if gone:
        _check(out, "certs", "warn", f"{_plural(len(gone), 'device certificate')} expired",
               ", ".join(gone[:6]) + ". Those devices need a new one from Set up this device.", cid="certs.dev_gone")
    if soon:
        _check(out, "certs", "info", f"{_plural(len(soon), 'device certificate')} expire soon",
               ", ".join(soon[:6]) + ". They renew when the device next opens Stargate.", cid="certs.dev_soon")


def check_backup(f, out):
    now = f["now"]
    b = f.get("backup") or {}
    last = b.get("last") or 0
    auto = b.get("auto") or {}
    if auto.get("error"):
        _check(out, "backup", "bad", "The last automatic backup failed", auto["error"], cid="backup.auto_err")
    if not last:
        _check(out, "backup", "warn", "No backup of this hub yet",
               "If this PC dies, every device has to be paired again. Back up under This computer, or turn on "
               "automatic backup to a USB drive.", cid="backup.none")
    elif now - last > BACKUP_WARN_DAYS * DAY:
        _check(out, "backup", "warn", f"Last backup was {_days(now - last)} ago",
               "Devices, wormholes and guest links made since then aren't in it." +
               (f" Plug in {auto['drive_name']} to back up automatically." if auto.get("drive_name") else ""),
               cid="backup.old")
    if auto.get("on") and auto.get("drive_name") and not auto.get("drive_known"):
        _check(out, "backup", "warn", "The backup drive was forgotten",
               "Automatic backup needs an approved drive. Choose another one under This computer.",
               cid="backup.drive")


def check_storage(f, out):
    min_free = f.get("min_free") or 0
    for d in f.get("disks") or []:
        total, free = d.get("total") or 0, d.get("free")
        if free is None or not total:
            continue
        label = d.get("label") or "A disk"
        shares = ", ".join(d.get("shares") or [])
        where = f" (holds {shares})" if shares else ""
        if min_free and free < min_free:
            _check(out, "storage", "bad", f"{label} is full: {_gb(free)} free{where}",
                   "Uploads and copies to it are refused until there's room again.", cid=f"storage.{label}")
        elif free < total * DISK_FREE_WARN:
            _check(out, "storage", "warn", f"{label} is nearly full: {_gb(free)} of {_gb(total)} free{where}",
                   "Offloading rules or the Trash on Storage can make room.", cid=f"storage.{label}")


def check_drives(f, out):
    now = f["now"]
    for d in f.get("drives") or []:
        if not d.get("approved") or d.get("ignored"):
            continue
        name = d.get("name") or "A drive"
        if d.get("connected"):
            total, free = d.get("total") or 0, d.get("free")
            if free is not None and total and free < total * DRIVE_FREE_WARN:
                _check(out, "drives", "warn", f"{name} is nearly full: {_gb(free)} free",
                       "Wormholes to it will stop when it's full.", cid=f"drives.{d.get('id')}.full")
        elif d.get("backup_target") and d.get("last_seen") and now - d["last_seen"] > BACKUP_WARN_DAYS * DAY:
            _check(out, "drives", "warn", f"{name} hasn't been plugged in for {_days(now - d['last_seen'])}",
                   "It's your backup drive: plug it in so the hub can back itself up.", cid=f"drives.{d.get('id')}.away")
    new = [d for d in f.get("drives") or [] if not d.get("approved") and not d.get("ignored") and d.get("connected")]
    if new:
        _check(out, "drives", "info", f"{_plural(len(new), 'new drive')} waiting for approval",
               ", ".join(d.get("name") or "unnamed" for d in new[:4]) + ". They aren't shared until you approve them.",
               cid="drives.new")


def check_wormholes(f, out):
    for p in f.get("pipelines") or []:
        name = p.get("name") or "A wormhole"
        last = p.get("last") or {}
        paused = p.get("paused")
        if paused:
            why = paused.get("why") if isinstance(paused, dict) else ""
            _check(out, "wormholes", "bad", f"{name} was paused" + (f": {why}" if why else ""),
                   "Stargate stopped it so the failures don't repeat. Open it, fix the cause, and turn it on again.",
                   cid=f"wormholes.{p.get('id')}.paused")
        elif last.get("status") == "failed" or last.get("errors"):
            n = last.get("errors") or 0
            _check(out, "wormholes", "bad", f"{name}: last run had {_plural(n, 'failure') if n else 'failures'}",
                   "Open it to see which files and why.", cid=f"wormholes.{p.get('id')}.failed")
        elif p.get("enabled", True) and p.get("needs_review"):
            _check(out, "wormholes", "warn", f"{name} waits for your review",
                   "New and changed wormholes run only after you look at a dry run.",
                   cid=f"wormholes.{p.get('id')}.review")


def check_transfers(f, out):
    now = f["now"]
    failed, paused = [], []
    for j in f.get("jobs") or []:
        when = j.get("finished") or j.get("created") or 0
        if j.get("status") == "failed" and now - when < JOB_WINDOW_DAYS * DAY:
            failed.append(j)
        elif j.get("status") == "paused":
            paused.append(j)
    if failed:
        _check(out, "transfers", "bad", f"{_plural(len(failed), 'transfer')} failed this week",
               "Retry or remove them on In transit.", cid="transfers.failed")
    if paused:
        _check(out, "transfers", "info", f"{_plural(len(paused), 'transfer')} paused",
               "They won't move until you resume them.", cid="transfers.paused")


def check_arrivals(f, out):
    a = f.get("landing") or {}
    if not a.get("scanner"):
        _check(out, "arrivals", "warn" if a.get("require_scan", True) else "bad", "No virus scanner found",
               "Arriving files wait in the Airlock until you release them by hand." if a.get("require_scan", True)
               else "Arriving files are delivered without a virus check. Install ClamAV or turn on Microsoft Defender.",
               cid="arrivals.scanner")
    if a.get("held"):
        _check(out, "arrivals", "warn", f"{_plural(a['held'], 'file')} held in the Airlock",
               "Flagged by the virus check, or not checked yet. Review them.", cid="arrivals.held")


def check_integrity(f, out):
    n = f.get("scrub_problems") or 0
    if n:
        _check(out, "integrity", "bad", f"{_plural(n, 'file')} changed without being saved",
               "Same size and date, different contents: possible disk damage. See Storage.", cid="integrity.problems")
    if f.get("scrub_off"):
        _check(out, "integrity", "info", "The integrity check is off",
               "Turn it on under Storage to spot damaged files early.", cid="integrity.off")


def check_computers(f, out):
    now = f["now"]
    for c in f.get("computers") or []:
        seen = c.get("last_seen") or 0
        if c.get("pending"):
            _check(out, "computers", "info", f"{c.get('name')} waits for approval", "Approve or remove it on Devices.",
                   cid=f"computers.{c.get('id')}.pending")
        elif not c.get("online") and seen and now - seen > COMPUTER_AWAY_DAYS * DAY:
            _check(out, "computers", "info", f"{c.get('name')} hasn't connected for {_days(now - seen)}",
                   "Its wormholes and folders are unavailable until it's back. Remove it on Devices if it's gone.",
                   cid=f"computers.{c.get('id')}.away")


CHECKS = [check_security, check_certs, check_backup, check_storage, check_drives, check_wormholes,
          check_transfers, check_arrivals, check_integrity, check_computers]


def evaluate(facts):
    """Facts in, the Health page out."""
    out = []
    for fn in CHECKS:
        try:
            fn(facts, out)
        except Exception as e:  # noqa: BLE001 - one broken rule must not hide the others
            area = fn.__name__[len("check_"):]
            _check(out, area, "warn", "This check couldn't run", f"{type(e).__name__}: {e}", cid=f"{area}.error")
    areas = []
    for aid, title, go in AREAS:
        rows = [c for c in out if c["area"] == aid]
        worst = max((RANK[c["level"]] for c in rows), default=0)
        level = next(k for k, v in RANK.items() if v == worst)
        areas.append({"id": aid, "title": title, "go": go, "level": level, "checks": rows})
    worst = max((RANK[a["level"]] for a in areas), default=0)
    level = next(k for k, v in RANK.items() if v == worst)
    return {"level": level, "checked": int(facts["now"]),
            "count": sum(1 for c in out if c["level"] in ("warn", "bad")),
            "areas": areas}


def badge(report):
    """What the sidebar shows: the worst level and how many need a look."""
    return {"level": report["level"], "count": report["count"]}
