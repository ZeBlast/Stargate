# Stargate website: landing page, live preview and privacy policy

Design for the `gh-pages` branch, served at https://zeblast.github.io/Stargate/.

## Why

People who hear about Stargate land on this site out of curiosity. They should be able to understand what it is in a few seconds, then click around something that looks and behaves exactly like the real app, without installing anything. The site also has to carry a real privacy policy at a stable address, because the Google sign-in screen used for Google Drive links to the home page and to `/privacy`.

## Goals

- A designed landing page at `/` that says plainly what Stargate is, shows it, explains the privacy model, and points to the preview, the download and the privacy policy.
- A view-only preview at `/demo/` that runs the real Stargate interface (`static/app.js`, `style.css`, starmap, viewer, timeline, search) against prepared example data, on desktop and phone.
- A real privacy policy at `/privacy` (and `/privacy.html`).
- One command rebuilds the preview from a Stargate checkout, so it stays in step with the app.

## Non-goals

- No server, accounts, uploads or storage of any kind. GitHub Pages serves fixed files only.
- No hand-built copy of the app's screens.
- No analytics, cookies, trackers or third-party scripts or fonts on any page.

## Anti-goals (failure even if it works)

- A visitor thinks the preview is a real hub, or that it touched their files.
- A Google reviewer opening the home page can't tell what the app is or how it uses Google data.
- Any real name, email, path, address, key or personal picture appears on the site.
- The preview breaks in a confusing way (blank page, endless spinner, raw error) when a visitor tries something it doesn't support.

## Constraints

- Served under the `/Stargate/` path, over HTTPS, as static files. The app uses root paths (`/style.css`, `/api/...`, `/sw.js`), so the copied files must work under `/Stargate/demo/`.
- `.nojekyll` at the root, so every file is served as is.
- GitHub Pages resolves `/privacy` to `privacy.html`; the old `privacy.md` is removed.
- Total site size stays reasonable for a first visit: target under 15 MB, with pictures as WebP.
- The app's service worker must not register on this site.
- Everything shown comes from the generated demo data (landscape and flower pictures made by script, neutral folder names "Home PC" and "Laptop", the name "Alex" where a person's name is needed).

## Approaches considered

- **A. Landing page plus the real app on recorded example data (chosen).** The genuine interface runs in the browser; a small layer answers its requests from recorded data. Most faithful, and stays current through a rebuild script. Costs the most to build.
- **B. Landing page plus a hand-built copy of a few screens.** Simpler, but shallow and drifts from the app.
- **C. Landing page with screenshots only.** Cheapest, but nothing to click.

The user picked A.

## How the preview works

### Files

```
/index.html, /landing.css, /landing.js    landing page
/privacy.html                             privacy policy
/.nojekyll
/images/                                  landing page pictures (WebP), favicon
/demo/index.html                          the app's index.html, paths rewritten, shim added first
/demo/app.js, style.css, theme.js, starmap.js, wormmap.js, fonts/, vendor/, icon*.svg
/demo/demo-shim.js                        answers the app's requests
/demo/data/responses.json                 recorded GET and read-only POST answers
/demo/data/files/                          pictures, thumbnails, posters served for /f/ and /api/thumbs
/tools/build_demo.py                       rebuild script
/tools/demo_hub.py                         makes the demo hub (from the README screenshot work)
/tools/record.js                           drives the demo hub with Playwright and records answers
/tools/DESIGN.md                           this file
```

### The shim (`demo-shim.js`), loaded before `app.js`

- Replaces `window.fetch`. Requests to `/api/...`, `/f/...`, `/ca.crt` are answered locally; everything else goes to the network.
- Read requests (GET, plus read-only POSTs such as `/api/thumbs`, `/api/search`, `/api/list`, `/api/timeline`) are looked up in `responses.json` by method, path and a normalised body or query. Pictures resolve to files under `data/files/`.
- A read request with no recording returns an empty but valid answer for that endpoint (empty list or `{}`), never an error, so screens show their normal empty state.
- Requests that would change something (upload, delete, rename, move, new folder, settings, pairing, sign-in, cloud, devices, trash, clipboard writes) return a refusal the app already handles (`403` with an error message), and the shim shows one friendly notice: "This is a preview. Run your own hub to do this." The notice links to Get started on the landing page.
- `/api/me` answers as a signed-in owner on a paired device, so no PIN or pairing screen appears.
- Replaces `window.EventSource` for `/api/live` with a quiet stand-in that opens and sends nothing.
- Stops `navigator.serviceWorker.register`.
- Rewrites root paths: `fetch("/x")` and asset URLs resolve under the demo folder.
- Search: answers are recorded for a handful of suggested queries (for example "sunset", "flowers", "mountains", "lake"). Any other query falls back to matching file and folder names in the recorded listings, so typing something still finds results.

### Pictures and media (builder's call, settled)

- The app loads pictures by URL, not `fetch`: `/t/<id>` thumbnails, `/p/<id>` previews, `/f/<id>` originals, `<video src>` and CSS `url(/...)`. The build script rewrites these root-path literals in the copied `app.js` and `index.html` to the demo prefix. That counts as "path prefixes only". No runtime property patching.
- The recorder saves every `/t/`, `/p/` and `/f/` answer it saw (including `?r=` variants) as a static file at the same path under `/demo/`. If extensionless files don't display in Edge and Firefox from GitHub Pages, the build saves them with their real extension and rewrites the app's URL builders to add it.
- Demo content: mostly pictures, plus a few small documents (a PDF, a text file) and one short video under 2 MB, so the viewer shows more than photos. GitHub Pages serves Range requests, so the video plays. Category filters with nothing in them show the app's normal empty state.

### Smart search (builder's call, settled)

The recorder runs real smart search on the demo hub for about eight queries. The demo offers those as suggestion chips under the search box ("sunset", "flowers", "mountains", "lake", …). Other queries fall back to name matching, and the results say so in one quiet line: "In the preview, only the suggested searches look inside photos."

### Uploads and other non-fetch writes (builder's call, settled)

The shim also replaces `XMLHttpRequest` for `/api/` paths and catches `navigator.sendBeacon` and `keepalive` fetches. File pickers, drag-and-drop and paste of files show the preview notice before any upload UI starts, so no progress bar is left stuck. Step-up (PIN) is never triggered: refusals use a `403` without `stepup`.

### Changes are refused, not faked (user's decision)

Every request that would change something on a hub is refused with the preview notice; nothing is pretended in memory. Chosen because it is simple and no visitor can believe a real file changed.

### Preferences kept in the browser

Anything the app keeps only in the browser (theme, picture size, sort order, view mode) works normally, since it never reaches a hub.

### A banner

The working folder `<site folder>` is a clone of the `gh-pages` branch; the old `index.html` and `privacy.md` are replaced.

A slim, persistent bar at the top of the demo (it pushes the app down rather than overlaying it, so the app's own header and phone bottom bar stay clear): "Preview with example pictures. Nothing here touches your files." with links "About Stargate" (landing page) and "Get started". It must not cover the app's own controls on phone or desktop.

### Recording (`build_demo.py`)

1. Takes a Stargate checkout path (required argument; no tag guessing). `demo_hub.py` is adapted from the existing README screenshot script (`readme_hub.py`) and moved into `tools/`.
2. Starts the demo hub on a private port (demo pictures, Home PC plus a linked Laptop, timeline over several years, smart search on if the model is available, otherwise name search).
3. Runs `record.js`, which opens the app in Playwright, visits each screen (starmap, each folder and subfolder, viewer on several pictures, timeline, search for the suggested queries, devices, storage, activity, settings pages that only read), and saves every read answer and every picture it loaded.
4. Copies the app's static files into `/demo/`, rewrites root paths, inserts the shim, writes `responses.json`.
5. Scans the output for privacy problems (names, emails, real paths, IP addresses other than documentation ranges, the word "secrets" content) and fails if any are found.
6. Stops the demo hub.

## Landing page

In the app's own design language: dark background, Orbitron for the name, Geist for text, the app's blue, served from local font files.

Sections, top to bottom:

1. **Hero:** the name, one line on what it is ("Your own private file hub. Your PC serves your phone and laptops over your home Wi-Fi. No cloud, no accounts."), buttons "Try the preview" and "Get Stargate" (GitHub releases), with the starmap screenshot or a framed, live view of the demo.
2. **What you can do:** short cards with screenshots: browse folders, the viewer, timeline, search by what's in a photo, phone backup, linked computers.
3. **How it fits together:** the overview diagram from the README.
4. **Private by design:** home network only, device certificates, landing zone virus check, no accounts, no analytics, no update checks.
5. **Google Drive (optional):** what it does, that it's off by default, what Google permission it asks for and why, that Google data goes only between Google and the user's own PC, and a link to the privacy policy. This section is what a Google reviewer needs.
6. **Get started:** download, run, pair the phone, with a link to the guide on GitHub.
7. **Footer:** GitHub, privacy policy, license.

Works on phones and with keyboard and screen readers; respects reduced motion.

## Privacy policy

A plain-language page covering:

- Stargate is software people run on their own computer; the site's publisher runs no server and receives no data.
- What the app stores, and where: on the user's own PC only (shared folder choices, device certificates, PIN hash, activity log, thumbnails).
- Google Drive: optional and off by default. When turned on, the app asks Google for read-only or full Drive permission, as the user chooses. Files and tokens travel only between Google and the user's PC. The tokens are stored on that PC. No Google data is sent to the publisher or any third party, sold, or used for advertising or AI training. The user can disconnect in the app and revoke access in their Google account. A statement that use of Google data follows the Google API Services User Data Policy, including the Limited Use requirements.
- Proton Drive and the remote computer: what they connect to and when.
- The website: static pages, no cookies, no analytics; GitHub hosts it and may keep standard server logs.
- Children, changes to the policy, and a contact route (GitHub issues on the repository).
- An effective date.

## Left to the builder

- Exact copy wording within the points above, picture choices and layout details.
- Which read-only POST endpoints need recording beyond those listed, found by running the recorder.
- How the path rewriting is done (rewrite at build time, at run time in the shim, or both), as long as the app's own files stay unmodified apart from path prefixes.

## Checks before publishing

- The demo loads with no console errors on Edge and Firefox, desktop and phone size, and every main screen shows content.
- Every refused action shows the preview notice and leaves the app usable.
- `/`, `/privacy`, `/privacy.html` and `/demo/` all load from a local static server rooted one folder up (to mimic `/Stargate/`).
- The privacy scan passes.
- The user sees the landing page, the demo and the policy before anything is pushed.
