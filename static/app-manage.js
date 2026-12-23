/* Stargate's page script, continued (app-manage.js): Devices (roles, folder access), This PC, pinned folders, viewer extras, Trash, Activity log, more of Storage, external drives.
   The page script is split over several files that index.html loads in order: app.js first, then
   app-storage.js, app-sharing.js, app-manage.js, app-hub.js, app-timeline.js, and app-start.js, which
   starts the page once everything is defined. They share one global scope, like one file. */
"use strict";
/* ------------------------------------------------------------ devices: role, clipboard, name */

document.addEventListener("change", async (e) => {
  const r = e.target.closest("[data-dev-role]"), c = e.target.closest("[data-dev-clip]");
  if (!r && !c) return;
  try {
    if (r) { await postJSON("/api/devices/role", { id: r.dataset.devRole, role: r.value }); toast(r.value === "view" ? "Now View-only" : "Now a Full device", { type: "success" }); }
    else { await postJSON("/api/devices/clip", { id: c.dataset.devClip, on: c.checked }); toast(c.checked ? "Shared clipboard on for that device" : "Shared clipboard off for that device", { type: "success" }); }
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  renderDevices();
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-dev-rename]");
  if (!b) return;
  const name = await promptDialog("Rename device", b.dataset.name, "Rename");
  if (!name) return;
  try { await postJSON("/api/devices/rename", { id: b.dataset.devRename, name }); renderDevices(); } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
});

/* ------------------------------------------------------------ Folder access per device */

// Each device can have its own rules for any shared folder or sub-folder:
// Edit, View, or Hidden. Without a rule a folder follows the device's role
// (Full or View-only) and whether the folder itself is read only. A rule
// can only narrow that: "Edit" on a View-only device still means View.
// The hub enforces every rule, for the page, the network drive and links.
const ACC_LABEL = { write: "Edit", read: "View", none: "Hidden" };
function accessable(share) { return !!share && share !== "@pc" && !share.startsWith("@inbox") && !isDeposit(share); }
function accKey(share, rel) { rel = (rel || "").replace(/^\/+|\/+$/g, ""); return rel ? `${share}/${rel}` : share; }
function accBase(dev, folder) { return dev.role === "full" && !folder.readonly ? "write" : "read"; }
// The same walk the hub does: any Hidden on the way hides it, else the closest rule, never above the base.
function accLevel(dev, folder, rel) {
  const base = accBase(dev, folder), rules = dev.access || {}, parts = (rel || "").split("/").filter(Boolean);
  let found = null;
  for (let i = 0; i <= parts.length; i++) {
    const lv = rules[accKey(folder.share, parts.slice(0, i).join("/"))];
    if (lv === "none") return "none";
    if (lv) found = lv;
  }
  if (!found) return base;
  return ["none", "read", "write"].indexOf(found) < ["none", "read", "write"].indexOf(base) ? found : base;
}
function accSeg(dev, folder, rel) {
  const k = accKey(folder.share, rel), cur = (dev.access || {})[k] || "default", base = accBase(dev, folder);
  const opts = [["default", "Default"], ["write", "Edit"], ["read", "View"], ["none", "Hidden"]];
  const lock = dev.me && !rel;  // a device can't hide a whole folder from itself
  return `<div class="seg small acc-seg" role="radiogroup" aria-label="${esc(dev.name)}: ${esc(rel ? rel.split("/").pop() : folder.name)}">${opts.map(([v, l]) =>
    `<button type="button" role="radio" aria-checked="${cur === v}" class="${cur === v ? "on" : ""}" data-acc-set="${v}" data-dev="${esc(dev.id)}" data-share="${esc(folder.share)}" data-path="${esc(rel || "")}"
      ${(v === "write" && base !== "write") || (v === "none" && lock) ? " disabled" : ""}>${l}</button>`).join("")}</div>`;
}
function accNow(dev, folder, rel) {
  const lv = accLevel(dev, folder, rel);
  return `<span class="acc-now acc-${lv}">${lv === "none" ? ICONS.lock : lv === "read" ? ICONS.eye : ICONS.pencil}${ACC_LABEL[lv]}</span>`;
}
let accData = null;
async function loadAccess() { accData = await api("/api/access"); return accData; }
// One device: every folder, with its sub-folder rules listed under it.
async function openDeviceAccess(devId) {
  try { await loadAccess(); } catch (err) { return toast(err.message || "Couldn't load folder access", { type: "error" }); }
  const paint = () => {
    const dev = accData.devices.find((d) => d.id === devId);
    if (!dev) return closeSheet();
    const rules = dev.access || {};
    const rows = accData.folders.map((f) => {
      const subs = Object.keys(rules).filter((k) => k.startsWith(f.share + "/")).sort();
      return `<div class="acc-folder"><div class="acc-row"><span class="nm">${ICONS.folder}<span><b>${esc(f.name)}</b><small class="meta">on ${esc(f.device)}${f.readonly ? " · read only" : ""}</small></span></span>
          ${accNow(dev, f, "")}${accSeg(dev, f, "")}</div>
        ${subs.map((k) => { const rel = k.slice(f.share.length + 1); return `<div class="acc-row sub"><span class="nm">${ICONS.caret}<span>${esc(rel.replace(/\//g, " › "))}</span></span>
          ${accNow(dev, f, rel)}${accSeg(dev, f, rel)}<button type="button" class="btn xs ghost" data-acc-set="default" data-dev="${esc(dev.id)}" data-share="${esc(f.share)}" data-path="${esc(rel)}" aria-label="Remove this rule">${ICONS.x}</button></div>`; }).join("")}</div>`;
    }).join("");
    const body = openSheet(`Folder access · ${dev.name}`, `<p class="placard">ACCESS · ${esc(dev.role === "view" ? "VIEW-ONLY DEVICE" : "FULL DEVICE")}</p>
      <p class="hint">Choose what <b>${esc(dev.name)}</b> may do in each folder. <b>Default</b> follows its role (${dev.role === "view" ? "View-only, so View everywhere" : "Full, so Edit wherever the folder isn't read only"}). <b>Hidden</b> folders don't appear on it at all, not in searches, the network drive or ZIPs either.
      For a sub-folder, right-click it and choose <b>Who can see this…</b></p>
      <div class="acc-list">${rows || '<p class="empty">No shared folders yet.</p>'}</div>
      <p class="hint">Changes need your PIN and apply straight away, also to anything that device has open.</p>`);
    body.addEventListener("click", accClick(paint));
  };
  paint();
}
// One folder: every device.
async function openFolderAccess(share, rel) {
  try { await loadAccess(); } catch (err) { return toast(err.message || "Couldn't load folder access", { type: "error" }); }
  const folder = accData.folders.find((f) => f.share === share);
  if (!folder) return toast("Rules can be set on shared folders and their sub-folders.", { type: "error" });
  const paint = () => {
    const name = rel ? rel.split("/").pop() : folder.name;
    const body = openSheet(`Who can see “${name}”`, `<p class="placard">ACCESS · ${esc(folder.device.toUpperCase())} · ${esc((rel ? `${folder.name}/${rel}` : folder.name).toUpperCase())}</p>
      <p class="hint">A rule here also covers everything inside “${esc(name)}”, unless a folder further in has its own.</p>
      <div class="acc-list">${accData.devices.map((d) => `<div class="acc-row"><span class="nm">${d.role === "view" ? ICONS.eye : ICONS.phone}<span><b>${esc(d.name)}</b>${d.me ? " (this one)" : ""}<small class="meta">${d.role === "view" ? "View-only" : "Full"}</small></span></span>
        ${accNow(d, folder, rel)}${accSeg(d, folder, rel)}</div>`).join("")}</div>`);
    body.addEventListener("click", accClick(paint));
  };
  paint();
}
function accClick(paint) {
  return async (e) => {
    const b = e.target.closest("[data-acc-set]");
    if (!b || b.disabled) return;
    try {
      const r = await postJSON("/api/access", { dev: b.dataset.dev, share: b.dataset.share, path: b.dataset.path, level: b.dataset.accSet });
      const d = accData.devices.find((x) => x.id === b.dataset.dev);
      if (d) d.access = r.access || {};
      paint();
      if (d && d.me) refreshInfo();
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  };
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-dev-access]");
  if (b) openDeviceAccess(b.dataset.devAccess);
});

/* ------------------------------------------------------------ Share a folder from This PC */

async function shareFromPC(rel) {
  if (!rel) return;
  const name = await promptDialog("Share this folder", rel.split("/").pop() || "Folder", "Share",
    "It becomes a shared folder on the Gateway, so your paired devices can open it. Nothing is copied or moved.");
  if (!name) return;
  try {
    await postJSON("/api/local/shares", { op: "add", rel, as: name });
    await refreshInfo();
    toast(`“${name}” is now shared`, { type: "success", desc: "Set who can see it under Devices › Folder access, or right-click it.", action: { label: "Open", fn: () => go(name, "") } });
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
}

/* ------------------------------------------------------------ Pinned folders */

function pins() { return (state.info && state.info.pins) || []; }
function isPinned(share, rel) { return pins().some((p) => p.share === share && p.path === (rel || "")); }
async function togglePin(share, rel) {
  const on = !isPinned(share, rel);
  try {
    await postJSON("/api/pins", { op: on ? "add" : "remove", share, path: rel || "" });
    await refreshInfo();
    toast(on ? "Pinned to the sidebar" : "Unpinned", { type: "success" });
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
}
function pinLabel(p) { return p.path ? p.path.split("/").pop() : folderName(p.share); }

/* ------------------------------------------------------------ viewer: star, rotate, show in folder */

const ROTATABLE = /\.(jpe?g|jpe|png|webp|tiff?|bmp)$/i;
function viewerExtras(m, vk) {
  const fav = isFav(m);
  $("#vFav").hidden = isView() || vk === "file" && !m.id;
  $("#vFav").setAttribute("aria-pressed", String(fav));
  $("#vFav").classList.toggle("on", fav);
  $("#vFav").querySelector("span").textContent = fav ? "Favourite" : "Add to Favourites";
  const rot = vk === "image" && ROTATABLE.test(m.name) && writable(m.share);
  $("#vRotL").hidden = $("#vRotR").hidden = !rot;
  const pg = parseHash().page;
  $("#vFolder").hidden = !(state.vResults || pg === "search" || pg === "favourites" || pg === "album" || (state.share && m.share !== state.share));
}
async function rotateCurrent(dir) {
  const m = vCurrent();
  if (!m) return;
  $("#vRotL").disabled = $("#vRotR").disabled = true;
  try {
    const r = await postJSON("/api/rotate", { share: m.share, path: m.rel, dir });
    state.rot.set(m.id, Date.now());
    forget(m);
    showMedia(state.vIndex);
    const tile = document.querySelector(`#main [data-key="${CSS.escape(m.key)}"] img`);
    if (tile) tile.src = thumbUrl(m);
    toast(dir === "left" ? "Rotated left" : "Rotated right", { desc: r.lossless ? "Saved to the photo. Only its rotation flag changed: the picture itself is untouched." : "Saved to the photo, keeping its details." });
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  $("#vRotL").disabled = $("#vRotR").disabled = false;
}
// The item you came back to stays highlighted as the current one (and
// in the preview panel), instead of a ring that flashed and got cut off.
function scrollToEntry(e, mark, focus) {
  if (!e) return;
  const tl = parseHash().page === "timeline";
  const el = tl ? tlineReveal(e.key || "") : VW ? vwReveal(e.key || "") : document.querySelector(`#main [data-key="${CSS.escape(e.key || "")}"]`);
  if (!el) return;
  if (!tl) el.scrollIntoView({ block: "nearest" });
  if (mark && !state.selecting) {
    // Coming back from the viewer, focus goes to the item itself
    // (for the keyboard); otherwise nothing keeps focus on what was before.
    if (focus) el.focus({ preventScroll: true });
    else if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    state.cur = e.key;
    $("#main").querySelectorAll(".cur").forEach((x) => x.classList.remove("cur"));
    el.classList.add("cur");
    if (!tapOpens()) paintPeek();
  }
}
// Works the same for a file on the hub, a linked computer or Drive.
function showInFolder(e) {
  if (!e) return;
  if (e.online === false || e.offline) return toast(`${e.device || "That computer"} is offline`, { type: "info", desc: "Turn it on (or open the Stargate app on it) to open the folder." });
  const parent = (e.rel || "").split("/").slice(0, -1).join("/");
  state.reveal = { place: e.share + "|" + parent, name: e.name };
  if (!$("#viewer").hidden) closeViewer(true);
  if (!$("#cmdk").hidden) closeCmdk();
  history.replaceState({}, "", "#/");
  go(e.share, parent);
}

/* ------------------------------------------------------------ Trash */

async function renderTrash() {
  $("#main").innerHTML = skeleton("list");
  let r;
  try { r = await api("/api/trash"); }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't open the Trash", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (parseHash().page !== "trash") return;
  state.trash = r.items;
  const where = { trash: "", bin: "In the Recycle Bin: restore it from there", drive: "In Google Drive's trash", gone: "Removed" };
  const total = r.items.reduce((n, i) => n + (i.size || 0), 0);
  $("#main").innerHTML = `<div class="page-head"><div><h1>Trash</h1>${lede(`Deleted through Stargate, on every computer. Kept ${r.days} days, then moved to that computer's Recycle Bin.`)}</div>
    ${r.items.length ? `<button class="btn ghost danger" data-trash-empty>${ICONS.trash}Empty Trash</button>` : ""}</div>` +
    (r.items.length ? `<p class="hint num">${r.items.length} item${r.items.length === 1 ? "" : "s"} · ${fmtSize(total)}</p><div class="rows trash-rows">${r.items.map((i) => `<div class="row">
      <span class="nm">${i.dir ? ICONS.folder : ICONS.file} <b>${esc(i.name)}</b>
        <br><small class="meta">From ${esc([i.computer, i.share, ...(i.path ? i.path.split("/") : [])].join(" › "))} · deleted ${ago(i.at)}${i.by_name ? ` by ${esc(i.by_name)}` : ""} · ${fmtSize(i.size || 0)}</small>
        ${where[i.where] ? `<br><small class="meta">${ICONS.info}${esc(where[i.where])}</small>` : ""}
        ${i.online === false ? `<br><small class="meta">${ICONS.note}${esc(i.computer)} is offline</small>` : ""}</span>
      <span class="row-actions">${i.where === "trash" ? `<button class="btn small" data-trash-restore="${esc(i.id)}">${ICONS.undo}Restore</button><button class="btn small ghost danger" data-trash-purge="${esc(i.id)}">Delete permanently</button>` : `<button class="btn small ghost" data-trash-purge="${esc(i.id)}">Forget</button>`}</span></div>`).join("")}</div>`
      : emptyState(ICONS.trash, "The Trash is empty", "Things you delete through Stargate land here first, so you can put them back."));
}
document.addEventListener("click", async (e) => {
  const rs = e.target.closest("[data-trash-restore]"), pg = e.target.closest("[data-trash-purge]"), em = e.target.closest("[data-trash-empty]");
  if (!rs && !pg && !em) return;
  try {
    if (rs) {
      const id = rs.dataset.trashRestore;
      try { await postJSON("/api/trash/restore", { id }); }
      catch (err) {
        if (!(err.data && err.data.exists)) throw err;
        const it = state.trash.find((x) => x.id === id);
        const pick = await openDialog({ title: `“${it.name}” is already there`, text: "Something with that name is in that folder now. Keep both (the restored one gets a new name), replace the one there now (it goes to the Trash), or leave it here?", ok: "Keep both" });
        if (!pick) return;
        await postJSON("/api/trash/restore", { id, policy: "keep_both" });
      }
      toast("Restored", { type: "success" });
    } else if (pg) {
      const it = state.trash.find((x) => x.id === pg.dataset.trashPurge);
      if (it.where === "trash" && !await confirmDialog(`Delete “${it.name}” permanently?`, "It can't be brought back after this.", "Delete permanently", true)) return;
      await postJSON("/api/trash/purge", { id: it.id });
    } else {
      if (!await confirmDialog("Empty the Trash?", "Everything in it is deleted permanently, on every computer.", "Empty Trash", true)) return;
      await postJSON("/api/trash/empty", {});
    }
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  renderTrash();
});

/* ------------------------------------------------------------ activity log */

const ACT_WORDS = {
  "device.paired": "paired", "pairing.code": "made a pairing code", "device.removed": "removed a device", "device.role": "changed what a device may do",
  "device.renamed": "renamed a device", "settings.clipboard": "changed shared-clipboard access", deleted: "deleted", "trash.restored": "restored from the Trash",
  "trash.deleted": "deleted permanently", "trash.emptied": "emptied the Trash", "album.created": "made an album", "album.deleted": "deleted an album",
  "guest.created": "made a guest link", "guest.opened": "opened a guest link", "guest.saved": "saved a file", "guest.zip": "downloaded a ZIP", "guest.revoked": "stopped a guest link",
  "guest.dropped": "sent a file through a drop link", "guest.drop_done": "finished sending", "guest.drop_accepted": "accepted a visitor's files", "guest.drop_declined": "declined a visitor's files",
  "log.cleared": "cleared the activity log", "landing.released": "released a held file", "landing.deleted": "deleted a held file",
  "handover.approved": "approved a hub switch", "handover.declined": "declined a hub switch", "cloud.enable": "turned Google Drive on or off",
  "proton.enable": "turned Proton Drive sharing on or off", "proton.signin": "signed in to Proton", "proton.signout": "signed out of Proton", "proton.share": "asked for a Proton link", "proton.shared": "made a Proton link", "proton.removed": "removed a Proton link", "proton.expired": "moved an ended Proton link's copy to Proton's trash",
  "cloud.client": "saved the Google sign-in key", "cloud.signin": "started a Google sign-in", "cloud.signout": "signed out of Google", "cloud.folders": "chose Drive folders",
  "settings.certificates": "changed device certificates", "settings.keep_awake": "changed keep awake", "settings.versions": "changed older versions", "settings.places": "changed Places", "settings.ocr": "changed Text in photos", "settings.guard": "changed the pause for devices that change lots of files",
  "file.version_restored": "put an older version back", "guard.paused": "paused a device's network drive (lots of files changed)", "guard.resumed": "allowed a paused device again", "settings.limit": "set a folder limit", "settings.originals": "changed what happens to originals",
  "drive.password": "made a network-drive password", "link.code": "made a link code", "link.phone": "linked the phone's folders", "link.removed": "unlinked a computer",
  "offload.saved": "saved an offload rule", "offload.deleted": "deleted an offload rule", "offload.dry": "dry-ran an offload rule", "offload.approved": "approved an offload rule",
  "offload.started": "started an offload", "offload.finished": "finished an offload", "offload.paused": "paused an offload rule (too many failures)",
  "scrub.mismatch": "found a file changed without being saved", "scrub.dismissed": "marked an integrity problem as seen",
  "cache.cleared": "cleared what viewing left behind", "cache.cap": "changed the viewing cache limit",
  "remote.code": "made a link code for a remote computer", "remote.linked": "linked over the outbound channel (waiting for approval)",
  "remote.approved": "approved a remote computer", "remote.removed": "removed a remote computer's access", "remote.connect": "connected over the outbound channel",
  "remote.refused": "was refused on the channel (not over the overlay)", "remote.nocert": "tried the channel without a certificate", "remote.badcode": "tried a wrong remote link code",
  "remote.listening": "started the remote channel", "overlay.up": "overlay came back", "overlay.down": "overlay went down",
};
async function renderActivity(before) {
  if (!before) $("#main").innerHTML = skeleton("list");
  let r;
  try { r = await postJSON("/api/activity", before ? { before } : {}); }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't open the activity log", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (parseHash().page !== "activity") return;
  const row = (ev) => {
    const extra = Object.entries(ev).filter(([k]) => !["t", "who", "do", "on", "who_name"].includes(k)).map(([k, v]) => `${k} ${typeof v === "number" && k.includes("bytes") ? fmtSize(v) : typeof v === "number" && (k === "until") ? fmtStamp(v) : v}`).join(" · ");
    // One line per event on a wide screen: when, what, details.
    return `<div class="row act-row"><small class="meta act-t">${fmtStamp(ev.t)}</small><span class="nm"><b>${esc(ev.who_name || "Someone")}</b> ${esc(ACT_WORDS[ev.do] || ev.do)}${ev.on ? `: <span class="act-on">${esc(ev.on)}</span>` : ""}</span>
      <small class="meta act-x">${extra ? esc(extra) : ""}</small></div>`;
  };
  const list = r.events.map(row).join("");
  if (before) { $("#actRows").insertAdjacentHTML("beforeend", list); }
  else {
    $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("activity")}</h1>${lede(`What happened on this hub. Kept only on this PC (${fmtSize(r.size)}), never sent anywhere.`, "<p>Pairings, guest links, deletes and restores, releases, offloads, hub switches, Google and Proton sign-in, and settings. Opening it needs your PIN.</p>")}</div>
      <button class="btn ghost danger" data-act-clear>${ICONS.trash}Clear activity log</button></div>
      <div class="rows" id="actRows">${list || ""}</div>${r.events.length ? "" : emptyState(ICONS.clock, "Nothing logged yet")}`;
  }
  const more = $("#actMore"); if (more) more.remove();
  if (r.events.length >= 300) $("#main").insertAdjacentHTML("beforeend", `<p><button class="btn" id="actMore" data-before="${r.events[r.events.length - 1].t}">Older</button></p>`);
}
document.addEventListener("click", async (e) => {
  if (e.target.closest("#actMore")) return renderActivity(+e.target.closest("#actMore").dataset.before);
  if (!e.target.closest("[data-act-clear]")) return;
  if (!await confirmDialog("Clear the activity log?", "Everything in it is removed from this PC. The new log starts with a note that you cleared it.", "Clear log", true)) return;
  try { await postJSON("/api/activity/clear", {}); toast("Activity log cleared"); renderActivity(); } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
});

/* ------------------------------------------------------------ Storage additions */

// Daily free space for the last 90 days, drawn small under each disk.
function freeSpark(pts) {
  if (!pts || pts.length < 2) return pts && pts.length ? `<small class="muted st-spark-note">Free-space history starts today; a line appears from tomorrow.</small>` : "";
  const W = 240, H = 36, total = Math.max(...pts.map((p) => p[2] || 0), ...pts.map((p) => p[1]));
  const x = (i) => (i / (pts.length - 1)) * W, y = (v) => H - 2 - (v / (total || 1)) * (H - 4);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const first = pts[0], last = pts[pts.length - 1], diff = last[1] - first[1];
  return `<div class="st-spark" data-tip="Free space each day, ${esc(first[0])} to ${esc(last[0])}"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Free space over ${pts.length} days">
    <path class="area" d="${d}L${W},${H}L0,${H}Z"/><path class="line" d="${d}"/></svg>
    <small class="muted num">${pts.length} days: ${diff < 0 ? fmtSize(-diff) + " less free" : diff > 0 ? fmtSize(diff) + " more free" : "no change"} since ${fmtDate(Date.parse(first[0]) / 1000)}</small></div>`;
}
// What viewing leaves behind on each computer, kept apart from
// what you chose to save, each with its own action.
function smartStorage(d, row) {
  return row("Smart search", `What ${d.smart.photos.toLocaleString()} photos look like, and the model that reads them. Turn it off on This computer to remove both.`, d.smart.bytes, "");
}
function viewCacheCard(devs) {
  const rows = devs.filter((d) => d.cache && d.online);
  if (!rows.length) return "";
  const hub = rows.find((d) => d.me) || rows[0];
  const full = !isView();
  const row = (name, what, bytes, btn) => `<div class="st-row static st-work"><span class="nm">${name}<small class="muted">${what}</small></span>
    <span class="num st-size">${bytes == null ? "" : fmtSize(bytes)}</span><span class="st-lim">${btn || ""}</span></div>`;
  const clear = (dev, what, label) => full ? `<button class="btn small ghost" data-cache-clear="${esc(what)}" data-dev="${esc(dev)}">${label || "Clear"}</button>` : "";
  let h = `<section class="card st-dev" id="viewCache"><div class="st-head"><span class="off-badge">${ICONS.eye || ICONS.photo}</span><div class="st-title"><b>What viewing leaves behind</b>
    <small>Viewer copies go when the viewer closes, after ${hub.cache.idle_minutes} minutes unused, or on restart. Encrypted thumbnails stay${hub.cache.medium != null ? ", and so do medium images unless you turn them off" : ""}.</small></div></div>`;
  for (const d of rows) {
    const c = d.cache;
    h += `<h3 class="st-h">${esc(d.name)} <span class="muted num">${fmtSize(c.total)} of ${fmtSize(c.cap)} limit</span>
      ${d.me && full ? `<button class="btn small ghost" data-cache-cap="${Math.round(c.cap / 1048576)}">Change limit</button>` : ""}</h3><div class="st-table">`
      + row("Viewed copies", "What open viewers need right now", c.view, clear(d.dev, "view"))
      + row("Thumbnails", "Small pictures for the grid, encrypted; made again if cleared", c.thumbs, clear(d.dev, "thumbs"))
      + (c.total ? row("Everything above", "Clear cache now", null, clear(d.dev, "all", "Clear all")) : "")
      // Kept on purpose, outside the limit, cleared on its own
      + (c.medium != null ? row("Medium images", "Screen-size copies of photos, encrypted, so they open at once. Not counted in the limit; made again if cleared.", c.medium,
        c.medium ? clear(d.dev, "medium") : "") : "")
      + (d.me && d.smart ? smartStorage(d, row) : "")
      + (d.me && d.ocr ? row("Text in photos and scans", "The models that read words in photos. The words themselves are in the search index. Turn it off on This computer to remove both.", d.ocr.bytes, "") : "")
      + `</div>`;
  }
  h += `<h3 class="st-h">Saved files</h3><div class="st-table">`
    + (hub.saved != null ? row("Waiting in Inboxes on " + esc(hub.name), "Files sent to a device, kept until it collects them. Clearing the cache never touches them.", hub.saved,
      `<button class="btn small ghost" data-cache-inbox>Open my Inbox</button>`) : "")
    + row("Saved on this device", "Files you Save or Download go where you chose (usually Downloads) and stay there. Stargate keeps no list of them.", null, "")
    + row("This browser", "Keeps only thumbnails, for an hour. Never previews or files.", null,
      `<button class="btn small ghost" data-cache-clear="browser" data-dev="browser">Clear</button>`)
    + `</div></section>`;
  return h;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-cache-clear]");
  if (b) {
    b.disabled = true;
    try {
      const r = b.dataset.dev === "browser" ? await postJSON("/api/cache/browser", {})
        : await postJSON("/api/cache/clear", { device: b.dataset.dev, what: b.dataset.cacheClear });
      toast(b.dataset.dev === "browser" ? "Cleared what this browser kept from Stargate." : `Removed ${fmtSize(r.removed || 0)}.`);
      renderStorage();
    } catch (err) { b.disabled = false; if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  const c = e.target.closest("[data-cache-cap]");
  if (c) {
    const v = await promptDialog("Limit for what viewing leaves behind (MB)", c.dataset.cacheCap, "Save", "Past this, the least recently used items go first. Thumbnails count toward it.");
    if (v == null || v === "") return;
    try { const r = await postJSON("/api/cache/cap", { device: "hub", cap_mb: v }); toast(`Limit set to ${r.cap_mb} MB.`); renderStorage(); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  if (e.target.closest("[data-cache-inbox]")) go("@inbox", "");
});
function workingCard(w) {
  if (!w || !w.length) return "";
  const total = w.reduce((n, x) => n + x.bytes, 0);
  return `<section class="card st-dev"><div class="st-head"><span class="off-badge">${ICONS.hub}</span><div class="st-title"><b>Stargate's own folders on ${esc(state.info.name)}</b>
    <small class="num">${fmtSize(total)} in all</small></div></div><div class="st-table">${w.map((x) => `<div class="st-row static st-work"><span class="nm">${esc(x.name)}<small class="muted">${esc(x.what)}</small></span>
    <span class="st-bar">${meter(total ? x.bytes / total : 0, "soft")}</span><span class="num st-size">${fmtSize(x.bytes)}</span></div>`).join("")}</div></section>`;
}
function scrubCard(s) {
  if (!s) return "";
  const comps = Object.entries(s.computers || {});
  const probs = s.problems || [];
  const last = comps.map(([, c]) => `${esc(c.name)}: ${c.running ? `checking now (${(c.checked || 0).toLocaleString()} so far)` : c.finished ? `last full check ${ago(c.finished)}` : "not checked yet"}`).join(" · ");
  return `<section class="card st-dev${probs.length ? " scrub-bad" : ""}"><div class="st-head"><span class="off-badge">${ICONS.pulse}</span><div class="st-title"><b>Integrity check</b>
    <small>Weekly, when idle, each computer re-reads files and compares their SHA-256 fingerprints. It only reports.</small></div></div>
    ${probs.length ? `<p class="st-note bad">${ICONS.bad}<span><b>${probs.length} file${probs.length === 1 ? "" : "s"} changed without being saved.</b> Same size and same date as when last checked, but different contents. That is what disk damage (bit rot) or tampering looks like; an edit would have changed the date. Open each one, and if it's damaged, restore it from a backup.</span></p>
      <div class="rows">${probs.map((p) => `<div class="row"><span class="nm"><b>${esc(p.path.split("/").pop())}</b>
        <br><small class="meta">${esc([p.device, p.share, ...p.path.split("/").slice(0, -1)].join(" › "))} · ${fmtSize(p.size || 0)}</small>
        <br><small class="meta mono">expected ${esc(p.expected.slice(0, 16))}… · found ${esc(p.actual.slice(0, 16))}…</small>
        <br><small class="meta">Last known good ${p.last_good ? fmtDate(p.last_good) : "unknown"} · noticed ${ago(p.found)}</small></span>
        ${isView() ? "" : `<button class="btn small ghost" data-scrub-ok="${esc(p.key)}">Mark as seen</button>`}</div>`).join("")}</div>`
      : `<p class="muted st-note">${ICONS.ok}<span>No problems found.${last ? " " + last + "." : ""}</span></p>`}</section>`;
}
function offloadReportsCard(reps) {
  if (!reps || !reps.length) return "";
  const st = (r) => r.dry ? `<span class="badge secondary">Dry run</span>` : r.status === "running" || !r.final ? `<span class="badge secondary">Running</span>`
    : r.failed ? `<span class="badge danger">${r.failed} failed</span>` : `<span class="badge ok">Done</span>`;
  return `<section class="card st-dev"><div class="st-head"><span class="off-badge">${ICONS.moveTo}</span><div class="st-title"><b>Offload runs</b><small>Every run leaves a report. A rule pauses itself if more than 10% of its files fail.</small></div></div>
    <div class="rows">${reps.slice(0, 20).map((r) => `<div class="row"><span class="nm"><b>${esc(r.rule_name || "Offload")}</b> ${st(r)}
      <br><small class="meta">${fmtStamp(r.t)} · ${r.dry ? `would move ${r.files.toLocaleString()} file${r.files === 1 ? "" : "s"} (${fmtSize(r.bytes || 0)})`
        : r.final ? `${(r.moved || 0).toLocaleString()} moved · ${(r.skipped || 0).toLocaleString()} skipped${r.held ? ` · ${r.held} held for the virus check` : ""} · ${(r.failed || 0).toLocaleString()} failed${r.freed ? ` · ${fmtSize(r.freed)} freed` : ""}` : `${r.files.toLocaleString()} files, ${fmtSize(r.bytes || 0)}`}${r.note ? " · " + esc(r.note) : ""}</small>
      ${r.paused_rule ? `<br><small class="meta bad">${ICONS.bad}The rule paused itself after this run.</small>` : ""}
      ${(r.errors || []).length ? `<details><summary class="meta">What went wrong</summary><ul class="meta">${r.errors.slice(0, 20).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` : ""}</span>
      ${r.list ? `<button class="btn small ghost" data-off-report="${esc(r.id)}">See the list</button>` : ""}</div>`).join("")}</div></section>`;
}
function showOffloadList(rep) {
  openSheet(`${rep.rule_name}: what it would move`, `<p class="hint num">${rep.files.toLocaleString()} file${rep.files === 1 ? "" : "s"}, ${fmtSize(rep.bytes)}, from ${esc(rep.from || "")} to ${esc(rep.to || "")}. Nothing was moved.${rep.files > rep.list.length ? ` The first ${rep.list.length} are listed.` : ""}</p>
    <div class="rows">${rep.list.map(([p, sz]) => `<div class="row"><span class="nm">${esc(p)}</span><span class="num muted">${fmtSize(sz)}</span></div>`).join("")}</div>`);
}
document.addEventListener("click", async (e) => {
  const ok = e.target.closest("[data-scrub-ok]");
  if (ok) {
    try { await postJSON("/api/scrub/dismiss", { key: ok.dataset.scrubOk }); state.info = await api("/api/shares").catch(() => state.info); renderSide(); renderStorage(); } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  const see = e.target.closest("[data-off-dry-see]");
  if (see) { const r = state.offload.rules.find((x) => x.id === see.dataset.offDrySee); if (r && r.dry_report) showOffloadList(r.dry_report); return; }
  const rep = e.target.closest("[data-off-report]");
  if (rep) { const r = (state.storage.offload_reports || []).find((x) => x.id === rep.dataset.offReport); if (r) showOffloadList(r); return; }
  const ack = e.target.closest("[data-off-ack]");
  if (ack) {
    try { state.offload = await postJSON("/api/offload/ack", { id: ack.dataset.offAck }); toast("Rule approved", { type: "success", desc: "It can now run on its schedule. Every run leaves a report on this page." }); renderStorage(); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  }
});

/* ------------------------------------------------------------ What the app itself uses */

// Measured, not estimated: the Stargate app on each computer reads its own
// memory and processor use every 10 seconds and keeps the last hour.
const QUEUE_WORDS = { thumbs: "thumbnails", sizes: "folder sizes", scrub: "integrity check" };
function resourceBlock(dev) {
  const r = dev.resources;
  if (!r || !r.now) return dev.online && !dev.me && dev.reachable ? `<p class="muted st-note">${ICONS.info}The Stargate app on ${esc(dev.name)} is older than 15, so it doesn't report what it uses.</p>` : "";
  const mb = (b) => b == null ? "–" : `${Math.round(b / 1048576)} MB`;
  const pct = (x) => x == null ? "–" : `${x < 1 ? x.toFixed(1) : Math.round(x)}%`;
  const cell = (label, s, note) => s ? `<div class="res-cell"><small class="muted">${label}</small><b class="num">${mb(s.rss_median)}</b><span class="num">${pct(s.cpu_avg)} CPU avg · ${pct(s.cpu_peak)} peak</span><small class="muted">${note(s)}</small></div>`
    : `<div class="res-cell"><small class="muted">${label}</small><span class="muted">Not seen in the last hour</span></div>`;
  const mins = Math.round(r.samples * r.every / 60);
  return `<h3 class="st-h">What the Stargate app uses here <span class="muted num">measured over the last ${mins < 60 ? mins + " min" : "hour"}</span></h3>
    <div class="res-grid"><div class="res-cell"><small class="muted">Right now</small><b class="num">${mb(r.now.rss)}</b><span class="num">${pct(r.now.cpu)} CPU</span><small class="muted">${r.now.busy ? "Working" : "Idle"} · ${r.threads} threads</small></div>
      ${cell("When idle", r.idle, (s) => `${s.samples} readings`)}${cell("While working", r.busy, (s) => `peak ${mb(s.rss_peak)} · ${s.samples} readings`)}</div>
    ${r.queue ? `<p class="muted st-note res-queue">${ICONS.clock}<span><b>Background queue:</b> <span class="num">${r.queue.waiting.toLocaleString()}</span> waiting${r.queue.waiting ? ` (${Object.entries(r.queue.by_kind).map(([k, n]) => `${n.toLocaleString()} ${QUEUE_WORDS[k] || k}`).join(", ")})` : ""} · <span class="num">${r.queue.running}</span> running on ${r.queue.workers} worker${r.queue.workers === 1 ? "" : "s"}${r.queue.interactive ? " · paused while you're waiting on something" : ""}. Thumbnails, folder sizes, the integrity check and video conversions wait here at low priority.</span></p>` : ""}
    <p class="muted st-note">${ICONS.info}Memory is the app's resident memory; CPU is the share of one processor core (100% = one core fully busy). Working means a transfer, a virus check or indexing was running, or the app had just started (its first minute).</p>`;
}

/* ------------------------------------------------------------ Toasts for drives and pipelines */

// Drives plugged in or out, and pipelines starting, finishing or needing a
// look, arrive with the regular status poll. Each shows once per device.
const EVT_SINCE = Date.now() / 1000 - 5;
function eventToasts(events) {
  let last = +(localGet("evt") || 0) || EVT_SINCE;  // first visit: only news since the page opened
  for (const e of events) {
    if (e.t <= last) continue;
    last = Math.max(last, e.t);
    if (e.type === "drive") {
      if (e.kind === "new" && !isView()) toast(`New drive: ${e.name || "unnamed"}`, { type: "info", desc: `Plugged into ${e.dev_name || "a computer"}. It isn't shared until you approve it.`, action: { label: "Review", fn: () => { location.hash = "#/drives"; } } });
      else if (e.kind === "connected") toast(`${e.name} connected to ${e.dev_name || "a computer"}`, { type: "success", desc: "It's in the sidebar under that computer." });
      else if (e.kind === "disconnected") toast(`${e.name} was unplugged`, { type: "info" });
    } else if (e.type === "pipeline") {
      const kinds = { started: ["Pipeline started", "info"], finished: ["Pipeline finished", "success"], review: ["Pipeline needs a look", "info"],
        paused: ["Pipeline paused itself", "error"], failed: ["Pipeline couldn't run", "error"], ejected: ["Drive ejected", "success"], eject_failed: ["Couldn't eject the drive", "error"] };
      const [title, type] = kinds[e.kind] || ["Pipeline", "info"];
      if (e.kind === "finished") notifyWork("pipeline");
      else if (e.kind === "paused" || e.kind === "failed" || e.kind === "review") notifyWork("pipeline_problem");
      toast(`${title}: ${e.name}`, { type, desc: e.text, action: { label: "Open", fn: () => { location.hash = "#/pipelines"; } } });
    }
  }
  localSet("evt", String(last));
}

/* ------------------------------------------------------------ External drives */

async function renderDrives() {
  $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("drives")}</h1><p>Looking for drives…</p></div></div>` + skeleton("list");
  let d;
  try { d = await api("/api/drives"); } catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't list drives", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (parseHash().page !== "drives") return;
  state.drives = d;
  const row = (x) => {
    const where = x.connected ? `Plugged into ${esc(x.dev_name || "")}` : `Not plugged in${x.last_seen ? ` · last seen ${ago(x.last_seen)}${x.last_dev_name ? ` on ${esc(x.last_dev_name)}` : ""}` : ""}`;
    const used = x.total && x.free != null ? 1 - x.free / x.total : 0;
    const status = x.ignored ? `<span class="badge secondary">Ignored</span>` : !x.approved ? `<span class="badge warn">${ICONS.note}Not shared</span>`
      : `<span class="badge${x.readonly ? " secondary" : ""}">${x.readonly ? ICONS.lock + "Read only" : ICONS.pencil + "Read-write"}</span>`;
    return `<section class="card drv${x.connected ? "" : " off"}"><div class="st-head"><span class="off-badge">${ICONS.usb}</span>
      <div class="st-title"><b>${esc(x.name)}</b><small>${where}${x.label && x.label !== x.name ? ` · label “${esc(x.label)}”` : ""}${x.fs ? ` · ${esc(({ vfat: "FAT32", msdos: "FAT32", fat32: "FAT32", exfat: "exFAT", ntfs: "NTFS", apfs: "APFS", hfs: "Mac OS Extended" })[x.fs.toLowerCase()] || x.fs.toUpperCase())}` : ""}</small></div>${status}</div>
      ${x.connected && x.total ? `${cargoRing(used)}<div class="st-disk-nums num"><span><b>${fmtSize(x.free)}</b> free</span><span class="muted">of ${fmtSize(x.total)}</span></div>` : ""}
      ${x.fs_note ? `<p class="muted st-note">${ICONS.info}${esc(x.fs_note)}. Stargate checks before copying and tells you rather than failing halfway.</p>` : ""}
      ${x.busy ? `<p class="muted st-note">${ICONS.xfer}${x.busy} transfer${x.busy === 1 ? "" : "s"} using this drive.</p>` : ""}
      <div class="row-actions">
        ${!x.approved && !x.ignored ? `<button class="btn primary small" data-drv-approve="${esc(x.id)}">${ICONS.ok}Share it…</button><button class="btn small ghost" data-drv-ignore="${esc(x.id)}">Ignore this drive</button>` : ""}
        ${x.approved ? `<button class="btn small" data-drv-edit="${esc(x.id)}">${ICONS.pencil}Settings</button>` : ""}
        ${x.ignored ? `<button class="btn small" data-drv-unignore="${esc(x.id)}">Stop ignoring</button>` : ""}
        ${x.share ? `<button class="btn small" data-drv-open="${esc(x.share)}">${ICONS.open}Open</button>` : ""}
        <span class="grow"></span>
        ${x.connected ? `<button class="btn small" data-drv-eject="${esc(x.id)}">${ICONS.eject}Safely remove</button>` : `<button class="btn small ghost danger" data-drv-forget="${esc(x.id)}">${ICONS.trash}Forget</button>`}
      </div></section>`;
  };
  $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("drives")}</h1>${lede("SSDs, USB sticks and SD cards on any of your computers. New drives aren't shared until you say so.", "<p>A drive is known by its serial number, so it stays the same drive whichever letter or port it gets.</p>")}</div>
    <button class="btn" data-act="retry">${ICONS.refresh}Look again</button></div>
    ${d.drives.length ? d.drives.map(row).join("") : emptyState(ICONS.usb, "No drives yet", "Plug an SSD, USB stick or SD card into this hub or a linked computer (with the Stargate app running). It shows up here within a few seconds.")}
    <p class="muted st-note">${ICONS.shield}Files copied off a drive onto a computer go through the landing zone's virus check, like any transfer to a computer. Copies onto a drive are checked by SHA-256 when they arrive.</p>`;
  sizeMeters($("#main"));
}
function editDrive(x, approving) {
  const body = openSheet(approving ? `Share ${x.name}?` : `${x.name} settings`, `<form class="off-form" id="drvForm">
    <label class="field"><span>Name</span><input name="name" value="${esc(x.name)}" maxlength="60"><small class="muted">How it shows in the sidebar and in pipelines.</small></label>
    <fieldset class="field"><span>Access</span>
      <label class="chk"><input type="radio" name="mode" value="ro"${x.readonly ? " checked" : ""}>Read only: browse and copy files off it</label>
      <label class="chk"><input type="radio" name="mode" value="rw"${x.readonly ? "" : " checked"}>Read-write: also copy files onto it, rename and delete</label></fieldset>
    ${approving ? `<p class="muted st-note">${ICONS.info}Anyone paired with full access will see it while it's plugged in. Approving asks for your PIN.</p>` : ""}
    <div class="row-actions">${approving ? "" : `<button type="button" class="btn ghost danger" id="drvUnshare">Stop sharing</button>`}<span class="grow"></span>
      <button type="button" class="btn" id="drvCancel">Cancel</button><button class="btn primary">${approving ? "Share it" : "Save"}</button></div></form>`);
  const f = body.querySelector("#drvForm");
  body.querySelector("#drvCancel").addEventListener("click", closeSheet);
  const un = body.querySelector("#drvUnshare");
  if (un) un.addEventListener("click", async () => {
    try { await postJSON("/api/drives/save", { id: x.id, approved: false }); closeSheet(); toast(`${x.name} is no longer shared`, { type: "success" }); await refreshInfo(); renderDrives(); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await postJSON("/api/drives/save", { id: x.id, approved: true, name: f.name.value.trim(), readonly: f.mode.value === "ro" });
      closeSheet();
      toast(approving ? `${f.name.value.trim()} is shared` : "Saved", { type: "success", desc: x.connected ? "It's in the sidebar now (a few seconds for a linked computer)." : "It will show up when it's plugged in." });
      await refreshInfo(); renderDrives();
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
document.addEventListener("click", async (e) => {
  const find = (attr) => { const b = e.target.closest(`[${attr}]`); return b ? [b, state.drives.drives.find((x) => x.id === b.getAttribute(attr))] : [null, null]; };
  let [b, x] = find("data-drv-approve");
  if (b) return editDrive(x, true);
  [b, x] = find("data-drv-edit");
  if (b) return editDrive(x, false);
  const op = e.target.closest("[data-drv-open]");
  if (op) return go(op.dataset.drvOpen);
  for (const [attr, body, msg] of [["data-drv-ignore", (x) => ({ id: x.id, ignored: true }), "Ignored. It won't be mentioned again."],
    ["data-drv-unignore", (x) => ({ id: x.id, ignored: false }), "No longer ignored"]]) {
    [b, x] = find(attr);
    if (b) { try { await postJSON("/api/drives/save", body(x)); toast(msg, { type: "success" }); renderDrives(); } catch (err) { if (err.message) toast(err.message, { type: "error" }); } return; }
  }
  [b, x] = find("data-drv-forget");
  if (b) {
    if (!await confirmDialog(`Forget ${x.name}?`, "Its name and settings are removed. Pipelines that use it will wait for a drive that never comes. Files on the drive aren't touched.", "Forget", true)) return;
    try { await postJSON("/api/drives/forget", { id: x.id }); renderDrives(); } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  [b, x] = find("data-drv-eject");
  if (b) {
    b.disabled = true;
    try {
      let r = await postJSON("/api/drives/eject", { id: x.id });
      if (!r.ok && r.busy) {
        if (!await confirmDialog(`Pause transfers and remove ${x.name}?`, r.message + " Paused transfers carry on when you press Resume in Transfers.", "Pause and remove")) { b.disabled = false; return; }
        r = await postJSON("/api/drives/eject", { id: x.id, pause: true });
      }
      toast(r.ok ? `Safe to unplug ${x.name}` : `Couldn't remove ${x.name}`, { type: r.ok ? "success" : "error", desc: r.ok ? "" : r.message });
      await refreshInfo(); renderDrives();
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); b.disabled = false; }
  }
});
