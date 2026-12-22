# Stargate website (landing page, live preview, privacy policy) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the bare `gh-pages` site with a landing page, a view-only preview running the real Stargate interface on recorded example data, and a real privacy policy.

**Architecture:** A demo hub (made-up pictures, "Home PC" plus a linked "Laptop") is driven by Playwright, which records every read answer and every picture into static files. A build script copies the app's static files into `demo/`, rewrites root asset paths to relative ones, and loads `demo-shim.js` first; the shim answers `/api/...` from the recording and refuses every change with a friendly notice. The landing page and policy are hand-written static pages in the app's design language.

**Tech Stack:** Python 3 (stdlib + Pillow, already used by the demo hub), Node + `playwright-core` with installed Chrome/Edge/Firefox, plain HTML/CSS/JS. No frameworks, no third-party requests.

**Spec:** `<site folder>\tools\DESIGN.md`

**Paths:** site root `SITE = <site folder>` (git clone of `gh-pages`); app checkout `APP = <Stargate checkout>`; starting point for the demo hub `the README screenshot script (readme_hub.py)`; Playwright install a local playwright-core install (set `NODE_PATH` to it, or `npm i playwright-core` in `SITE\tools`, which `.gitignore`s `node_modules`).

## Global Constraints

- Static files only; served under `/Stargate/` over HTTPS; `.nojekyll` at the root.
- `/privacy` and `/privacy.html` both load the policy; `privacy.md` is removed.
- No analytics, cookies, trackers or third-party scripts or fonts on any page. No request may leave the site's own origin.
- The app's service worker must not register on this site.
- Total site size under 15 MB; pictures as WebP where the site owns the format.
- The app's own files are unmodified apart from path prefixes (and the one `<script>` tag that loads the shim).
- Every change request is refused with: "This is a preview. Run your own hub to do this." (links to the landing page's Get started section). Refusals are `403` with `{"error": <that text>}` and never `stepup`.
- Banner text: "Preview with example pictures. Nothing here touches your files." with links "About Stargate" and "Get started". It pushes the app down; it never overlays the app's header or phone bottom bar.
- Name-search fallback line: "In the preview, only the suggested searches look inside photos."
- Nothing real: no names (people appear only as "Alex"), emails, real paths, IP addresses outside documentation ranges, keys, or personal pictures.
- Commits on this branch use author and committer `ZeBlast <82423088+ZeBlast@users.noreply.github.com>` (set with `git config user.name/user.email` in `SITE` only).
- Never push to GitHub without the user's explicit yes after they've seen the site.

## Review Focus

1. A visitor reloads or opens a deep link (`/Stargate/demo/#...` for a folder, the viewer or the timeline): that view appears, not a blank page or the starmap. Pinned in Task 4.
2. A visitor opens any folder, subfolder or picture the listings show, including ones the recorder's scripted path never clicked: it shows content. Pinned in Task 2 (crawl every listed folder) and Task 3 (integrity check).
3. A visitor scrolls a big folder or the timeline past the first page, or arrows through pictures in the viewer: every thumbnail, preview and original referenced by a recorded listing exists as a file. Pinned in Task 3.
4. A visitor tries download, "download as zip", share, drag-in a file, or paste a file: single-file download of a demo picture works (it's a static file); zip, share and every upload path show the notice and leave no stuck progress UI. Pinned in Task 4.
5. A visitor on a phone in light theme: the banner doesn't cover the app's bars, the theme switch works and persists after reload. Pinned in Task 5.

---

### Task 1: Demo hub generator

**Files:**
- Create: `SITE/tools/demo_hub.py` (adapted from `readme_hub.py`)
- Create: `SITE/tools/.gitignore` (`node_modules/`, `out/`, `__pycache__/`)

**Interfaces:**
- Produces: `python tools/demo_hub.py APP INFO_JSON [--smart-from DIR]`. Writes `{"base": "https://127.0.0.1:<port>", "home": <dir>, "pin": <pin>}` to `INFO_JSON` and runs until killed. With `--smart-from`, copies `DIR/.cache/smart` into the demo home before start, so smart search runs (pass the live hub folder `<a hub folder with smart search on>`; copy only `.cache/smart`, read nothing else there).

- [ ] **Step 1:** Copy `readme_hub.py` to `tools/demo_hub.py`. Keep its picture generator, folders (Holidays/Coast, Holidays/Mountains, Lake weekend, Garden, Sky, Documents) and the linked "Laptop" share "Projects". Add to Documents: one PDF (made with Pillow's PDF save from a drawn page, title "Trip checklist"), one text file `packing list.txt`, and one video under 2 MB (`Sky/clouds.mp4`, 6 seconds, made with `ffmpeg` from generated frames if `ffmpeg` is on PATH, else skipped with a printed warning). Add `--smart-from`.
- [ ] **Step 2: Verify.** Run `py tools/demo_hub.py %APP% out/info.json --smart-from <a hub folder with smart search on>`, then `curl -k <base>/api/health`. Expected: JSON answer; `out/info.json` has base, home, pin. Stop the process by its PID.
- [ ] **Step 3: Commit** `tools/demo_hub.py tools/.gitignore` — "Demo hub for the website preview".

### Task 2: Recorder and the shared request key

**Files:**
- Create: `SITE/demo/demo-key.js` (works in the browser and in Node)
- Create: `SITE/tools/record.js`
- Test: `SITE/tools/test_key.js`

**Interfaces:**
- Produces: `demoKey(method: string, url: string, body: string|null) -> string`. Format: `METHOD path` + (`?` + query params sorted by name, if any) + (`#` + JSON of the parsed body with keys sorted recursively, if a body is JSON). Drop the query param `r` and any param named `_`/`t` used for cache-busting.
- Produces: `node tools/record.js INFO_JSON OUT_DIR` writes `OUT_DIR/responses.json` = `{ "<key>": {"status": int, "type": "json"|"text", "body": <parsed JSON or text>} }` and saves every `/t/`, `/p/`, `/f/` response to `OUT_DIR/files/<t|p|f>/<id>` (query dropped). Read-only POSTs recorded: `/api/thumbs`, `/api/search`, `/api/list`, `/api/timeline`, `/api/dirsize`, `/api/check`, `/api/meta`, `/api/albums/get`, `/api/thumbs/progress`, plus any POST whose path the recorder finds is read-only while running (ledger it).

- [ ] **Step 1: Failing test** `tools/test_key.js` (plain `node:assert`):
  - `demoKey("GET","/api/list?share=Pictures&path=Sky",null) === demoKey("GET","/api/list?path=Sky&share=Pictures",null)`
  - `demoKey("POST","/api/search",'{"q":"sunset","a":1}') === 'POST /api/search#{"a":1,"q":"sunset"}'`
  - `demoKey("GET","/t/abc?r=90",null) === "GET /t/abc"`
- [ ] **Step 2:** `node tools/test_key.js` → fails (module missing).
- [ ] **Step 3:** Write `demo-key.js` (UMD: `module.exports` in Node, `window.demoKey` in the browser).
- [ ] **Step 4:** `node tools/test_key.js` → passes.
- [ ] **Step 5:** Write `record.js`. Start from `readme_shots.js`'s login and launch code. Listen to every response; keep those matching the rules above. Visit: starmap (wait 4 s); every share and, by walking `/api/list` answers breadth-first, **every folder and subfolder on Home PC and Laptop**, in grid and list view, sorted by date and by name; open the viewer on the first, middle and last item of each folder and arrow through each folder once (records `/p/` and `/f/`); the PDF, text file and video; timeline (scroll to the end); search for `sunset`, `flowers`, `mountains`, `lake`, `snow`, `night sky`, `beach`, `forest`; devices, storage, activity, favourites, albums, clipboard, settings pages (open only, click nothing). Use desktop 1440×900 and phone 390×844 passes. Strip `Set-Cookie`. Write the search query list to `OUT_DIR/suggested.json`.
- [ ] **Step 6: Verify.** With the Task 1 hub running: `node tools/record.js out/info.json out/rec`. Expected: `responses.json` contains `GET /api/me`, `GET /api/shares`, a list answer for every folder, 8 search answers; `files/t`, `files/p`, `files/f` non-empty.
- [ ] **Step 7: Commit** `demo/demo-key.js tools/record.js tools/test_key.js` — "Record the demo hub's answers".

### Task 3: Build script, path rewriting, integrity and privacy checks

**Files:**
- Create: `SITE/tools/build_demo.py`
- Test: `SITE/tools/test_build.py` (unittest)

**Interfaces:**
- Consumes: Task 1 and Task 2 commands and output layout.
- Produces: `py tools/build_demo.py APP [--smart-from DIR]` runs Tasks 1–2 end to end, then writes `SITE/demo/` (app files + `data/responses.json`, `data/suggested.json`, `data/files/...` moved to `demo/t`, `demo/p`, `demo/f`), and exits non-zero if a check fails. Functions:
  - `rewrite_paths(text: str) -> str`: turns root asset literals into relative ones. Roots: `/t/ /p/ /f/ /vendor/ /fonts/ /starmap. /wormmap. /theme.js /style.css /app.js /icon.svg /icon-tile.svg /manifest.webmanifest /ca.crt /sw.js` when they start a quoted string, a backtick string, `src="`, `href="` or `url(`. `/api/` is left alone (the shim handles it).
  - `insert_shim(index_html: str) -> str`: adds `<script src="demo-key.js"></script><script src="demo-shim.js"></script>` before the first `<script`, and `<link rel="stylesheet" href="demo.css">` after `style.css`.
  - `missing_files(responses: dict, demo_dir: str) -> list[str]`: for every entry with an `id` in any recorded list/timeline/search answer, `t/<id>` (if it's an image or video kind), `p/<id>` (images) and `f/<id>` must exist.
  - `privacy_problems(root: str) -> list[str]`: scans every text file and JSON under `root` for: words from the uncommitted `tools/private-words.txt`, `gmail.com` other than `alex@gmail.com`, `C:\Users\` other than `C:\Users\you`, `/home/` other than `/home/user`, IPv4 addresses outside 127.0.0.0/8, 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, the tailnet range (100.64/10), and the strings `BEGIN PRIVATE KEY`, `client_secret`, `refresh_token`. Returns `"<file>:<line>: <match>"` items.
  - The demo home's real temp path (from `info.json`) is also scanned for and must not appear.

- [ ] **Step 1: Failing tests** in `test_build.py`:
  - `rewrite_paths('im.src = "/t/" + k')` → `'im.src = "./t/" + k'`; `rewrite_paths('fetch("/api/me")')` unchanged; `rewrite_paths('url(/fonts/Geist.woff2)')` → `'url(./fonts/Geist.woff2)'`; `rewrite_paths('<script src="/app.js">')` → `'<script src="./app.js">'`; `rewrite_paths('a = "/tmp/x"')` unchanged.
  - `insert_shim('<head><link rel="stylesheet" href="./style.css"><script src="./theme.js"></script>')` puts `demo-key.js` then `demo-shim.js` before `theme.js`, and `demo.css` after `style.css`.
  - `missing_files({"GET /api/list?path=Sky&share=Pictures": {"status":200,"type":"json","body":{"entries":[{"id":"x1","kind":"image"}]}}}, tmp)` → reports `t/x1`, `p/x1`, `f/x1`; after creating them → `[]`.
  - `privacy_problems` on a temp dir with a made-up Gmail address that isn't alex's and a 10.x private address reports both; with `"alex@gmail.com"` and `"192.0.2.4"` reports nothing.
- [ ] **Step 2:** `py -m unittest tools/test_build.py` → fails.
- [ ] **Step 3:** Implement the four functions and the end-to-end `main`. Adjust `missing_files`'s field names to what the recorded answers really use (ledger it). Pictures in `demo/t|p|f` keep the hub's bytes and names. After writing, if `demo/` plus the rest of the site exceeds 15 MB, fail and print the biggest files.
- [ ] **Step 4:** `py -m unittest tools/test_build.py` → passes.
- [ ] **Step 5: Verify end to end.** `py tools/build_demo.py %APP% --smart-from <a hub folder with smart search on>`. Expected: exit 0, "missing files: 0", "privacy problems: 0", size printed under 15 MB; the hub process it started is gone.
- [ ] **Step 6: Commit** `tools/build_demo.py tools/test_build.py demo/` — "Build the preview from a Stargate checkout".

### Task 4: The shim

**Files:**
- Create: `SITE/demo/demo-shim.js`
- Create: `SITE/tools/serve.py` (static server for checks: serves `SITE` at `http://127.0.0.1:8099/Stargate/`)
- Test: `SITE/tools/check_demo.js`

**Interfaces:**
- Consumes: `window.demoKey`; `data/responses.json`; `data/suggested.json`.
- Produces: `window.demoNotice(): void` (shows the preview notice; used by Task 5's UI); `window.DEMO = { suggested: string[], nameSearch(q: string): object }`.

Shim behaviour (the spec's "How the preview works" section is binding):
- Loads `data/responses.json` synchronously before `app.js` runs (sync XHR is acceptable here, it's one file; or block `app.js` by having the shim inject it after load — implementer's choice, ledger it).
- `fetch`: `/api/live/watch`, reads → recorded answer, else an empty valid answer (`{}` for objects; `{"entries":[]}`-shaped where the endpoint returns a list: derive the shape from any recorded answer of the same path). `/api/me` → recorded answer. `/ca.crt` → `404`. Change requests (any non-read POST/PUT/DELETE under `/api/`) → `403 {"error": <notice text>}` plus `demoNotice()`. Anything else → real network.
- `XMLHttpRequest` to `/api/` → same rules, delivered asynchronously with `load` events; `navigator.sendBeacon` to `/api/` → `true`, nothing sent.
- `EventSource("/api/live")` → object that fires `open` once and nothing else.
- `navigator.serviceWorker.register` → resolved promise, nothing registered.
- File `<input type=file>` change, drop of files, and paste of files anywhere in the app: `demoNotice()` and stop the event before the app sees it (capture phase).
- Search: a `/api/search` body whose query is in `suggested` → recorded answer; else `DEMO.nameSearch(q)`: builds a result in the recorded search answer's shape from every recorded list entry whose name contains `q` (case-insensitive), and sets a flag Task 5 reads to show the fallback line.

- [ ] **Step 1: Failing check** `tools/check_demo.js` (Playwright, Chrome, desktop 1440×900), run against `serve.py`. Assertions:
  - opening `/Stargate/demo/` shows the starmap canvas and no PIN screen within 8 s;
  - no `pageerror`, no console errors, and no request to any origin other than `127.0.0.1:8099`;
  - `navigator.serviceWorker.getRegistrations()` resolves to `[]`;
  - `go('Pictures','Holidays/Coast')` shows ≥ 5 `#main .tile.loaded img`;
  - opening the first tile shows the viewer image with `naturalWidth > 0`; ArrowRight changes the shown picture;
  - reloading with the viewer's hash in the URL opens that view again (Review Focus 1); same for a folder hash and the timeline;
  - the timeline shows day groups with loaded images;
  - triggering rename on a file shows the notice text and the app stays usable (a folder still opens afterwards);
  - `setInputFiles` on the app's upload input shows the notice and no element with the app's upload-progress class appears (Review Focus 4);
  - "download as zip" on a selection shows the notice; single download of a picture returns 200;
  - `/api/search` for `sunset` returns ≥ 1 result; for `coast` returns ≥ 1 result via name search.
- [ ] **Step 2:** `py tools/serve.py` in the background, then `node tools/check_demo.js` → fails (no shim yet).
- [ ] **Step 3:** Implement `demo-shim.js` and `serve.py`.
- [ ] **Step 4:** `node tools/check_demo.js` → all pass. Stop `serve.py` by its PID.
- [ ] **Step 5: Commit** `demo/demo-shim.js tools/serve.py tools/check_demo.js` — "Preview shim: answer reads, refuse changes".

### Task 5: Preview banner, notice, search suggestions

**Files:**
- Create: `SITE/demo/demo.css`, `SITE/demo/demo-ui.js` (loaded by `insert_shim` right after `demo-shim.js`; update Task 3's `insert_shim` test and function accordingly)
- Test: extend `SITE/tools/check_demo.js`

**Interfaces:**
- Consumes: `window.demoNotice` (implemented here; Task 4 calls it), `window.DEMO.suggested`, the name-search flag from Task 4.
- Produces: nothing for later tasks.

- [ ] **Step 1: Failing checks** added to `check_demo.js`:
  - the banner with the exact Global Constraints text is visible, and its bottom edge is above the top edge of the app's header (desktop) and the phone bottom bar is fully visible (390×844);
  - "Get started" links to `../#get-started`, "About Stargate" to `../`;
  - `demoNotice()` shows one notice with the exact text and a "Get started" link; calling it twice in a row still shows one;
  - focusing the search box shows chips for each `suggested` query; clicking `sunset` runs that search;
  - searching `coast` shows the fallback line with its exact text; searching `sunset` doesn't;
  - phone size, light theme: switching theme in the app persists after reload (Review Focus 5).
- [ ] **Step 2:** `node tools/check_demo.js` → new checks fail.
- [ ] **Step 3:** Implement. The banner is a normal-flow element before the app's root, height via a CSS variable the app's fixed elements are offset by (`demo.css` overrides the app's `top`/`padding-top` for its fixed header and viewer; the app's files stay unchanged). The notice uses the app's own toast styles if available (`#toaster`), otherwise a matching element. Chips use the app's filter-chip classes. Respect `prefers-reduced-motion`.
- [ ] **Step 4:** `node tools/check_demo.js` → all pass; rerun `py -m unittest tools/test_build.py` → passes.
- [ ] **Step 5: Commit** — "Preview banner, notice and suggested searches".

### Task 6: Landing page

**Files:**
- Create: `SITE/index.html` (replace), `SITE/landing.css`, `SITE/landing.js` (small: reduced-motion-aware reveal and the phone menu only), `SITE/images/` (WebP screenshots copied from `APP/docs/images/`: starmap, folder, viewer, timeline, search, phone, overview; `favicon.svg` from `APP/static/icon.svg`), `SITE/fonts/` (Geist, Orbitron woff2 plus their OFL files from `APP/static/fonts/`)
- Test: `SITE/tools/check_site.js`

**Interfaces:**
- Consumes: nothing from earlier tasks except the `/demo/` URL and the `#get-started` anchor that Task 5 links to.

Content and order are the spec's "Landing page" section. Fixed values: the hero line is "Your own private file hub. Your PC serves your phone and laptops over your home Wi-Fi. No cloud, no accounts."; buttons "Try the preview" (`demo/`) and "Get Stargate" (`https://github.com/ZeBlast/Stargate/releases`); section ids `what`, `how`, `private`, `google-drive`, `get-started`. The Google Drive section states: off by default; asks Google for read-only or full Drive permission as the user chooses, and why full permission is needed for read-and-write; files and sign-in tokens go only between Google and the user's own PC; nothing is sent to the publisher or anyone else; link to the policy. Footer: GitHub, Privacy policy (`privacy`), License.

- [ ] **Step 1: Failing check** `tools/check_site.js` (Chrome, 1440×900 and 390×844):
  - `/Stargate/` has `<title>` containing "Stargate", an `h1`, the exact hero line, and visible links to `demo/`, `privacy`, the releases URL;
  - `#google-drive` exists and contains "read-only", "off by default" and a link to `privacy`;
  - every `<img>` has non-empty `alt` and `naturalWidth > 0`;
  - no request leaves `127.0.0.1:8099`; no console errors;
  - no horizontal scroll at 390 px; all sections reachable by Tab.
- [ ] **Step 2:** `node tools/check_site.js` → fails.
- [ ] **Step 3:** Build the page in the app's design tokens (colours from `APP/static/style.css` `:root` dark theme; Orbitron for the wordmark; Geist for text). Render it with `render_diagram.js`-style screenshots at both sizes and look at them before moving on.
- [ ] **Step 4:** `node tools/check_site.js` → passes.
- [ ] **Step 5: Commit** — "New landing page".

### Task 7: Privacy policy and site housekeeping

**Files:**
- Create: `SITE/privacy.html`, `SITE/.nojekyll`
- Modify: `SITE/README.md` (what the branch holds and how to rebuild: `py tools/build_demo.py <checkout>`)
- Delete: `SITE/privacy.md`
- Test: extend `SITE/tools/check_site.js`

Content is the spec's "Privacy policy" section; the effective date is the publish date; contact is GitHub issues at `https://github.com/ZeBlast/Stargate/issues`. Include the Google API Services User Data Policy / Limited Use statement verbatim in meaning: use and transfer of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements (link to `https://developers.google.com/terms/api-services-user-data-policy`).

- [ ] **Step 1: Failing checks:** `/Stargate/privacy` and `/Stargate/privacy.html` both load a page whose `h1` contains "Privacy policy"; the page contains "Limited Use", "read-only", "no cookies", "GitHub"; it links back to `./`; `serve.py` maps extensionless paths to `.html` the way GitHub Pages does (add that to `serve.py`).
- [ ] **Step 2:** run → fails.
- [ ] **Step 3:** Write the page with the landing page's styles.
- [ ] **Step 4:** run → passes; `privacy_problems(SITE)` from Task 3 → empty.
- [ ] **Step 5: Commit** — "Real privacy policy; .nojekyll".

### Task 8: Whole-site checks and hand-over

- [ ] **Step 1:** Run `py tools/build_demo.py %APP% --smart-from <a hub folder with smart search on>` from clean (`git clean -n demo/` first, then remove generated files only). Expected: exit 0, 0 missing, 0 privacy problems, size under 15 MB.
- [ ] **Step 2:** Run `check_demo.js` and `check_site.js` in Chrome, then with Edge (`msedge.exe`) and Firefox (`playwright-core` Firefox if available; otherwise open the pages in Firefox manually and say so). Expected: all pass, or each difference ledgered.
- [ ] **Step 3:** Screenshots of the landing page (desktop, phone), the demo (starmap, folder, viewer, timeline, search with chips, the notice) and the policy into `tools/out/shots/`, and send them to the user.
- [ ] **Step 4:** Commit any fixes. Show the user `git status`, `git log --oneline origin/gh-pages..HEAD` and the site size, then stop and ask whether to push `gh-pages` to GitHub.
