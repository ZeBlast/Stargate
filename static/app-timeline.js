/* Stargate's page script, continued (app-timeline.js): Proton Drive sharing, the Timeline, the date bar, the page's scroll bar.
   The page script is split over several files that index.html loads in order: app.js first, then
   app-storage.js, app-sharing.js, app-manage.js, app-hub.js, app-timeline.js, and app-start.js, which
   starts the page once everything is defined. They share one global scope, like one file. */
"use strict";
/* ------------------------------------------------------------ Proton Drive sharing (stargate_proton) */
// Only the hub talks to Proton, through Proton's own command-line tool. Hub files only:
// a linked computer's file would first have to be copied to the hub.
function protonOffered(one) {
  const p = state.info && state.info.proton;
  return !!(p && p.enabled && one && !isView() && !isRemote(one.share) && !String(one.share).startsWith("@inbox") && one.rel);
}
const PROTON_ENDS = [["1d", "1 day"], ["7d", "7 days"], ["30d", "30 days"], ["", "Never"], ["date", "On a date…"]];
function protonEnds(exp) {
  return exp ? "until " + new Date(exp * 1000).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }) : "no end date";
}
async function copyText(text, inp) {
  try { await navigator.clipboard.writeText(text); toast("Copied"); } catch { if (inp) inp.select(); toast("Selected. Press Ctrl+C to copy."); }
}
async function protonDialog(target) {
  let st;
  try { st = await api("/api/proton"); } catch (err) { toast(err.message, { type: "error" }); return; }
  const what = target.file ? "file" : "folder";
  if (!st.enabled || !st.cli.found || !st.signed_in) {
    const why = !st.enabled ? "Proton Drive sharing is off." : !st.cli.found ? "Proton's command-line tool isn't installed on the hub yet." : "Stargate isn't signed in to Proton.";
    const body = openSheet("Share via Proton Drive", `<p>${why} Set it up under <b>Stars</b>, then come back to this ${what}.</p>
      <div class="row-actions"><span class="grow"></span><button class="btn" data-px>Cancel</button><a class="btn primary" href="#/cloud" data-px>Open Stars</a></div>`);
    body.querySelectorAll("[data-px]").forEach((b) => b.addEventListener("click", closeSheet));
    return;
  }
  const minDate = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  const body = openSheet(`Share a ${what} via Proton Drive`, `<form class="off-form" id="pxForm">
    <p>${what[0].toUpperCase() + what.slice(1)}: <b>${esc(target.name)}</b> <span class="muted" id="pxSize"></span></p>
    <p class="hint">${esc(st.hub)} uploads a copy to <b>your</b> Proton Drive (My files › ${esc(st.base)}) and makes a link anyone can open, in any browser, without a Proton account. Proton encrypts it on ${esc(st.hub)} before it leaves, names included, so Proton can't read it. View and download only.</p>
    <p class="hint warn" id="pxHidden" hidden></p>
    <fieldset class="field"><span>Link ends</span><div class="seg">${PROTON_ENDS.map(([v, l], i) => `<label class="chk"><input type="radio" name="ends" value="${v}"${i === 1 ? " checked" : ""}>${l}</label>`).join("")}</div></fieldset>
    <label class="field" id="pxDate" hidden><span>End date</span><input type="date" name="date" min="${minDate}"></label>
    <label class="field"><span>Password (optional)</span><input name="password" type="password" maxlength="50" autocomplete="new-password" spellcheck="false" placeholder="Anyone with the link can open it"></label>
    <p class="hint">With a password, the person needs the link <b>and</b> the password. Tell them the password another way, like in person or by phone.</p>
    <label class="chk"><input type="checkbox" name="trash" checked> Move the copy to Proton's trash when the link ends</label>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-px-x>Cancel</button><button class="btn primary">${ICONS.cloud}Upload and make link</button></div></form>`);
  const f = body.querySelector("#pxForm");
  body.querySelector("[data-px-x]").addEventListener("click", closeSheet);
  const sync = () => {
    const v = f.ends.value;
    body.querySelector("#pxDate").hidden = v !== "date";
    f.trash.disabled = v === "";
    if (v === "") f.trash.checked = false;
  };
  f.querySelectorAll("[name=ends]").forEach((r) => r.addEventListener("change", sync));
  postJSON("/api/proton/check", { share: target.share, path: target.path }).then((c) => {
    const sz = body.querySelector("#pxSize");
    if (sz) sz.textContent = `(${fmtSize(c.size)}${c.kind === "folder" ? `, ${c.files} file${c.files === 1 ? "" : "s"}` : ""})`;
    const hid = body.querySelector("#pxHidden");
    if (hid && c.hidden) { hid.hidden = false; hid.textContent = `This folder holds ${c.hidden} hidden or system file${c.hidden === 1 ? "" : "s"} (like desktop.ini) that Stargate doesn't show. They'll be uploaded too.`; }
  }).catch(() => {});
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    let expires = f.ends.value;
    if (expires === "date") {
      if (!f.date.value) { toast("Choose an end date", { type: "error" }); return; }
      expires = f.date.value;
    }
    try {
      const r = await postJSON("/api/proton/share", { share: target.share, path: target.path, password: f.password.value, expires, remove_after: f.trash.checked });
      f.password.value = "";
      protonProgress(body, r.id, target.name);
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
function protonProgress(body, id, name) {
  body.innerHTML = `<div class="pair guest-made"><h2>${ICONS.spin}<span> Uploading to Proton…</span></h2>
    <p class="hint"><b>${esc(name)}</b> is being encrypted and uploaded from the hub. You can close this: the link will also be on the Stars page when it's ready.</p>
    <div class="row-actions"><span class="grow"></span><button class="btn ghost danger" data-px-cancel>Cancel upload</button><button class="btn" data-px-close>Close</button></div></div>`;
  body.querySelector("[data-px-close]").addEventListener("click", closeSheet);
  body.querySelector("[data-px-cancel]").addEventListener("click", async () => {
    try { await postJSON("/api/proton/cancel", { id }); toast("Upload cancelled"); closeSheet(); } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
  const tick = async () => {
    if (!body.isConnected || !body.querySelector("[data-px-cancel]")) return;
    let s;
    try { s = (await api("/api/proton")).shares.find((x) => x.id === id); } catch { return setTimeout(tick, 4000); }
    if (!s || !body.isConnected) return;
    if (s.state === "linking") body.querySelector("h2").lastChild.textContent = " Making the link…";
    if (s.state === "ready") {
      body.innerHTML = `<div class="pair guest-made"><h2>Proton link ready</h2>
        <p class="hint">Opens <b>${esc(s.name)}</b> for anyone with the link, ${esc(protonEnds(s.exp))}.${s.password ? " They also need the password you chose." : ""} Send it over a private message.</p>
        <span class="copyrow"><input readonly id="pxUrl" value="${esc(s.url)}"><button class="btn" data-px-copy>Copy</button></span>
        <p><a class="btn ghost" href="#/cloud">All Proton links</a></p></div>`;
      body.querySelector("[data-px-copy]").addEventListener("click", () => copyText(s.url, body.querySelector("#pxUrl")));
      return;
    }
    if (s.state === "failed") {
      body.innerHTML = `<div class="pair guest-made"><h2>Couldn't share it</h2><p class="hint">${esc(s.error || "Proton's tool stopped with an error.")}</p>
        <div class="row-actions"><span class="grow"></span><button class="btn" data-px-close>Close</button></div></div>`;
      body.querySelector("[data-px-close]").addEventListener("click", closeSheet);
      return;
    }
    if (s.state !== "cancelled") setTimeout(tick, 1500);
  };
  setTimeout(tick, 800);
}
async function paintProton() {
  const box = $("#protonBox");
  if (!box) return;
  let p;
  try { p = await api("/api/proton"); } catch (err) { box.innerHTML = `<p class="hint">${esc(err.message)}</p>`; return; }
  if (!$("#protonBox") || p.unavailable) { if (box) box.innerHTML = ""; return; }
  const hub = esc(p.hub);
  const touch = `<ul class="cl-checks">
    <li class="ok">${ICONS.lock}<span><b>Reaches Proton:</b><span class="muted">your sign-in, the files and folders you choose to share (encrypted on ${hub} before they leave, names included), small encrypted previews of photos, and each link's settings. Proton's tool also sends anonymous crash reports and usage counts if your Proton account allows them (Proton: Settings › Privacy).</span></span></li>
    <li class="ok">${ICONS.shield}<span><b>Never reaches Proton:</b><span class="muted">anything you didn't share: no other names or files, no search words, nothing from phones or laptops.</span></span></li>
    <li class="ok">${ICONS.info}<span><b>Stored on ${hub}:</b><span class="muted">Proton's tool keeps its sign-in in Windows Credential Manager, encrypted for your Windows account. Stargate never sees your Proton password. The links it made are saved encrypted the same way.</span></span></li></ul>`;
  let h = `<section class="card cl-card" id="protonCard"><div class="cl-hero"><span class="cl-mark">${ICONS.cloud}</span><div><h2>Proton Drive sharing${p.enabled ? "" : " is off"}</h2>
    <p class="muted">Right-click a file or folder and choose <b>Share via Proton Drive…</b> for a link anyone can open. ${hub} uploads an end-to-end encrypted copy; your PC stays closed to the internet.</p></div></div>`;
  if (!p.enabled) {
    h += `<h3 class="st-h">Before you start</h3><ul class="cl-checks">${protonCliItem(p)}
      <li class="todo">${ICONS.info}<span><b>A Proton account</b><span class="muted">The free plan has 5 GB; shared copies count against it.</span></span></li></ul>
      <details class="cl-touch"><summary>${ICONS.info}What touches Proton, and what never does</summary>${touch}</details>
      <div class="row-actions"><span class="grow"></span><button class="btn primary" data-px-act="enable"${p.cli.found ? "" : " disabled"}>${ICONS.cloud}Turn on Proton Drive sharing</button></div></section>`;
    box.innerHTML = h;
    return;
  }
  if (!p.cli.found) {
    h += `<ul class="cl-checks">${protonCliItem(p)}</ul>`;
  } else if (!p.signed_in) {
    const sig = p.signin;
    if (sig && sig.step === "waiting" && sig.url) {
      h += `<div class="cl-signin"><p><b>Finish signing in to Proton.</b> A Proton sign-in page should have opened on ${hub}. If you're not at ${hub}, open it on this device:</p>
        <p><a class="btn primary" href="${esc(sig.url)}" target="_blank" rel="noopener noreferrer">Open Proton sign-in</a> <button class="btn ghost" data-px-act="signin-cancel">Cancel</button></p>
        <p class="muted cl-small">This page notices when you're done. The sign-in link works for a few minutes.</p></div>`;
      setTimeout(() => { if (parseHash().page === "cloud") paintProton(); }, 3000);
    } else {
      if (sig && sig.step === "failed") h += `<p class="hint warn">Sign-in didn't finish: ${esc(sig.error)}</p>`;
      if (p.signed_in === null) h += `<p class="hint warn">Couldn't reach Proton just now. Check ${hub}'s internet connection.</p>`;
      h += `<p class="muted">Proton's tool is installed${p.cli.version ? ` <span class="cl-small">(${esc(p.cli.version)})</span>` : ""}. Sign in with your Proton account. Proton shows a note that this is a third-party app using its official tool; that's expected.</p>
        <div class="row-actions"><span class="grow"></span><button class="btn primary" data-px-act="signin">${ICONS.lock}Sign in to Proton</button></div>`;
    }
  } else {
    h += `<div class="cl-bar"><h2 class="section-title">Links</h2><span class="muted">Signed in · ${esc(p.cli.version || "Proton Drive")}</span></div>`;
    h += p.shares.length ? `<div class="rows">${p.shares.map(protonRow).join("")}</div>`
      : `<p class="hint">No Proton links yet. Right-click a file or folder on ${hub} and choose <b>Share via Proton Drive…</b></p>`;
    if (p.shares.some((s) => ["waiting", "uploading", "linking"].includes(s.state))) setTimeout(() => { if (parseHash().page === "cloud") paintProton(); }, 2500);
  }
  h += `<details class="cl-more"><summary>${ICONS.info}What touches Proton, and what never does</summary>${touch}</details>
    <div class="cl-off">${p.signed_in ? `<button class="btn ghost" data-px-act="signout">Sign out of Proton</button>` : ""}<button class="btn ghost danger" data-px-act="disable">Turn off Proton Drive sharing</button>
    <span class="muted">Links you made keep working until they end or you remove them in Proton.</span></div></section>`;
  box.innerHTML = h;
}
function protonCliItem(p) {
  return `<li class="${p.cli.found ? "ok" : "todo"}">${p.cli.found ? ICONS.ok : ICONS.note}<span>${p.cli.found
    ? `<b>Proton's command-line tool is installed</b> <span class="muted">Proton's own official tool. Stargate asks it to upload and make links; it does the encryption.</span>`
    : `<b>Install Proton's command-line tool on ${esc(p.hub)}</b><span class="muted">Download it from <b>proton.me/download/drive/cli</b> (Windows). Put <code>proton-drive.exe</code> in Stargate's <code>tools</code> folder, then restart Stargate.</span>`}</span></li>`;
}
function protonRow(s) {
  const st = { waiting: "Waiting", uploading: "Uploading…", linking: "Making link…", ready: "", failed: "Failed", cancelled: "Cancelled" }[s.state] ?? s.state;
  const ended = s.exp && s.exp * 1000 < Date.now();
  return `<div class="row px-row"><span class="nm">${ICONS.cloud} ${esc(s.name)} <span class="badge secondary">${s.kind === "file" ? "File" : "Folder"}</span>${st ? ` <span class="badge${s.state === "failed" ? " danger" : ""}">${esc(st)}</span>` : ended ? ` <span class="badge">Ended</span>` : ""}${s.password ? ` <span class="badge secondary">${ICONS.lock}Password</span>` : ""}
    <br><small class="meta">${fmtSize(s.size)} · ${esc(protonEnds(s.exp))}${s.remove_after ? ", then to Proton's trash" : ""} · shared ${ago(s.created)} from ${esc(s.from || "the hub")}</small>
    ${s.error ? `<br><small class="meta">${esc(s.error)}</small>` : ""}
    ${s.url ? `<br><span class="copyrow"><input readonly value="${esc(s.url)}" aria-label="Link"><button class="btn" data-px-copy="${esc(s.url)}">Copy</button></span>` : ""}</span>
    ${["waiting", "uploading", "linking"].includes(s.state) ? `<button class="btn ghost" data-px-cancel="${esc(s.id)}">Cancel</button>` : `<button class="btn ghost" data-px-remove="${esc(s.id)}" data-name="${esc(s.name)}">Remove</button>`}</div>`;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-px-act], [data-px-copy], [data-px-cancel], [data-px-remove]");
  if (!b || !$("#protonBox") || !$("#protonBox").contains(b)) return;
  try {
    if (b.dataset.pxCopy) return copyText(b.dataset.pxCopy, b.previousElementSibling);
    if (b.dataset.pxCancel) { await postJSON("/api/proton/cancel", { id: b.dataset.pxCancel }); return paintProton(); }
    if (b.dataset.pxRemove) {
      if (!await confirmDialog("Remove this Proton link?", `The link to ${b.dataset.name} stops working, and its copy goes to your Proton Drive's trash.`, "Remove", true)) return;
      b.disabled = true;
      await postJSON("/api/proton/remove", { id: b.dataset.pxRemove });
      toast("Link removed", { type: "success" });
      return paintProton();
    }
    const act = b.dataset.pxAct;
    if (act === "enable" || act === "disable") {
      if (act === "disable" && !await confirmDialog("Turn off Proton Drive sharing?", "Stargate signs out of Proton. Links you already made keep working until they end, or until you remove them in the Proton Drive app.", "Turn off", true)) return;
      await postJSON("/api/proton/enable", { on: act === "enable" });
      await refreshInfo();
      return paintProton();
    }
    if (act === "signin") {
      b.disabled = true;
      const r = await postJSON("/api/proton/signin", {});
      if (r.signin && r.signin.url && !(state.info && state.info.here)) window.open(r.signin.url, "_blank", "noopener,noreferrer");
      return paintProton();
    }
    if (act === "signin-cancel" || act === "signout") { await postJSON("/api/proton/" + act, {}); return paintProton(); }
  } catch (err) { b.disabled = false; if (err.message) toast(err.message, { type: "error" }); }
});

/* ------------------------------------------------------------ The Timeline */

// Every file on the hub and linked computers, newest first (date taken, else
// modified), from the hub's index: no other computer is asked anything to
// draw it, so it opens even when one is off. The summary (how many files on
// each day) sizes the whole page at once, exactly: one block per day, rows of
// the current column count. Files are fetched in pages only for the days in
// view (a jump with the date bar asks for that day directly), and only the
// rows near the screen are in the page. Drive isn't in the index, so it isn't here.
const TLINE_KINDS = [["all", "All"], ["media", "Photos & videos"], ["docs", "Documents"], ["other", "Other"]];
const TLINE_PAGE = 300, TLINE_OVER_PX = 700, TLINE_SUMMARY_MS = 5 * 60000;
const TLINE = { kind: localGet("tlKind") || "media", devs: [], days: null, total: 0, index: null, byDay: new Map(), seen: new Set(),
  secs: [], cols: 0, rowH: 0, filling: new Map(), gen: 0, gen2: 0, epoch: 0, sumAt: 0, raf: 0 };
// "Tue 3 June 2025" from "2025-06-03"; this year's days leave the year out
function dayLabel(day) {
  const [y, m, d] = day.split("-").map(Number), dt = new Date(y, m - 1, d);
  const part = (o) => dt.toLocaleDateString(undefined, o);
  return `${part({ weekday: "short" })} ${d} ${part({ month: "long" })}${y === new Date().getFullYear() ? "" : " " + y}`;
}
function tlineBody(extra) { return { kind: TLINE.kind, devs: TLINE.devs, ...extra }; }
// A page of rows into the day buckets. Each bucket only ever holds the start
// of its day, in order (a page starts at a day's start or where it left off),
// so a row already there is skipped and the rest follow on.
function tlineAdd(results) {
  for (const r of results) {
    const id = r.cursor[1];
    if (TLINE.seen.has(id)) continue;
    TLINE.seen.add(id);
    const x = searchEntry(r);
    x.cursor = r.cursor; x.day = r.day; x.date = r.date;
    if (!TLINE.byDay.has(r.day)) TLINE.byDay.set(r.day, []);
    TLINE.byDay.get(r.day).push(x);
    state.shown.set(x.key, x);
  }
}
function tlineReset() { TLINE.byDay = new Map(); TLINE.seen = new Set(); TLINE.filling = new Map(); }
// The summary: asked when the page opens and every 5 minutes while it's in view.
async function tlineSummary() {
  const gen = TLINE.gen;
  const r = await postJSON("/api/timeline", tlineBody({ summary: true, limit: TLINE_PAGE }));
  if (gen !== TLINE.gen) return false;
  TLINE.sumAt = Date.now();
  const same = TLINE.days && JSON.stringify(TLINE.days) === JSON.stringify(r.days);
  TLINE.index = r.index;
  if (!same) {
    // days whose count changed, or that are gone (their files moved to the
    // day they were taken), are fetched again; the rest stay as they are
    const was = new Map(TLINE.days || []), now = new Map(r.days);
    for (const d of new Set([...was.keys(), ...now.keys()])) {
      if (was.get(d) === now.get(d)) continue;
      for (const x of TLINE.byDay.get(d) || []) { TLINE.seen.delete(x.cursor[1]); state.shown.delete(x.key); }
      TLINE.byDay.delete(d);
    }
    TLINE.epoch++;  // a page still on its way was asked for under the old days: it's dropped
    TLINE.filling = new Map();
    TLINE.days = r.days; TLINE.total = r.total;
  }
  tlineAdd(r.results);
  return !same;
}
// Load day i up to `need` files (a page at a time, from where its bucket ends).
function tlineFill(i, need) {
  const sec = TLINE.secs[i];
  if (!sec || TLINE.filling.has(sec.day)) return TLINE.filling.get(sec && sec.day);
  const gen = TLINE.gen, epoch = TLINE.epoch, filling = TLINE.filling;
  const p = (async () => {
    try {
      for (let guard = 0; guard < 40; guard++) {
        const have = (TLINE.byDay.get(sec.day) || []).length;
        if (have >= Math.min(need, sec.n)) return;
        const last = have ? TLINE.byDay.get(sec.day)[have - 1].cursor : null;
        const r = await postJSON("/api/timeline", tlineBody(last ? { before: last, limit: TLINE_PAGE } : { day: sec.day, limit: TLINE_PAGE }));
        if (gen !== TLINE.gen || epoch !== TLINE.epoch) return;
        tlineAdd(r.results);
        if ((TLINE.byDay.get(sec.day) || []).length === have) { sec.n = have; return; }  // the index changed under us: take what's there
      }
    } finally { filling.delete(sec.day); }
  })();
  TLINE.filling.set(sec.day, p);
  p.then(() => { if (gen === TLINE.gen) tlinePaint(); }, () => {});
  return p;
}
function renderTimeline() {
  const devs = devices().filter((d) => d.id === "hub" || (d.kind !== "cloud" && (!TLINE.index || TLINE.index.devices.some((x) => x.dev === d.id))));
  const chip = (attr, v, label, on) => `<button class="chip-btn${on ? " on" : ""}" role="radio" aria-checked="${on}" ${attr}="${esc(v)}">${esc(label)}</button>`;
  $("#main").innerHTML = `<div class="tline-page">
    <div class="page-head"><div><h1>Timeline</h1>${lede("Everything on every device, newest first.")}</div></div>
    <div class="tline-bar"><div class="chips" role="radiogroup" aria-label="Show">${TLINE_KINDS.map(([k, l]) => chip("data-tkind", k, l, TLINE.kind === k)).join("")}</div>
    <div class="chips" role="radiogroup" aria-label="Devices">${chip("data-tdev", "all", "Every device", !TLINE.devs.length)}${devs.map((d) => chip("data-tdev", d.id, d.name, TLINE.devs.length === 1 && TLINE.devs[0] === d.id)).join("")}</div></div>
    <div id="tlBody">${TLINE.days ? "" : `<div class="grid">${'<span class="tile skel"></span>'.repeat(18)}</div>`}</div></div>`;
  if (TLINE.days) tlineDraw();
  const gen = TLINE.gen;
  tlineSummary().then((changed) => {
    if (gen !== TLINE.gen || parseHash().page !== "timeline") return;
    if (changed || !TLINE.secs.length) tlineDraw(true); else tlinePaint();
  }, (err) => {
    if (TLINE.days || !$("#tlBody")) return;
    $("#tlBody").innerHTML = emptyState(ICONS.bad, err.status === 503 ? "The index is still being built" : "The Timeline didn't load", err.status === 503 ? "Every file is being read once; the Timeline fills in when that's done." : esc(err.message));
  });
}
document.addEventListener("click", (e) => {
  const k = e.target.closest("[data-tkind], [data-tdev]");
  if (!k || parseHash().page !== "timeline") return;
  if (k.dataset.tkind) { TLINE.kind = k.dataset.tkind; localSet("tlKind", TLINE.kind); }
  else TLINE.devs = k.dataset.tdev === "all" ? [] : [k.dataset.tdev];
  TLINE.gen++; TLINE.days = null; TLINE.secs = []; tlineReset();
  scrollTo(0, 0);
  renderTimeline();
});
setInterval(() => {
  if (parseHash().page !== "timeline" || document.hidden || !$("#viewer").hidden || Date.now() - TLINE.sumAt < TLINE_SUMMARY_MS) return;
  const gen = TLINE.gen;
  tlineSummary().then((changed) => { if (changed && gen === TLINE.gen && parseHash().page === "timeline") tlineDraw(true); }, () => {});
}, 30000);
// One block per day, sized from the summary. `keep`: hold the first file in view where it is.
function tlineDraw(keep) {
  const body = $("#tlBody");
  if (!body || !TLINE.days) return;
  const anchor = keep ? tlineAnchor() : null;
  if (!TLINE.days.length) {
    TLINE.secs = []; barModelOverride = null;
    body.innerHTML = emptyState(ICONS.clock, "Nothing here yet", TLINE.kind === "media" ? "Photos and videos on the hub and linked computers show here, newest first." : "No files of this kind on these devices.");
    return;
  }
  body.innerHTML = TLINE.days.map(([d]) => dayHead({ day: d, label: dayLabel(d) }) + `<div class="tl-day" data-tday="${d}"><div class="tl-in grid"></div></div>`).join("");
  const els = body.querySelectorAll(".tl-day");
  TLINE.secs = TLINE.days.map(([day, n], i) => ({ day, n, el: els[i], inner: els[i].firstElementChild, from: -1, to: -1, top: 0 }));
  tlineLayout();
  if (anchor) tlineRestore(anchor);
  tlinePaint();
  paintPeek();
}
// Columns and row height from one tile of the real grid (theme, size, width), then every day's height.
function tlineLayout() {
  const s0 = TLINE.secs[0];
  if (!s0) return;
  s0.inner.innerHTML = `<span class="tile"></span>`;
  const cs = getComputedStyle(s0.inner), one = s0.inner.firstElementChild;
  TLINE.cols = Math.max(1, cs.gridTemplateColumns.split(" ").filter(Boolean).length);
  TLINE.rowH = one.getBoundingClientRect().height + (parseFloat(cs.rowGap) || 0);
  s0.inner.textContent = "";
  for (const x of TLINE.secs) { x.el.style.height = Math.round(Math.ceil(x.n / TLINE.cols) * TLINE.rowH) + "px"; x.from = x.to = -1; x.inner.textContent = ""; }
  for (const x of TLINE.secs) { x.top = x.el.getBoundingClientRect().top + scrollY; x.head = x.el.previousElementSibling.getBoundingClientRect().top + scrollY; }
  TLINE.width = $("#tlBody").clientWidth;
  barModelOverride = { v: ++TLINE.gen2, stops: tlineStops() };
  dateBar.refresh();
}
function tlineStops() {
  const stops = [];
  let lastYear = null;
  for (const x of TLINE.secs) {
    const y = x.day.slice(0, 4);
    stops.push({ y: x.head, sub: new Date(+y, +x.day.slice(5, 7) - 1, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" }), mark: y !== lastYear ? y : undefined });
    lastYear = y;
  }
  return stops;
}
function tlineTile(f) {
  if (f.online === false) return iconTileHtml(f).replace('class="tile icon-tile', 'class="tile icon-tile offline');
  if (f.kind === "image" || (f.kind === "video" && tlFor(f))) return tileHtml(f, 0);
  if (f.kind === "video") return `<button class="tile vid loaded${itemCls(f)}" data-key="${esc(f.key)}" data-id="${esc(f.id || "")}" draggable="true" aria-label="${esc(f.name)}"><span class="vph" aria-hidden="true">${ICONS.video}</span><span class="badge">▶ VIDEO</span><span class="also"></span><span class="cap">${esc(f.name)} · ${fmtSize(f.size)}</span><span class="check"></span></button>`;
  return iconTileHtml(f);
}
// The rows near the screen, for the days near the screen; anything not loaded yet is asked for.
function tlinePaint() {
  if (!TLINE.secs.length || !TLINE.secs[0].el.isConnected) return;
  if ($("#tlBody").clientWidth !== TLINE.width) return tlineDraw(true);
  const y0 = scrollY - TLINE_OVER_PX, y1 = scrollY + innerHeight + TLINE_OVER_PX, rowH = TLINE.rowH, cols = TLINE.cols;
  let lo = 0, hi = TLINE.secs.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; const x = TLINE.secs[m]; if (x.top + Math.ceil(x.n / cols) * rowH < y0) lo = m + 1; else hi = m; }
  const live = new Set();
  for (let i = lo; i < TLINE.secs.length && TLINE.secs[i].top <= y1; i++) {
    const x = TLINE.secs[i], rows = Math.ceil(x.n / cols);
    live.add(x);
    const from = Math.max(0, Math.floor((y0 - x.top) / rowH)), to = Math.min(rows, Math.ceil((y1 - x.top) / rowH));
    const have = TLINE.byDay.get(x.day) || [];
    if (have.length < Math.min(x.n, to * cols)) tlineFill(i, to * cols);
    const items = have.slice(from * cols, to * cols);
    const key = from + ":" + items.length;
    if (x.painted === key) continue;
    x.painted = key;
    vwFill({ inner: x.inner, render: tlineTile }, items);
    x.inner.style.transform = `translateY(${Math.round(from * rowH)}px)`;
  }
  for (const x of TLINE.painted || []) if (!live.has(x)) { x.inner.textContent = ""; x.painted = ""; }
  TLINE.painted = live;
  const rg = document.querySelector("#peek [data-tl-range]");
  if (rg) rg.textContent = tlineRange();
  tlSoon();
}
addEventListener("scroll", () => {
  if (TLINE.raf || parseHash().page !== "timeline") return;
  TLINE.raf = requestAnimationFrame(() => { TLINE.raf = 0; tlinePaint(); });
}, { passive: true });
addEventListener("resize", () => { if (parseHash().page === "timeline" && TLINE.secs.length) requestAnimationFrame(tlinePaint); });
// Where file `key` is drawn (day index, row), or null.
function tlinePlace(key) {
  const f = shown(key);
  if (!f || !f.day) return null;
  const i = TLINE.secs.findIndex((x) => x.day === f.day);
  const j = i < 0 ? -1 : (TLINE.byDay.get(f.day) || []).indexOf(f);
  return j < 0 ? null : { i, y: TLINE.secs[i].top + Math.floor(j / TLINE.cols) * TLINE.rowH };
}
function tlineAnchor() {
  const topBar = document.querySelector(".topbar").getBoundingClientRect().bottom;
  const el = [...$("#main").querySelectorAll(".tl-day [data-key]")].find((t) => t.getBoundingClientRect().bottom > topBar);
  return el ? { key: el.dataset.key, at: el.getBoundingClientRect().top } : null;
}
function tlineRestore(a) { const p = tlinePlace(a.key); if (p) scrollTo(0, p.y - a.at); }
// Bring file `key` into view (coming back from the viewer); its element, once drawn.
function tlineReveal(key) {
  const p = tlinePlace(key);
  if (!p) return null;
  const topBar = document.querySelector(".topbar").getBoundingClientRect().bottom;
  if (p.y - scrollY < topBar || p.y + TLINE.rowH - scrollY > innerHeight) scrollTo(0, p.y - topBar - Math.max(0, (innerHeight - topBar - TLINE.rowH) / 2));
  tlinePaint();
  return $("#main").querySelector(`.tl-day [data-key="${CSS.escape(key)}"]`);
}
// The viewer steps through the files loaded in a row around the one opened,
// and asks for more as it nears either end.
function tlineRun(a) {
  const out = [];
  for (let j = a; j < TLINE.secs.length; j++) {
    const have = TLINE.byDay.get(TLINE.secs[j].day) || [];
    out.push(...have);
    if (have.length < TLINE.secs[j].n) break;
  }
  return out;
}
function tlineOpen(f) {
  const media = (x) => x.kind === "image" || x.kind === "video";
  const i = TLINE.secs.findIndex((x) => x.day === f.day);
  if (i < 0) return false;
  let a = i;
  while (a > 0 && (TLINE.byDay.get(TLINE.secs[a - 1].day) || []).length >= TLINE.secs[a - 1].n) a--;
  const online = (x) => x.online !== false;
  let run = tlineRun(a);  // every file loaded in a row, offline ones too: what's counted and paged by
  const list = run.filter(online);  // what the viewer steps through
  if (TLINE.kind !== "media") {
    // mixed kinds: photos step through photos, other files through other files (what's loaded)
    if (media(f)) { const l = list.filter(media); openViewer(l.indexOf(f), l); } else openFile(f, list.filter((x) => !media(x)));
    return true;
  }
  const before = (k) => TLINE.secs.slice(0, k).reduce((s, x) => s + x.n, 0);
  const src = {
    total: TLINE.total, offset: before(a), first: a, busy: [null, null],
    // where file m is in the whole Timeline (offline files count, so the numbers match the page)
    pos(m) { return this.offset + run.indexOf(m) + 1; },
    more(dir) { return dir > 0 ? run.length + this.offset < this.total : this.first > 0; },
    // more files at one end; resolves to how many the viewer got (it keeps going past offline ones)
    loadMore(dir) {
      const b = dir > 0 ? 1 : 0;
      if (this.busy[b]) return this.busy[b];
      const step = async () => {
        if (dir > 0) {
          // the day the run ends in: the rest of it (or the next day)
          let j = this.first, n = 0;
          while (j < TLINE.secs.length && n + TLINE.secs[j].n <= run.length) n += TLINE.secs[j++].n;
          if (j >= TLINE.secs.length) return 0;
          await (tlineFill(j, (TLINE.byDay.get(TLINE.secs[j].day) || []).length + TLINE_PAGE) || Promise.resolve());
          const fresh = tlineRun(this.first);
          if (fresh.length <= run.length) return 0;
          const add = fresh.slice(run.length);
          run = fresh; list.push(...add.filter(online));
          return add.filter(online).length;
        }
        const j = this.first - 1;
        await (tlineFill(j, TLINE.secs[j].n) || Promise.resolve());
        const add = TLINE.byDay.get(TLINE.secs[j].day) || [];
        run = [...add, ...run]; this.first = j; this.offset -= TLINE.secs[j].n;
        const got = add.filter(online);
        list.unshift(...got);
        if (state.vList === list) state.vIndex += got.length;
        return got.length;
      };
      this.busy[b] = (async () => {
        try {
          for (let guard = 0; guard < 20; guard++) { const k = await step(); if (k || !this.more(dir)) return k; }
          return 0;
        } finally { this.busy[b] = null; }
      })();
      return this.busy[b];
    },
  };
  openViewer(list.indexOf(f), list, src);
  return true;
}

/* ------------------------------------------------------------ The date bar */

// The window's system scroll bar is hidden (on computers with a mouse) and
// the app draws its own rail, under the top bar and beside the preview
// panel. It also says where you are. In a folder its marks follow the
// sort (years for Newest, letters for Name, size bands for Size), and
// pointing at or dragging it shows a bubble ("June 2023"); a click jumps
// there. The Timeline gives it its own marks (see timelineBarModel). On a
// touch screen the system bar stays, and a handle with the same bubble
// appears while you scroll. It only drives the page's normal scrolling, so
// the keyboard, the wheel, Page Up/Down and screen readers work as before.
// Forced colours, or "Use the system scroll bar" (menu), turn it off.
//
// A model is { stops: [{ y, sub, mark }] } in page coordinates, in order:
// `sub` is the bubble's text from y on, `mark` (optional) a label on the rail.
const DATE_BAR_GAP = 14;  // px: a mark closer than this to the previous one is left out
const SIZE_BANDS = [[1 << 30, "> 1 GB"], [100 << 20, "100 MB–1 GB"], [10 << 20, "10–100 MB"], [1 << 20, "1–10 MB"], [0, "< 1 MB"]];
function sizeBand(n) { return SIZE_BANDS.find(([min]) => (n || 0) >= min)[1]; }
function monthYear(t) { return new Date(t * 1000).toLocaleDateString(undefined, { month: "long", year: "numeric" }); }
// Where each drawn-or-not entry starts on the page, in the order shown.
// A day's first row starts at its "Group by date" heading, so a jump shows the heading too.
function itemPlaces() {
  const headTop = (grid) => { const h = grid && grid.previousElementSibling; return h && h.classList.contains("day-head") ? h.getBoundingClientRect().top + scrollY : null; };
  if (VW && VW.secs.every((x) => x.el.isConnected)) {
    const out = [];
    for (const x of VW.secs) {
      const top = x.el.getBoundingClientRect().top + scrollY, head = headTop(x.el);
      x.items.forEach((f, j) => { const row = Math.floor(j / x.cols); out.push({ f, y: row === 0 && head !== null ? head : top + row * x.rowH }); });
    }
    return out;
  }
  return allItemEls().map((el) => {
    const g = el.parentElement, head = g && el.offsetTop === g.firstElementChild.offsetTop ? headTop(g) : null;
    return { f: shown(el.dataset.key), y: head !== null ? head : el.getBoundingClientRect().top + scrollY };
  }).filter((x) => x.f);
}
function folderBarModel(sort) {
  const places = itemPlaces();
  if (!places.length) return null;
  const stops = [];
  let lastMark = null, lastSub = null;
  const firstDir = places.find((p) => p.f.dir);
  if (firstDir) { stops.push({ y: firstDir.y, sub: "Folders" }); lastSub = "Folders"; }
  for (const { f, y } of places) {
    if (f.dir) continue;  // folders are listed first, by name, whatever the sort
    let mark, sub;
    if (sort === "name") {
      const c = (f.name || "").trim().charAt(0).toUpperCase();
      mark = sub = /[A-Z]/.test(c) ? c : "#";
    } else if (sort === "size") {
      mark = sub = sizeBand(f.size);
    } else {
      if (!f.mtime) continue;
      mark = String(new Date(f.mtime * 1000).getFullYear());
      sub = monthYear(f.mtime);
    }
    if (sub === lastSub && mark === lastMark) continue;
    stops.push({ y, sub, mark: mark !== lastMark ? mark : undefined });
    lastMark = mark; lastSub = sub;
  }
  return { stops };
}
// The model for what's on screen now (null: just a scroll bar).
let barModelOverride = null;  // the Timeline sets its own
function currentBarModel() {
  const { share, page } = parseHash();
  if (page === "timeline") return barModelOverride;
  if (!share || page || $("#viewer").hidden === false) return null;
  return folderBarModel(state.sort);
}
function subAt(model, y) {
  let lo = 0, hi = model.stops.length - 1, best = model.stops[0];
  while (lo <= hi) { const m = (lo + hi) >> 1; if (model.stops[m].y <= y + 1) { best = model.stops[m]; lo = m + 1; } else hi = m - 1; }
  return best ? best.sub : "";
}
const dateBar = (function () {
  const fine = matchMedia("(hover: hover) and (pointer: fine)"), forced = matchMedia("(forced-colors: active)");
  const bar = document.createElement("div"), thumb = document.createElement("div"), marks = document.createElement("div"), bubble = document.createElement("div");
  bar.className = "datebar"; thumb.className = "datebar-thumb"; marks.className = "datebar-marks"; bubble.className = "datebar-bubble";
  bar.setAttribute("aria-hidden", "true");
  bubble.hidden = true;
  // While dragging, a wheel of the months (letters, sizes) beside the thumb: the one
  // you're at, largest and furthest out; the ones before and after curving back to the rail.
  // It rolls with the scroll (a month glides up as you pass through it), so the thumb, the
  // page and the wheel always agree.
  const wheel = document.createElement("div");
  wheel.className = "datebar-wheel";
  wheel.setAttribute("aria-hidden", "true");
  const WHEEL_N = 4, WHEEL_ROW = 24, WHEEL_R = 34, WHEEL_A = 0.38;
  const spokes = new Map();  // label index -> its element, while it's on the wheel
  bar.append(marks, thumb, bubble, wheel);
  document.body.appendChild(bar);
  let hideT = 0, drag = null, raf = 0, geo = { top: 0, h: 0, th: 0, max: 0 }, model = null, modelKey = "", marksKey = "";
  const touch = () => !fine.matches;
  const on = () => !forced.matches && localGet("pageBar") !== "0";
  function apply() {
    // One bar, on phones too: the app's rail replaces the system's wherever it's on
    document.documentElement.classList.toggle("sg-bar", on());
    bar.hidden = !on();
    bar.classList.toggle("touch", touch());
    paint(true);
  }
  // marks are worked out again only when what they depend on changed
  function freshModel(force) {
    const doc = document.documentElement;
    const key = [location.hash, JSON.stringify(history.state), state.sort, state.entries && state.entries.length, doc.scrollHeight,
      VW ? VW.secs.map((x) => x.cols + "x" + x.rowH + "x" + x.items.length + (x.el.isConnected ? "" : "-")).join() : $("#main").childElementCount,
      barModelOverride && barModelOverride.v].join("|");
    // an empty answer is never kept: the folder may still be arriving
    if (force || key !== modelKey || !model) { modelKey = key; model = currentBarModel(); }
    return model;
  }
  function paint(force) {
    if (!on()) return;
    const doc = document.documentElement, max = doc.scrollHeight - innerHeight;
    const tb = document.querySelector(".topbar"), top = Math.max(4, tb ? Math.round(tb.getBoundingClientRect().bottom) + 4 : 4);
    const peek = $("#peek"), right = peek && !peek.hidden ? peek.offsetWidth : 0;
    // ...and it ends above the phone's bottom tab bar, never behind it
    const tabs = document.querySelector(".tabbar"), tr = tabs && tabs.getClientRects().length ? tabs.getBoundingClientRect() : null;
    const h = (tr && tr.height ? tr.top : innerHeight) - top - 6;
    bar.classList.toggle("none", max <= 1 || h < 40);
    if (max <= 1 || h < 40) return;
    const th = touch() ? 44 : Math.max(36, Math.round(h * innerHeight / doc.scrollHeight));
    geo = { top, h, th, max };
    bar.style.top = top + "px"; bar.style.height = h + "px"; bar.style.right = right + "px";
    thumb.style.height = th + "px";
    thumb.style.transform = `translateY(${Math.round((h - th) * Math.min(1, scrollY / max))}px)`;
    const m = touch() ? null : freshModel(force);
    const mk = m ? modelKey + "|" + h : "";
    if (mk !== marksKey) {
      marksKey = mk;
      // built as elements: the page's security policy drops inline style="" attributes
      const out = [];
      let last = -1e9;
      for (const st of (m && m.stops) || []) {
        if (!st.mark) continue;
        const at = Math.round((h - th) * Math.min(1, st.y / max) + th / 2);
        if (at - last < DATE_BAR_GAP) continue;
        last = at;
        const el = document.createElement("span");
        el.className = "datebar-mark"; el.style.top = at + "px"; el.dataset.y = Math.round(st.y); el.textContent = st.mark;
        out.push(el);
      }
      marks.replaceChildren(...out);
    }
    bar.classList.toggle("has-marks", !!marks.firstChild);
  }
  function soon() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; paint(); }); }
  function show() {
    if (!on()) return;
    bar.classList.add("on");
    clearTimeout(hideT);
    hideT = setTimeout(() => { if (!drag && !bar.matches(":hover")) { bar.classList.remove("on"); bubble.hidden = true; } }, touch() ? 1500 : 1100);
  }
  // the bubble beside the rail: what's at page position y
  function say(y, clientY) {
    const m = freshModel();
    const text = m && m.stops.length ? subAt(m, y + under()) : "";
    bubble.hidden = !text;
    if (!text) return;
    bubble.textContent = text;
    bubble.style.top = Math.max(0, Math.min(geo.h - 28, clientY - geo.top - 14)) + "px";
  }
  // the model's labels, each once, in order (worked out once per model)
  let labelsOf = null, labels = [];
  function wheelLabels(m) {
    if (labelsOf === m) return labels;
    labelsOf = m; labels = [];
    for (const st of m.stops) if (!labels.length || labels[labels.length - 1].sub !== st.sub) labels.push({ sub: st.sub, y: st.y });
    return labels;
  }
  const outer = Math.cos(Math.min(WHEEL_N * WHEEL_A, 1.5));
  function wheelAt(y) {
    const m = freshModel();
    const list = m && m.stops.length ? wheelLabels(m) : [];
    if (!list.length) { wheelOff(); return; }
    bubble.hidden = true;
    // what's at this scroll position (just under the top bar), and how far through it
    const at = y + under();
    let lo = 0, hi = list.length - 1, i = 0;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (list[mid].y <= at + 1) { i = mid; lo = mid + 1; } else hi = mid - 1; }
    const from = list[i].y, to = i + 1 < list.length ? list[i + 1].y : Math.max(from + 1, geo.max + under());
    const frac = Math.max(0, Math.min(0.999, (at - from) / Math.max(1, to - from)));
    const p = i + (at < from ? 0 : frac);
    // the thumb's middle, as paint() places it: the wheel's centre
    const cy = geo.th / 2 + (geo.h - geo.th) * Math.min(1, Math.max(0, y) / Math.max(1, geo.max));
    const keep = new Set();
    for (let j = Math.max(0, Math.floor(p) - WHEEL_N - 1); j <= Math.min(list.length - 1, Math.ceil(p) + WHEEL_N + 1); j++) {
      const d = j - p, ad = Math.abs(d);
      if (ad > WHEEL_N + 0.75) continue;
      keep.add(j);
      let el = spokes.get(j);
      if (!el) { el = document.createElement("span"); el.textContent = list[j].sub; spokes.set(j, el); wheel.appendChild(el); }
      // on a circle: the further from where you are, the further back towards the rail
      const x = ((outer - Math.cos(Math.min(ad * WHEEL_A, 1.5))) * WHEEL_R).toFixed(1);
      el.style.transform = `translate(${x}px, ${(cy + d * WHEEL_ROW).toFixed(1)}px) translateY(-50%) scale(${(1.1 - 0.075 * ad).toFixed(3)})`;
      el.style.opacity = Math.max(0, 1 - Math.pow(ad / (WHEEL_N + 0.75), 2)).toFixed(3);
      el.classList.toggle("cur", j === i);
    }
    for (const [j, el] of spokes) if (!keep.has(j)) { el.remove(); spokes.delete(j); }
    wheel.classList.add("show");
  }
  function wheelOff() {
    wheel.classList.remove("show");
    for (const el of spokes.values()) el.remove();  // labels of another folder are never shown again
    spokes.clear();
    labelsOf = null;
  }
  // the top bar stays put over the page: what's "at" a scroll position is just below it
  const under = () => Math.max(0, geo.top - 4);
  const yAt = (clientY) => Math.max(0, Math.min(1, (clientY - geo.top - geo.th / 2) / Math.max(1, geo.h - geo.th))) * geo.max;
  addEventListener("scroll", () => { soon(); show(); if (drag) wheelAt(scrollY); }, { passive: true });
  addEventListener("resize", soon);
  // body is 100% tall: what grows as a folder arrives is #main
  const ro = new ResizeObserver(soon); ro.observe(document.body); ro.observe($("#main"));
  new MutationObserver(soon).observe($("#peek"), { attributes: true, attributeFilter: ["hidden"] });
  // pointing near the right edge shows it, so it can be grabbed without scrolling first
  addEventListener("pointermove", (e) => { if (e.pointerType === "mouse" && !drag && innerWidth - e.clientX - parseFloat(bar.style.right || 0) < 18 && e.clientY > geo.top) show(); }, { passive: true });
  bar.addEventListener("pointermove", (e) => { if (!drag && e.pointerType === "mouse") say(yAt(e.clientY), e.clientY); });
  bar.addEventListener("pointerleave", () => { if (!drag) bubble.hidden = true; });
  thumb.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    drag = { y: e.clientY, s: scrollY };
    thumb.setPointerCapture(e.pointerId);
    bar.classList.add("drag", "on");
    wheelAt(scrollY);
  });
  thumb.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const room = geo.h - geo.th;
    if (room > 0) scrollTo(0, drag.s + (e.clientY - drag.y) * geo.max / room);
    wheelAt(scrollY);
  });
  const end = () => { if (!drag) return; drag = null; bar.classList.remove("drag"); bubble.hidden = true; wheel.classList.remove("show"); show(); landAt(scrollY); };
  // Letting go says where you landed: the date heading there lights up
  // for a moment, or, with none on screen, the month shows briefly under the top bar.
  let landEl = null;
  function landAt(y) {
    if (reducedMotion()) return;
    const top = geo.top, heads = $("#main").querySelectorAll(".day-head");
    for (const h of heads) {
      const r = h.getBoundingClientRect();
      if (r.bottom > top - 2 && r.top < top + 140) {
        h.classList.remove("land"); void h.offsetWidth; h.classList.add("land");
        h.addEventListener("animationend", () => h.classList.remove("land"), { once: true });
        return;
      }
    }
    const m = freshModel();
    const text = m && m.stops.length ? subAt(m, y + under()) : "";
    if (!text) return;
    if (landEl) landEl.remove();
    const el = landEl = document.createElement("div");
    el.className = "date-land";
    el.setAttribute("aria-hidden", "true");
    el.textContent = text;
    const mr = $("#main").getBoundingClientRect();
    el.style.top = top + 10 + "px";
    el.style.left = Math.round(mr.left + mr.width / 2) + "px";
    document.body.appendChild(el);
    el.addEventListener("animationend", () => { el.remove(); if (landEl === el) landEl = null; });
  }
  thumb.addEventListener("pointerup", end);
  thumb.addEventListener("pointercancel", end);
  // a click on the rail (or a year on it) jumps there
  bar.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || e.target === thumb || e.target === bubble) return;
    e.preventDefault();
    const mark = e.target.closest(".datebar-mark");
    const y = mark ? Number(mark.dataset.y) - under() - 8 : yAt(e.clientY);
    scrollTo({ top: y, behavior: "auto" });
    if (VW) vwPaint();
    show();
  });
  fine.addEventListener("change", apply);
  forced.addEventListener("change", apply);
  $("#sysBarToggle").checked = localGet("pageBar") === "0";
  $("#sysBarToggle").addEventListener("change", (e) => { localSet("pageBar", e.target.checked ? "0" : "1"); apply(); });
  apply();
  return { refresh: () => paint(true) };
})();
