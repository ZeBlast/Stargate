/* Stargate's page script, continued (app-sharing.js): Google Drive accounts, favourites and albums, Save as ZIP, guest and drop links.
   The page script is split over several files that index.html loads in order: app.js first, then
   app-storage.js, app-sharing.js, app-manage.js, app-hub.js, app-timeline.js, and app-start.js, which
   starts the page once everything is defined. They share one global scope, like one file. */
"use strict";
/* ------------------------------------------------------------ cloud accounts (Google Drive, opt-in) */

// Each Google account is shown like one more computer. Only the hub talks to
// Google; this page turns it on, adds accounts and picks their folders.
const CLOUD_TOUCH = [
  ["Signing in", "Your Google sign-in, on the hub only", "Your Stargate PIN, pairings or certificates"],
  ["Browsing and search", "Requests to list the Drive folders you picked", "Your search words: search runs on the hub's own index"],
  ["Opening or copying from Drive", "Requests to download those Drive files", "Which device you opened them on"],
  ["Copying to Drive", "The files you choose to copy, with their details", "Anything you didn't choose"],
  ["Everything else", "Nothing", "Files and names from your computers and phones"],
];
function cloudTouchTable() {
  return `<div class="cl-table" role="table"><div class="cl-tr cl-th" role="row"><span role="columnheader"></span><span role="columnheader">Goes to Google</span><span role="columnheader">Never goes to Google</span></div>
    ${CLOUD_TOUCH.map(([a, b, c]) => `<div class="cl-tr" role="row"><b role="cell">${a}</b><span role="cell">${b}</span><span role="cell" class="muted">${c}</span></div>`).join("")}</div>`;
}
function cloudWhere(f) {
  const root = f.root === "shared" ? "Shared with me" : f.root.startsWith("td:") ? "Shared drive" : "My Drive";
  return [root, ...(f.path ? f.path.split("/") : [])].join(" › ");
}
async function renderCloud(fresh) {
  if (!fresh) $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("cloud")}</h1><p>Loading…</p></div></div>` + skeleton("list");
  let c;
  try { c = fresh || await api("/api/cloud"); }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't load cloud accounts", esc(err.message)); return; }
  if (parseHash().page !== "cloud") return;
  state.cloud = c;
  const hub = esc(c.hub);
  let h = `<div class="page-head"><div><h1>${TH("cloud")}</h1>${lede(`Google Drive and Proton Drive. Each stays off until you turn it on, and only ${hub} talks to them.`)}</div></div>`;
  if (c.unavailable) {
    $("#main").innerHTML = h + emptyState(ICONS.cloud, "Only on the hub", "Cloud accounts are set up on the hub PC.");
    return;
  }
  if (!c.enabled) {
    h += `<section class="card cl-card"><div class="cl-hero"><span class="cl-mark">${ICONS.cloud}</span><div><h2>Google Drive is off</h2>
      <p class="muted">Browse, search and copy the Drive folders you pick, from any device. Several accounts are fine.</p></div></div>
      <h3 class="st-h">Before you start</h3><ul class="cl-checks">
      <li class="${c.rclone.found ? "ok" : "todo"}">${c.rclone.found ? ICONS.ok : ICONS.note}<span>${c.rclone.found ? `<b>rclone is installed</b> <span class="muted">(${esc(c.rclone.version || "")}): the open-source tool Stargate uses to talk to Google Drive.</span>`
        : `<b>Install rclone on ${hub}</b><span class="muted">Run <code>winget install Rclone.Rclone</code>, or put <code>rclone.exe</code> in Stargate's <code>tools</code> folder, then restart Stargate.</span>`}</span></li>
      <li class="todo">${ICONS.info}<span><b>Your own Google sign-in key</b><span class="muted">About 10 minutes in Google Cloud; the steps come next.</span></span></li></ul>
      <details class="cl-touch"><summary>${ICONS.info}What touches Google, and what never does</summary>${cloudTouchTable()}</details>
      <div class="row-actions"><span class="grow"></span><button class="btn primary" data-cl="enable"${c.rclone.found ? "" : " disabled"}>${ICONS.cloud}Turn on Google Drive</button></div></section>`;
    $("#main").innerHTML = h.replace('<section class="card cl-card">', '<div class="cols even cl-cols"><div><section class="card cl-card">') + `</div><div id="protonBox"></div></div>`;
    paintProton();
    return;
  }
  if (!c.client.set) h += cloudClientCard(c, true);
  h += vaultCard(c);
  h += `<div class="cols even cl-cols"><div class="cl-google"><div class="cl-bar"><h2 class="section-title">Accounts</h2>
    <button class="btn primary" data-cl="add"${c.client.set ? "" : ` disabled data-tip="Add your sign-in key first"`}>${ICONS.plus}Add Google account</button></div>`;
  if (!c.accounts.length) {
    h += `<div class="cl-empty">${emptyState(ICONS.cloud, "No Google accounts yet", c.client.set ? "Add one, then pick which of its Drive folders show up in Stargate." : "Add your sign-in key above, then add an account.")}</div>`;
  }
  for (const a of c.accounts) h += cloudAccountCard(a, c);
  if (c.client.set) h += cloudClientCard(c, false);
  h += `<details class="card cl-card cl-more"><summary>${ICONS.info}What touches Google, and what never does</summary>${cloudTouchTable()}
    <p class="muted cl-small">Stored on ${hub}: each account's sign-in, encrypted with Windows' own protection for your user account, and the names and sizes of files in the folders you picked, for search. Copies from Drive go through the landing zone's virus check like any other arrival. Google Docs, Sheets and Slides are saved as Word, Excel and PowerPoint.</p></details>
    <div class="cl-off"><button class="btn ghost danger" data-cl="disable">${ICONS.x || ""}Turn off Google Drive</button><span class="muted">Signs out of every account and removes their files from search.</span></div></div>`;
  $("#main").innerHTML = h + `<div id="protonBox"></div></div>`;
  paintProton();
  sizeMeters($("#main"));
  const sig = c.signin;
  if (sig && (sig.step === "waiting" || sig.step === "starting") && $("#sheet").hidden) cloudSigninSheet({ resume: true });
}
function cloudClientCard(c, first) {
  if (!first) {
    return `<div class="cl-client muted">${ICONS.shield}<span>Google sign-in key <code>${esc(c.client.hint)}</code></span><button class="btn ghost" data-cl="client">Change</button></div>`;
  }
  return `<section class="card cl-card"><h2 class="cl-h2">Your Google sign-in key</h2>
    <p class="muted">Stargate signs in to Google with a key you make yourself, so it never depends on anyone else's. You do this once, on any computer.</p>
    <ol class="cl-steps">
      <li>Open <b>console.cloud.google.com</b>, sign in with one of your Google accounts and create a project called <b>Stargate</b>.</li>
      <li>Under <b>APIs &amp; Services › Library</b>, find <b>Google Drive API</b> and click <b>Enable</b>.</li>
      <li>Under <b>Google Auth Platform › Branding</b>, set the app name to <b>Stargate</b> and add your email. Under <b>Audience</b>, choose <b>External</b>, then click <b>Publish app</b>. If you leave it in Testing, Google signs Stargate out every 7 days.</li>
      <li>Under <b>Clients</b>, click <b>Create client</b>, choose <b>Desktop app</b>, name it <b>Stargate</b>, and copy the <b>Client ID</b> and <b>Client secret</b> into the boxes below.</li>
    </ol>
    <p class="muted cl-small">When you sign in, Google shows "Google hasn't verified this app". That's expected for a key you made yourself: click <b>Advanced</b>, then <b>Go to Stargate</b>.</p>
    <form class="off-form" id="clClient"><label class="field"><span>Client ID</span><input name="client_id" autocomplete="off" spellcheck="false" placeholder="1234567890-abc….apps.googleusercontent.com"></label>
      <label class="field"><span>Client secret</span><input name="client_secret" type="password" autocomplete="off" spellcheck="false" placeholder="GOCSPX-…"></label>
      <div class="row-actions"><span class="grow"></span><button class="btn primary">Save key</button></div></form></section>`;
}
// The key that encrypts Drive folders, and each folder's state.
function encBadge(f) {
  const m = f.migration || {};
  if (f.encryption === "encrypted") return `<span class="badge success">${ICONS.lock}Encrypted</span>`;
  if (f.encryption === "encrypting") return `<span class="badge secondary">${ICONS.spin}Encrypting ${m.total == null ? "" : `${m.done} of ${m.total}`}</span>`;
  if (f.encryption === "partly") return `<span class="badge warn" data-tip="${esc((m.failed || []).length + " files couldn't be encrypted; they're still plain in Drive. Encrypt again to retry.")}">${ICONS.note}Partly encrypted</span>`;
  return `<span class="badge secondary">Not encrypted</span>`;
}
function vaultCard(c) {
  const v = c.vault;
  if (!v) return "";
  const lose = "Losing the master key means losing the data. Stargate can't get it back, and neither can Google.";
  const anyEnc = c.accounts.some((a) => a.folders.some((f) => f.encryption !== "plain"));
  let h = `<section class="card cl-card cl-vault"><div class="st-head"><span class="off-badge">${ICONS.lock}</span><div class="st-title"><b>Encryption for Drive folders</b>
    <small>Encrypted folders are scrambled on ${esc(c.hub)} before anything goes to Google: file contents, names, folder lists and thumbnails. Google stores only data it can't read, so its own previews show nothing. Sizes and when you use them are still visible to Google.</small></div></div>`;
  if (!v.exists) {
    h += anyEnc
      ? `<div class="alert warn cl-alert">${ICONS.note}<span><b>A folder here is encrypted, but this hub has no key for it</b><small>Type the recovery key you saved when it was made to open it again.</small></span><button class="btn primary" data-cl-vault="restore">Restore with recovery key…</button></div>`
      : `<p class="muted">Make a key first. You'll get a recovery key to save somewhere safe (on paper, or in a password manager): it's the only way back in if this computer is lost. ${lose}</p>
        <div class="row-actions"><button class="btn primary" data-cl-vault="create">${ICONS.lock}Make an encryption key</button><button class="btn ghost" data-cl-vault="restore">I have a recovery key…</button></div>`;
    return h + `</section>`;
  }
  if (v.locked) {
    return h + `<div class="alert warn cl-alert">${ICONS.lock}<span><b>Locked</b><small>The key has a password, and it hasn't been typed since ${esc(c.hub)} started. Encrypted folders can't be opened until it is.</small></span><button class="btn primary" data-cl-vault="unlock">Unlock…</button></div></section>`;
  }
  if (!v.confirmed) {
    h += `<div class="alert warn cl-alert">${ICONS.note}<span><b>Save your recovery key, then confirm it</b><small>Nothing can be copied to an encrypted folder until you do. ${lose}</small></span><button class="btn primary" data-cl-vault="show">Show recovery key…</button></div>`;
  }
  h += `<div class="st-table">
    <div class="st-row static st-work"><span class="nm">Key<small class="muted">Made ${v.created ? fmtDate(v.created) : ""}${v.generation > 1 ? ` · replaced ${v.generation - 1} time${v.generation > 2 ? "s" : ""}` : ""}. Kept in .secrets on ${esc(c.hub)}, readable only by its user account.</small></span>
      <span class="st-lim"><button class="btn small ghost" data-cl-vault="rotate">Make a new key…</button></span></div>
    <div class="st-row static st-work"><span class="nm">Password<small class="muted">${v.password ? `On: after every restart, type it to open encrypted folders (Argon2id, ${v.argon2id.memory_mib} MB, ${v.argon2id.iterations} passes). The password itself isn't stored.` : "Off: the key opens by itself when the hub starts. Add one so a copy of the hub's files alone can't open your Drive."}</small></span>
      <span class="st-lim">${v.password ? `<button class="btn small ghost" data-cl-vault="lock">Lock now</button><button class="btn small ghost" data-cl-vault="nopassword">Remove</button>` : `<button class="btn small ghost" data-cl-vault="password">Add password…</button>`}</span></div></div>`;
  return h + `</section>`;
}
async function vaultAction(kind, c) {
  const post = (step, body) => postJSON("/api/cloud/" + step, body || {});
  const showKey = async (key, intro) => {
    const body = openSheet("Your recovery key", `<p>${intro}</p>
      <p class="mono cl-rk" id="rkText">${esc(key)}</p>
      <div class="row-actions"><button class="btn" id="rkCopy">${ICONS.copy || ""}Copy</button><button class="btn" id="rkSave">${ICONS.save}Save as a text file</button></div>
      <p class="hint"><b>Losing the master key means losing the data.</b> Keep this somewhere other than this computer: on paper, or in a password manager. Anyone with it can read your encrypted folders.</p>
      <form id="rkForm" class="off-form"><label class="field"><span>Type or paste it here to confirm you saved it</span><input name="k" autocomplete="off" spellcheck="false" placeholder="SGRK-…"></label>
      <div class="row-actions"><span class="grow"></span><button class="btn primary">Confirm</button></div></form>`);
    body.querySelector("#rkCopy").addEventListener("click", () => navigator.clipboard && navigator.clipboard.writeText(key).then(() => toast("Copied")).catch(() => {}));
    body.querySelector("#rkSave").addEventListener("click", () => {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([`Stargate recovery key for ${c.hub}\n\n${key}\n\nLosing the master key means losing the data. Keep this safe.\n`], { type: "text/plain" }));
      a.download = "Stargate recovery key.txt"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    body.querySelector("#rkForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await post("vault-confirm", { key: e.target.k.value }); closeSheet(); toast("Recovery key confirmed", { type: "success" }); renderCloud(); }
      catch (err) { toast(err.message, { type: "error" }); }
    });
  };
  if (kind === "create") {
    if (!await confirmDialog("Make an encryption key?", "You'll see a recovery key once. Save it before you continue: losing the master key means losing the data.", "Make key")) return;
    const r = await post("vault-create");
    return showKey(r.recovery_key, "This is the only way to open your encrypted folders if this hub is lost or its files are deleted.");
  }
  if (kind === "show") { const r = await post("vault-show"); return showKey(r.recovery_key, "Save it, then confirm it below."); }
  if (kind === "rotate") {
    if (!await confirmDialog("Make a new key?", "Every encrypted folder's records are re-sealed with a new key; files themselves aren't re-uploaded. Your old recovery key stops working, and you'll get a new one to save.", "Make new key")) return;
    const r = await post("vault-rotate");
    return showKey(r.recovery_key, `Done: ${r.records} folder record${r.records === 1 ? "" : "s"} re-sealed. Your old recovery key no longer works. Save this one.`);
  }
  if (kind === "password") {
    const pw = await promptDialog("Password for the encryption key", "", "Set password", "At least 10 characters. You'll type it after every restart of the hub. It's never stored; if you forget it, the recovery key still works.");
    if (!pw) return;
    await post("vault-password", { password: pw }); toast("Password set", { type: "success" }); return renderCloud();
  }
  if (kind === "nopassword") {
    if (!await confirmDialog("Remove the password?", "The key then opens by itself when the hub starts, protected only by this computer's account.", "Remove")) return;
    await post("vault-password", { password: "" }); return renderCloud();
  }
  if (kind === "lock") { await post("vault-lock"); return renderCloud(); }
  if (kind === "unlock") {
    const pw = await promptDialog("Unlock encrypted folders", "", "Unlock", "The key's password.");
    if (!pw) return;
    await post("vault-unlock", { password: pw }); toast("Unlocked", { type: "success" }); return renderCloud();
  }
  if (kind === "restore") {
    const encs = c.accounts.flatMap((a) => a.folders.map((f) => ({ a, f })));
    if (!encs.length) return toast("Choose the encrypted Drive folder first (Choose folders…), then restore.", { type: "error" });
    const body = openSheet("Restore with recovery key", `<form id="rsForm" class="off-form"><label class="field"><span>Encrypted folder</span><select name="f">${encs.map(({ a, f }, i) => `<option value="${i}">${esc(a.label)} › ${esc(f.name)}</option>`).join("")}</select></label>
      <label class="field"><span>Recovery key</span><input name="k" autocomplete="off" spellcheck="false" placeholder="SGRK-…"></label>
      <div class="row-actions"><span class="grow"></span><button class="btn primary">Restore</button></div></form>`);
    body.querySelector("#rsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { a, f } = encs[+e.target.f.value];
      try { await post("vault-restore", { acct: a.id, folder: f.name, key: e.target.k.value }); closeSheet(); toast("Restored", { type: "success" }); renderCloud(); }
      catch (err) { toast(err.message, { type: "error" }); }
    });
  }
}
async function encryptFolder(acctId, name, c) {
  const a = c.accounts.find((x) => x.id === acctId);
  const f = a && a.folders.find((x) => x.name === name);
  if (!f) return;
  if (!await confirmDialog(`Encrypt ${name}?`, "From now on, everything copied here is encrypted on the hub first. Files already in it are encrypted one by one (each is downloaded, encrypted and uploaded again, then the plain copy goes to Drive's trash). Google's own previews and search won't show anything in this folder. Losing the master key means losing the data.", "Encrypt")) return;
  const r = await postJSON("/api/cloud/encrypt", { acct: acctId, folder: name });
  toast(r.encrypt.state === "encrypted" ? `${name} is encrypted` : `Encrypting ${r.encrypt.files} item${r.encrypt.files === 1 ? "" : "s"} in ${name}…`, { type: "success" });
  renderCloud(r);
  if (r.encrypt.state !== "encrypted") {
    const tick = async () => {
      if (parseHash().page !== "cloud") return;
      const c2 = await api("/api/cloud").catch(() => null);
      if (!c2) return;
      renderCloud(c2);
      const f2 = c2.accounts.find((x) => x.id === acctId)?.folders.find((x) => x.name === name);
      if (f2 && f2.encryption === "encrypting") setTimeout(tick, 2000);
    };
    setTimeout(tick, 2000);
  }
}
function cloudAccountCard(a, c) {
  const dv = devices().find((d) => d.id === a.id) || { id: a.id, name: a.label, kind: "cloud", hue: hueFor(a.id) };
  const state = a.state === "ok" || a.state === "unknown" ? `<span class="badge success">${ICONS.ok}Connected</span>`
    : a.state === "signed_out" ? `<span class="badge danger">${ICONS.note}Signed out</span>` : `<span class="badge secondary">Can't reach Google</span>`;
  let h = `<section class="card cl-card cl-acct"><div class="st-head">${chip(dv)}<div class="st-title"><b>${esc(a.label)}</b>
    <small>${a.access === "write" ? "Read and write" : a.access === "app" ? "Stargate folder only" : "Read only"} · added ${fmtDate(a.added)}</small></div>${state}</div>`;
  if (a.state === "signed_out") {
    h += `<div class="alert warn cl-alert">${ICONS.note}<span><b>Google signed this account out</b><small>This happens if the password changed, access was removed in your Google account, or the sign-in key is still in Testing. Sign in again to pick up where you left off.</small></span>
      <button class="btn" data-cl-resign="${esc(a.id)}">Sign in again</button></div>`;
  }
  if (a.quota && a.quota.total) {
    const used = a.quota.used / a.quota.total, low = a.quota.free / a.quota.total < 0.05 ? "bad" : a.quota.free / a.quota.total < 0.1 ? "warn" : "";
    h += `<div class="st-disk cl-quota"><div class="st-disk-top">${ICONS.cloud}<b>Google storage</b><span class="muted">shared by Drive, Gmail and Photos</span></div>
      ${cargoRing(used)}<div class="st-disk-nums num"><span><b>${fmtSize(a.quota.free)}</b> free</span><span class="muted">${fmtSize(a.quota.used)} used of ${fmtSize(a.quota.total)}</span></div></div>`;
  }
  h += `<h3 class="st-h">Folders in Stargate</h3>`;
  h += a.folders.length ? `<div class="st-table">${a.folders.map((f) => `<a href="#/browse" class="st-row cl-frow" data-go="folder" data-share="${esc(`@link:${a.id}:${f.name}`)}" data-path="">${ICONS.folder}
      <span class="nm">${esc(f.name)}<small class="muted">${esc(cloudWhere(f))}</small></span>
      ${encBadge(f)}<span class="badge ${f.writable ? "outline" : "secondary"}">${f.writable ? "Read-write" : `${ICONS.lock}Read only`}</span>${ICONS.chev}</a>`).join("")}</div>`
    : `<p class="muted st-note">${ICONS.info}No folders chosen yet, so nothing from this account shows up in Stargate.</p>`;
  const plain = a.folders.filter((f) => f.encryption === "plain" && f.writable);
  if (plain.length && c.vault && c.vault.exists) {
    h += `<div class="cl-enc">${plain.map((f) => `<div class="cl-enc-row">${ICONS.note}<span><b>${esc(f.name)}</b> isn't encrypted: Google can read what's in it.</span>
      <button class="btn small" data-cl-encrypt="${esc(f.name)}" data-acct="${esc(a.id)}"${c.vault.confirmed && !c.vault.locked ? "" : " disabled"}>${ICONS.lock}Encrypt…</button></div>`).join("")}</div>`;
  }
  h += `<div class="row-actions"><button class="btn" data-cl-folders="${esc(a.id)}">${ICONS.folder}Choose folders…</button>
    <button class="btn ghost" data-cl-rename="${esc(a.id)}">Rename</button><span class="grow"></span>
    <button class="btn ghost danger" data-cl-signout="${esc(a.id)}">Sign out</button></div></section>`;
  return h;
}
let cloudPoll = null;
function cloudSigninSheet(opts = {}) {
  const c = state.cloud, hub = esc(c.hub);
  clearTimeout(cloudPoll);
  const body = openSheet(opts.replace ? "Sign in again" : "Add a Google account", `<div id="clSign"></div>`);
  const box = body.querySelector("#clSign");
  const ask = () => {
    box.innerHTML = `<form class="off-form" id="clSignForm">
      <label class="field"><span>Name in Stargate</span><input name="label" maxlength="40" value="${esc(opts.label || "")}" placeholder="Empty: named after the email (name@gmail)"></label>
      <fieldset class="field"><span>What Stargate may do in this Drive</span>
        <label class="cl-opt"><input type="radio" name="access" value="read"${opts.access === "write" || opts.access === "app" ? "" : " checked"}><span><span class="cl-opt-t"><b>Read only</b><span class="badge secondary">Recommended</span></span><small class="muted">Browse, view, search and copy from Drive. Google is asked for read-only permission, so Stargate can't change anything there.</small></span></label>
        <label class="cl-opt"><input type="radio" name="access" value="write"${opts.access === "write" ? " checked" : ""}><span><b>Read and write</b><small class="muted">Also copy files to Drive, make folders, rename, and delete to Drive's trash. You still choose which folders allow it.</small></span></label>
        <label class="cl-opt"><input type="radio" name="access" value="app"${opts.access === "app" ? " checked" : ""}><span><span class="cl-opt-t"><b>Stargate folder only</b><span class="badge secondary">Most private</span></span><small class="muted">Stargate makes one folder called “Stargate” in your Drive and works only there: copy to it, open, rename and delete inside it. Google won't let Stargate see anything else in your Drive.</small></span></label></fieldset>
      <p class="muted cl-small" id="clScope"></p>
      <p class="muted cl-small">${ICONS.info}Google's sign-in page opens in a browser on ${hub}, because that's the only computer that talks to Google. This is the one exception to "nothing leaves your network": what you open or copy in Drive goes to and from Google.</p>
      ${c.tokens ? `<p class="muted cl-small">${ICONS.lock}Google's sign-in is kept on ${hub} ${esc(c.tokens.how)}.</p>` : ""}
      <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-cl-x>Cancel</button><button class="btn primary">Continue to Google</button></div></form>`;
    const scopeNote = () => {
      const f = box.querySelector("#clSignForm"), w = (c.scopes || {})[f.access.value];
      box.querySelector("#clScope").innerHTML = w ? `${ICONS.shield}Google will ask: <b>“${esc(w.google_says)}”</b> (${esc(w.scope)}). ${esc(w.why)}` : "";
    };
    box.querySelector("#clSignForm").addEventListener("change", scopeNote);
    scopeNote();
    box.querySelector("#clSignForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        const r = await postJSON("/api/cloud/signin", { label: f.label.value.trim(), access: f.access.value });
        state.cloud = r; wait();
      } catch (err) { toast(err.message, { type: "error" }); }
    });
  };
  const wait = () => {
    const s = state.cloud.signin || {};
    if (s.step === "done") {
      closeSheet();
      toast(`${s.label} added`, { type: "success", desc: "Now pick which of its folders show up in Stargate." });
      refreshInfo().then(async () => {
        if (opts.replace) {
          const old = state.cloud.accounts.find((a) => a.id === opts.replace);
          if (old) {
            await postJSON("/api/cloud/folders", { acct: s.lid, folders: old.folders }).catch(() => {});
            await postJSON("/api/cloud/signout", { acct: opts.replace }).catch(() => {});
          }
          await refreshInfo();
          return renderCloud();
        }
        await renderCloud();
        const a = state.cloud.accounts.find((x) => x.id === s.lid);
        if (a) cloudFolderPicker(a);
      });
      return;
    }
    if (s.step === "failed" || !s.step) {
      box.innerHTML = `<div class="cl-wait">${ICONS.bad}<div><b>The sign-in didn't finish</b><p class="muted">${esc(s.error || "It was cancelled.")}</p></div></div>
        <div class="row-actions"><span class="grow"></span><button class="btn" data-cl-x>Close</button><button class="btn primary" data-cl-again>Try again</button></div>`;
      box.querySelector("[data-cl-again]").addEventListener("click", ask);
      return;
    }
    if (!box.querySelector(".cl-wait.live")) {
      box.innerHTML = `<div class="cl-wait live">${ICONS.spin}<div><b>Finish signing in on ${hub}</b>
        <p class="muted">Choose your Google account, allow access, then come back here. This page carries on by itself.</p></div></div>
        <div class="cl-go">${c.here ? `<a class="btn primary" href="${esc(s.url || "#")}" target="_blank" rel="noopener noreferrer">${ICONS.ext}Open Google sign-in</a>`
          : `<button class="btn primary" data-cl-open>${ICONS.hub}Open it on ${hub}</button><span class="muted cl-small">Or open Stargate on ${hub} and come back to this page.</span>`}</div>
        <div class="row-actions"><span class="grow"></span><button class="btn ghost" data-cl-cancel>Cancel sign-in</button></div>`;
      const o = box.querySelector("[data-cl-open]");
      if (o) o.addEventListener("click", () => postJSON("/api/cloud/signin-open", {}).then(() => toast(`Opened on ${c.hub}`)).catch((err) => toast(err.message, { type: "error" })));
      box.querySelector("[data-cl-cancel]").addEventListener("click", async () => { clearTimeout(cloudPoll); await postJSON("/api/cloud/signin-cancel", {}).catch(() => {}); closeSheet(); });
    }
    cloudPoll = setTimeout(async () => {
      if ($("#sheet").hidden || !box.isConnected) return;
      try { state.cloud = await api("/api/cloud"); } catch { /* keep waiting */ }
      wait();
    }, 1500);
  };
  box.addEventListener("click", (e) => { if (e.target.closest("[data-cl-x]")) closeSheet(); });
  if (opts.resume) wait(); else ask();
}
async function refreshInfo() { state.info = await api("/api/shares").catch(() => state.info); renderSide(); }
function cloudFolderPicker(a) {
  const write = a.access === "write" || a.access === "app";
  let picked = a.folders.map((f) => ({ ...f }));
  let loc = { root: "mydrive", path: "", label: "My Drive" }, drives = [], seq = 0;
  const body = openSheet(`Folders from ${a.label}`, `<div class="cl-pick"><p class="muted">Tick the folders that should show up in Stargate. Open a folder to look inside it.</p>
    <div class="cl-places" id="clPlaces"></div><div class="cl-crumbs" id="clCrumbs"></div><div class="cl-dirs" id="clDirs"></div>
    <h3 class="st-h">Showing in Stargate <span class="muted num" id="clN"></span></h3><div class="cl-picked" id="clPicked"></div>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-cl-x>Cancel</button><button class="btn primary" id="clSave">Save</button></div></div>`);
  const isPicked = (root, path) => picked.some((f) => f.root === root && f.path === path);
  const toggle = (root, path, name, on) => {
    if (on && !isPicked(root, path)) picked.push({ root, path, name, writable: false });
    if (!on) picked = picked.filter((f) => !(f.root === root && f.path === path));
    drawPicked(); drawDirs.last && drawDirs(drawDirs.last);
  };
  const places = () => {
    const ps = a.access === "app" ? [{ root: "mydrive", label: "My Drive (only the Stargate folder)" }]
      : [{ root: "mydrive", label: "My Drive" }, ...drives.map((d) => ({ root: "td:" + d.id, label: d.name })), { root: "shared", label: "Shared with me" }];
    body.querySelector("#clPlaces").innerHTML = ps.map((p) => `<button class="btn ${p.root === loc.root ? "secondary on" : "ghost"}" data-place="${esc(p.root)}" data-label="${esc(p.label)}">${p.root.startsWith("td:") ? ICONS.computer : p.root === "shared" ? ICONS.link : ICONS.cloud}${esc(p.label)}</button>`).join("");
  };
  const crumbs = () => {
    const parts = loc.path ? loc.path.split("/") : [];
    body.querySelector("#clCrumbs").innerHTML = [`<button class="lnk" data-crumb="">${esc(loc.label)}</button>`,
      ...parts.map((p, i) => `<button class="lnk" data-crumb="${esc(parts.slice(0, i + 1).join("/"))}">${esc(p)}</button>`)].join(SEP);
  };
  function drawDirs(dirs) {
    drawDirs.last = dirs;
    const here = loc.path ? loc.path.split("/").pop() : loc.label;
    body.querySelector("#clDirs").innerHTML = `<label class="cl-dir cl-here"><input type="checkbox" data-pick-here${isPicked(loc.root, loc.path) ? " checked" : ""}><span>${loc.path ? `All of <b>${esc(here)}</b>` : `All of <b>${esc(loc.label)}</b>`}</span></label>`
      + (dirs.length ? dirs.map((d) => {
        const p = loc.path ? loc.path + "/" + d : d;
        return `<div class="cl-dir"><input type="checkbox" data-pick="${esc(d)}" aria-label="Show ${esc(d)} in Stargate"${isPicked(loc.root, p) ? " checked" : ""}>
          <button class="cl-into" data-into="${esc(d)}">${ICONS.folder}<span>${esc(d)}</span>${ICONS.chev}</button></div>`;
      }).join("") : `<p class="muted cl-small">No folders inside.</p>`);
  }
  const drawPicked = () => {
    body.querySelector("#clN").textContent = picked.length ? `(${picked.length})` : "";
    body.querySelector("#clPicked").innerHTML = picked.length ? picked.map((f, i) => `<div class="cl-prow">${ICONS.folder}<span class="nm"><input class="cl-name" data-name="${i}" value="${esc(f.name)}" aria-label="Name in Stargate" maxlength="60"><small class="muted">${esc(cloudWhere(f))}</small></span>
      ${write && f.root !== "shared" ? `<label class="off-toggle cl-rw"><span class="switch"><input type="checkbox" data-rw="${i}"${f.writable ? " checked" : ""}><span></span></span>Read-write</label>` : `<span class="badge secondary">${ICONS.lock}Read only</span>`}
      <button class="btn ghost icon" data-unpick="${i}" aria-label="Remove">${ICONS.x || "×"}</button></div>`).join("")
      : `<p class="muted cl-small">Nothing yet. Tick a folder above.</p>`;
  };
  const load = async () => {
    const my = ++seq;
    places(); crumbs();
    body.querySelector("#clDirs").innerHTML = `<p class="muted cl-small">${ICONS.spin} Asking Google Drive…</p>`;
    try {
      const r = await postJSON("/api/cloud/browse", { acct: a.id, root: loc.root, path: loc.path });
      if (my !== seq) return;
      if (r.drives && r.drives.length && !drives.length) { drives = r.drives; places(); }
      drawDirs(r.dirs);
    } catch (err) { if (my === seq) body.querySelector("#clDirs").innerHTML = `<p class="muted cl-small">${ICONS.note}${esc(err.message)}</p>`; }
  };
  body.addEventListener("click", (e) => {
    const t = e.target;
    if (t.closest("[data-cl-x]")) return closeSheet();
    const pl = t.closest("[data-place]");
    if (pl) { loc = { root: pl.dataset.place, path: "", label: pl.dataset.label }; return load(); }
    const cr = t.closest("[data-crumb]");
    if (cr) { loc.path = cr.dataset.crumb; return load(); }
    const into = t.closest("[data-into]");
    if (into) { loc.path = loc.path ? loc.path + "/" + into.dataset.into : into.dataset.into; return load(); }
    const un = t.closest("[data-unpick]");
    if (un) { picked.splice(+un.dataset.unpick, 1); drawPicked(); return drawDirs(drawDirs.last || []); }
  });
  body.addEventListener("change", (e) => {
    const t = e.target;
    if (t.matches("[data-pick-here]")) return toggle(loc.root, loc.path, loc.path ? loc.path.split("/").pop() : loc.label, t.checked);
    if (t.matches("[data-pick]")) { const p = loc.path ? loc.path + "/" + t.dataset.pick : t.dataset.pick; return toggle(loc.root, p, t.dataset.pick, t.checked); }
    if (t.matches("[data-rw]")) picked[+t.dataset.rw].writable = t.checked;
  });
  body.addEventListener("input", (e) => { if (e.target.matches("[data-name]")) picked[+e.target.dataset.name].name = e.target.value; });
  body.querySelector("#clSave").addEventListener("click", async () => {
    try {
      await postJSON("/api/cloud/folders", { acct: a.id, folders: picked });
      closeSheet();
      toast("Folders saved", { type: "success", desc: picked.length ? `${picked.length} Drive folder${picked.length === 1 ? "" : "s"} now in the sidebar under ${a.label}.` : "Nothing from this account shows in Stargate." });
      await refreshInfo(); renderCloud();
    } catch (err) { toast(err.message, { type: "error" }); }
  });
  drawPicked(); load();
}
$("#main").addEventListener("click", async (e) => {
  const c = state.cloud;
  const b = e.target.closest("[data-cl], [data-cl-folders], [data-cl-rename], [data-cl-signout], [data-cl-resign], [data-cl-vault], [data-cl-encrypt]");
  if (!b || !c || parseHash().page !== "cloud") return;
  const acct = (id) => c.accounts.find((a) => a.id === id);
  try {
    if (b.dataset.clVault) return await vaultAction(b.dataset.clVault, c);
    if (b.dataset.clEncrypt) return await encryptFolder(b.dataset.acct, b.dataset.clEncrypt, c);
    if (b.dataset.cl === "enable") { await postJSON("/api/cloud/enable", { on: true }); await refreshInfo(); return renderCloud(); }
    if (b.dataset.cl === "disable") {
      if (!await confirmDialog("Turn off Google Drive?", "Stargate signs out of every Google account, forgets their sign-ins, and removes their files from search. Nothing in your Drive changes.", "Turn off", true)) return;
      await postJSON("/api/cloud/enable", { on: false }); await refreshInfo(); return renderCloud();
    }
    if (b.dataset.cl === "add") return cloudSigninSheet();
    if (b.dataset.cl === "client") {
      const body = openSheet("Google sign-in key", cloudClientCard(c, true).replace(/^<section class="card cl-card">/, "<div>").replace(/<\/section>$/, "</div>"));
      body.querySelector("#clClient").addEventListener("submit", cloudSaveClient);
      return;
    }
    if (b.dataset.clFolders) return cloudFolderPicker(acct(b.dataset.clFolders));
    if (b.dataset.clResign) { const a = acct(b.dataset.clResign); return cloudSigninSheet({ replace: a.id, label: a.label, access: a.access }); }
    if (b.dataset.clRename) {
      const a = acct(b.dataset.clRename);
      const v = await promptDialog("Rename this account", a.label, "Rename", "The name shown in the sidebar and in search.");
      if (v == null) return;
      await postJSON("/api/cloud/rename", { acct: a.id, label: v }); await refreshInfo(); return renderCloud();
    }
    if (b.dataset.clSignout) {
      const a = acct(b.dataset.clSignout);
      if (!await confirmDialog(`Sign out of ${a.label}?`, "Stargate forgets this account's sign-in and removes its files from search. Nothing in your Drive changes, and you can add it again later.", "Sign out", true)) return;
      await postJSON("/api/cloud/signout", { acct: a.id }); await refreshInfo(); toast(`Signed out of ${a.label}`); return renderCloud();
    }
  } catch (err) { toast(err.message, { type: "error" }); }
});
async function cloudSaveClient(e) {
  e.preventDefault();
  const f = e.target;
  try {
    await postJSON("/api/cloud/client", { id: f.client_id.value.trim(), secret: f.client_secret.value.trim() });
    if (!$("#sheet").hidden) closeSheet();
    toast("Sign-in key saved", { type: "success" });
    renderCloud();
  } catch (err) { toast(err.message, { type: "error" }); }
}
$("#main").addEventListener("submit", (e) => { if (e.target.id === "clClient") cloudSaveClient(e); });


/* ------------------------------------------------------------ favourites and albums */

function favKey(share, rel) { return share + "␟" + rel; }
async function loadCollections() {
  try {
    const c = await api("/api/collections");
    state.coll = { favs: c.favs, albums: c.albums, keys: new Set(c.favs.map((f) => favKey(f.share, f.path))) };
  } catch { /* shown again next time */ }
}
function isFav(e) { return !!e && state.coll.keys.has(favKey(e.share, e.rel != null ? e.rel : e.path)); }
async function setFav(entries, on) {
  const items = entries.map((e) => ({ share: e.share, path: e.rel != null ? e.rel : e.path }));
  try { await postJSON("/api/favs", { items, on }); } catch (err) { if (err.message) toast(err.message, { type: "error" }); return; }
  for (const i of items) { if (on) state.coll.keys.add(favKey(i.share, i.path)); else state.coll.keys.delete(favKey(i.share, i.path)); }
  toast(on ? (items.length === 1 ? "Added to Favourites" : `${items.length} files added to Favourites`) : "Removed from Favourites", { type: "success" });
  await loadCollections();
  if (parseHash().page === "favourites") renderFavourites();
}
// Entries from the hub's favourites/album lists, shaped like folder entries.
function refEntries(list) {
  return list.map((r) => {
    const e = decorate({ ...r, dir: false }, r.share, r.path.split("/").slice(0, -1).join("/"));
    e.kind = r.kind === "image" || r.kind === "video" ? r.kind : "file";
    if (!r.exists || r.online === false) e.offline = true;
    return e;
  });
}
function refNote(list, what) {
  const off = list.filter((e) => e.offline);
  if (!off.length) return "";
  const devs = [...new Set(off.map((e) => e.device || "another computer"))];
  return `<p class="hint">${ICONS.info}${off.length} ${what} ${off.length === 1 ? "is" : "are"} on ${esc(devs.join(", "))}, which ${devs.length === 1 ? "is" : "are"} off right now (or the file was deleted). They show again when it's back.</p>`;
}
async function renderFavourites() {
  $("#main").innerHTML = skeleton("grid");
  await loadCollections();
  if (parseHash().page !== "favourites") return;
  const all = refEntries(state.coll.favs);
  const list = all.filter((e) => !e.offline);
  renderListing(list, {
    keepOrder: true,
    header: `<div class="page-head"><div><h1>Favourites</h1>${lede("Starred files from every device. A list, not a copy.")}</div></div>` + refNote(all, "favourite" + (all.length === 1 ? "" : "s")),
    empty: emptyState(ICONS.star, "No favourites yet", "Star a photo in the viewer, or choose Add to Favourites from a file's menu."),
  });
}
async function renderAlbums() {
  $("#main").innerHTML = skeleton("grid");
  await loadCollections();
  if (parseHash().page !== "albums") return;
  const al = state.coll.albums;
  $("#main").innerHTML = `<div class="page-head"><div><h1>Albums</h1>${lede("Photos and files from any device. Deleting an album never deletes a photo.")}</div>
    ${isView() ? "" : `<button class="btn primary" data-album-new>${ICONS.plusCircle}New album</button>`}</div>` +
    (al.length ? `<div class="album-grid">${al.map((a) => `<button class="album-card" data-album-open="${esc(a.id)}">
      <span class="album-cover">${a.cover ? `<img alt="" loading="lazy" src="${state.info.thumbs ? "/t/" : "/f/"}${esc(a.cover)}">` : ICONS.album}</span>
      <b>${esc(a.name)}</b><small class="muted num">${a.count} item${a.count === 1 ? "" : "s"}</small></button>`).join("")}</div>`
      : emptyState(ICONS.album, "No albums yet", "Select photos in any folder, then choose Add to album. They can come from different computers."));
}
function openAlbum(id) { history.pushState({ album: id }, "", "#/album"); render(); }
async function renderAlbum(id) {
  $("#main").innerHTML = skeleton("grid");
  let r;
  try { r = await postJSON("/api/albums/get", { id }); }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't open this album", esc(err.message), `<a class="btn" href="#/albums">${ICONS.album}All albums</a>`); return; }
  if (parseHash().page !== "album") return;
  state.album = r.album;
  const all = refEntries(r.items), list = all.filter((e) => !e.offline);
  renderListing(list, {
    keepOrder: true,
    header: `<div class="page-head"><div><h1>${esc(r.album.name)}</h1><p class="num">${all.length} item${all.length === 1 ? "" : "s"} · made ${fmtDate(r.album.created)}</p></div>
      <div class="row-actions"><button class="btn" data-album-zip>${ICONS.archive}Save as ZIP</button>
      ${isView() ? "" : `<button class="btn" data-album-guest>${ICONS.guest}Share with a guest</button><button class="btn ghost" data-album-rename>${ICONS.pencil}Rename</button><button class="btn ghost danger" data-album-delete>${ICONS.trash}Delete album</button>`}</div></div>` + refNote(all, "item" + (all.length === 1 ? "" : "s")),
    empty: emptyState(ICONS.album, "This album is empty", "Select photos in any folder, then choose Add to album."),
  });
}
async function addToAlbum(entries) {
  if (!entries.length) return;
  await loadCollections();
  const items = entries.map((e) => ({ share: e.share, path: e.rel }));
  const body = openSheet(`Add ${countLabel(entries)} to an album`, `<div class="pick-album">
    ${state.coll.albums.map((a) => `<button class="st-row" data-pick-album="${esc(a.id)}">${ICONS.album}<span class="nm">${esc(a.name)}</span><span class="muted num">${a.count}</span>${ICONS.caret}</button>`).join("")}
    <form id="albumNewForm" class="copyrow"><input name="name" maxlength="80" placeholder="New album name" required><button class="btn primary">${ICONS.plusCircle}Make album</button></form>
    <p class="hint">Albums point at files where they are (on any device). Nothing is copied.</p></div>`);
  body.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-pick-album]");
    if (!b) return;
    try {
      await postJSON("/api/albums/add", { id: b.dataset.pickAlbum, items });
      closeSheet(); exitSelect();
      const a = state.coll.albums.find((x) => x.id === b.dataset.pickAlbum);
      toast(`Added to ${a ? a.name : "the album"}`, { type: "success", action: { label: "Open", fn: () => openAlbum(b.dataset.pickAlbum) } });
      loadCollections();
    } catch (err) { toast(err.message, { type: "error" }); }
  });
  body.querySelector("#albumNewForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await postJSON("/api/albums/new", { name: e.target.name.value.trim(), items });
      closeSheet(); exitSelect();
      toast(`Album “${e.target.name.value.trim()}” made`, { type: "success", action: { label: "Open", fn: () => openAlbum(r.id) } });
      loadCollections();
    } catch (err) { toast(err.message, { type: "error" }); }
  });
}
async function albumRemove(entries) {
  const a = state.album;
  if (!a) return;
  try {
    await postJSON("/api/albums/remove", { id: a.id, items: entries.map((e) => ({ share: e.share, path: e.rel })) });
    exitSelect(); toast(`Removed from ${a.name}`, { desc: "The files themselves are untouched." }); renderAlbum(a.id);
  } catch (err) { toast(err.message, { type: "error" }); }
}
document.addEventListener("click", async (e) => {
  const o = e.target.closest("[data-album-open]");
  if (o) return openAlbum(o.dataset.albumOpen);
  if (e.target.closest("[data-album-new]")) {
    const name = await promptDialog("New album", "", "Make album", "Add photos to it from any folder with Add to album.");
    if (!name) return;
    try { const r = await postJSON("/api/albums/new", { name }); await loadCollections(); openAlbum(r.id); } catch (err) { toast(err.message, { type: "error" }); }
    return;
  }
  const a = state.album;
  if (!a || parseHash().page !== "album") return;
  if (e.target.closest("[data-album-zip]")) return saveZipPlan({ items: state.media.concat([...state.shown.values()].filter((x) => x.kind === "file")).map((x) => ({ share: x.share, path: x.rel })), name: a.name + ".zip" }, a.name);
  if (e.target.closest("[data-album-guest]")) return guestDialog({ album: a.id, name: a.name });
  if (e.target.closest("[data-album-rename]")) {
    const name = await promptDialog("Rename album", a.name, "Rename");
    if (!name) return;
    try { await postJSON("/api/albums/rename", { id: a.id, name }); renderAlbum(a.id); } catch (err) { toast(err.message, { type: "error" }); }
    return;
  }
  if (e.target.closest("[data-album-delete]")) {
    if (!await confirmDialog(`Delete the album “${a.name}”?`, "Only the album goes. Every photo stays exactly where it is. Guest links to this album stop working.", "Delete album", true)) return;
    try { await postJSON("/api/albums/delete", { id: a.id }); toast("Album deleted"); await loadCollections(); location.hash = "#/albums"; } catch (err) { toast(err.message, { type: "error" }); }
  }
});

/* ------------------------------------------------------------ Save as ZIP */

async function saveZip(entries) {
  const items = entries.map((e) => ({ share: e.share, path: e.rel != null ? e.rel : e.path }));
  return saveZipPlan({ items }, entries.length === 1 ? entries[0].name : `${entries.length} items`);
}
// The hub works out the size first; the download starts only when you say so.
async function saveZipPlan(body, label) {
  let plan;
  try { plan = await postJSON("/api/zip", body); } catch (err) { if (err.message) toast(err.message, { type: "error" }); return; }
  if (!await confirmDialog(`Save ${label} as a ZIP?`, `${plan.files.toLocaleString()} file${plan.files === 1 ? "" : "s"}, ${fmtSize(plan.bytes)} in all. It's built as it downloads (nothing extra is stored on the hub); photos and videos go in as they are, everything else is compressed. The link works once, for 10 minutes.`, "Download " + fmtSize(plan.bytes))) return;
  const a = document.createElement("a");
  a.href = "/z/" + plan.token;
  a.download = plan.name;
  document.body.appendChild(a); a.click(); a.remove();
  exitSelect();
}

/* ------------------------------------------------------------ guest links */

const GUEST_FOR = [["1h", "1 hour"], ["tonight", "Until tonight"], ["24h", "24 hours"]];
function guestDialog(target, once) {
  // A one-time link opens on the first device only and ends when its download finishes.
  const what = target.album ? "album" : target.file ? "file" : "folder";
  const title = once ? `One-time link to a ${what}` : target.album ? "Share this album with a guest" : "Share a folder with a guest";
  const body = openSheet(title, `<form class="off-form" id="guestForm">
    <p>${what[0].toUpperCase() + what.slice(1)}: <b>${esc(target.name)}</b></p>
    ${once ? `<p class="hint"><b>Works once.</b> The first phone or computer to open the link is the only one that can; anyone else gets "already used". It stops working as soon as the download finishes${target.file ? "" : " (the folder comes as one ZIP)"}, or at the time you choose below, whichever is first. They must be on your home network.</p>`
      : `<p class="hint">The guest gets a link (or QR code) that opens only this ${target.album ? "album" : "folder and the folders inside it"}, read-only. They see nothing else on your hub: no other folders, no Inbox, no clipboard. They must be on your home network.</p>`}
    <fieldset class="field"><span>${once ? "Ends anyway after" : "Works for"}</span><div class="seg">${GUEST_FOR.map(([v, l], i) => `<label class="chk"><input type="radio" name="for" value="${v}"${i === 0 ? " checked" : ""}>${l}</label>`).join("")}</div></fieldset>
    ${once ? "" : `<label class="chk"><input type="checkbox" name="zip"> Let them download everything as a ZIP</label>`}
    <label class="field"><span>Name it (optional)</span><input name="label" maxlength="60" placeholder="${esc(target.name)}"></label>
    <p class="hint">Photos keep their details (date, camera, location) as with any copy. You can stop the link any time under Devices; it also ends by itself at the time you chose, even mid-download.</p>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-g-x>Cancel</button><button class="btn primary">Make link</button></div></form>`);
  body.querySelector("[data-g-x]").addEventListener("click", closeSheet);
  body.querySelector("#guestForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const r = await postJSON("/api/guests/new", { ...(target.album ? { album: target.album } : { share: target.share, path: target.path }), for: f.for.value, zip: !!(f.zip && f.zip.checked), once: !!once, label: f.label.value.trim() });
      const until = new Date(r.exp * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
      body.innerHTML = `<div class="pair guest-made"><h2>${r.once ? "One-time link ready" : "Scan with the guest's phone"}</h2>${r.svg ? `<div class="qr">${r.svg}</div>` : ""}
        <p class="hint">${r.once ? `Opens <b>${esc(r.label)}</b> on <b>one</b> device, for one download, until <b>${esc(until)}</b> at the latest.` : `Opens <b>${esc(r.label)}</b> until <b>${esc(until)}</b>.`} Or send this link (only over a private message: ${r.once ? "whoever opens it first gets it" : "anyone with it on your network can look"}):</p>
        <span class="copyrow"><input readonly id="guestUrl" value="${esc(r.url)}"><button class="btn" data-copy-guest>Copy</button></span>
        ${r.alts && r.alts.length ? `<p class="hint">If it won't open on the other device, try the same link on this PC's other address${r.alts.length > 1 ? "es" : ""}: ${r.alts.map((u) => `<code class="guest-alt">${esc(u)}</code>`).join(" ")}. The other device must be on the same Wi-Fi as this PC (not a guest network).</p>` : `<p class="hint">The other device must be on the same Wi-Fi as this PC (not a guest network).</p>`}
        <p><a class="btn ghost" href="#/devices">Guest links</a></p></div>`;
      body.querySelector("[data-copy-guest]").addEventListener("click", async () => {
        const inp = body.querySelector("#guestUrl");
        try { await navigator.clipboard.writeText(inp.value); toast("Copied"); } catch { inp.select(); toast("Selected. Press Ctrl+C to copy."); }
      });
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
// Drop links: a visitor sends files to the hub. They wait, unopened, until
// Accept; then each goes through the Airlock's virus check into Drops.
const DROP_SIZES = [["100m", "100 MB"], ["1g", "1 GB"], ["5g", "5 GB"]];
function dropRow(g) {
  const d = g.drop, until = new Date(g.exp * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
  const state = g.ended ? "Ended" : d.done ? "Visitor is done" : g.claimed ? "Opened" : "Not opened yet";
  return `<div class="row"><span class="nm">${ICONS.upload} ${esc(g.label)} <span class="badge secondary">Drop</span> <span class="badge">${esc(state)}</span>
    <br><small class="meta">Into ${esc([g.share, ...d.folder.split("/")].join(" › "))} · ${fmtSize(d.got)} of ${fmtSize(d.max)} sent${g.ended ? "" : ` · until ${until}`}${d.auto ? " · accepted by itself" : ""}</small>
    <br><small class="meta">${d.held ? `<b>${d.held} file${d.held === 1 ? "" : "s"} (${fmtSize(d.held_bytes)}) waiting for you.</b> ` : ""}${d.accepted ? `${d.accepted} accepted. ` : ""}${d.declined ? `${d.declined} declined. ` : ""}Made by ${esc(g.by || "a device")} ${ago(g.created)}</small></span>
    ${d.held ? `<button class="btn small primary" data-drop-op="accept" data-drop-id="${esc(g.id)}">Accept</button><button class="btn small ghost" data-drop-op="decline" data-drop-id="${esc(g.id)}">Decline</button>` : ""}
    ${g.ended ? "" : `<button class="btn ghost" data-guest-stop="${esc(g.id)}">Stop</button>`}</div>`;
}
function dropDialog() {
  const body = openSheet("Ask a visitor for files", `<form class="off-form" id="dropForm">
    <p class="hint">The visitor gets a link (or QR code) that lets them <b>send</b> files to this hub, from their phone or laptop on your home network. They can't see anything on your hub, not even what's in the folder. Only the first device to open the link can use it.</p>
    <p class="hint">What they send waits, unopened, until you press <b>Accept</b> under Devices. Then each file goes through the virus check, into a new folder under Drops in your upload folder.</p>
    <fieldset class="field"><span>Works for</span><div class="seg">${GUEST_FOR.map(([v, l], i) => `<label class="chk"><input type="radio" name="for" value="${v}"${i === 0 ? " checked" : ""}>${l}</label>`).join("")}</div></fieldset>
    <fieldset class="field"><span>They may send up to</span><div class="seg">${DROP_SIZES.map(([v, l], i) => `<label class="chk"><input type="radio" name="size" value="${v}"${i === 1 ? " checked" : ""}>${l}</label>`).join("")}</div></fieldset>
    <label class="chk"><input type="checkbox" name="auto"> Accept what they send by itself (it's still virus-checked)</label>
    <label class="field"><span>Name it (optional)</span><input name="label" maxlength="60" placeholder="Files for you"></label>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-g-x>Cancel</button><button class="btn primary">Make link</button></div></form>`);
  body.querySelector("[data-g-x]").addEventListener("click", closeSheet);
  body.querySelector("#dropForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const r = await postJSON("/api/guests/new", { drop: true, for: f.for.value, size: f.size.value, auto: f.auto.checked, label: f.label.value.trim() });
      const until = new Date(r.exp * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
      body.innerHTML = `<div class="pair guest-made"><h2>Scan with the visitor's phone</h2>${r.svg ? `<div class="qr">${r.svg}</div>` : ""}
        <p class="hint">They can send up to <b>${fmtSize(r.max)}</b> until <b>${esc(until)}</b>, or until they press Done. Or send this link (only over a private message: whoever opens it first gets it):</p>
        <span class="copyrow"><input readonly id="guestUrl" value="${esc(r.url)}"><button class="btn" data-copy-guest>Copy</button></span>
        <p class="hint">${r.auto ? "What they send goes through the virus check by itself" : "What they send waits for you under Devices"}, then into ${esc(r.folder)}. The other device must be on the same Wi-Fi as this PC (not a guest network).</p>
        <p><a class="btn ghost" href="#/devices">Guest links</a></p></div>`;
      body.querySelector("[data-copy-guest]").addEventListener("click", () => copyText(body.querySelector("#guestUrl").value, body.querySelector("#guestUrl")));
      paintGuests();
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
document.addEventListener("click", async (e) => {
  if (e.target.closest("[data-drop-new]")) return dropDialog();
  const b = e.target.closest("[data-drop-op]");
  if (!b) return;
  const accept = b.dataset.dropOp === "accept";
  if (!accept && !await confirmDialog("Decline these files?", "They're deleted from this PC without being opened. The visitor isn't told.", "Decline", true)) return;
  try {
    const r = await postJSON("/api/guests/drop", { id: b.dataset.dropId, op: b.dataset.dropOp });
    toast(accept ? `${r.files} file${r.files === 1 ? "" : "s"} accepted` : "Declined", { type: "success", desc: accept ? "They're being virus-checked in the Airlock, then go into Drops." : "" });
    paintGuests();
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
});
async function paintGuests() {
  const box = $("#guestList");
  if (!box) return;
  let r;
  try { r = await api("/api/guests"); } catch (err) { box.innerHTML = `<p class="hint">${esc(err.message)}</p>`; return; }
  box.innerHTML = r.guests.length ? `<div class="rows">${r.guests.map((g) => g.drop ? dropRow(g) : `<div class="row"><span class="nm">${ICONS.guest} ${esc(g.label)} <span class="badge secondary">${g.kind === "album" ? "Album" : g.kind === "file" ? "File" : "Folder"}</span>${g.once ? ` <span class="badge">${g.claimed ? "One-time · opened" : "One-time"}</span>` : ""}
      <br><small class="meta">${g.kind === "album" ? "Album " + esc(g.name) : esc([g.share, ...(g.path ? g.path.split("/") : [])].join(" › "))} · until ${new Date(g.exp * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })}${g.zip ? " · may download a ZIP" : ""}</small>
      <br><small class="meta">Made by ${esc(g.by || "a device")} ${ago(g.created)} · opened ${g.opens} time${g.opens === 1 ? "" : "s"}${g.last ? `, last ${ago(g.last)}` : ""}</small></span>
      <button class="btn ghost" data-guest-stop="${esc(g.id)}">Stop</button></div>`).join("")}</div>`
    : `<p class="hint">None. Right-click a file, folder or album and choose Share with a guest.</p>`;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-guest-stop]");
  if (!b) return;
  try { await postJSON("/api/guests/revoke", { id: b.dataset.guestStop }); toast("Guest link stopped", { desc: "It stops working at once, even mid-download." }); paintGuests(); } catch (err) { toast(err.message, { type: "error" }); }
});
/* ------------------------------------------------------------ friend hubs (hub to hub, over the internet) */

// Two people who both run Stargate send each other files and folders directly. The hub does the
// work (stargate_friends.py); this panel turns it on, makes and adds friend codes, and accepts or
// declines what a friend sends. Accepted files go through the virus check into From friends.
function friendSendOffered(entries) {
  return !isView() && state.info && state.info.friends && entries.length &&
    entries.every((e) => e.share && !String(e.share).startsWith("@") && !String(e.share).includes(":"));
}
const FRIEND_STATES = { preparing: "Getting ready", sent: "Waiting for them to accept", receiving: "Sending", delivered: "Delivered",
  partly: "Delivered, with some files missing", declined: "Declined", cancelled: "Stopped", error: "Couldn't send", waiting: "Waiting for you" };
function friendInRow(o) {
  const pct = o.total ? Math.min(100, Math.round(o.got / o.total * 100)) : 100;
  const names = o.names.map(esc).join(", ") + (o.files > o.names.length ? `, and ${o.files - o.names.length} more` : "");
  return `<div class="row"><span class="nm">${ICONS.inbox} From ${esc(o.from)} <span class="badge${o.state === "waiting" ? " warn" : ""}">${esc(o.state === "receiving" ? `Receiving ${pct}%` : FRIEND_STATES[o.state] || o.state)}</span>
    <br><small class="meta">${o.files} file${o.files === 1 ? "" : "s"}, ${fmtSize(o.total)} · ${ago(o.received)}${o.folder ? ` · into ${esc(o.folder)}` : ""}</small>
    <br><small class="meta">${names}</small>${o.note ? `<br><small class="meta">“${esc(o.note)}”</small>` : ""}
    ${o.failed.length ? `<br><small class="meta">${o.failed.map((f) => `${esc(f.p)}: ${esc(f.error)}`).join("<br>")}</small>` : ""}</span>
    ${o.state === "waiting" ? `<button class="btn small primary" data-friend-op="accept" data-friend-id="${esc(o.id)}">Accept</button><button class="btn small ghost" data-friend-op="decline" data-friend-id="${esc(o.id)}">Decline</button>` : ""}</div>`;
}
function friendOutRow(o) {
  const live = ["preparing", "sent", "receiving"].includes(o.state);
  return `<div class="row"><span class="nm">${ICONS.send} To ${esc(o.to)} <span class="badge">${esc(FRIEND_STATES[o.state] || o.state)}</span>
    <br><small class="meta">${o.files} file${o.files === 1 ? "" : "s"}, ${fmtSize(o.total)} · ${ago(o.created)}${o.error ? ` · ${esc(o.error)}` : o.state === "preparing" && o.waiting ? ` · ${esc(o.waiting)}` : ""}${o.result && o.result.failed ? ` · ${o.result.failed} couldn't be sent` : ""}</small></span>
    ${live ? `<button class="btn small ghost" data-friend-cancel="${esc(o.id)}">Stop</button>` : ""}</div>`;
}
let friendsTimer = 0;
async function paintFriends() {
  const box = $("#friendsBox");
  clearTimeout(friendsTimer);
  if (!box) return;
  let r;
  try { r = await api("/api/friends"); } catch (err) { box.innerHTML = `<p class="hint">${esc(err.message)}</p>`; return; }
  if (!r.available && !r.enabled) {
    box.innerHTML = `<p class="hint">Send files and folders straight to a friend who also runs Stargate, over the internet. This PC needs Stargate's build of the iroh library first: see tools/iroh_build in the Stargate folder.</p>`;
    return;
  }
  if (!r.enabled) {
    box.innerHTML = `<p class="hint">Send files and folders straight to a friend who also runs Stargate, over the internet. Your hubs connect directly; one of you runs a small relay that introduces them. Nothing is copied until the person receiving presses Accept, and every file is virus-checked.</p>
      <div class="btn-row"><button class="btn small primary" data-friends-on>Turn on</button></div>`;
    return;
  }
  const rl = r.relay;
  box.innerHTML = `${r.error ? `<p class="hint warn">${esc(r.error)}</p>` : ""}
    <p class="hint">${r.home_relay ? `Found through ${r.home_relay_own ? "this hub's own relay" : "a friend's relay"}.` : "Turn on Relay for friends below, or add a friend who runs one, so friends can find this hub."}</p>
    <div class="btn-row"><button class="btn small" data-friend-code${r.home_relay ? "" : " disabled"}>Make a friend code</button><button class="btn small" data-friend-add>Add a friend…</button></div>
    ${r.in.length ? `<h3>Sent to you</h3><div class="rows">${r.in.map(friendInRow).join("")}</div>` : ""}
    <h3>Friends</h3>${r.friends.length ? `<div class="rows">${r.friends.map((f) => `<div class="row"><span class="nm">${ICONS.hub} ${esc(f.name)}${f.path ? ` <span class="badge secondary">${f.path === "direct" ? "Direct" : "Through the relay"}</span>` : ""}
      <br><small class="meta">Added ${ago(f.added)} · key ${esc(f.short)}…</small></span><button class="btn small ghost" data-friend-remove="${esc(f.id)}" data-friend-name="${esc(f.name)}">Remove</button></div>`).join("")}</div>`
      : `<p class="hint">None yet. Make a friend code and send it to your friend (by text or email), or paste theirs with Add a friend.</p>`}
    ${r.out.length ? `<h3>You sent</h3><div class="rows">${r.out.map(friendOutRow).join("")}</div>` : ""}
    <h3>Relay for friends <span class="badge${rl.running ? " secondary" : ""}">${rl.run ? (rl.running ? "On" : "Not running") : "Off"}</span></h3>
    <form class="off-form" id="relayForm">
      <p class="hint">A relay lets your friends' hubs find this one across the internet. Only hubs with a friend code from you (or from a friend who uses your relay) can use it, and it can't read what passes through. It needs these ports forwarded to this PC on your router: ${rl.port} (TCP), and ${rl.quic_port} and ${rl.hub_port} (UDP).${rl.installed ? "" : " <b>The relay program (iroh-relay) isn't installed on this PC yet.</b>"}</p>
      ${rl.error ? `<p class="hint warn">${esc(rl.error)}</p>` : ""}
      <label class="chk"><input type="checkbox" name="run"${rl.run ? " checked" : ""}> Run a relay for friends on this hub</label>
      <label class="field"><span>This hub's public address</span><input name="host" value="${esc(rl.public_host)}" placeholder="203.0.113.7 or home.example.org"></label>
      <div class="row-actions"><label class="field"><span>Port (TCP)</span><input name="port" type="number" value="${rl.port}"></label><label class="field"><span>Relay port (UDP)</span><input name="quic" type="number" value="${rl.quic_port}"></label><label class="field"><span>Hub port (UDP)</span><input name="hubp" type="number" value="${rl.hub_port}"></label></div>
      <div class="row-actions"><button type="button" class="btn small ghost" data-friends-off>Turn off Friends</button><span class="grow"></span><button class="btn small">Save</button></div></form>`;
  box.querySelector("#relayForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await postJSON("/api/friends/settings", { relay: { run: f.run.checked, public_host: f.host.value.trim(), port: +f.port.value, quic_port: +f.quic.value, hub_port: +f.hubp.value } });
      toast("Saved", { type: "success" });
      paintFriends();
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
  if (r.in.some((o) => o.state === "receiving") || r.out.some((o) => ["preparing", "sent", "receiving"].includes(o.state)))
    friendsTimer = setTimeout(paintFriends, 3000);
}
function friendCodeSheet() {
  return postJSON("/api/friends/code", {}).then((r) => {
    const until = new Date(r.exp * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
    const body = openSheet("Your friend code", `<div class="pair guest-made">
      <p class="hint">Send this to your friend over a private message. They paste it under Devices › Friends › Add a friend on their hub. It works <b>once</b>, until <b>${esc(until)}</b>.</p>
      <textarea readonly id="friendCode" rows="6" class="code-box">${esc(r.code)}</textarea>
      <div class="row-actions"><span class="grow"></span><button class="btn primary" data-copy-friend>Copy</button></div>
      <p class="hint">Anyone who has this code before your friend uses it can become your friend instead, so don't post it anywhere public.</p></div>`);
    body.querySelector("[data-copy-friend]").addEventListener("click", () => copyText(body.querySelector("#friendCode").value, body.querySelector("#friendCode")));
  }).catch((err) => { if (err.message) toast(err.message, { type: "error" }); });
}
function friendAddSheet() {
  const body = openSheet("Add a friend", `<form class="off-form" id="friendAddForm">
    <p class="hint">Paste the friend code your friend sent you. Their hub must be on, with Friends turned on.</p>
    <textarea name="code" rows="6" required placeholder="SGF1-…"></textarea>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-f-x>Cancel</button><button class="btn primary">Add</button></div></form>`);
  body.querySelector("[data-f-x]").addEventListener("click", closeSheet);
  body.querySelector("#friendAddForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector(".primary");
    btn.disabled = true;
    try {
      const r = await postJSON("/api/friends/add", { code: e.target.code.value.trim() });
      closeSheet();
      toast(`${r.name} is now your friend`, { type: "success", desc: "You can send each other files and folders." });
      paintFriends();
    } catch (err) { btn.disabled = false; if (err.message) toast(err.message, { type: "error" }); }
  });
}
async function friendSendDialog(entries) {
  let r;
  try { r = await api("/api/friends"); } catch (err) { return toast(err.message, { type: "error" }); }
  if (!r.friends.length) return toast("Add a friend first", { desc: "Devices › Friends › Add a friend, with their friend code." });
  const body = openSheet(`Send ${countLabel(entries)} to a friend`, `<form class="off-form" id="friendSendForm">
    <fieldset class="field"><span>To</span><div class="seg">${r.friends.map((f, i) => `<label class="chk"><input type="radio" name="to" value="${esc(f.id)}"${i === 0 ? " checked" : ""}>${esc(f.name)}</label>`).join("")}</div></fieldset>
    <label class="field"><span>A note (optional)</span><input name="note" maxlength="300"></label>
    <p class="hint">They see the names and sizes first, and nothing is copied until they press Accept. Folders go with everything inside them, except hidden files.</p>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" data-f-x>Cancel</button><button class="btn primary">Send</button></div></form>`);
  body.querySelector("[data-f-x]").addEventListener("click", closeSheet);
  body.querySelector("#friendSendForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const s = await postJSON("/api/friends/send", { to: f.to.value, note: f.note.value.trim(), items: entries.map((x) => ({ share: x.share, path: x.rel != null ? x.rel : x.path })) });
      closeSheet();
      toast(`Offered ${s.files} file${s.files === 1 ? "" : "s"} (${fmtSize(s.total)})`, { type: "success", desc: "They'll see it once their hub is online. Devices › Friends shows how it's going." });
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
document.addEventListener("click", async (e) => {
  const t = e.target;
  try {
    if (t.closest("[data-friends-on]")) { await postJSON("/api/friends/settings", { enabled: true }); await refreshInfo(); return paintFriends(); }
    if (t.closest("[data-friends-off]")) {
      if (!await confirmDialog("Turn off Friends?", "Friends can't send you anything, and transfers in progress stop until you turn it on again. Your friends stay on the list.", "Turn off")) return;
      await postJSON("/api/friends/settings", { enabled: false }); await refreshInfo(); return paintFriends();
    }
    if (t.closest("[data-friend-code]")) return friendCodeSheet();
    if (t.closest("[data-friend-add]")) return friendAddSheet();
    const rm = t.closest("[data-friend-remove]");
    if (rm) {
      if (!await confirmDialog(`Remove ${rm.dataset.friendName}?`, "Their hub can't send you anything any more, and transfers between you stop. To be friends again, one of you makes a new friend code.", "Remove", true)) return;
      await postJSON("/api/friends/remove", { id: rm.dataset.friendRemove }); return paintFriends();
    }
    const op = t.closest("[data-friend-op]");
    if (op) {
      const accept = op.dataset.friendOp === "accept";
      if (!accept && !await confirmDialog("Decline these files?", "Nothing is copied, and your friend's hub is told you declined.", "Decline", true)) return;
      await postJSON("/api/friends/answer", { id: op.dataset.friendId, op: op.dataset.friendOp });
      toast(accept ? "Accepted" : "Declined", { type: "success", desc: accept ? "The files come straight from your friend's hub, then through the virus check into From friends." : "" });
      return paintFriends();
    }
    const c = t.closest("[data-friend-cancel]");
    if (c) { await postJSON("/api/friends/cancel", { id: c.dataset.friendCancel }); return paintFriends(); }
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
});
