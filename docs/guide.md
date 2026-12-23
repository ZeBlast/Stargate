# Stargate user guide

Everything Stargate does, and how to set it up. The [README](../README.md) has the short version.

Something not working? See [Troubleshooting](troubleshooting.md), organised by what you see.

## 1. Install Python (once)

Stargate needs **Python 3.11 or newer**.

- **Windows:** install Python from python.org or the Microsoft Store. In the python.org installer, tick "Add python.exe to PATH".
- **Mac/Linux:** check with `python3 --version`. On a Mac, the python.org installer is the easiest way to get 3.11+. On Linux you may need the `python3-tk` and `python3-venv` packages.

The start scripts install a few helper packages the first time (`cryptography` for encryption, `pillow` for thumbnails, `qrcode` for pairing codes, `send2trash` for the Recycle Bin, `wsgidav` and `cheroot` for the network drive, and a few for viewing documents). This needs internet once. Every package is pinned to an exact version and checked against its SHA-256 fingerprint before it's installed, so a changed or tampered package is refused (see *Updating packages*). On a Mac or Linux they go into a `.venv` folder inside Stargate, so they don't touch the rest of your system.

## 2. Start it

Install Stargate the same way on **every** computer: the hub PC, your laptop, any other PC. It's one app.

- **Windows:** double-click `start-windows.bat`
- **Mac:** double-click `start.command`
- **Linux:** run `./start.sh`

Stargate starts in the background (there's no Stargate window any more) and opens in your browser. The first time, the page asks *What is this computer?*

- **Make this computer the hub** on the PC that's usually on and has the most space. It shows your **PIN** once (write it down), then opens the hub in the same browser, already signed in.
- **Join my hub** on every other computer. See *Linked computers* below.

On the hub, everything the old window had is in the browser under **Menu › This computer**: a **Disconnect / Connect** button that stops or starts the hub's connection for your other devices, your shared folders, the privacy switches, start at sign-in, the shared clipboard, the certificate, the PIN, the name and **Stop Stargate**. On any other computer the start script opens *this computer's own page* (`http://127.0.0.1:8764`, which only that computer can open) with the same kind of controls.

Closing the browser doesn't stop anything. Run the start script again to get the page back. Turn on **Start Stargate when I sign in** to start it with Windows (in the background, no browser). Add `--console` to the start script (for example `start-windows.bat --console`) to run the hub with its log in a terminal instead. The command line (`python stargate.py …`) works as before.

If Windows asks about the firewall, allow access on **Private networks** only. Leave "Public networks" unticked so the hub stays closed on café or hotel Wi‑Fi.

## 3. Connect your phone (once)

In the browser, open **Menu › Pair a shuttle** (*Pair a phone or tablet* with plain names on). No code is made until you press **Show a pairing code**. Then either:

**In the browser (any phone, tablet or computer):**
1. Scan the QR code with your phone's camera and open the link.
2. The browser warns that the connection isn't trusted yet. That's expected the first time: tap **Advanced**, then **Proceed**.
3. The hub then shows **This device's certificate**: a password and a **Download** button, with the steps for your phone. Install it within 15 minutes. From now on the hub only lets this phone in with that certificate.
4. Open the menu (⋮) and choose **Set up this device** to install the hub's own certificate too. After that there are no warnings, and the **Share** button sends photos straight to Discord and other apps.

Tip: in your phone browser choose "Add to Home screen" to get an app icon.

**In the Android app:** install the app first, click **Pairing the Android app?** under the QR code, then scan it with the phone's camera: it opens in the app. The app makes its own certificate and needs no steps. See *The Android app*.

Pairing codes work once and expire after 5 minutes (a bar shows the time left; press **Show a new code** when it runs out). `python stargate.py --pair` on the PC prints one too. Making a pairing code asks for the PIN if you haven't typed it in the last 5 minutes (see *What a paired device can do*).

## 4. Choose your folders

A new hub shares **only its upload folder** (`Stargate Uploads` in your home folder), so nothing on the PC is visible to a phone until you choose it. Add folders under **Menu › This computer › Shared folders** (**Add folder…** opens a folder chooser for the whole PC; it asks for the PIN; choose **Read only** if devices should only look), or in `config.json` next to `stargate.py` and restart. Every start prints the folders that are shared.

`config.json` looks like this:

```json
{
  "name": "Gaming PC",
  "port": 8765,
  "shares": {
    "Pictures": "C:/Users/you/Pictures",
    "Screenshots": "C:/Users/you/Videos/Captures",
    "Phone uploads": "C:/Users/you/Stargate Uploads"
  },
  "upload_share": "Phone uploads",
  "allow_delete": false,
  "lan_only": true,
  "https": true,
  "peers": [
    { "name": "Laptop", "url": "https://192.168.1.20:8765" }
  ]
}
```

- `shares`: the only folders devices can see. Nothing outside them is reachable.
- `readonly_shares`: folders from `shares` that devices and the network drive may only read, like `["Pictures"]`.
- `upload_share`: where "Quick drop" uploads go. Uploading inside any shared folder puts files right there.
- `transfers_dir`: where each device's Inbox lives on the PC (default `Stargate Transfers` in your home folder).
- `landing_dir`: the landing zone, where incoming files wait to be virus-checked (default `Stargate Landing` in your home folder). See "Landing zone" below.
- `scanner` (`"auto"`): which virus scanner checks incoming files. `"auto"` uses Microsoft Defender on Windows, otherwise ClamAV if it's installed. You can also write `"defender"`, `"clamav"`, `"none"`, or your own command as a list, like `["C:/Tools/scan.exe", "{file}"]` (exit code 0 = clean, 1 = threat, anything else = couldn't check).
- `require_scan` (`true`): if no scanner is available, hold incoming files until you release them. Set to `false` to deliver them unchecked instead.
- `peers`: other hubs on your network (a second, separate Stargate). They show up under "Other computers". For computers that share folders *into* this hub, use *Linked computers* instead.
- Privacy switches (all start in the private setting; see "Privacy" in [ARCHITECTURE.md](../ARCHITECTURE.md)):
  - `strip_metadata` (`true`): Share and Save remove location and camera details from photos.
  - `allow_vpn` (`false`): answer devices connecting through Tailscale or a similar VPN.
  - `use_hostname` (`false`): let devices reach the hub by your PC's name. This puts the name in the certificate that anyone on the network can see.
  - `bind` (`"0.0.0.0"`): which network the hub listens on. Set it to your PC's Wi‑Fi address to ignore other networks, such as a VPN or a wired network.
  - `allow_insecure_http` (`false`): never turn this on unless you know why.
  - `client_certs` (`true`): every device needs its own certificate to connect (see *Device certificates*). `drive_client_cert` (`true`) applies the same to the network drive.
  - `index_contents` (`false`): also copy the words inside documents into the search index (see *Search*).
  - `network_drive` (`false`): the network drive for laptops (see *Network drive*).
  - `clipboard` (`true`) and `clipboard_hours` (`24`): the shared clipboard. `clipboard_sync` (`false`) syncs this computer's own clipboard automatically.
  - `trash_days` (`30`): how long deleted items stay in the Trash before going to the computer's Recycle Bin.
  - `scrub` (`true`), `scrub_days` (`7`), `scrub_files_per_minute` (`4`): the weekly integrity check.
  - `client_certs_loopback` (`false`): also require a device certificate from the hub PC's own browser.
- To set a new PIN, add `"pin": "your new pin"` and restart (it's hashed and removed from the file), or run `python stargate.py --set-pin`.

## What a paired device can do

When you pair a device you choose what it may do:
- **Full** (the default): browse every shared folder, upload, download, copy, move, rename, rotate and delete (to the Trash, with Undo), star files and make albums. Folders in `readonly_shares` it can only read.
- **View-only**: browse, view, search, Save, Share and Save as ZIP. It can't change or delete anything, pair or manage devices, release held files, read the shared clipboard or change settings. Good for a TV, a tablet the kids use, or a relative's phone. The hub checks this on every request, not just the page.

**Menu › Devices** groups what's signed in by where it is: browsers on the Gateway (hub) itself, browsers on each linked computer, and phones and tablets. The line at the top says how many computers and how many phones or other browsers that is, and **How Stargate counts devices** explains it. Signing in again on the same computer with the same browser (with the PIN, from the start script, or from a linked computer's **Open my Gateway**) reuses that device instead of adding a new one; a plain pairing code always makes a new device with the role it was made for. An entry that looks like an older copy of the same phone (same name and kind, unused for two weeks) is marked *Probably an old copy of …* so you can remove it. **Menu › Devices** also shows each device's role, and you can change it there (PIN). The shared clipboard is a separate switch per device, off for newly paired devices (see *Shared clipboard*).

### Folder access per device

On top of Full or View-only, any device can have its own rule for any shared folder or sub-folder: **Edit**, **View** or **Hidden**. Open **Menu › Devices › Folder access** next to a device to see every folder at once, or right-click a folder › **Who can see this…** to see every device for that folder. **Default** means the folder follows the device's role. A rule can only narrow what the device may do (Edit on a View-only device still means View), the closest rule wins (a folder set to View can have an Edit sub-folder), and **Hidden** hides the folder and everything inside it: it doesn't appear in the folder, in searches, on the network drive or in ZIPs, and opening it by its address looks the same as a folder that doesn't exist. Rules work the same for folders on linked computers. Changing them needs the PIN and is listed in Activity.

Owner-level actions need the **PIN typed again** on that device within the last 5 minutes. The page asks when needed:
- making a pairing code, removing or renaming a device
- linking or unlinking a computer, and letting the hub browse the Android phone's folders
- making a network drive password
- releasing a file the virus check couldn't check
- approving a hub handover, changing what happens to offloaded originals
- Google Drive sign-in and settings, and turning device certificates on or off
- changing a device's role or clipboard access, making a guest link
- opening or clearing the activity log, deleting from the Trash for good, approving an offload rule's dry run

So someone who picks up your unlocked phone for a minute can look at files, but can't pair a device of their own or lock you out.

**How long a device stays signed in:** 30 days after it was last used, and 180 days at most. Then it asks for the PIN again. Signing back in keeps the same device, with its name, Inbox and certificate. Remove a lost device under **Menu › Devices**: its connections are cut at once.

## Using the hub

- **The Starmap.** The home page is a 3D map of your Stargate: the Gateway (the hub) as the star in the middle, its station ring (Cargo hold = storage, Airlock = landing zone, Docks = external drives), linked computers as planets, phones as shuttles, cloud accounts as stars, wormholes (pipelines) and cargo in transit. Drag to turn it, scroll to zoom, click anything to see it and jump there. **Hide map** folds it away. It's drawn in this browser with three.js, which ships with Stargate (`static/vendor/three`), so nothing loads from the internet. It's drawn as a glowing hologram wire chart. On a browser without WebGL it shows a plain list instead.
- **Theme names.** Pages use the space names (Starmap, Planets, Shuttles, Arrivals, Airlock, In transit, Wormholes, Stars, Cargo hold, Off-world mode, Portals, Visitors, Flight log, Systems). Turn on **Plain names** in the menu to see Overview, Linked computers, Phones and tablets, Inbox, Landing zone, Transfers, Pipelines, Cloud accounts, Storage, Away mode, Shared clipboard, Guest links, Activity log and Health instead.
- **Every device in one place.** The sidebar (on a phone, the Devices tab) lists this PC and every linked computer, each with its own colour, online dot and folders. Click a device's name to fold its folders away. The overview page shows them all as cards.
- **Light and dark.** It follows your device's setting by default. Pick Auto, Light or Dark at the bottom of the sidebar (on a phone: More › Theme). The choice is saved on that device only.
- **Grid or list.** Switch with the buttons above the files; sort by Newest, Name or Size.
- **The date bar**. On a computer with a mouse, the bar at the right edge of a folder shows where you are: years when sorted by Newest, letters by Name, size bands by Size. Point at it or drag it and a bubble says the month ("June 2023"); click a year to jump there. On a touch screen the normal scroll bar stays, and a handle with the same bubble appears while you scroll. **Use the system scroll bar** (menu) turns it off.
- **Group by date**. The calendar button beside Grid/List puts a heading over each day ("Tue 3 June 2025") in the grid. It works when sorted by Newest.
- **The side panel**. On a window 1100 px wide or more, the panel on the right stays: it sums up the folder (what's in it, how big, which dates) when nothing is selected, shows the file when one is, and shows the selection (thumbnails, total size and the same buttons as the selection bar) when there are several. The files never change width as you click. Its **Hide** button tucks it into a thin edge. On narrower windows and phones it shows only while a file is selected, as before.
- **Coming back from a photo** is instant: closing the viewer doesn't reload the folder or move it, on the hub, a linked computer, Drive or the VM.
- **Filter a folder.** The box above a folder's files (or **Ctrl+F** / ⌘F while in it) shows only names with the words you type, in that folder. *Search everywhere* takes the same words to the full search.
- **Search everything.** Press **Ctrl+K** (⌘K on a Mac) or `/` anywhere, or use the Search tab on a phone. See *Search* below.
- **Fold the sidebar** to a strip of icons with **Ctrl+B** (⌘B) or the button at the top left. Hover an icon to see its name.
- **Undo.** Deleting and renaming show a notice with **Undo** for a few seconds. Press `?` to see every keyboard shortcut.
- **Transfers.** Uploads show a live panel with speed, time left, a speed graph and each file's progress, including the virus check. The Transfers page (sidebar or tab bar) shows the full list.
- **Favourites and albums.** Star a photo or file in the viewer (☆) or from its menu; **Favourites** in the sidebar (and among the smart searches) lists them from every device. Select photos and choose **Add to album** to make albums that mix files from any computer. They're lists, not copies: the files stay where they are, and stars and albums follow files you rename or move through Stargate (and, once the file's fingerprint is known, files renamed outside it).
- **Save as ZIP.** Select files or folders, or open an album, and choose **Save as ZIP**. It shows the number of files and total size first, then downloads one ZIP built as it goes (nothing extra is stored on the hub). Photos and videos go in as they are, keeping their details.
- **Trash.** Anything deleted through Stargate (from the page, the network drive or a linked computer's read-write folder) goes to the **Trash** page, which shows the name, where it was, which device deleted it, when, and the size. **Restore** puts it back; **Delete permanently** needs the PIN. After 30 days items move on to that computer's own Recycle Bin.
- **Rotate.** In the photo viewer, the rotate buttons turn the photo on the computer where it lives. JPEGs only get their rotation flag changed, so the picture isn't recompressed.
- **Back where you were.** Closing a photo, or coming back to a folder, scrolls to the last photo you looked at. On a phone, tapping the left or right third of a photo goes back or forward, like a swipe. **Show in folder** (viewer, from search or Favourites) opens the folder that holds the file, on any device.
- **Guest links.** Right-click a folder (or open an album) and choose **Share with a guest**. Pick how long it works (1 hour, until tonight, 24 hours) and whether they may download everything as a ZIP. You get a QR code and a link. The guest sees only that folder or album, read-only, and nothing else on your hub; they must be on your home network. The link stops by itself at the time you chose, even mid-download, and you can stop it early under **Devices › Guest links**. Photos keep their details, as with any copy.
- **One-time links**. Right-click a file or a folder and choose **One-time link…**. The first phone or computer to open the link is the only one that can (anyone else gets "already used", and the Activity log notes the try); it stops working as soon as the download finishes, or at the time you chose, whichever is first. A file downloads as itself; a folder can be looked through and then downloads as one ZIP. A download that drops can be tried again from the same device until it completes; a player asking for a part of the file doesn't use it up. Home network only, like every guest link. For sharing beyond your network, see *Sharing beyond home with Proton Drive*.
- **Drop links: let a visitor send you files.** Under **Devices › Guest links**, press **Ask a visitor for files…**. Pick how long it works, how much they may send (100 MB, 1 GB or 5 GB) and, if you like, a name. They scan the QR code (or open the link) on their phone or laptop, on your home network, and choose files to send; they see only what they sent themselves, never anything on your hub. Only the first device to open the link can use it, and it ends when they press **Done**, at the time you chose, or when you press **Stop**. What they send waits, unopened, until you press **Accept** (or **Decline**, which deletes it unopened) next to the link. Accepted files go through the virus check in the Airlock, like any arrival, into a new folder under **Drops** in your upload folder (for example *Phone uploads › Drops › From Sam 2026-12-22*). Tick **Accept what they send by itself** to skip the waiting step; the virus check still runs. Stopping a link that has files waiting keeps them waiting for you.
- **Activity log** (sidebar, PIN): what happened on the hub, newest first: pairings and removals, role and clipboard changes, guest links, deletes and restores, landing-zone releases, offload runs, hub handover, Google sign-in and settings. It's kept only on the hub PC (`.secrets/activity.jsonl`, up to about 4 MB) and never sent anywhere. **Clear activity log** starts it fresh (the new log's first line says who cleared it).
- Phones get the same features with a bottom tab bar (Devices, Search, Transfers, More) and a round upload button.

## Search: find anything on any device

The hub keeps one search index of every shared folder on every device: file and folder names, where they are, sizes, dates, the date a photo was taken (from the camera's own record), and, if you turn it on, the words inside documents (text files, Word, Excel, PowerPoint, OpenDocument and PDF). The index lives only on the hub, in `.secrets/search.db`.

- **Ctrl+K / ⌘K** opens a quick search box over whatever you're doing. Type and the best matches from every device appear as you type, with photo thumbnails. It also jumps to any folder or page and runs actions (Upload here, New folder, Theme…). Arrow keys and Enter, or click.
- **The Search page** (sidebar › *Search*, or the Search tab on a phone) adds:
  - **Filters** for Type, Device, Date and Size, each with a count of how many results it would give.
  - **Smart searches:** Recent, Photos, Documents, Large files and **Duplicates** (the same file, by name and size, in more than one place, with how much space the extra copies use).
  - **Results** that show which device each file is on, the folder it's in, and the matching lines from inside documents. Files on a computer that's switched off still show (greyed out), so you know where they are.
- **Type it the way you'd say it.** The hub turns plain words into filters and shows what it understood as chips you can remove with ×:
  - `photos from july on laptop` → Photos, July, On Laptop
  - `tax pdf 2025`, `screenshots this week`, `videos over 1 gb`, `budget -old`, `"exact words"`
  - Exact filters work too: `type:photo` `ext:pdf` `on:laptop` `in:School` `size:>100mb` `after:2025-06` `before:2026` `sort:big` (also `new`, `old`, `small`, `name`) `is:folder`.
- Right-click a result for Open, **Show in folder**, Copy to…, Delete and the rest.
- **Privacy:** by default the index holds only names, folders, sizes and dates, never what's inside your documents. To search the words inside documents too, turn on **Search inside documents** under **Menu › This computer** (or set `"index_contents": true`). That copies their text into `.secrets/search.db`, which is readable only by your account. Turning it off deletes the stored text. For linked computers you also need `"index_linked_contents": true` on the hub, *and* the laptop must allow it (`"share_contents_for_search"`, on by default). Nothing leaves your network. Delete `.secrets/search.db` any time; it's rebuilt.
- **Big or odd files can't swamp the PC:** text is read from a document only up to a few MB per part and 64 KB of text per file, and PDFs up to 60 pages.

### Smart search: photos by what's in them

Search can also find photos by what they show, not only by their names: type `dog on the beach`, `sunset` or `food` and matching photos appear in a band above the normal results ("Photos that look like…"), best first, with **Show all** for more.

- It's **off until you turn it on**: Menu › This computer › **Smart search**. Turning it on downloads about 630 MB once (three Python packages and Google's SigLIP model, each file checked against a fingerprint kept in Stargate's code) into `.cache/smart/` in Stargate's folder. Turning it off deletes all of it.
- Your photos never leave the PC. The hub looks at each photo itself, on the graphics card if it can (an AMD, NVIDIA or Intel card through DirectML), otherwise on the processor, and keeps what it learnt in `.secrets/smart.db`.
- It works only while **nobody is using the PC** (2 minutes without keyboard or mouse, and no game or film filling the screen) and the hub isn't busy, so it never slows a game or your work. The setting shows how far it has got.
- Linked computers send the hub a small copy of each photo and keep nothing.
- The band follows the search's filters (`red car on laptop`, `sunset 2024`, `beach in:Holidays`) and each device's folder rules. Words that are filters (`photos`, `screenshots`, `pdf`, dates) aren't sent to the model.
- **In a folder** too: type into *Filter this folder* and, above the folder's own name matches, a band shows the photos in that folder and the folders inside it that look like the words.
- How strong a match must be to show: `smart_min` in config.json (default 0.003; higher shows fewer, surer matches).
- **Similar photos** (a smart search on the Search page) finds sets of photos that look nearly the same and were taken within 15 minutes of each other: bursts, retakes and edited copies. In each set, Stargate suggests the one to keep: the sharpest (measured on the hub's own photos), then the biggest file. Tick **Keep** on any others you want, then **Move the others to the Trash** for one set or **Clean up every set** for all of them. They go to the Trash with Undo, like any delete. How alike photos must be is `similar_min` in config.json (default 0.93; higher finds fewer, closer matches), and how far apart in time `similar_window` (seconds, default 900).

### Text in photos and scans: find the words in pictures

Search can also find the words *inside* pictures: a confirmation code in a screenshot, the shop on a receipt, the name on a sign or a whiteboard, and the text of scanned PDFs. Type the words as usual (`QX7R2P`, `hardware receipt`, `lease oak avenue`); a match shows with the line it was found in, like a document's.

- It's **off until you turn it on**: Menu › This computer › **Text in photos and scans**. Turning it on downloads about 115 MB once (two Python packages, and PaddleOCR's three small text models taken from the RapidOCR package on PyPI, each file checked against a fingerprint kept in Stargate's code) into `.cache/ocr/` in Stargate's folder. Turning it off deletes all of it, and every word it found.
- Your pictures never leave the PC. The hub reads each one itself, on the processor, and puts the words in its search index (`.secrets/search.db`) beside the file's name. **Info** on a photo shows the words it found, with **Copy the text**.
- Like smart search, it works only while **nobody is using the PC** and the hub isn't busy. The setting shows how far it has got. A typical photo takes under a second; a full page of small print a few seconds.
- What it reads: photos and screenshots the viewer opens (JPEG, PNG, WebP, BMP, HEIC) on the hub and on linked computers, which send the hub a 2048 px copy and keep nothing (a linked computer needs this version of Stargate; until then the setting names it). Phones' photos are read once they're backed up to the hub. **Scanned PDFs** on the hub are read too while **Search inside documents** is on, because they're documents: only pages with no text of their own, up to 20 pages per file.
- It reads printed English and Chinese best, and other languages written in the Latin alphabet mostly, though accents may be lost. Handwriting, very small text and text at a steep angle are often missed, and a word can come out misspelt, so search for a distinctive word or two rather than a whole sentence.
- The words in photos stay when Search inside documents is turned off (they belong to this setting); a scanned PDF's words go with the rest of the documents' text.

## Timeline: everything, newest first

**Timeline** in the sidebar shows every file on the hub and on linked computers in one long grid, newest first, with a heading for each day. A photo's date is when it was taken (from the camera's record), anything else's is when it was last changed.

- Choose **All**, **Photos & videos** (the default), **Documents** or **Other**, and **Every device** or just one.
- The date bar at the right edge jumps to any year at once; the files for that day are fetched as you get there.
- Open a photo and swipe (or use the arrow keys) through the whole timeline: more are fetched as you go.
- It's drawn from the hub's search index, so it opens even when a laptop is switched off (its files show greyed out). Google Drive isn't in the index, so it isn't in the Timeline.

## On this day

The home page shows **On this day** when the hub has photos or videos taken on today's date in earlier years: a row for each year ("2 years ago"), newest first. Click one to open it and swipe through the rest. It's drawn from the date each photo was taken (the camera's own record), so it needs nothing turned on, and each device sees only the folders it may open.

## Places: photos by where they were taken (optional, off by default)

Turn on **Places** under **Menu › This computer**. The hub then reads where each photo was taken (most phone photos carry it) and names the town from its own list of about 144,000 towns and cities (`data/places.tsv.gz`, from GeoNames), with no map service and nothing sent anywhere. **Search › Places** shows every place with how many photos were taken there; open one to see them.

- A photo within about 50 km of a town gets that town ("Sintra, Portugal"); further out, the country; at sea, nothing.
- Positions and place names are kept only in the hub's index (`.secrets/search.db`). Linked computers send a photo's position only while Places is on. Turning it off deletes every position and name from the index.
- Photos you sent from the Android app with *photo locations* turned off have no position, so they aren't in Places.

## Away mode: phone and laptop without the hub

When you're away from your PC (on a trip, at school), your phone can talk straight to your laptop, with the same app and the same look.

1. On the laptop's Stargate page, turn on **Off-world mode** (*Away mode* with plain names on). It starts a small Stargate on the laptop.
2. Click **Pair a shuttle**, press **Show a pairing code** and scan it with the phone, once. The phone then opens the laptop's address (shown on the page) whenever you want.
3. Connect both to the same Wi-Fi, or turn on the **laptop's Mobile hotspot** (Windows) or the **iPhone's Personal Hotspot** and join it with the other device. No internet is needed.

What you get away from home:
- Browse, view, search and save everything in the laptop's shared folders from the phone.
- Send photos from the phone to the laptop: they land in **Away uploads** (`Stargate Away` in your home folder), after the same virus check. Other folders are read only from the phone in away mode.
- **When the laptop is home again**, the hub copies new files from *Away uploads* into `<your upload folder>/From <laptop> (away)/` through the landing zone, keeping their original dates and details. It checks again every 30 minutes and never copies a file twice. Turn this off with `"away_copy_back": false` on the hub.

The certificate, plainly: while it's at home, the laptop asks the hub for a certificate that covers only the hotspot addresses (192.168.137.1 and 172.20.10.1 to 14), the address the hub sees it on, and `<laptop name>.local`, so a phone that already trusts the hub trusts the laptop too. It lasts 30 days and renews itself while the laptop is home. Your phone's device certificate works on the laptop as well, so there's nothing more to install. On a network the hub's certificate doesn't cover, the laptop uses its own, and the phone shows a warning until you install the laptop's certificate once (the banner's **Set up this device** button). On Windows, allow Python through the firewall for **Private networks** when asked, and mark the hotspot or Wi-Fi as Private.

## Working with files like a file manager

**Tabs:** like File Explorer, each tab keeps its own folder (on any device), view and sort. Right-click a folder › **Open in new tab**, or middle-click it. Drag files onto a tab to move or copy them into its folder, or hold them there a moment to open it. Alt+1…9 switches tabs. On a phone, the number button in the top bar lists your tabs. Tabs are remembered in that browser only.

- **Right-click** a file, folder or empty space (on a phone, **press and hold**) for Open, Download, Copy to…, Move to…, Rename, Delete, New folder, Info and Select all.
- **Select several** with Ctrl-click (Cmd on a Mac) and Shift-click, or tick the boxes on a phone.
- **Drag and drop** files onto a folder or a device in the sidebar. On the same device they move (hold Ctrl to copy); to another device they're copied (hold Shift to move). Drop files from your desktop onto the window to upload them into the folder you're looking at.
- **Keyboard:** Ctrl+A select all, Ctrl+C / Ctrl+X then Ctrl+V to copy or move into the open folder, Delete, F2 to rename, Enter to open, Esc to clear.
- **Paste files and screenshots:** copy files in File Explorer or Finder, or take a screenshot, then press Ctrl+V (Cmd+V on a Mac) in an open folder on the Stargate page: they upload into that folder, through the same duplicate check as any upload. A screenshot is named by the time it was pasted (*Screenshot 2026-12-22 14.05.09.png*). If you've copied or cut files inside Stargate, Ctrl+V pastes those first.
- **Notifications when work finishes:** tick **Menu › Notify me when work finishes** (per browser; the browser asks once whether Stargate may show notifications). While Stargate is in the background you then get a notification when a transfer or a wormhole finishes or needs a look, when your uploads from this device are done, or when another device has sent files. They're in fixed words, like *Transfer finished*: they never name a file, folder, device or wormhole, because a notification can show on a lock screen. Untick it to stop them.
- **Send to Stargate from a computer:** on Windows, turn on **Send to Stargate** (on the hub: *This computer*; on a linked computer: its own Stargate page). Then right-click files or folders in File Explorer › **Send to** › **Stargate**. On any computer, the same from a terminal: `python stargate.py --send FILE_OR_FOLDER ...`. From a linked computer they go to the hub, into *<upload folder> › From <that computer's name>*; on the hub itself into *From <hub name>*. Folders keep their folders inside; hidden files are left out. Each file is checked against its fingerprint on arrival and goes through the virus check like any other. Stargate must be running on that computer.
- **Share to Stargate from another app:** once Stargate is installed as an app on a phone or computer (the browser's *Install* or *Add to Home screen*), it shows up in the share sheet. Share photos or files to it and Stargate opens with them ready to upload to the folder you last had open (or your upload folder). Shared text or a link can go on **Portals**. What you share is held only in the browser's memory until the page takes it, never on disk. If Stargate says *Nothing arrived*, open it once, then share again.
- Deleting always sends files to the **Recycle Bin** of the computer they're on, so nothing is lost by a slip.
- **Click** a file to see a preview and its details on the side; **double-click** (or Enter) opens it. Clicking anywhere outside an open file closes it, and the file you had open stays highlighted so you can see where you were. In selection mode, clicking empty space ends the selection.
- **List or grid:** the switch at the top of every folder. This browser remembers your choice for every folder.
- **Live folders:** a folder you have open updates by itself. Files a phone is backing up, a wormhole is copying, another device is saving, or someone saves over the network drive appear (with a short glow) and deleted or renamed ones fade out, usually within a second. Your selection, the file open on the side and where you've scrolled to stay as they are. A linked computer's folder updates every few seconds while it's open; Google Drive folders don't update by themselves (that would ask Google all the time), so use Refresh there.
- **Folder sizes:** every folder shows the size of everything inside it, all the way down, so a parent folder's size includes its sub-folders. Big folders count in the background and show *≥* and *still counting* until done; a change made through Stargate counts again at once, other changes within 2 minutes.

### Making and editing text files

On the hub (and in *This PC*), right-click empty space › **New text file**, or right-click a text file › **Edit**. The editor is plain text (notes, Markdown, code, CSV, settings files, up to 2 MB). **Save** keeps the file's line endings and encoding, and keeps the version before your edit with the file's other versions for 30 days (see *Older versions of a file*). If the file changed somewhere else while you were editing, Stargate says so instead of overwriting it. Every save goes through the landing zone's virus check before it's written. View-only devices, read-only folders and files on linked computers can't be edited here (copy a file to the hub to edit it).

### This PC: the whole computer, on the computer itself

On the hub, the sidebar has **This PC**: every drive and folder on the computer, like File Explorer, for picking folders to share, to copy from or to set up wormholes (pipelines). It only shows in a browser on the hub computer itself, signed in as a Full device, and never in away mode; phones, other computers and View-only devices never see it, and the hub refuses their requests whatever they ask for. Stargate's own key folder (`.secrets`) is always hidden. Turn it off under **Menu › This computer › This PC**.

Drives are remembered for two minutes and looked at again quietly after that, so This PC opens at once; after plugging a drive in, press **Check drives again**. A whole drive shows how full its disk is instead of adding up every file on it. Right-click a folder in This PC › **Share this folder…** to make it a shared folder (PIN), without copying anything.

### Pinned folders

Right-click any folder › **Pin to the sidebar**, and it sits at the top of the sidebar on every device that may open it. Hover a pin and press its × to unpin it.

## Sending, queuing and scheduling

- Every copy or move between devices becomes a job on the **Transfers** page. Jobs run one at a time, in order, and you can **Pause**, **Resume**, **Cancel**, **Retry** or **Remove** each one.
- **Choose when:** the Copy to / Move to window offers **Now**, **Tonight (1 AM)** or **Pick a time**. Scheduled jobs wait on the hub, so the device you started them from can be switched off. **Start now** runs one early.
- Jobs survive a restart of the hub. A job that was cut off starts again and skips the files it had already finished.
- Uploads from a browser start right away (the browser has to stay open to send them), but they resume where they left off if Wi-Fi drops or the phone sleeps.

### Keep the hub awake during work (optional, off by default)

A PC that goes to sleep by itself stops a "Tonight (1 AM)" job, a wormhole or an automatic backup halfway; it carries on when someone wakes the PC. To stop that, turn on **Keep awake during work** under *This computer › Privacy and features*.

- While a transfer is running, waiting its turn or scheduled for later, a wormhole run is waiting for a computer or drive, or an automatic backup is being written, Stargate asks the PC not to sleep by itself. As soon as there's nothing left, the PC sleeps as usual.
- The screen can still turn off. Closing a laptop's lid, or choosing Sleep yourself, still puts it to sleep. Stargate never wakes a PC that is already asleep and never changes your power plan.
- How: on Windows, `SetThreadExecutionState`, repeated every 30 seconds while there's work; on a Mac, `caffeinate`; on Linux, `systemd-inhibit`. The Mac and Linux helpers end by themselves if Stargate stops.
- The setting is `keep_awake` in `config.json` (`false` until you turn it on). Turning it on or off is in the activity log.

## Older versions of a file

When a file on the hub is replaced or saved over, Stargate keeps the one that was there: after **Replace** in a copy, move or upload, a wormhole set to replace, a save in the text editor, or a save over the network drive. Open **Info** on the file: **Versions** lists each older one with when, why and which device, and **Save** downloads it to compare. **Put back** restores it, and keeps the file as it is now as a version too, so you can change your mind.

- They're kept in a hidden folder at the top of the shared folder, on the same disk, so keeping one takes no time and no extra space at that moment. Nobody sees that folder: not devices, the network drive or search.
- Each file keeps its 10 newest older versions (`versions_per_file`), each for 30 days (`versions_days`). After that they move on to the PC's Recycle Bin, as the Trash does.
- A file renamed through Stargate keeps its versions. Files on linked computers and in *This PC* have none: they go to that computer's Recycle Bin, as before.
- Turn it off under **Menu › This computer › Keep older versions** (PIN). Versions already kept stay until their time is up.

### A device that changes lots of files is paused

If a device's network drive saves over, renames or deletes 200 files within 5 minutes (a script gone wrong, or ransomware on a laptop that has the drive mapped), Stargate pauses that device's drive: it can still open and copy files, but can't change, add or delete anything. Diagnostics shows it as a problem, the Activity log notes it, and **Devices** shows the device with **Allow again** (PIN). Before you allow it, check that computer. What it deleted is in the Trash, and what it saved over has its older version in Info. Change the numbers with `guard_files` and `guard_minutes` in config.json, or turn it off under **Menu › This computer** (PIN). Deletes and Replace from the Stargate page itself are never counted: you confirm those yourself.

## Duplicates: same file or same name

Before anything is copied, moved or uploaded, the hub checks the destination:
- **The same file is already there** (same size and the same SHA-256 fingerprint, even under another name): it says so, and the default is **Skip**.
- **A different file has the same name:** you choose **Skip**, **Replace** (on the hub the old one is kept as an older version, see *Older versions of a file*; elsewhere it goes to the Recycle Bin), **Keep both** (the new one becomes `name (2).jpg`) or **Rename**. Tick **Do this for all** to answer once for a whole batch.

## Already on another device

Files show a small badge when an identical copy exists on another device: **On PC** on your laptop's files, **On Laptop** on the PC's files, and so on. Info lists every place a copy lives. The match is by content, not by name. The hub keeps a list of names and sizes for each device and only fingerprints files whose size matches, so it stays quick. Phones aren't checked, because nothing is stored on them through the hub.

## Integrity: how the hub keeps files intact

- **Never half a file.** Every file is written under a hidden temporary name in the destination folder, flushed to disk, checked, and only then renamed into place in one step, and the rename itself is flushed to disk too. After a crash there's no partial file; after a power cut you have the old file or the new one, never a mix (leftovers are cleaned up automatically). Settings, device lists and the transfer queue are saved the same way.
- **Replace never loses the old file.** If the old file can't go to the Recycle Bin, the replace stops and says so, instead of overwriting it.
- **Fingerprint checked end to end.** Each copy's SHA-256 is compared with the original's before it's put in place. Copies on the same PC are read back from disk and checked too (`verify_copies`). A file that doesn't match is thrown away and reported, never delivered. On the **Transfers** page, a finished copy or move shows a **green check** when every file it placed was checked this way. It's all or nothing: one file that couldn't be checked (with `verify_copies` off, or going to Google Drive, which gives Stargate nothing to check against), a problem, or a file held by the virus check, and there's no check.
- **Uploads in checked pieces.** Browser uploads go in 8 MB pieces, each with its own fingerprint. A damaged piece is refused and sent again, and a dropped connection resumes from the last good piece. The whole file is checked once more at the end.
- **The virus check is checked too.** The landing zone fingerprints a file when it arrives and again before delivering it, so nothing can be swapped in between.
- **Encrypted on the network.** Everything travels over HTTPS with the hub's own certificate, which also detects any change in transit.

### Weekly integrity check

Disks can slowly damage files without anyone touching them ("bit rot"). Once a week, each computer re-reads its own shared files, a few a minute and only while nothing else is going on, and compares each one with the fingerprint (SHA-256) it recorded before.
- If a file's size or date changed, it was edited: the new fingerprint is simply recorded.
- If the **size and date are the same but the contents differ**, the file changed without being saved. That's what disk damage looks like, and you get a banner and a list on the Storage page: the file, the computer, the fingerprint expected and found, and when it was last known good.
- It only reports. It never changes, deletes or restores anything: restore the file from a backup if you have one, then dismiss the warning.
- On a big library the first full pass takes a while (about 40,000 files a week by default). Set `"scrub_files_per_minute"` higher to go faster, or `"scrub": false` to turn it off.

## How fast is it?

Your home network is almost always the limit; the hub itself is much faster.

| Link | Realistic speed | 1 GB video | 100 phone photos (~300 MB) |
| --- | --- | --- | --- |
| Wi-Fi 5 (most phones/routers) | 20–50 MB/s | 20–50 s | 6–15 s |
| Wi-Fi 6 / 6E, close to router | 50–100 MB/s | 10–20 s | 3–6 s |
| Gigabit cable | ~110 MB/s | ~9 s | ~3 s |

The hub itself is faster than any of these. Measured with the hub talking to itself (so the network isn't involved), on a 4-core Intel Xeon 2.1 GHz test machine running Linux and Python 3.13, with 200 MB files and no virus scanner: uploads (checksummed, through the landing zone) at 337 MB/s, downloads at 479 MB/s, listing a folder in about 45 ms. A desktop PC with an SSD should do at least as well. Run the same script on your own hub PC for its numbers. Real virus scanners like Defender add roughly a second per large file.

What makes browsing feel quick:
- **Thumbnails** are 400 px JPEGs made once and cached; big photos are decoded at reduced size (about 50 ms each), several at a time.
- **Photo viewer** shows the blurry thumbnail instantly, then a 2048 px preview (typically 200–400 KB instead of a 5–12 MB original). "Full resolution" loads the original only when you ask. The next and previous photos are loaded in the background. Previews never include the photo's hidden details.
- **Videos** stream; they start playing before they finish downloading. From a linked laptop they arrive in 8 MB pieces.
- **Uploads** send 3 files at a time, which fills Wi-Fi better than one by one. Keep the phone's screen on for big batches.

## How much does it use?

Stargate is meant to run in the background all the time, so it's built to sit still when nothing is happening. Its background checks are small: whether a scheduled transfer or pipeline is due, which drives are plugged in (every 5 seconds), the folders a pipeline watches, keeping the search index current, and the weekly integrity check at a few files a minute.

**Measured** on a Linux cloud test machine (4-core Intel Xeon at 2.1 GHz, 16 GB RAM, Python 3.13). This is **not your PC**: Windows counts memory a little differently and Python on Windows tends to use a bit more, so treat these as a guide. A test hub with 4,300 files in a shared folder (all indexed for search) and a linked computer sharing 1,000 files, read from outside both programs once a second:

| | Hub | Linked computer |
|---|---|---|
| **Idle** (5 minutes, nothing happening) | 0.1 % of one core on average, peaks of 1 %; 104 MB of memory | under 0.1 % of one core, peaks of 1 %; 80 MB |
| **Copying a 1.5 GB video** from the laptop to the hub (11 s, 144 MB/s, with SHA-256 checks and a virus scanner stand-in) | 49 % of one core on average, 100 % at peak; up to 115 MB | 24 % on average, 75 % at peak; 80 MB |
| **Answering 100 searches** in 4 seconds | 17 % on average; 118 MB | not involved |
| **Afterwards** (30 s later) | back to 0.4 %; 118 MB (Python keeps memory it has used) | back to under 0.1 %; 80 MB |

In other words: idle, it costs about as much as a tray icon (roughly 100 MB of memory and no measurable processor time). While copying, it uses at most one core of your processor, so the computer stays usable. A real virus scanner such as Windows Defender adds its own work on top while files are checked.

**Your own numbers** are on the Storage page: for the hub and each linked computer, what the Stargate app uses right now, when idle and while working, over the last hour (measured by the app itself every 10 seconds). "Working" there includes the first minute after starting.

## Linked computers: see your laptop's folders from the hub

A laptop (or any other computer) can share chosen folders *into* the hub. They show up on the hub's home screen as **Folders on <laptop name>**, and from the PC's browser or your phone you can browse them, see photo thumbnails, open photos, videos and documents, read every file's details with **Info**, and search them, all without copying the files onto the PC.

**Set up the laptop (once):**
1. Copy the Stargate folder onto the laptop (the same download) and install Python, as in step 1 above.
2. On the laptop, start Stargate (`start-windows.bat`, `start.command` or `start.sh`) and choose **Join my hub**.
3. On the hub, in the browser, open **Menu › Devices › Link a computer** and copy the link code. It works once, for 10 minutes, and asks for the PIN.
4. Paste it into the laptop's Stargate page, give the laptop a name, and click **Link**. The laptop makes its own certificate and the hub signs it; it renews itself every year.
5. Click **Add folder…** for each folder the hub should see. You can rename or remove them at any time.

The laptop's page shows whether it's connected and lets you:
- **Open the hub in my browser**: opens the hub on the laptop already paired, with no PIN or QR code. Use it to browse the PC's folders from the laptop.
- **Trust the hub's certificate**, so the laptop's browser shows no warning.
- **Disconnect / Connect**: pause sharing, and start it again.
- **Start Stargate when I sign in**: starts it minimized whenever you log in.
- **Sync my clipboard with my other devices** (see *Shared clipboard*).
- **Unlink** the laptop from the hub.

Sharing runs in the background, with or without the page open, until you press **Disconnect** or **Stop Stargate**.

Prefer a terminal? `python stargate.py --link FH1-…` (the hub shows the full command), `python stargate.py --share "C:\Users\you\Documents\Projects" --as "Projects"`, then `python stargate.py`.

**What the hub can and can't do with the laptop's folders:**
- It can list them, show thumbnails, stream files for viewing, read metadata and search names. Nothing is saved on the PC while you look. Files are sent with "don't store" instructions, and videos are streamed in 8 MB pieces.
- Each shared folder is **Read only** (the default) or **Read-write**. Read only: the hub can look and copy files *from* it, but can't change anything. Read-write: the hub can also send files *into* it and create, rename, move and delete there. Choose per folder on the laptop's Stargate page (**Edit** on the folder) or with `--share FOLDER --writable`. A lock icon marks read-only folders.
- It can't see any folder you didn't share. The laptop checks every request itself and refuses changes to read-only folders.
- Files sent *to* the laptop are virus-checked in the hub's landing zone first, then the laptop fetches them, checks their fingerprint and puts them in place. Deletes on the laptop go to the laptop's own Recycle Bin.
- **Copy to…** brings files over, through the landing zone and the virus check like everything else.
- Purge isn't offered for laptop files. Copy the file to the PC first, or run Stargate on the laptop itself.

**Privacy and the network:** the laptop opens **no ports** and needs no firewall change. It connects out to the hub, on your home network only, and refuses a hub address that isn't private. It checks the hub's certificate against the fingerprint in the link command, so another device pretending to be your hub can't fool it. The hub stores only a hash of the laptop's key.

**Stopping or removing it:** press **Disconnect** on the laptop's page to stop sharing for now (its folders show as offline). Remove it for good with **Unlink**, either on the laptop's Stargate page or under Menu › Devices on the hub. Unlinking also cancels the laptop's certificate. If the hub PC's IP address changes, link the laptop again with a new command.

## Landing zone (virus check)

Every file that arrives from another device lands in a holding folder on the PC first. A virus scanner checks it there, and only clean files move on to the folder or Inbox they were sent to. This covers uploads from a phone or laptop, files sent from one device to another, and files sent from the PC's folders to a device's Inbox.

- **Clean** files are delivered right away, usually within a second or two, with their original details and date.
- **Flagged** files stay in the landing zone. You see them under **Menu › Landing zone** (and a red card on the home screen), where they can only be deleted, never opened or released.
- **Couldn't be checked** (no scanner, or the scan failed): the file is held. You can **Check again**, or **Release** it if you trust where it came from.
- **Live:** leave the Airlock open while a phone backs up and you see each file arrive, get checked and move on. Files delivered in the last 2 minutes are listed under **Just landed** with where they went.

**Which scanner:** on Windows the hub uses **Microsoft Defender**, which is already on your PC. Nothing to install. On a Mac or Linux PC, install the free open-source **ClamAV** (`brew install clamav` or `sudo apt install clamav`), and the hub finds it automatically. ClamAV also works on Windows if you prefer it to Defender.

**Network drive:** a file saved over the drive is written under a hidden name next to its final place, checked, and only then put in place, so it never appears unchecked. Until then other devices see the old version (or nothing). The save takes as long as the scan (about a second with Defender). If the scanner flags it, or it can't be checked, it isn't saved: the program shows a save error and the file waits in the landing zone like any other.

**Privacy note for Defender:** the scan itself runs on your PC. But Defender's own settings decide whether it also checks with Microsoft's cloud, and *Automatic sample submission* can upload a suspicious file to Microsoft. This applies to every file on your PC, not just the hub's. For the most private setup, open **Windows Security › Virus & threat protection › Manage settings** and turn off **Automatic sample submission**. You can leave cloud-delivered protection on (it sends file fingerprints and details, not whole files) or turn it off too, at the cost of slower detection of brand-new threats. ClamAV never uploads files. It only downloads virus-signature updates.

## Network drive (laptops and desktops)

Your shared folders can also show up in **File Explorer** or **Finder** like a USB drive, so you can search, open and edit files in any program. It's **off** until you turn it on: turn on **Network drive** under the hub's **Menu › This computer** (the hub restarts by itself), or set `"network_drive": true` in `config.json` and restart. Then, on the laptop, open the hub in the browser and choose **Menu › Open as a network drive**. That page gives the address, a user name and a drive password for that laptop (it asks for the PIN), with step-by-step instructions for Windows and Mac.

- It uses the same encryption as the web app and only answers devices on your home network. Each device has its own drive password, and removing the device under **Devices** also disconnects its drive.
- **A drive password can change every shared folder** except those in `readonly_shares`. Make folders read only there if a laptop should only look.
- **Certificates:** the drive also asks for the laptop's device certificate (install the browser's certificate in the computer's own store: the certificate page shows how). Windows' built-in drive should use it, but this hasn't been tested yet. If File Explorer can't connect, set `"drive_client_cert": false`, or use rclone, which takes `--client-cert` and `--client-key`.
- Files deleted from the drive go to the hub PC's **Recycle Bin**. Hidden files stay hidden.
- Windows' built-in drive support stops at 50 MB per file unless you raise the limit (the setup page shows the one-line command). Microsoft has also marked that built-in feature as deprecated, though it still ships with Windows 10 and 11. For big files or extra speed, use the free open-source **rclone** with WinFsp instead:
  ```
  rclone obscure "YOUR-DRIVE-PASSWORD"      (copy what it prints)
  rclone mount :webdav: H: --webdav-url https://192.168.1.42:8766/ --webdav-user device-xxxxxxxx --webdav-pass PRINTED-VALUE --ca-cert Stargate.crt --vfs-cache-mode writes
  ```
- The drive runs on port 8766 (`drive_port`). Set `"network_drive": false` to turn it off.

## Viewing files in the browser

Photos open fitted to the screen. Zoom with the mouse wheel (it zooms around the pointer), drag to move around a zoomed photo, double-click to switch between fitted and actual size, or use **+**, **−** and **0**. On a phone, pinch and swipe as usual. A film strip of the other files in the folder runs along the bottom on bigger screens.

Click or tap a file to open it in the viewer. Arrow keys or a swipe go to the next one.

- **PDF:** every page, with zoom and page numbers. Uses Mozilla's pdf.js, served by the hub itself.
- **Word, PowerPoint, OpenDocument:** the words, headings, tables and pictures, without the exact layout (Save it to see it exactly as made).
- **Excel, ODS and CSV:** a table with a tab for each sheet.
- **Markdown** shown formatted, with a *Source* button; **text and code** with line numbers and wrapping.
- **ZIP:** the list of what's inside, with sizes.
- **Audio:** MP3, M4A, AAC, WAV, FLAC, Ogg and Opus.
- **iPhone HEIC and camera RAW** (NEF, CR2, CR3, ARW, DNG and more) are shown as normal pictures, made on the computer that holds the file. HEIC needs the `pillow-heif` package, which the start script installs.
- **Videos a browser can't play** (AVI, WMV, older MKV and similar) say so and offer **Save**, to play them in an app on that device such as VLC.
- **Audio** (MP3, M4A, AAC, WAV, FLAC, OGG, Opus) opens in the gate player: the ring fills as the track plays and the sound is drawn around it; click or drag the ring to jump. Play/pause, back and forward 10 seconds, previous and next track, a position slider and volume (remembered on that device). Keys: Space or K play and pause, J and L skip 10 seconds, M mutes; the phone's lock screen and keyboard media keys work too. At the end of a track the next one in the folder plays. With reduced motion turned on, the rays stay still.

### What viewing leaves behind

**Opening a file to look at it doesn't save it.** Saving does. Only Save, Download, files sent to a device's Inbox and the folders you share keep files; viewing never touches those.

- Everything a computer keeps only because someone looked at a file is in one folder, `.cache` inside the Stargate folder, readable only by your own account (like `.secrets`): `thumbs` (grid thumbnails) and `view` (previews, playable copies of videos, Google Drive files fetched to read).
- **Closing the viewer** deletes that file's preview, playable copy and fetched copy on the computer that holds it, straight away (a conversion still running is stopped). Anything unused for 15 minutes goes too (a phone that closed its tab without saying so), and **every start** sweeps the whole `view` folder, so a crash leaves nothing behind for long.
- **Thumbnails** are kept between sessions. They're stored encrypted (AES-256-GCM, key in `.secrets/cache.key`).
- **Medium images** are kept too: the 2048-pixel copy the photo viewer shows, so a photo opens at once instead of being resized every time. They're encrypted the same way, in `.cache/medium`, and made ahead of time in the background for the hub's photos (and for photos in linked-computer or Drive folders you open, never whole libraries). On a typical library they add about 15% to the photos' size. They're deleted with their photo, don't count toward the limit below, and the **Storage** page shows their size with a **Clear**. To go back to the old way (made while viewing, deleted when the viewer closes), turn off **Keep medium images** on *This computer*, which also deletes the ones already made.
- Previews are made in memory and stored encrypted. Videos stream, so watching one leaves no copy.
- Everything in `.cache` counts toward one limit, 500 MB by default (change it on the **Storage** page, PIN needed). Past it, what was used longest ago goes first.
- The **Storage** page has a *What viewing leaves behind* card for each computer: viewing copies, thumbnails and what's in Inboxes, each with its own **Clear**. Clearing also clears this browser's own cache.
- The Android app clears its own web cache each time it starts, and has **Clear cache** in its menu.
- Deleting is ordinary deleting: files are removed from the disk's folder listing at once. Stargate doesn't overwrite them first, because on SSDs and journaling file systems that can't be guaranteed.

Documents are read on the computer that holds them, so a laptop's file never has to be copied to the hub to be viewed. That computer's readers do process the file's contents, so viewing a file that came from somewhere untrusted runs those readers on it there; nothing in the file is ever run as a program.

## Storage: free space, folder sizes and limits

**Menu › Storage** shows, for every computer:
- each drive with how much is free,
- what's using the space (photos, videos, documents…), the shared folders by size, and the biggest files,
- how much space likely duplicate copies take, with a link to review them,
- a small line of each drive's free space over the last 90 days (one point a day), so you can see when space went,
- how much Stargate's own folders take on the hub (landing zone, caches, search index, Trash, `.secrets`),
- the integrity check's results, and each offload run's report,
- how much memory and processor time the Stargate app uses on that computer: right now, when idle, and while working, over the last hour (see *How much does it use?*).

Click a folder to look inside it, sorted by size.

**Only one copy** (beside the computers) lists the shared folders with files that exist in one place only, biggest first: how much of each has no copy on another computer or another disk. Those are the files a broken disk or a lost laptop would take with it. **Back up…** opens a new wormhole from that folder, ready to point at a drive or another computer. A copy counts when the same file (same size, then the same SHA-256 fingerprint) is on another computer or on another disk of the same one; a second copy on the same disk doesn't. Fingerprints are worked out in the background, so a big library can show *still checking* for a while. Google Drive isn't counted, and a computer that has been off since the hub started isn't either (the card names it).

**Nothing is copied that won't fit.** Before any copy, move, upload or offload starts, the hub checks that the destination has room and still leaves 1 GB free (`"min_free_mb"` in `config.json`). If not, it says so straight away instead of failing half-way.

**Folder size limits.** On a folder's Storage page, click **Set a limit**. From 90 % full the folder shows a warning; a file that would take it past its limit is refused (an upload waiting in the landing zone stays there until there's room). Limits for a laptop's folders are set on that laptop, on its Stargate page (**Edit** on the folder, *Size limit*), so each computer stays in charge of its own disk.

## Offloading: move old files off a computer

On the Storage page, **Offloading › New rule** moves files that match off a computer: for example *photos older than 3 months from Laptop › Camera roll to Gaming PC › Pictures › From laptop*. Choose the kinds of files, their age and size, and whether it runs by hand (**Run now**), every night or every week. The preview shows what it would move right now.

Each file is copied, virus-checked, and checked against its fingerprint at its new place before the original is removed. Folders inside keep their structure.

**A new rule starts with a dry run.** Its first run (and the first run after you change what it matches or where it goes) moves nothing: it lists what it *would* move. Look at the list and press **Looks right** (PIN); only then can the rule run by hand or on its schedule.

**Every run leaves a report** on the Storage page: what moved, what was skipped, what failed and why, and how much space it freed. **If more than 10 % of a run's files fail, the rule pauses itself** and says why; fix the cause, then turn it back on.

**What happens to the original** is a setting you choose: per computer on the Storage page (*After a file is moved off …*), and per rule if you like. The default is that computer's **Recycle Bin**, so nothing is lost if you change your mind; or **Deleted straight away** to free the space at once. Transfers shows how much space each run freed.

## External drives (SSDs, USB sticks, SD cards)

Plug a drive into the hub or into any linked computer (with the Stargate app running there). Within a few seconds a notification says *New drive: Samsung T7*, and it appears under **Menu › External drives**.

- **Nothing is shared until you say so.** Click **Share it…**, give it a name if you like, choose **Read only** (the default) or **Read-write**, and confirm with your PIN. Or click **Ignore this drive** and it won't be mentioned again.
- **A drive is known by the drive itself** (its serial number or filesystem ID), not by its letter or port. Plug the same SSD into another USB port, or into the laptop instead of the PC, and it's the same drive with the same settings.
- Once shared, it appears in the sidebar under the computer it's plugged into, with a USB icon, and works like any shared folder: browse, view, search, copy on and off.
- **Copying off a drive onto a computer goes through the landing zone's virus check**, like any transfer to a computer. Copying onto a drive is checked by SHA-256 when the file arrives.
- **FAT32** (many SD cards and older sticks) can't hold files over 4 GB. Stargate checks before copying and tells you, rather than failing halfway. The drive card says what its filesystem can't do (FAT32 and exFAT keep no file permissions).
- **Safely remove**: click it on the drive's card, on the hub or for a drive plugged into the laptop. It won't while copies are using the drive. Then the OS says it's safe to unplug. The drive stays approved for next time.
- View-only devices can't see the drives page or change anything there.

## Pipelines: copies and moves that run on their own

**Menu › Pipelines** (Wormholes) holds rules of the form *when this happens, copy (or move) these files there*. Each one has:

- **A trigger:** **Run now** only; **a schedule** (every day or every week at a time); **a computer comes online** (a linked computer connects); **a drive is plugged in** (an approved drive, into any of your computers); **files are added to a folder** (on the hub or a linked computer); or **the phone is home** (the Android app, on home Wi-Fi).
- **What to take:** one or more folders on any device, which kinds of files (photos, videos, audio, documents, archives), how old, how big, and **only new or changed files** (Stargate remembers what it already copied; **Start over** forgets).
- **Where they go:** any folder you can write to, or a drive (*wherever it's plugged in*). Keep the folders as they are, sort by month taken (2026/11), or put everything in one folder. If a name is taken: keep both, skip, or replace.
- **Copy or move.** Move only from read-write folders; what happens to the originals is the same setting as offloading (Recycle Bin by default).

Two templates fill in your two examples: **Phone photos come home** and **Back up to a drive when it's plugged in** (optionally **Safely remove the drive afterwards**).

**Files are added to a folder.** Stargate looks at the folder every 10 seconds on the hub and every 30 seconds on a linked computer. When new files appear, it waits until they've stopped changing for 30 seconds (so a scan or a big download is finished), then takes only those new files. Files already there when you approve the pipeline don't count; files added while the hub was off do.

**The phone is home.** The Android app checks with the hub whenever it's on Wi-Fi that isn't metered (at most every 15 minutes, and each time you open the app). If the phone is charging or above 30 % battery, it uploads the new photos and videos itself. The phone opens no port; Android decides the exact moment.

**Safety, the same as offloading:** a new or changed pipeline first does a **dry run** that copies nothing; check its list and press **Looks right** (PIN) before it can run on its own. Every run leaves a report (done, already there, held for the virus check, failed and why). If more than 10 % of a run's files fail, it **pauses itself**. Everything a pipeline copies onto a computer goes through the landing zone's virus check. Pipelines run one at a time each, and a slow or missing computer never holds up the others.

Copies between two linked computers pass through the hub (and its virus check), so they cross your network twice. A drive plugged into the hub is copied to without using the network at all.

### The wormhole map

On a computer with a mouse, the Wormholes page opens as a **map**: boxes for your devices (a row per shared folder), drives, your phone's camera roll, or one folder further down, joined by glowing lines that are your wormholes. **Map | List** at the top switches between the two; phones start on the list, and both show and edit the same wormholes.

- **Add boxes** from the panel on the left (click, or drag onto the map), with **Pick a folder…**, by dragging a folder from the sidebar or a folder tab onto the map, or with **Add to the wormhole map** in a folder's right-click menu.
- **Make a wormhole** by dragging from a folder's row to a row in another box. The side panel opens with the usual settings already filled in (by default it starts when files are added to the first folder; from a drive or to a drive, when the drive is plugged in; from the phone, when it's home). Rows with a lock are read only: files can come from them, not go to them.
- **Click a line** to see how it's doing and change it: when it runs, which files, copy or move, **one way or both ways**, plus Dry run, Looks right, Run now and Turn off.
- **Both ways** joins exactly two read-write folders with two linked wormholes that are saved, approved and deleted together. Each way copies new files only, and a file whose name is already on the other side is skipped, so nothing bounces back and forth and nothing is deleted.
- **Live:** a line glows blue when ready, animates while files are moving, turns amber when it needs a look or is waiting, red when its last run had failures or it paused itself, and grey dashes when it's off. The map refreshes every few seconds while something runs.
- Drag boxes to arrange them (or press **Tidy up**); with the keyboard, Tab to a box and use the arrow keys, Enter for its details, Delete to take it off the map. Where the boxes sit is saved on the hub with its other settings and nowhere else.

## When the hub computer is off

Stargate expects the hub PC to stay on: everything goes through it. If a browser can't reach it, Stargate shows a small "Can't reach the Gateway" page (once this device trusts the hub's certificate) and comes back by itself when the hub answers. The Android app has **Wake the hub** for PCs set up for Wake-on-LAN.

## Backing up the hub, and moving it to a new PC

Your devices, guest links, wormholes, settings and keys live on the hub PC. To keep them safe:
1. Menu › This computer › **Back up…**. Type a passphrase twice and press **Make the backup**. Your browser saves `stargate-backup-<date>.sgb`.
2. Keep a copy somewhere other than the PC. The file is encrypted, so a cloud drive is a good place for it. Your files themselves are not in it.

If you lose the PC **and** this file **and** its passphrase, you start over and pair every device again.

To restore, unzip Stargate on the new PC and start it. On the welcome page choose **Restore from a backup…**, pick the file, type the passphrase, press **Check the backup** and then **Restore this Gateway**. Your phone and other devices keep working without pairing again. A shared folder that doesn't exist on the new PC comes back marked *missing*, so you can point it at the right place. A wrong passphrase or a damaged file changes nothing. From a terminal: `python stargate.py --backup FILE` and `python stargate.py --restore FILE`.

### Automatic backup to a USB drive

Diagnostics › **Set up automatic backup…** (or This computer › Backup). Approve a USB drive as **read-write** under Cargo pods first, then choose it, how often (every 6 hours, daily or weekly) and how many to keep, and type a backup passphrase once. Whenever that drive is plugged into the hub PC and a backup is due, the hub writes the same encrypted `.sgb` file to `Stargate backups` on the drive and deletes its own oldest ones beyond the number you chose (it never touches other files there). It restores like any other backup, with the same passphrase.

The hub keeps only a key made from the passphrase (locked to your Windows account on Windows), never the passphrase itself, and that key is never put inside a backup. Backups are only written to a drive plugged into the hub PC, never sent over the network. A drive left behind reveals nothing without the passphrase.

### Recovery sheet

Diagnostics › **Print the recovery sheet…** prints one page: the hub's name and addresses, its certificate fingerprint, where its backups are, blanks to write where you keep the passphrase, and the steps to restore on a new PC. It holds no PIN, passphrase or key. The same fingerprint is shown on **Set up this device**, so you can check you're talking to your own hub.

## Diagnostics: what needs a look

Systems › **Diagnostics** gathers in one place what's worth a look: missing or nearly full drives and disks, failed or paused wormholes, failed transfers, certificates close to expiring, how old the last backup is, files held in the Airlock, wrong PINs typed in the last day, the integrity check, and linked computers that haven't been seen for a while. A number on the sidebar shows how many things need attention. It's all worked out on the hub from what it already knows; nothing is sent anywhere.

The hub also renews its own HTTPS certificate by itself (checked every hour, renewed 30 days before it expires), so a hub that runs for months without a restart doesn't end up with an expired certificate.

## Updating Stargate

Stargate never checks for updates by itself. Menu › This computer › **Updates**: type a folder (for example a USB stick holding `stargate.zip` and `stargate.zip.sig`) or an `https://` address of a release `.zip`, and press **Check for updates**. To follow the published releases, use `https://github.com/ZeBlast/Stargate/releases/latest/download/stargate.zip`: it always points at the newest one. A release is installed only if its signature matches the release key of the copy you already have, and it never touches your settings, keys or cache. **Install and restart** keeps the version it replaces, so **Roll back** puts it back in one go. A release that needs different helper packages has to be unzipped into a new folder instead (the page says so).

## Switching which computer is the hub

To make a linked laptop the hub instead (for example when the PC is being replaced):
1. On the laptop's Stargate page, click **Make this computer the Gateway**. It shows a 6-digit code.
2. On the current hub's page (any paired phone or browser), click the card *… wants to become the hub* and type the code.

Your PIN, paired phones and computers (with their certificates), offload rules, waiting transfers and settings move to the laptop over the encrypted link. The old hub becomes a linked computer and keeps sharing its folders (read-write). For a week it also answers at its old address: phones that open it are sent on to the new hub and signed in there, and linked computers are told the new address. Nothing needs to be paired again. The switch is refused while a transfer is running or files are being virus-checked.

## Google Drive (optional, off by default)

Stargate can show folders from Google Drive next to your computers, with **several Google accounts** (for example personal and school). Each account appears in the sidebar like another device, with a cloud icon. You can browse, view, search and copy Drive files like any other folder.

**This is the one part of Stargate that talks to an outside service, so it's off until you turn it on**, and only the hub PC ever talks to Google: phones and laptops don't.

| | Goes to Google | Never goes to Google |
|---|---|---|
| Signing in | Your Google sign-in, on the hub only | Your Stargate PIN, pairings or certificates |
| Browsing and search | Requests to list the Drive folders you picked | Your search words: search runs on the hub's own index |
| Opening or copying from Drive | Requests to download those Drive files | Which device you opened them on |
| Copying to Drive | The files you choose to copy, with their details | Anything you didn't choose |
| Everything else | Nothing | Files and names from your computers and phones |

**Stargate folder only** (the most private choice when signing in): Google is asked for its narrowest permission, `drive.file`. Stargate makes a folder called *Stargate* in your Drive and can only see and change what it put there. The rest of your Drive is invisible to it, and so are files you add to that folder from Drive's website.

**Set it up (once):**
1. Install **rclone** on the hub PC (free, open source): `winget install Rclone.Rclone`, or put `rclone.exe` in Stargate's `tools` folder. Restart Stargate.
2. Open **Menu › Cloud accounts** and click **Turn on Google Drive**.
3. Make your own Google sign-in key (about 10 minutes, the page walks you through it): in Google Cloud Console, create a project, enable the Google Drive API, set up the consent screen as *External* and **publish** it (in *Testing*, Google signs you out every 7 days), then create a *Desktop app* client. Paste its Client ID and Client secret into the page. Using your own key means no one else's key is involved.
4. Click **Add Google account**, give it a name or leave the name empty to have it named after the account's email without the ending (`alex@gmail.com` shows as **alex@gmail**), and choose **Read only** (recommended: Google is asked for read-only permission, so Stargate can't change anything in that Drive) or **Read and write**. The page shows what each one asks Google for, in Google's words. **Read and write needs Google's full Drive permission, which covers your whole Drive**, not only the folders you pick: Google has no narrower permission that can work with folders you already have. Stargate only uses the folders you pick, but if the hub PC were ever compromised that permission would reach all of your Drive.
5. Google's sign-in page opens in a browser **on the hub PC** (the page offers to open it there if you're on your phone). Google will say it "hasn't verified this app": that's expected for your own key. Click *Advanced › Go to Stargate*.
6. Tick the folders that should show up: anything in My Drive, Shared drives, or *Shared with me*. For a read-and-write account, choose per folder whether Stargate may change it.

**How it behaves:**
- Copies **from** Drive go through the landing zone's virus check like everything else, and are checked against Drive's own MD5 fingerprint. Google Docs, Sheets and Slides are saved as Word, Excel and PowerPoint.
- Copies **to** Drive ask first, once for each Drive folder: *This sends files to Google*. Deleted files go to **Drive's trash** (kept 30 days), or are deleted straight away only if you chose that for offloaded originals.
- Opening a photo or document fetches it from Google through the hub. Files fetched whole (for thumbnails, previews, documents and video conversion) are viewing copies in `.cache/view/cloud` on the hub: deleted when the viewer closes, like every other viewing copy (see *What viewing leaves behind*).
- Search covers Drive file names, folders, sizes and dates. The words inside Drive documents aren't read, because that would mean downloading them all.
- Storage shows each account's Google storage (shared by Drive, Gmail and Photos).
- Without internet, Drive accounts show as offline and come back by themselves; everything else keeps working.
- **Sign out** (on the Cloud accounts page) forgets that account's sign-in, its cached files and its search entries. **Turn off Google Drive** does that for every account. Nothing in your Drive changes either way.
- Switching the hub to another computer doesn't move Google sign-ins: the old hub signs out, and you sign in again on the new one.
- **Where the sign-in is kept:** in `.secrets/cloud.json` on the hub. On Windows it's encrypted for your Windows account. **On Mac and Linux it's a plain file**, protected only by the folder's permissions (only your account can read it).
- **Check it yourself:** `python tools/trace_egress.py --cloud --home <your Stargate folder>` (with Stargate stopped) logs every outgoing connection while browsing your Drive accounts and fails if anything other than Google or your own network was contacted.

### Encrypted Drive folders

A Drive folder can be **encrypted on the hub** before anything goes to Google. Google then stores only data it can't read: scrambled file contents, scrambled names, sealed folder lists and scrambled thumbnails. You browse, view and copy it in Stargate as before.

1. Open **Menu › Cloud accounts**. Under **Encryption for Drive folders**, click **Make an encryption key** (PIN needed).
2. You see a **recovery key** (`SGRK-…`) once. Save it somewhere safe (on paper, or in a password manager), then type it back to confirm. Nothing can be copied to an encrypted folder until you do. **Losing the key means losing the data**: Stargate can't get it back, and neither can Google.
3. Next to a read-and-write Drive folder, click **Encrypt…**. New copies to it are encrypted from then on. Files already in it are encrypted one by one: each is downloaded, encrypted, uploaded and checked, and then the plain copy goes to **Drive's trash**. Google keeps its trash for 30 days unless you empty it, and anything Google held before can't be made secret afterwards. The page shows each folder as *Encrypted*, *Encrypting*, *Partly encrypted* or *Not encrypted*.

Good to know:
- **Google can still see** how big each file is (rounded up to 256 KB), how many files and folders there are, how they're nested, and when they're written and read. It can't see names, contents, types, dates or pictures. Google's own previews and search show nothing for these folders.
- **Optional password:** with one, the key opens only after you type it following each restart of the hub (Argon2id, 64 MB, 3 passes). The password isn't stored; the recovery key still works if you forget it.
- **Make a new key** re-seals every encrypted folder under a new key without uploading the files again. Your old recovery key stops working, and you get a new one to save.
- **A new hub** (or this one after its files were lost): sign in to the same Google account, pick the encrypted folder, and click **Restore with recovery key**.
- Pictures and documents are decrypted in the hub's memory to show them; videos and music fetch only the part you're watching or listening to. A damaged or altered file stops with "This file is damaged" rather than showing anything wrong.
- The key is kept in `.secrets/vault.json` on the hub, readable only by your own account, like the hub's other keys.

## Sharing beyond home with Proton Drive (optional, off by default)

To share a file or folder with someone **outside** your home network, Stargate can put an end-to-end encrypted copy on **your own Proton Drive** and give you a link. The person opens it in any browser, with no Proton account and nothing to install. Your PC stays closed to the internet: nothing reaches in, the hub only sends out.

Stargate does this through **Proton's own official command-line tool**, `proton-drive` (download from proton.me/download/drive/cli; MIT source in github.com/ProtonDriveApps/sdk). It doesn't talk to Proton itself and uses no unofficial interface. Proton's tool encrypts everything on the hub before it leaves, names included.

| | Goes to Proton | Never goes to Proton |
|---|---|---|
| Signing in | Your Proton sign-in, in a browser | Your Stargate PIN, pairings or certificates |
| Sharing | The file or folder you chose, encrypted, with encrypted names and modification times; small encrypted previews of photos; the link's settings (password, end date) | Anything you didn't choose to share |
| Proton's tool itself | Anonymous crash reports and usage counts, **only if your Proton account allows them** (Proton: Settings › Privacy) | Your files' contents or names in those reports |
| Everything else | Nothing | Files and names from your computers and phones, search words |

**Set it up (once, on the hub PC):**
1. Download Proton's command-line tool for Windows from **proton.me/download/drive/cli** and put `proton-drive.exe` in Stargate's `tools` folder. Restart Stargate.
2. Open **Stars** (Menu › Cloud accounts), scroll to **Proton Drive sharing** and click **Turn on Proton Drive sharing** (PIN needed).
3. Click **Sign in to Proton**. Proton's sign-in page opens in the hub PC's browser; from your phone, tap **Open Proton sign-in** instead. Proton notes that this is a third-party app using its official tool: that's expected. The page notices when you're done.

**Sharing:** right-click a file or folder on the hub and choose **Share via Proton Drive…** Choose when the link ends (1, 7 or 30 days, a date, or never) and, if you like, a password. Then click **Upload and make link**. The copy goes to *My files › Stargate shares › (date and name)* in your Proton Drive. When it's ready you get the link to copy; every link is also listed on the Stars page, with **Copy** and **Remove**.

Good to know:
- **Remove** stops the link and moves the copy to your Proton Drive's trash. With **Move the copy to Proton's trash when the link ends** ticked (the default), the hub does that by itself once the end date passes, if it's running then.
- **A password** means the person needs the link and the password. Tell them the password another way. Stargate passes it to Proton's tool and never saves it. While the tool runs (a second or two), other programs running as your Windows user on the hub could read it from the tool's command line.
- **Hub files only.** Files on a linked laptop, a phone or Google Drive aren't offered; copy them to the hub first.
- **Hidden and system files** inside a folder (like `desktop.ini`) are uploaded too. The share window tells you how many there are first.
- Shared copies count against your Proton storage (5 GB on the free plan) until they're removed.
- **Where the sign-in is kept:** Proton's tool keeps it in **Windows Credential Manager**, encrypted for your Windows account. Stargate never sees your Proton password or session. The links Stargate made are saved in `.secrets/proton-shares.json`, encrypted with Windows' protection for your account (DPAPI). Proton's tool keeps its cache in `.secrets/proton/`.
- **Turn off Proton Drive sharing** signs Stargate out of Proton. Links you already made keep working until they end or you remove them in the Proton Drive app.
- Only the owner can do any of this, and each step needs the PIN.

## Sending to a friend's Stargate (Friends, optional, off by default)

If a friend also runs Stargate, your two hubs can send each other files and folders directly over the internet. Nothing goes through a cloud service.

**What you need.**
- Stargate's build of the iroh library on each PC (see `tools/iroh_build/README.md`). The `iroh` package on PyPI won't do: it can't trust your relay's certificate.
- One of you runs **Relay for friends**: a small program (`iroh-relay`, from the same build) that helps the two hubs find each other. That person forwards three ports on their router to the hub PC: one TCP port and two UDP ports (3443, 7842 and 7843 unless you change them), and types the router's public address. The relay is only for your friends: it needs a password that only friend codes carry, and it can't read what passes through it.

**Becoming friends.**
1. Devices › Friends › **Turn on** (PIN).
2. One of you presses **Make a friend code** (PIN) and sends it by text or email. It works once, within 24 hours.
3. The other presses **Add a friend…** (PIN) and pastes it. Both hubs now list each other.

**Sending.** Right-click files or folders › **Send to a friend…**, pick the friend, add a note if you like. They see the names and sizes under Devices › Friends and press **Accept** (PIN) or **Decline**. Nothing is copied before Accept.

**Receiving.** Accepted files come straight from your friend's hub, are checked against what was sent, go through the virus check, and land in *From friends* in your upload folder, in a folder named after your friend and the date. If the connection drops or a hub restarts, the transfer picks up where it stopped once both hubs are on again.

**Good to know.**
- Your hubs connect directly most of the time. When they can't, the relay passes the encrypted data along, which is slower.
- Whoever runs the relay can see that your hubs use it, and when; never what you send.
- Remove a friend under Devices › Friends to stop everything between you at once.

## Remote computers: one folder out, one Inbox in, beyond the home network

For a machine **outside** your home (such as a cloud VM), Stargate can link it as a **remote computer**. That VM can't accept connections at all, so it works like a linked laptop at home, the other way round from a server: **the VM dials out to your PC** over your tailnet and keeps that connection open, and your PC sends its requests down it.

- It shows up in **Devices** as a linked computer, marked **Remote (outbound channel)**, and works only while its channel is open. When it isn't, it says **Remote computer offline** (never a sign-in problem).
- **One published folder, read only:** browse and view it like any linked folder.
- **One Inbox, drop only:** send files into it, but nothing can list, open, rename, delete or overwrite anything there (a name already there with different content gets " (2)" on the VM, and the same file sent twice is kept once, without saying so). Everything is virus-checked on your PC first and again on the VM (ClamAV), and quarantined there if flagged. If the connection drops mid-way, the file is reported **interrupted** and is not resent by itself.
- **Off by default.** Turning it on (`"remote_channel"` in config.json) adds a second listener on your PC's **tailnet address only**, which speaks only the linking protocol. The web app never answers over the tailnet, and nothing opens your PC to the internet.
- **Locks, all needed:** the tailnet policy (the VM may reach only your PC's channel port; nothing may reach the VM), the VM platform's own approval of that one address, the channel's checks before any encryption starts, the VM's own certificate (and the VM checks your PC's), and your **approval** (PIN) after it links.
- The tailnet is coordinated by **hosted Tailscale** (your choice): Tailscale Inc. sees device names, addresses and systems, and **when the VM is connected** (it now holds a connection to your PC most of the time), but never file names or contents, which are encrypted end to end. This is the one place Stargate's design involves an outside service other than Google Drive.
- **Remove remote access** (Devices > Remote computers, PIN needed) withdraws the VM's certificate and closes its connection at once, removes its tailnet node if you set that up (otherwise remove it in your tailnet's admin console), and shows both halves.
- Updates on the VM are installed only from releases signed with Stargate's release key (`update.sh`); there's no automatic update.

Setting it up, linking, removing and updating, and the pilot checklist: [deploy/vm-outbound/README.md](../deploy/vm-outbound/README.md).

## Device certificates (mutual TLS)

Every paired device has its own certificate from the hub, and the hub asks for it at the very start of each connection, before any page or sign-in. A device without one gets nothing at all: not even the login screen. So a stolen sign-in cookie, link code or drive password is useless on another device.

- **Getting one:** right after pairing, the hub shows **This device's certificate**: a password and a **Download** button, with the steps for Android, iPhone/iPad, Windows and Mac. You have 15 minutes. The Android app and linked computers get theirs automatically, with keys that never leave them.
- **Removing a device** (Menu › Devices, or Unlink for a computer) cancels its certificate and cuts its open connections at once.
- **Lost it, new phone, or reset the browser?** Open a pairing window on the hub (**Pair a phone…**, or `python stargate.py --pair`). While it's open, devices without a certificate can reach only the sign-in and certificate pages. Sign in with the PIN and download a new certificate.
- **Devices paired before this version** keep working for 14 days, with a banner asking them to install a certificate (Menu › This device's certificate).
- **The hub PC's own browser** (`https://localhost:8765` or `127.0.0.1`) doesn't need one. That applies to any program on the hub PC: it can reach the sign-in and pairing pages without a certificate (it still needs the PIN or a pairing code). To require a certificate there too, set `"client_certs_loopback": true`; then the hub PC's browser must install one like any other device.
- **Turning it off:** turn off **Device certificates** under **Menu › This computer**, or set `"client_certs": false`. Everything else (PIN, pairing, encryption) stays as it is. `"drive_client_cert": false` turns it off for the network drive only.
- Certificates last two years for phones and browsers (Devices shows when each runs out) and one year for linked computers, which renew their own.

## Shared clipboard

**Portals** is one step from the front page: paste into the bar on the Starmap home page and press Enter, or open **Portals** in the sidebar (Ctrl+Shift+V) for the full list. What you send shows up on every device with the shared clipboard on.

Copy on one device, paste on another. The hub keeps the last 20 things sent to the shared clipboard, **in memory only**: nothing is written to disk, and it's all gone when the hub stops, after 24 hours (`clipboard_hours`), or when you click **Clear all**. Text up to 64 KB, and PNG or JPEG pictures up to 5 MB.

- **In a browser:** press **Ctrl+Shift+V**, or **Menu › Shared clipboard**. Click an item to copy it, or **Send my clipboard** to share what's on this device's clipboard.
- **On a computer:** turn on **Portals** (*Shared clipboard*) on that computer's Stargate page (on the hub: **Menu › This computer**) (off by default, per computer). Then what you copy there appears on the others, and theirs there. Things a password manager marks as private are never sent, nor is anything that looks like a password or a key.
- **On Android:** **Send clipboard** in the app, from the share sheet or a quick-settings tile you can add.

**Who can read it:** only devices you allowed. A newly paired device has the shared clipboard **off** until you tick **Shared clipboard** for it under Devices (PIN); view-only devices can't have it. **Anything copied on a computer that syncs its clipboard is visible to every device allowed to read the shared clipboard.** The password filter is a best guess, so turn sync off before copying something secret. **Clear all** empties the hub and tells synced computers to forget what they received.

## The Android app

An optional app for Android 8 or newer, installed straight from the file (it isn't on Google Play). The browser keeps working too; the app adds what a browser can't do in the background.

- **Install:** copy `Stargate.apk` to the phone and open it. Android asks to allow installing from that app (Files, Chrome…); allow it once. Then, on the hub, click **Pair a phone…**, then **Pairing the Android app?**, and scan the code with the phone's camera: it opens the app, which pairs. The app makes its own key in the phone's secure key store and gets its certificate; there's nothing else to install.
- **The phone's menu is in the page:** **More › This phone** has Back up photos now, Send this phone's clipboard, Phone settings, Clear what viewing left on this phone, and Reload, with how many files this phone has sent. Android's own title bar shows only when the hub can't be reached (for **Wake the hub**) or with an older hub. The app's own screens and dialogs use the hub page's colours, light or dark like the phone.
- **Back up photos and videos:** new ones go to `<upload folder>/Camera` on the hub, only on Wi-Fi that isn't metered and only when the hub answers (so only at home). They go through the virus check and keep their original details. Android asks whether the app may see where photos were taken; say no to leave locations out.
- **Nothing is sent twice.** The app keeps a record of every file it has sent (Phone settings shows it, and can forget it). Photo backup doesn't send a file on that record again, so one you deleted on the hub stays deleted. Before sending anything, the app asks the hub whether it has the file already, anywhere in its folders, even moved or renamed. It asks by name and size first, and reads the file on the phone to compare fingerprints only if the hub might have it. A pipeline counts only its own destination folder.
- **Pipelines from the phone:** a *Phone photos come home* pipeline (set up on the hub's Pipelines page) runs from the app: on home Wi-Fi, when charging or above 30 % battery, it uploads new photos and videos, sorted the way the pipeline says. The first time, it only sends the hub the list for you to check.
- **Receive files:** files sent to the phone from the hub (Send to…) are saved in **Downloads › Stargate**.
- **Let the hub browse the phone:** pick folders (Camera, Downloads…) under Settings. The hub can list and copy from them, never change them, and only while that's switched on (Android shows a notification the whole time). Turning it on asks for the PIN.
- **Wake the hub:** the app learns the hub PC's network card address and can wake it with Wake-on-LAN. The PC needs Wake-on-LAN turned on in its settings, and the phone must be on the home Wi-Fi.
- **Send clipboard**, from the share sheet or the quick-settings tile.
- **Permissions:** network access, photos and videos (only for backup), photo locations (optional), notifications, and starting after a restart.
- If the hub PC's address changes, change it in the app's Settings (**Hub address**).
- **Pairing asks first.** Opening a pairing code or link shows *Pair with the hub at 192.168.1.42?*; nothing happens until you tap **Pair**. If the address isn't a home-network address, it warns you: only pair with a code you just made on your own hub.
- **Versions.** The app checks the hub's version when pairing and every time it connects, and shows a banner if they differ (for example an older app with a newer hub). Install the app that comes with your hub's version.
- **Updates and the signing key.** Every Stargate APK is signed with the same key. Android checks this itself when you install an update: it installs only if the new APK has the same key as the installed app. To check an APK before installing, run `apksigner verify --print-certs Stargate.apk` (Android SDK build tools) and compare the *certificate SHA-256 digest* with `be6aa99ccfa6cae1c4b2e6dffbbf4bb69ae5e7740ee346708b320a9b3a0d70a7`. v15 has a new key and package name (the app was renamed from Data Hub), so it installs as a separate app: uninstall any old Data Hub app. Later versions install over v15.

To build the APK yourself: `android/build.sh` (needs the Android SDK build tools and an `android.jar` for API 34; no Gradle). See the comments at the top of the script.

## No more "Not secure"

Stargate encrypts every connection with its own certificate, which no browser knows until you tell it to trust it once. Until then the browser shows **Not secure** (the connection is still encrypted; the browser just can't confirm it's your hub). To remove it:

- **On the hub PC:** open **Menu › This computer**, click **Trust Stargate's certificate** and answer **Yes** when Windows asks. (Same as `python stargate.py --trust-ca`.)
- **On another Windows PC:** open the hub, Menu › **Set up this device** › **Download certificate**, open the file, **Install Certificate…** › **Current User** › **Place all certificates in the following store** › **Browse** › **Trusted Root Certification Authorities** › Next › Finish › Yes. Don't leave it on "Automatically select the certificate store": Windows then files it under Intermediate Certification Authorities, where it doesn't remove the warning.
- **Then close the browser completely** (every window; Edge and Chrome often keep running in the system tray) and open it again. A browser that already showed the warning keeps showing it until it's restarted.
- **Firefox** has its own list: Settings › Privacy & Security › Certificates › View Certificates › Authorities › Import, then tick **Trust this CA to identify websites**.
- Use `https://localhost:8765` or the hub's network address (e.g. `https://192.168.1.20:8765`). Both are on the certificate. The PC's name (`https://mypc:8765`) is only on it when `use_hostname` is on.

To check where it went on Windows: press Win+R, type `certmgr.msc`, and look for **Stargate local CA** under *Trusted Root Certification Authorities › Certificates*. If it's under *Intermediate Certification Authorities* instead, delete it there and install it again as above.

The certificate can only vouch for home-network addresses (`localhost`, `.local` names and private IP ranges), so trusting it doesn't let anything read your traffic to other websites. Tested here: Chromium trusts it for `localhost` and `127.0.0.1` once it's installed, and refuses it before.

## Keys on disk

The `.secrets` folder holds the hub's certificate authority key, the PIN hash, device and computer key hashes, the search index, the key for encrypted thumbnails and previews (`cache.key`) and, if you encrypt Drive folders, their key (`vault.json`). Stargate makes it readable only by your own account: on Windows with an access list (other Windows accounts on the PC get no access), on Mac and Linux with file permissions. You can still open everything in it yourself (it's only shut to other accounts); Stargate checks this each time the hub starts and gives your account its access back if it was lost. If that can't be done or checked, the hub says so at startup and in its window.

If Windows ever says you don't have permission to open `.secrets`, open Command Prompt in the Stargate folder and run `icacls .secrets\* /reset /T /C`. That makes the files inside take their access from the folder, which only your account has. Don't put Stargate inside a folder that's synced to the cloud (OneDrive, Dropbox, iCloud), because `.secrets` would be uploaded with it.

## Updating packages

Stargate's packages are pinned to exact versions in `requirements.txt`, each with the SHA-256 fingerprints of its published files, so a fresh install gets exactly the code that was tested. Nothing updates by itself. To update deliberately, on one computer:
1. Change the versions in `requirements.in` (the packages Stargate uses directly).
2. `pip install pip-tools`, then `pip-compile --generate-hashes requirements.in -o requirements.txt`.
3. `python tools/check_lock.py`: pip-compile only sees the system it runs on, so this checks the result for Windows, macOS and Linux (every package each one needs is pinned, with a hashed file for it). Add any line it reports missing (with its platform condition and hashes).
4. Run the tests (`python -m unittest discover tests`).
5. Copy the new `requirements.txt` to each computer, delete `.secrets/deps-v6-ok` there, and run the start script again.

## Tests and checks

- `python -m unittest discover tests` runs the automated tests: paths and symlinks, pairing, PIN limits, step-up, roles, the host check, read-only folders, the landing zone, duplicates and Replace, the network drive, Windows key protection, search limits, device certificates, the clipboard, the Trash, ZIPs, guest links, favourites and albums, rotation, the integrity check, offload dry runs and reports, version checks, external drives (simulated), every pipeline trigger, the resource meter, the Android app's hub side, the viewing cache, encrypted Drive folders (against rclone with a local stand-in for Google), remote computers over the outbound channel (a simulated VM platform with its CONNECT proxy, and a real Headscale + Tailscale tailnet when `STARGATE_PILOT_BIN` points at their binaries; Linux and root only) and signed releases.
- `STARGATE_FAKE_VOLUMES=<folder>` makes every subfolder of `<folder>` holding a `.stargate-volume.json` (`{"id", "label", "fs"}`) count as a plugged-in drive, for trying drives and pipelines without a real drive.
- On Windows, double-click **`run-tests-windows.bat`**: it runs the same tests and saves `test-results.txt`.
- `python tools/trace_egress.py --cloud --home <Stargate folder>` does the same check with Google Drive on: only Google may be contacted.
- `python tools/trace_egress.py` runs a test hub, logs every network connection and name lookup it makes during a session, and tells you if anything left your home network.

## Handy commands

| Command | What it does |
|---|---|
| `python stargate.py --pair` | Print a new pairing QR code |
| `python stargate.py --devices` | List paired devices |
| `python stargate.py --revoke ID` | Remove one device (`all` removes every device) |
| `python stargate.py --set-pin` | Change the PIN |
| `python stargate.py --trust-ca` | Trust the hub's certificate on this PC, so its own browser shows no warning |
| `python stargate.py --link FH1-…` | (On a laptop, without the browser page) link it to the hub. The hub gives you this command |
| `python stargate.py --share FOLDER [--as NAME] [--writable]` | (On a laptop) share a folder with the hub, read only unless `--writable` |
| `python stargate.py --unlink` | (On a laptop) stop sharing with the hub |
| `python stargate.py --send FILE_OR_FOLDER ...` | Send files to the hub, through its virus check: from a linked computer into *From <computer>*, or on the hub into *From <hub>*. Stargate must be running |
| `python stargate.py --away` | (On a linked laptop) run away mode from a terminal. The laptop's Stargate page does this for you |
| `python stargate.py --remote-link` | (On the hub) make a one-time code to link a remote computer over the tailnet |
| `python stargate.py --remote-approve ID` | (On the hub) let a newly linked remote computer in |
| `python stargate.py --remote-remove ID` | (On the hub) remove a remote computer's access: its certificate and its tailnet node, both checked |
| `python stargate.py --remote-status` | (On the hub) show the channel, the tailnet, remote computers and removals |
| `python tools/make_release.py KEY.pem` | Build `release/stargate.zip` from the current commit, sign it and check the signature against the pinned release key (for whoever publishes releases) |
| `python tools/verify_release.py stargate.zip` | Check a release's signature (`stargate.zip.sig` beside it) against the release key before installing it |
| `start-windows.bat --console` | Run the hub with its log in a terminal window instead of in the background (also `start.sh --console`) |

You can also see and remove devices under **Menu › Devices**.

## Notes

- **Save** and transfers keep files exactly as they are, metadata included. **Share** to other apps removes location and camera details from photos (switch in the menu).
- **Info** shows a file's hidden details (camera, dates, GPS and more). **Purge** inside it removes them from the file on the PC (JPEG and PNG).
- **Laptop → phone (or any device → any device):** select files and tap **Send to…**, or use *Menu › Send files from this device to…*. They appear in the other device's **Inbox**.
- **Select files** also gives Move, Rename and Delete. Deleting sends files to the PC's Recycle Bin.
- iPhone HEIC photos upload fine. Only Safari can preview them, though; other browsers offer to download.
- Uploads keep the original file and its date. If a file with the same name exists, the hub asks what to do (see Duplicates).
- Away from home, use **Away mode** (above) between your laptop and phone. Don't open a port on your router.
- Stop the server with **Stop Stargate** under Menu › This computer, or with Ctrl+C when it runs in a terminal (`--console`).
