/* Stargate on a computer that isn't the hub: this computer's own page.
   Served only on 127.0.0.1 to a browser on this computer, signed in by the
   one-time key the launcher puts after the # (it never reaches the network). */
"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const I = {
  folder: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  pencil: '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>',
  lock: '<svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/></svg>',
  chev: '<svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  up: '<svg viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg>',
  plane: '<svg viewBox="0 0 24 24"><path d="M2 16l20-8-20-4 4 8-4 4z"/></svg>',
  shield: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/></svg>',
  open: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5"/></svg>',
  hub: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>',
};
let S = null, poll = null;

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Stargate": "1" }, body: JSON.stringify(body) };
  const r = await fetch(path, { credentials: "same-origin", ...opts });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(d.error || r.statusText); e.status = r.status; throw e; }
  return d;
}
let toastT;
function toast(msg, bad) {
  const t = $("#lToast");
  t.textContent = msg; t.hidden = false; t.classList.toggle("bad", !!bad);
  clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, bad ? 7000 : 3500);
}
// The sheet keeps focus inside while it's open (Tab wraps), closes with
// Escape, and gives focus back to what opened it.
let sheetOpener = null;
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
function sheet(title, html) {
  if ($("#lSheet").hidden) sheetOpener = document.activeElement;
  $("#lSheetTitle").textContent = title; $("#lSheetBody").innerHTML = html; $("#lSheet").hidden = false;
  setTimeout(() => { const f = [...$("#lSheetBody").querySelectorAll(FOCUSABLE)]; (f[0] || $("#lSheetClose")).focus(); }, 30);
  return $("#lSheetBody");
}
function closeSheet() {
  $("#lSheet").hidden = true; $("#lSheetBody").innerHTML = "";
  if (sheetOpener && sheetOpener.isConnected) sheetOpener.focus();
  sheetOpener = null;
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Tab" || $("#lSheet").hidden) return;
  const f = [...$("#lSheet").querySelectorAll(FOCUSABLE)].filter((x) => x.getClientRects().length);
  if (!f.length) return;
  const i = f.indexOf(document.activeElement);
  if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
  else if (!e.shiftKey && (i === f.length - 1 || i < 0)) { e.preventDefault(); f[0].focus(); }
});
$("#lSheetClose").addEventListener("click", closeSheet);
$("#lSheet").addEventListener("click", (e) => { if (e.target.id === "lSheet") closeSheet(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#lSheet").hidden) closeSheet(); });
function fmtSize(n) { if (n == null) return ""; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return `${n < 10 && i ? n.toFixed(1) : Math.round(n)} ${u[i]}`; }

async function start() {
  // The launcher opens http://127.0.0.1:port/#k=KEY: trade the key for a cookie, then forget it.
  const k = new URLSearchParams(location.hash.slice(1)).get("k");
  if (k) {
    history.replaceState(null, "", "/");
    try { await api("/api/m/login", { k }); } catch (e) { return fatal(e.message); }
  }
  refresh();
}
function fatal(msg) {
  $("#lBody").innerHTML = `<section class="card l-card"><h2>Open Stargate from its shortcut</h2><p class="muted">${esc(msg)}</p>
    <p class="muted">On this computer, double-click <b>start-windows.bat</b> (on a Mac, <b>start.command</b>) and this page opens signed in.</p></section>`;
}
async function refresh() {
  try { S = await api("/api/m/status"); } catch (e) { return fatal(e.status === 401 ? e.message : `Stargate isn't answering (${e.message}). Start it again with its shortcut.`); }
  render();
}

function render() {
  clearTimeout(poll);
  $("#lhSub").textContent = S.role === "none" ? "Getting started" : `${S.name} · ${S.linked ? `linked to ${S.hub || "your Gateway"}` : "not linked yet"}`;
  if (S.role === "none") return renderWelcome();
  if (!S.linked) return renderLink();
  renderMember();
  if (S.connection === "starting" || (S.handover && S.handover.state === "waiting")) poll = setTimeout(refresh, 1500);
  else poll = setTimeout(refresh, 8000);
}

/* ---------------- first run */
function renderWelcome() {
  $("#lBody").innerHTML = `<section class="l-hero"><h1>Set up Stargate on this computer</h1>
      <p class="muted">Pick what this computer is. You can change it later.</p></section>
    <label class="field l-name"><span>This computer's name</span><input id="wName" value="${esc(S.hostname)}" maxlength="40"></label>
    <div class="l-choice">
      <button class="card l-pick" data-choose="hub"><span class="l-pick-ic">${I.hub}</span><b>This is my main computer</b>
        <small>It becomes the Gateway: your phones and other computers connect to it. Choose this on the computer that's on most of the time.</small></button>
      <button class="card l-pick" data-choose="member"><span class="l-pick-ic">${I.plus}</span><b>Join my Gateway</b>
        <small>Link this computer to the Gateway you already set up, and choose which folders it shares there.</small></button>
    </div>
    <p class="l-restore muted">Replacing your Gateway's PC? <button class="btn small" id="wRestore">Restore from a backup…</button></p>`;
  $("#wRestore").addEventListener("click", restoreSheet);
  document.querySelectorAll("[data-choose]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      const r = await api("/api/m/choose", { role: b.dataset.choose, name: $("#wName").value });
      if (r.pin) return hubChosen(r);
      S = r; render();
    } catch (e) { toast(e.message, true); b.disabled = false; }
  }));
}
function hubChosen(r) {
  $("#lBody").innerHTML = `<section class="card l-card l-pin"><h2>This computer is now the Gateway</h2>
    <p class="muted">Your PIN, to sign in phones and confirm changes. Write it down; you can change it later.</p>
    <div class="l-pin-num num">${esc(r.pin)}</div>
    <p class="muted" id="hubWait">Stargate is restarting as the Gateway…</p>
    <a class="btn primary big" id="hubGo" href="${esc(r.next)}" hidden>Open Stargate</a></section>`;
  setTimeout(() => { $("#hubWait").textContent = "Ready. Your browser may warn that the connection isn't private: that's Stargate's own certificate, and the Gateway page has a button to trust it."; $("#hubGo").hidden = false; }, 4000);
}

/* ---------------- restore a Gateway from its backup */
function restoreSheet() {
  const body = sheet("Restore from a backup", `<form class="l-form" id="rsForm">
    <p class="muted">This computer becomes your Gateway again, with the same identity: paired phones, linked computers and guest links carry on without pairing again. Your folders' files aren't in the backup; their folders need to be on this computer.</p>
    <label class="field"><span>Backup file (.sgb)</span><input type="file" id="rsFile" accept=".sgb" required></label>
    <label class="field"><span>Passphrase</span><input type="password" id="rsPass" autocomplete="current-password" required></label>
    <div id="rsPlan"></div>
    <p class="muted" id="rsErr" role="alert"></p>
    <button class="btn primary" id="rsGo">Check the backup</button></form>`);
  let checked = null, sent = null;
  const err = body.querySelector("#rsErr"), go = body.querySelector("#rsGo"), planEl = body.querySelector("#rsPlan");
  body.querySelector("#rsFile").addEventListener("change", () => { checked = null; planEl.innerHTML = ""; go.textContent = "Check the backup"; });
  body.querySelector("#rsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    err.textContent = "";
    const file = body.querySelector("#rsFile").files[0], pass = body.querySelector("#rsPass").value;
    if (!file) return;
    go.disabled = true;
    try {
      if (sent !== file) {
        go.textContent = "Reading the file…";
        const r = await fetch("/api/m/restore-upload", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/octet-stream", "X-Stargate": "1" }, body: file });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.error || r.statusText);
        sent = file;
      }
      if (!checked) {
        go.textContent = "Checking…";
        checked = await api("/api/m/restore", { passphrase: pass, check: true });
        const p = checked;
        planEl.innerHTML = `<div class="card l-card"><b>Backup from ${esc(p.made || "an unknown date")}</b>
          <p class="muted">${p.shares} shared folder${p.shares === 1 ? "" : "s"}${p.index ? ", with the search index" : ""}.</p>
          ${p.missing.length ? `<p class="muted">${I.folder}Not on this computer: <b>${p.missing.map(esc).join(", ")}</b>. ${p.missing.length === 1 ? "It's" : "They're"} kept and shown as missing until you plug in the drive or change ${p.missing.length === 1 ? "it" : "them"} on the Gateway's This computer page.</p>` : ""}
          <p class="muted">After the restore, sign in to Google Drive again if you used it. If this PC has a new network address, phones find it again on the same Wi-Fi; linked computers may need a moment.</p>
          ${p.identity === "other" ? `<p><b>This computer already belongs to a different Gateway or is linked to one.</b> What's here is saved first, encrypted with the same passphrase, next to Stargate's settings.</p>
            <label class="field"><span>Type “${esc(p.confirm)}” to replace it</span><input id="rsConfirm" autocomplete="off" spellcheck="false"></label>` : ""}</div>`;
        go.textContent = "Restore this Gateway";
        go.disabled = false;
        return;
      }
      go.textContent = "Restoring…";
      const c = body.querySelector("#rsConfirm");
      const r = await api("/api/m/restore", { passphrase: pass, confirm: c ? c.value : "" });
      restored(r);
    } catch (x) {
      err.textContent = x.message;
      if (x.status === 403) checked = null;
      go.disabled = false;
      go.textContent = checked ? "Restore this Gateway" : "Check the backup";
    }
  });
}
function restored(r) {
  closeSheet();
  $("#lBody").innerHTML = `<section class="card l-card l-pin"><h2>Your Gateway is back</h2>
    <p class="muted">Use your usual PIN. Paired phones and linked computers reconnect by themselves.${r.saved ? " What was on this computer before is saved in the settings folder." : ""}</p>
    <p class="muted" id="hubWait">Stargate is restarting as the Gateway…</p>
    <a class="btn primary big" id="hubGo" href="${esc(r.next)}" hidden>Open Stargate</a></section>`;
  setTimeout(() => { $("#hubWait").textContent = "Ready. If the browser warns about the connection, the Gateway page has a button to trust its certificate."; $("#hubGo").hidden = false; }, 4000);
}

/* ---------------- linking */
function renderLink() {
  $("#lBody").innerHTML = `<section class="card l-card"><h2>Join your Gateway</h2>
    <ol class="muted l-steps"><li>On the Gateway (your main computer), open Stargate, go to <b>Devices</b> and press <b>Link a computer</b>.</li>
      <li>Paste the link code here. It works once, for 10 minutes.</li></ol>
    <form id="lkForm" class="l-form">
      <label class="field"><span>Link code</span><input id="lkCode" autocomplete="off" spellcheck="false" placeholder="stargate-link:…" required></label>
      <label class="field"><span>Show this computer as</span><input id="lkName" value="${esc(S.name)}" maxlength="40"></label>
      <button class="btn primary">Link</button></form>
    <p class="muted l-note">${I.lock}Linking opens no network ports on this computer: it connects out to the Gateway, and shares only the folders you choose.</p></section>`;
  $("#lkForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const b = e.target.querySelector("button"); b.disabled = true; b.textContent = "Linking…";
    try { S = await api("/api/m/link", { code: $("#lkCode").value.trim(), name: $("#lkName").value.trim() }); toast("Linked"); render(); }
    catch (err) { toast(err.message, true); b.disabled = false; b.textContent = "Link"; }
  });
}

/* ---------------- a linked computer */
const CONN = {
  online: ["Connected", "This computer is reachable through your Gateway. Its shared folders show up on your other devices."],
  offline: ["Can't reach the Gateway", "Stargate keeps trying. Is the Gateway on, and is this computer on the same network?"],
  starting: ["Connecting…", "Reaching your Gateway."],
  paused: ["Disconnected", "Your Gateway can't see this computer's folders until you connect again. Nothing is shared meanwhile."],
  unlinked: ["The Gateway unlinked this computer", "Link it again to share folders."],
};
function sw(key, on, title, text, dis) {
  return `<label class="set-sw${dis ? " dis" : ""}"><span class="set-txt"><b>${title}</b><small>${text}</small></span>
    <span class="switch"><input type="checkbox" data-set="${key}"${on ? " checked" : ""}${dis ? " disabled" : ""}><span></span></span></label>`;
}
function renderMember() {
  const [title, text] = CONN[S.connection] || CONN.starting;
  const on = S.sharing;
  const ho = S.handover;
  const folder = (x) => `<div class="row comp-folder${x.missing ? " ro" : ""}"><span class="thumb">${I.folder}</span>
    <span class="nm"><b>${esc(x.name)}</b><small class="where">${esc(x.path)}${x.missing ? " · can't be found" : ""}</small></span>
    <span class="badge${x.readonly ? " secondary" : ""}">${x.readonly ? "Read only" : "Read-write"}</span>${x.limit ? `<span class="meta">≤ ${fmtSize(x.limit)}</span>` : ""}
    <button class="icon-btn small" data-folder="${esc(x.name)}" aria-label="Change ${esc(x.name)}">${I.pencil}</button></div>`;
  $("#lBody").innerHTML = `
    <section class="card conn-card ${on && S.connection === "online" ? "on" : on ? "wait" : "off"}">
      <span class="conn-orb" aria-hidden="true">${I.hub}</span>
      <div class="conn-txt"><b>${title}</b><small>${text}${S.version_warning ? ` ${esc(S.version_warning)}` : ""}</small></div>
      <button class="btn ${on ? "" : "primary"} conn-btn" id="connBtn">${on ? "Disconnect" : "Connect"}</button>
    </section>
    <div class="comp-grid">
      <section class="card comp-sec">
        <div class="comp-h"><h2>Shared with your Gateway</h2><button class="btn small primary" id="addFolder">${I.plus}Add a folder…</button></div>
        <p class="muted">Only these folders can be seen from your other devices. Everything else on this computer stays private.</p>
        <div class="rows">${S.shares.length ? S.shares.map(folder).join("") : `<p class="muted pad">No folders yet. Add one to see it on your phone and the Gateway.</p>`}</div>
      </section>
      <section class="card comp-sec">
        <h2>Off-world mode</h2>
        <p class="muted">For when you take this computer away from home: it serves its own shared folders to your phone directly, with the same PIN and certificates.</p>
        ${sw("away", S.away_mode, "Off-world mode", S.away ? (S.away.ip ? `On at <span class="num">https://${esc(S.away.ip)}:${esc(S.away.port)}</span>` : "On") : S.away_mode ? "On, but not running" : "Off")}
        ${S.away ? `<div class="row-actions"><button class="btn small" data-away-open="">${I.open}Open</button><button class="btn small" data-away-open="add-device">Pair a shuttle</button></div>` : ""}
      </section>
      <section class="card comp-sec">
        <h2>This computer</h2>
        ${sw("autostart", S.autostart, "Start when I sign in", "Stargate starts in the background when you sign in.")}
        ${S.sendto_ok ? sw("sendto", S.sendto, "Send to Stargate", "Right-click files in File Explorer › Send to › Stargate sends them to the Gateway, into a folder named after this computer.") : ""}
        ${sw("clipboard_sync", S.clipboard_sync, "Portals with this computer's clipboard", S.clipboard_ok ? "Text you copy here appears on your other devices, and the other way round." : "This computer has no clipboard Stargate can use.", !S.clipboard_ok && !S.clipboard_sync)}
        <div class="set-act"><span class="set-txt"><b>Open my Gateway</b><small>Opens Stargate from the Gateway in this browser, signed in.</small></span><button class="btn small" id="openHub"${S.connection === "online" ? "" : " disabled"}>${I.open}Open</button></div>
        <div class="set-act"><span class="set-txt"><b>Trust the Gateway's certificate</b><small>Removes the “Not secure” warning in browsers on this computer.</small></span><button class="btn small" id="trustBtn">${I.shield}Trust</button></div>
        <div class="set-act"><span class="set-txt"><b>Name</b><small>${esc(S.name)}</small></span><button class="btn small" id="renameBtn">${I.pencil}Rename</button></div>
      </section>
      <section class="card comp-sec">
        <h2>Bigger changes</h2>
        <div class="set-act"><span class="set-txt"><b>Make this computer the Gateway</b><small>Moves the Gateway here: devices, links and settings come across, and the old Gateway becomes a linked computer. Both need to be on.</small></span>
          <button class="btn small" id="makeHub"${ho && ho.state === "waiting" ? " disabled" : ""}>Move…</button></div>
        ${ho ? `<div class="l-handover ${esc(ho.state)}">${ho.state === "waiting" ? (ho.code ? `Confirm on the Gateway: the code there should read <b class="num">${esc(ho.code)}</b>. <button class="btn xs ghost" id="hoCancel">Cancel</button>` : "Asking the Gateway…") : ho.state === "done" ? `Done. <a class="btn small primary" href="${esc(ho.next)}">Open the new Gateway</a>` : `It didn't move: ${esc(ho.error || "")}`}</div>` : ""}
        <div class="set-act"><span class="set-txt"><b>Unlink</b><small>Stops sharing and forgets the Gateway. Your files stay where they are.</small></span><button class="btn small ghost danger" id="unlinkBtn">Unlink</button></div>
        <div class="set-act stop"><span class="set-txt"><b>Stop Stargate</b><small>Until you start it again from its shortcut.</small></span><button class="btn small danger" id="stopBtn">Stop</button></div>
        <p class="muted st-note">Stargate ${esc(S.version)}</p>
      </section>
    </div>`;
}
function folderPicker() {
  const body = sheet("Choose a folder", `<div class="fp"><div class="fp-path num" id="fpPath"></div><div class="rows fp-list" id="fpList"></div>
    <label class="field"><span>Show it as</span><input id="fpAs" maxlength="60" placeholder="The folder's own name"></label>
    <div class="row-actions"><span class="grow"></span><button class="btn" id="fpCancel">Cancel</button><button class="btn primary" id="fpOk" disabled>Share this folder</button></div></div>`);
  let cur = null;
  const load = async (rel) => {
    let d;
    try { d = await api(`/api/m/folders?rel=${encodeURIComponent(rel || "")}`); } catch (e) { return toast(e.message, true); }
    cur = rel === null ? null : d;
    body.querySelector("#fpPath").textContent = rel === null ? "Choose a place to start" : d.path || "This computer";
    body.querySelector("#fpOk").disabled = rel === null || !d.path;
    const upTo = rel === null ? undefined : rel === "" ? "places" : rel.includes("/") ? rel.slice(0, rel.lastIndexOf("/")) : "";
    const list = rel === null ? d.places : d.folders;
    body.querySelector("#fpList").innerHTML = (upTo !== undefined ? `<button class="row" data-up="${esc(upTo)}">${I.up}<span class="nm">Up one level</span></button>` : "")
      + (list.length ? list.map((x) => `<button class="row" data-rel="${esc(x.rel)}"><span class="dir-icon">${I.folder}</span><span class="nm">${esc(x.name)}</span>${I.chev}</button>`).join("") : `<p class="muted pad">No folders inside.</p>`);
  };
  body.addEventListener("click", async (e) => {
    const u = e.target.closest("[data-up]"); if (u) return load(u.dataset.up === "places" ? null : u.dataset.up);
    const r = e.target.closest("[data-rel]"); if (r) return load(r.dataset.rel);
    if (e.target.closest("#fpCancel")) return closeSheet();
    if (e.target.closest("#fpOk") && cur) {
      try { S = await api("/api/m/shares", { op: "add", rel: cur.rel, as: body.querySelector("#fpAs").value.trim() }); closeSheet(); toast("Folder shared"); render(); }
      catch (err) { toast(err.message, true); }
    }
  });
  load(null);
}
function editFolder(x) {
  const body = sheet(x.name, `<form class="off-form" id="efForm"><p class="where-line">${esc(x.path)}</p>
    <label class="field"><span>Name</span><input name="name" value="${esc(x.name)}" maxlength="60"></label>
    <fieldset class="field"><span>Access from your other devices</span>
      <label class="chk"><input type="radio" name="mode" value="ro"${x.readonly ? " checked" : ""}>Read only: open and copy files</label>
      <label class="chk"><input type="radio" name="mode" value="rw"${x.readonly ? "" : " checked"}>Read-write: also add, rename and delete</label></fieldset>
    <label class="field"><span>Size limit</span><input name="limit" value="${x.limit ? esc(fmtSize(x.limit)) : ""}" placeholder="No limit (for example 20 GB)"></label>
    <div class="row-actions"><button type="button" class="btn ghost danger" id="efRemove">Stop sharing</button><span class="grow"></span><button class="btn primary">Save</button></div></form>`);
  const f = body.querySelector("#efForm");
  body.querySelector("#efRemove").addEventListener("click", async () => {
    try { S = await api("/api/m/shares", { op: "remove", name: x.name }); closeSheet(); toast(`${x.name} is no longer shared`); render(); } catch (e) { toast(e.message, true); }
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    let name = x.name;
    try {
      const nn = f.name.value.trim(), ro = f.mode.value === "ro", lim = f.limit.value.trim();
      if (nn && nn !== name) { S = await api("/api/m/shares", { op: "rename", name, new_name: nn }); name = nn; }
      if (ro !== x.readonly) S = await api("/api/m/shares", { op: "access", name, readonly: ro });
      if (lim !== (x.limit ? fmtSize(x.limit) : "")) S = await api("/api/m/shares", { op: "limit", name, limit: lim });
      closeSheet(); toast("Saved"); render();
    } catch (err) { toast(err.message, true); refresh(); }
  });
}
document.addEventListener("click", async (e) => {
  const t = e.target;
  const act = async (fn) => { try { await fn(); } catch (err) { toast(err.message, true); } };
  if (t.closest("#connBtn")) return act(async () => { S = await api("/api/m/sharing", { on: !S.sharing }); toast(S.sharing ? "Connecting to your Gateway" : "Disconnected: nothing on this computer is shared now"); render(); });
  if (t.closest("#addFolder")) return folderPicker();
  const fb = t.closest("[data-folder]"); if (fb) return editFolder(S.shares.find((x) => x.name === fb.dataset.folder));
  const ao = t.closest("[data-away-open]");
  if (ao) return act(async () => { const r = await api("/api/m/away-open", { page: ao.dataset.awayOpen }); window.open(r.url, "_blank", "noopener"); });
  if (t.closest("#openHub")) return act(async () => { const r = await api("/api/m/open-hub", {}); window.open(r.url, "_blank", "noopener"); });
  if (t.closest("#trustBtn")) return act(async () => { const r = await api("/api/m/trust", {}); toast(r.msg || (r.ok ? "Done" : "That didn't work"), !r.ok); });
  if (t.closest("#renameBtn")) {
    const body = sheet("Rename this computer", `<form id="rnForm" class="l-form"><label class="field"><span>Name</span><input id="rnName" value="${esc(S.name)}" maxlength="40"></label><button class="btn primary">Rename</button></form>`);
    body.querySelector("#rnForm").addEventListener("submit", (ev) => { ev.preventDefault(); act(async () => { S = await api("/api/m/settings", { name: $("#rnName").value }); closeSheet(); render(); }); });
    return;
  }
  if (t.closest("#makeHub")) return act(async () => { S = await api("/api/m/make-hub", {}); render(); });
  if (t.closest("#hoCancel")) return act(async () => { S = await api("/api/m/make-hub", { cancel: true }); render(); });
  if (t.closest("#unlinkBtn")) {
    const body = sheet("Unlink this computer?", `<p class="muted">It stops sharing and forgets the Gateway. Your files stay where they are. You can link it again with a new code.</p>
      <div class="row-actions"><span class="grow"></span><button class="btn" id="ulNo">Cancel</button><button class="btn danger" id="ulYes">Unlink</button></div>`);
    body.querySelector("#ulNo").addEventListener("click", closeSheet);
    body.querySelector("#ulYes").addEventListener("click", () => act(async () => { S = await api("/api/m/unlink", {}); closeSheet(); render(); }));
    return;
  }
  if (t.closest("#stopBtn")) {
    return act(async () => {
      await api("/api/m/stop", {});
      clearTimeout(poll);
      $("#lBody").innerHTML = `<section class="card l-card"><h2>Stargate has stopped</h2><p class="muted">Start it again with start-windows.bat (on a Mac, start.command).</p></section>`;
    });
  }
});
document.addEventListener("change", async (e) => {
  const t = e.target.closest("[data-set]");
  if (!t) return;
  try {
    if (t.dataset.set === "away") S = await api("/api/m/away", { on: t.checked });
    else S = await api("/api/m/settings", { [t.dataset.set]: t.checked });
    render();
  } catch (err) { toast(err.message, true); refresh(); }
});
start();
