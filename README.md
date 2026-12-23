# Stargate

**A private file hub for your home.** Stargate runs on a PC you already have and turns it into one place for every photo and file on your phone, laptop and other computers, reached from any browser on your home Wi‑Fi. Your files stay at home unless you turn on a cloud feature, and there's no account to make.

![The Starmap: the hub, a linked laptop and the station's systems at a glance](docs/images/starmap.webp)

<table>
  <tr>
    <td width="50%"><img src="docs/images/folder.webp" alt="A folder of photos in the grid view"></td>
    <td width="50%"><img src="docs/images/viewer.webp" alt="A photo open in the viewer"></td>
  </tr>
  <tr>
    <td align="center">Folders on every device, with thumbnails, dates and a preview panel</td>
    <td align="center">A viewer that opens photos, videos, PDFs and Office files</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/timeline.webp" alt="The Timeline: every photo, newest first"></td>
    <td width="50%"><img src="docs/images/search.webp" alt="Search across every device"></td>
  </tr>
  <tr>
    <td align="center">The Timeline: everything on every device, newest first</td>
    <td align="center">One search box for every device: names, dates and words inside documents</td>
  </tr>
</table>

<p align="center"><img src="docs/images/phone.webp" alt="Stargate on a phone: a folder of photos and the Starmap" width="560"></p>

*All screenshots come from a demo hub filled with generated pictures.*

## What it does

- **Your phone, at home.** Drop photos and files from your phone onto the PC, browse every shared folder, swipe through full-size photos and videos, and share straight to other apps. Use the browser, or the Android app for automatic photo backup.
- **Every computer in one place.** A linked laptop's folders show up on the hub with thumbnails, without copying anything over. Plugged-in SSDs, USB sticks and SD cards can join too, once you say so.
- **Find anything.** Search every device at once by name, date or the words inside documents. Optional *smart search* finds photos by what's in them (say, "sunset over a lake"), and *text in photos* finds the words in screenshots, receipts and scanned PDFs, both worked out on your own PC.
- **Opens almost everything in the browser:** PDFs, Word, Excel, Markdown, ZIPs, audio, iPhone HEIC and camera RAW photos. Nothing is left behind on the device once you close a file.
- **Safe arrivals.** Every incoming file waits in a landing zone until your PC's own virus scanner (Microsoft Defender or ClamAV) has checked it, and every copy is checked against its SHA-256 fingerprint.
- **Tidies up for you.** Pipelines copy or move files on their own: when a drive is plugged in, when your phone comes home, or on a schedule. Storage limits, offloading of old files, a Trash with undo, and a weekly check for disk damage.
- **Shares on your terms.** Per-device roles (Full or View only), folder access per device, guest links that expire on their own, and a shared clipboard between your devices.
- **Optional extras, off by default:** Google Drive folders (with encryption on the hub, so Google can't read them), sharing through Proton Drive, and a remote computer that dials in over your own tailnet.

## How it works

![How Stargate fits together: phones, laptops and linked computers reach the hub over HTTPS with a device certificate; the hub serves only the folders you choose, checks every arrival in the landing zone, and keeps its keys in .secrets](docs/images/overview.webp)

The same program (`stargate.py`, Python) runs on every computer. One of them is the **hub**: a small web server that only answers devices on your home network. Phones and other computers open it like a website. A **linked computer** connects out to the hub and answers its requests for its own folders, so it never opens a port.

[ARCHITECTURE.md](ARCHITECTURE.md) explains every part: connections, pairing, encryption, linked computers, the landing zone and the remote channel.

## Private by design

- **It stays at home.** The hub goes online only for things you start or turn on: installing, setting up smart search, an update you ask for, and the optional Google Drive and Proton Drive features. No accounts, no analytics, no automatic update checks, no fonts or scripts from the web.
- **Encrypted everywhere.** The hub makes its own certificate authority, limited to private addresses. Each paired device also gets its own certificate, and the hub won't finish a connection without one.
- **Invisible to strangers.** It doesn't announce itself on the network, and unpaired devices see no names, folders or files.
- **No names in addresses.** Files are fetched by random ids, so browser history and sync never contain your folder or file names.
- **Your phone keeps no copies.** Viewed files aren't cached, and what a viewer leaves behind on a computer is encrypted and deleted when it closes.

## Get started

You need **Python 3.11 or newer** on Windows, macOS or Linux.

1. **Start it.** Download `stargate.zip` from the [latest release](https://github.com/ZeBlast/Stargate/releases/latest), unzip it and run `start-windows.bat` (Windows), `start.command` (Mac) or `./start.sh` (Linux). The first start installs a few pinned, hash-checked packages, then opens Stargate in your browser.
2. **Make this computer the hub** on the PC that's usually on. Write down the PIN it shows.
3. **Pair your phone.** Open **Menu › Pair a shuttle**, press **Show a pairing code** and scan it with your phone.
4. **Choose your folders** under **Menu › This computer › Shared folders**. A new hub shares only its own upload folder until you add more.
5. On your other computers, choose **Join my hub** to link them.

The [user guide](docs/guide.md) covers everything else: settings, linked computers, pipelines, Google Drive, the Android app and more. If something isn't working, [Troubleshooting](docs/troubleshooting.md) is organised by what you see.

## The Android app

The app in `android/` adds background photo backup, receiving files, Wake-on-LAN for the hub and a quick-settings tile for the shared clipboard. It's a plain Java app with no libraries, built with `android/build.sh`, and sideloaded rather than installed from Google Play. Every release is signed with the same key; check an APK with `apksigner verify --print-certs Stargate.apk` and compare the certificate's SHA-256 digest with `be6aa99ccfa6cae1c4b2e6dffbbf4bb69ae5e7740ee346708b320a9b3a0d70a7`.

## Is this download genuine?

Releases are signed. With `stargate.zip` and `stargate.zip.sig` side by side, run:

```
python tools/verify_release.py stargate.zip
```

It checks the signature against the release key in `deploy/vm-outbound/release-key.pub` and refuses anything changed or signed by another key. The hub's own **Check for updates** runs the same check before installing.

## For developers

```
python -m unittest discover tests
```

runs the automated tests (on Windows, `run-tests-windows.bat` saves the results to `test-results.txt`). Some tests drive a real browser through Playwright and are skipped when it isn't installed.

| Where | What |
|---|---|
| `stargate.py` | The hub and its web API; also the entry point for every computer |
| `stargate_*.py` | One module per part: linked computers, search, storage, pipelines, the landing zone, Drive, smart search, … |
| `static/` | The web app: plain JavaScript and CSS, no build step |
| `android/` | The Android app |
| `deploy/vm-outbound/` | Setting up a cloud VM as a remote computer |
| `tools/` | Release signing and checking, the package lock check, the outgoing-connection tracer |
| `tests/` | Automated tests |

`python tools/trace_egress.py` starts a throwaway hub with every outgoing connection logged and fails if anything leaves your network.

## Credits

- The look follows **shadcn/ui** (MIT), rewritten as plain CSS and JavaScript so nothing is loaded from the internet.
- Fonts: **Geist** and **Geist Mono** by Vercel, and **Orbitron** by The League of Moveable Type (SIL Open Font License, in `static/fonts/`).
- The Starmap is drawn with **three.js** (MIT, `static/vendor/three/`). PDFs are shown with **pdf.js** by Mozilla (Apache 2.0, `static/vendor/pdfjs/`).
- **pypdf** (BSD) reads PDF text for search, **openpyxl** (MIT) reads Excel files, and **pillow-heif** (BSD) reads HEIC photos.
- Smart search uses the **SigLIP** model (Apache 2.0) through **ONNX Runtime** (MIT), downloaded only if you turn it on.
- Text in photos uses **PaddleOCR**'s PP-OCRv4 models (Apache 2.0), as packaged by **RapidOCR** (Apache 2.0), through ONNX Runtime, downloaded only if you turn it on.
- Place names come from **GeoNames** (geonames.org, CC BY 4.0, towns of 1,000 people or more) and country names from ISO 3166 via **pycountry**, in `data/places.tsv.gz`.
- Optional: **rclone** (MIT) connects Google Drive.

## License

MIT. See [LICENSE](LICENSE).
