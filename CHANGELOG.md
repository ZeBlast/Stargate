# Changelog

## Unreleased

- **Keep the hub awake during work** (off until you turn it on, *This computer*): the PC doesn't sleep by itself while transfers, wormholes or an automatic backup are running or waiting for tonight.
- **Drop links**: a visitor on your home network can send you files from their phone. What they send waits, unopened, until you accept it, then goes through the virus check into *Drops*.
- **Share to Stargate** from other apps (once it's installed as an app), and **paste files or screenshots** into a folder with Ctrl+V.
- **Send to Stargate** from a computer: `python stargate.py --send` and, on Windows, *Send to › Stargate* in File Explorer.
- **Notifications when work finishes** (per browser, off until you turn them on), in fixed words that never name a file.
- **A green check on Transfers** when every file of a job matched its original's fingerprint.
- **Similar photos** on the Search page: bursts and near-identical shots in sets, with the sharpest suggested to keep and the rest one tap from the Trash (needs smart search).
- **Older versions of a file**: a file replaced or saved over on the hub (Replace, a wormhole, the text editor, the network drive) keeps the one before for 30 days, listed in Info with **Put back**.
- **A device that changes lots of files is paused**: 200 saves over, renames or deletes in 5 minutes over the network drive, and that device's drive can only read until you allow it again (PIN).
- **On this day** on the home page: photos and videos taken on today's date in earlier years.
- **Places** (off until you turn it on): photos grouped by the town they were taken in, named on the hub from its own list of towns, under Search › Places.
- **Text in photos and scans** (off until you turn it on): search finds the words in screenshots, receipts, signs and scanned PDFs, read on the hub itself by a small text model it downloads once (about 115 MB). Info on a photo shows its words, with **Copy the text**.
- **Only one copy** on the Storage page: which folders have files on one disk only, with **Back up…** to start a wormhole from there.
- **Friends** (off until you turn it on): send files and folders straight to a friend who also runs Stargate, over the internet, hub to hub. Make a friend code, they paste it, and you can send each other things with right-click › *Send to a friend*. Nothing is copied until they press **Accept**, every file is virus-checked, and a transfer that stops picks up where it stopped. One of you runs a small relay that introduces the hubs; no outside service is used. Needs Stargate's build of the iroh library (see `tools/iroh_build/`).
- **Troubleshooting**: [docs/troubleshooting.md](docs/troubleshooting.md), organised by what you see.
- For developers: the tests run on GitHub for Windows, macOS and Linux; the page script is split over several files, and guest links and `--send` have their own modules.

## v17.30 (2026-12-21): a clean public start

- **A README with pictures.** Screenshots of the Starmap, folders, the viewer, the Timeline, search and the phone layout, plus diagrams of how the pieces connect. The full user guide moved to [docs/guide.md](docs/guide.md).
- **Diagrams in [ARCHITECTURE.md](ARCHITECTURE.md)** for the hub and its devices, linked computers, the landing zone and the remote channel.
- **Device names read properly again.** Devices signed in from a browser were named like "Windows PC Â· Chrome"; they are now "Windows PC · Chrome", and names already saved that way are put right when the hub starts. The same garbling is gone from a photo's dimensions (1600 × 1067) and location (°), from Drive folder paths (›), and from shortened names (…).
- The code's comments now explain how things work, not when they changed. Unused functions, styles and developer-only scripts are gone.

## Android app 17.29 (2026-12-13): lighter on the battery when sharing folders

- **One connection while idle.** With "Share folders with your hub" on, the app keeps one connection waiting on the hub instead of three (about 2–3 wake-ups a minute instead of 7).
- **Still quick when the hub asks.** As soon as a request comes in, a second connection opens, so the hub never loses sight of the phone mid-transfer. Up to three are open at the busiest.
- The hub needs no update for this; install the new app over the old one (same signing key).

## Earlier versions

| Version | Date | What it brought |
|---|---|---|
| 17.29.6 | 2026-12-14 | Photos open ready to zoom, with a smoother grow-and-shrink animation |
| 17.29.5 | 2026-12-14 | A phone that shares folders is one shuttle; pinch zoom, one scroll bar and a menu that fits on phones |
| 17.29.4 | 2026-12-12 | Motion everywhere: photos grow out of their tile, menus fade, pages slide |
| 17.29.3 | 2026-12-11 | A smoother date wheel |
| 17.29.2 | 2026-12-11 | Photos first in Search, every file by date, the date wheel |
| 17.29.1 | 2026-12-10 | Smart search in folders |
| 17.29 | 2026-12-09 | Smart search: find photos by what's in them, analysed on your own PC |
| 17.28 | 2026-12-09 | The Timeline, the date bar, medium-size images, a steady preview panel |
| 17.27 | 2026-12-07 | The integrity check and the phone |
| 17.26 | 2026-12-07 | The integrity check leaves the VM alone; the log keeps up |
| 17.25 | 2026-12-07 | Phone updates; opening files from the VM and Drive |
| 17.24 | 2026-12-06 | The grid with the preview panel open; folders as cards |
| 17.23 | 2026-12-06 | Google accounts are named after their email |
| 17.22 | 2026-12-06 | Faster deposits, connection bursts and page loads |
| 17.21 | 2026-12-06 | The VM deploy works as shipped |
| 17.20 | 2026-12-06 | Folders of photos and videos open faster |
| 17.19 | 2026-12-06 | Folders of 10,000 photos open fast |
| 17.18 | 2026-12-06 | Smoother folders, phone backups in transit |
| 17.17 | 2026-12-06 | Live folders |
| 17.16 | 2026-12-06 | No more console windows flashing on Windows |
| 17.13 | 2026-12-04 | Diagnostics, automatic backup to a USB drive, security checks |
| 17.12 | 2026-12-04 | The wormhole map |
| 17.11 | 2026-12-04 | Every page laid out for a desktop monitor; frosted glass for the viewer |
| 17.10 | 2026-12-04 | Share via Proton Drive; one-time links; one Starmap look |
| 17.9 | 2026-12-03 | Starmap looks, three.js r187, a round pairing QR |
| 17.8 | 2026-12-03 | Docking, launches, empty-page scenes, the gate spinner |
| 17.7 | 2026-12-02 | Frosted glass |
| 17.6 | 2026-12-02 | Audio player, the portal gate, one-time links; FFmpeg no longer needed |
| 17.5 | 2026-12-02 | Portals (the shared clipboard) one step from the front page |
| 17.4 | 2026-12-02 | Tabs |
| 17.3 | 2026-12-02 | Folder access per device, pinned folders, photo zoom, the design language |
| 17.2 | 2026-12-01 | Hub backup and restore, signed updates, big folders, accessibility, an offline page |
| 17.1 | 2026-12-01 | A polish round |
| 17 | 2026-12-01 | Everything in the browser, a better file browser, the Stargate theme |
| 16 | 2026-11-30 | Viewed files go away, encrypted Drive folders, a remote computer that dials out |
| 15 | 2026-11-29 | The name Stargate; external drives, pipelines, the resource meter |
| 14 | 2026-11-29 | Roles, Trash, guest links, Save as ZIP, favourites and albums, rotate, the integrity check, the activity log |
| 13 | 2026-11-29 | Security hardening, the shared clipboard |
