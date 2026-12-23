# Troubleshooting

Find what you see, then try the fixes in order. Each one says what's going on, so you can tell when it doesn't apply. The [user guide](guide.md) explains every feature in full; *Diagnostics* (Systems › Diagnostics on the hub) lists much of what's below as it happens.

If nothing here helps, run the tests on the hub PC (`run-tests-windows.bat` on Windows, `python -m unittest discover -s tests` elsewhere) and keep the `test-results.txt` it writes: it says a lot about the PC without anything leaving it.

**Contents**

- [The phone or laptop can't open the hub](#the-phone-or-laptop-cant-open-the-hub)
- ["Not secure" in the address bar](#not-secure-in-the-address-bar)
- ["This device needs its Stargate certificate"](#this-device-needs-its-stargate-certificate)
- [The PIN isn't accepted, or "Too many tries"](#the-pin-isnt-accepted-or-too-many-tries)
- [Files don't arrive, or wait in the Airlock](#files-dont-arrive-or-wait-in-the-airlock)
- [A transfer, wormhole or backup stopped overnight](#a-transfer-wormhole-or-backup-stopped-overnight)
- [A transfer has no green check](#a-transfer-has-no-green-check)
- [A linked computer shows as offline](#a-linked-computer-shows-as-offline)
- [Guest and drop links](#guest-and-drop-links)
- [Sharing, pasting and Send to](#sharing-pasting-and-send-to)
- [No notifications](#no-notifications)
- [The network drive won't map](#the-network-drive-wont-map)
- [Stargate won't start](#stargate-wont-start)
- [Slow transfers](#slow-transfers)

## The phone or laptop can't open the hub

**"Can't reach the Gateway"** (Stargate's own page) or the browser's *can't connect* page:

1. **Is the hub PC on and awake, and is Stargate running?** On the hub PC, run the start script again: it opens the page if Stargate is running, and starts it if not. The Android app's **Wake the hub** helps if the PC is set up for Wake-on-LAN.
2. **Same network?** The other device must be on the same Wi‑Fi as the hub PC. A *guest* Wi‑Fi network usually can't reach other devices, so it won't work. Phone data (4G/5G) never works.
3. **Windows firewall.** The first time, Windows asks whether Python may use the network: allow **Private networks**. If you said no, or your network is set to *Public*, open *Windows Security › Firewall & network protection › Allow an app through firewall* and tick **Private** for Python. Check the Wi‑Fi itself is a *Private* network (Settings › Network & internet › Wi‑Fi › your network).
4. **The address changed.** If your router gave the PC a new address, open the hub on the PC itself (`https://localhost:8765`): *Menu › This computer* shows the current address. Pair or scan again from there, or give the PC a fixed address in your router.
5. **Disconnected on purpose.** *This computer* shows **Disconnected** after someone pressed **Disconnect**: other devices get *Stargate's connection is off on the hub*. Press **Connect**.

**"Only devices on your local network can connect"**: the device reached the hub from outside your home network, or through a VPN. Turn the VPN off on that device (or set `"allow_vpn": true` if you mean to use Tailscale or similar; see the guide).

**"Unknown host name"**: the address typed isn't one the hub answers to. Use its IP address (`https://192.168.x.x:8765`) or `https://localhost:8765` on the hub PC. A name like `https://mypc:8765` works only with `use_hostname` on.

## "Not secure" in the address bar

The connection is encrypted; the browser just doesn't know Stargate's certificate yet. Install it once per device: on the hub PC, *Menu › This computer › Trust Stargate's certificate*; on other devices, *Menu › Set up this device*. Then **close every window of the browser** (Edge and Chrome keep running in the system tray) and open it again. Details, including Firefox and where Windows must file it, are in the guide under *No more "Not secure"*.

## "This device needs its Stargate certificate"

The hub lets a device in only with its own certificate (see *Device certificates* in the guide). This shows when the certificate was never installed, was removed (a browser reset, a new phone), or has run out.

1. On the hub, open a pairing window: *Menu › Pair a shuttle › Show a pairing code* (or `python stargate.py --pair`). While it's open, devices without a certificate can reach the sign-in and certificate pages.
2. On the device, open the hub, sign in with the PIN, and download and install **This device's certificate** within 15 minutes.

The hub PC's own browser never needs one.

## The PIN isn't accepted, or "Too many tries"

After 5 wrong PINs from one device, that device waits 30 seconds, then longer each time. After 20 wrong PINs from all devices in 10 minutes, PIN sign-in pauses for everyone for a while; the activity log notes it. Wait, then try again carefully. On the hub PC, `python stargate.py --set-pin` sets a new PIN.

## Files don't arrive, or wait in the Airlock

Every file from another device is virus-checked in the landing zone (the **Airlock**) before it reaches its folder.

- **Held: couldn't be checked.** No virus scanner was found, or the scan failed. On Windows Stargate uses Microsoft Defender; check that it's on (*Windows Security › Virus & threat protection*). On a Mac or Linux, install ClamAV (`brew install clamav`, `sudo apt install clamav`). Then **Check again** in the Airlock, or **Release** a file you trust.
- **Flagged by the scanner.** It stays in the Airlock and can only be deleted. If you're sure it's a false alarm, the scanner's own settings decide that, not Stargate.
- **A visitor's files (drop link).** They wait, unopened, until you press **Accept** under *Devices › Guest links*, and only then go to the Airlock.
- **"Not enough space".** Stargate always leaves `min_free_mb` (1 GB unless you changed it) free on each drive, and folders can have size limits (*Storage*). Free some space or change the limit.

## A transfer, wormhole or backup stopped overnight

The PC most likely went to sleep: a sleeping PC runs nothing, so a "Tonight (1 AM)" job waits until someone wakes it. Turn on **Keep awake during work** under *This computer › Privacy and features* (off until you turn it on). While there is work, Stargate then asks the PC not to sleep by itself. It can't wake a PC that's already asleep, and closing a laptop's lid still puts it to sleep.

A job that was cut off by a restart or power cut starts again by itself and skips the files it had already finished.

## A transfer has no green check

The check on the *Transfers* page means every file the job placed was checked against its original's SHA-256. It's all or nothing, so there's none when:

- `verify_copies` is off (copies on the same PC aren't read back),
- the files went to Google Drive (Drive gives Stargate nothing to check against),
- a file was held or flagged by the virus check, or the job had a problem (its row says so), or
- the job ran on a Stargate version from before the check (it never counted).

A file whose check *fails* is never delivered; it shows as a problem on the job.

## A linked computer shows as offline

1. Is Stargate running on that computer? Run its start script: its own page (`http://127.0.0.1:8764`) shows **Connected**, or what's wrong.
2. Same network as the hub, and the hub reachable (see the first section)?
3. On that computer's page, if it says **Disconnected**, press **Connect**.
4. If it was unlinked on the hub, link it again with a new code (*Devices › Link a computer*).

## Guest and drop links

- **"This one-time link was already opened on another device"**: one-time links and drop links work on the first device that opens them only. Make a new link.
- **"This link has expired"** or **"…or was stopped"**: make a new one. Links end at the time you chose even mid-download.
- **The visitor's phone can't open it**: guests must be on your home Wi‑Fi too, not a guest network. The link dialog lists the hub's other addresses to try.
- **A drop link's files aren't in Drops**: they wait for **Accept** (unless you ticked *Accept what they send by itself*), then go through the virus check. Look in the Airlock if they don't appear.
- **"That's more than this link takes"**: the visitor reached the size you chose (100 MB, 1 GB or 5 GB) or 500 files. Make another link.

## Sharing, pasting and Send to

- **Stargate isn't in the phone's share sheet**: install it as an app first (the browser's *Install app* or *Add to Home screen*), with its certificate installed so the browser trusts it. Some browsers (Safari on iPhone, Firefox) don't offer web apps in the share sheet at all.
- **"Nothing arrived" after sharing**: the browser closed Stargate's background helper before the page took the files. Open Stargate once, then share again.
- **Ctrl+V doesn't upload**: open a folder you can add to (not a read-only one, and not a page like Storage), and click somewhere in the folder first so the page, not a text box, gets the paste. If you've copied files inside Stargate, Ctrl+V pastes those instead.
- **No "Stargate" under Send to**: it's Windows only; turn on **Send to Stargate** on that computer's Stargate page (the hub: *This computer*). **"Stargate isn't running on this computer"** when sending: start it and send again.

## No notifications

They're per browser and off until you tick *Menu › Notify me when work finishes*. They only show while Stargate is in the background, never for what you're looking at. If the browser blocked notifications for the site, allow them in its site settings, then tick the switch again. Windows' *Do not disturb* and Focus also hide them.

## The network drive won't map

Turn on **Network drive** under *This computer* (it asks for the PIN). It needs the hub's certificate trusted on that computer (Windows won't connect otherwise) and, with device certificates on, the computer's own certificate too. See *Network drive* in the guide for the exact steps and the drive password.

## Stargate won't start

- **"The tests need Python 3.11 or newer"** or nothing happens: install Python 3.11+ from python.org (tick *Add to PATH*), then run the start script again.
- **Installing the helper packages failed**: each download is checked against `requirements.txt`, so a changed or half-downloaded package is refused. Run the start script again on a working connection.
- **"This computer is linked to a hub … won't start"**: a linked computer whose settings are gone never starts as a hub. Put `config.json` back, or run `python stargate.py --unlink` if it should stop being linked.
- Run `start-windows.bat --console` (or `./start.sh --console`) to see the hub's own messages.

## Slow transfers

On Wi‑Fi expect roughly 20–60 MB/s, on a cable about 110 MB/s. Files between computers go through the hub and its virus check, so a slow scanner slows them too. Pause big jobs while you use the PC, or schedule them for tonight (with *Keep awake during work* on).
