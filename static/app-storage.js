/* Stargate's page script, continued (app-storage.js): Storage, Health, the network drive.
   The page script is split over several files that index.html loads in order: app.js first, then
   app-storage.js, app-sharing.js, app-manage.js, app-hub.js, app-timeline.js, and app-start.js, which
   starts the page once everything is defined. They share one global scope, like one file. */
"use strict";
/* ------------------------------------------------------------ storage */

// Storage: how full each drive is, what's using the space (by folder and by
// kind of file, from the hub's index) and folder size limits. Every copy,
// move and upload is checked against free space and limits on the computer
// it's going to, so a drive or a limited folder can't overfill.
const SPACE_GROUPS = [
  ["photos", "Photos", ["photo"]], ["videos", "Videos", ["video"]], ["audio", "Audio", ["audio"]],
  ["docs", "Documents", ["doc", "pdf", "sheet", "slides"]], ["archives", "Archives", ["archive"]],
  ["code", "Code and text", ["code"]], ["other", "Other", ["other"]],
];
function parseSize(t) {
  const m = /^\s*([\d.,]+)\s*(b|kb|mb|gb|tb)?\s*$/i.exec(String(t || ""));
  if (!m) return NaN;
  const n = parseFloat(m[1].replace(",", "."));
  return Math.round(n * 1024 ** ({ b: 0, kb: 1, mb: 2, gb: 3, tb: 4 }[(m[2] || "gb").toLowerCase()]));
}
// Design language: progress and amounts are rings and arcs, never bars.
// Drawn with SVG attributes (the page's CSP allows no inline styles).
function arc(frac, size = 20, cls = "", label = "", width) {
  const f = Math.max(0, Math.min(1, frac || 0)), sw = width || Math.max(2.4, size / 9), r = (size - sw) / 2, c = 2 * Math.PI * r;
  return `<span class="arc ${cls}${size >= 40 ? " lg" : ""}" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(f * 100)}" data-size="${size}">` +
    `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" aria-hidden="true"><circle class="r-track" cx="${size / 2}" cy="${size / 2}" r="${r.toFixed(2)}" stroke-width="${sw}"/>` +
    `<circle class="r-fill" cx="${size / 2}" cy="${size / 2}" r="${r.toFixed(2)}" stroke-width="${sw}" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${(c * (1 - f)).toFixed(2)}"${f <= 0 ? ' stroke-opacity="0"' : ""}/></svg>` +
    (label ? `<b>${label}</b>` : "") + `</span>`;
}
// The cargo ring: a disk as ten arc sections, like the Starmap's station ring.
// A lit section is a tenth of the disk; the last ones turn amber, then red, near full.
function cargoRing(frac, size = 56, label) {
  const f = Math.max(0, Math.min(1, frac || 0)), lit = Math.min(10, Math.ceil(f * 10 - 0.05)), sw = size / 8, r = (size - sw) / 2, c = 2 * Math.PI * r;
  const gap = c * 0.018, segLen = c / 10 - gap;
  let segs = "";
  for (let i = 0; i < 10; i++) {
    const on = i < lit, k = !on ? "seg-off" : f >= 1 && i >= 8 ? "seg-bad" : f >= 0.9 && i >= 8 ? "seg-warn" : "seg-on";
    segs += `<circle class="${k}" cx="${size / 2}" cy="${size / 2}" r="${r.toFixed(2)}" fill="none" stroke-width="${sw}" stroke-dasharray="${segLen.toFixed(2)} ${(c - segLen).toFixed(2)}" stroke-dashoffset="${(-i * c / 10 - gap / 2).toFixed(2)}"/>`;
  }
  return `<span class="arc cargo lg" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(f * 100)}" aria-label="${Math.round(f * 100)}% full">` +
    `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" aria-hidden="true">${segs}</svg><b>${label === undefined ? Math.round(f * 100) + "%" : label}</b></span>`;
}
function meter(frac, cls = "") { return arc(frac, 20, cls === "soft" ? "soft" : cls); }
// Widths are set from script (the CSP allows no inline styles).
function sizeMeters(root) { root.querySelectorAll("[data-w]").forEach((el) => { el.style.width = el.dataset.w + "%"; }); }
function limitState(pct) { return pct >= 1 ? "bad" : pct >= (state.storage && state.storage.warn_at || 0.9) ? "warn" : ""; }
function limitBadge(lim) {
  const st = limitState(lim.pct);
  return `<span class="badge ${st === "bad" ? "danger" : st === "warn" ? "warn" : "secondary"} num">${st ? ICONS.note : ""}${fmtSize(lim.used)} of ${fmtSize(lim.bytes)}</span>`;
}
async function renderStorage(fresh) {
  const sf = (history.state || {}).sf;
  if (sf) return renderStorageFolder(sf);
  if (!fresh) $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("storage")}</h1><p>Checking every drive…</p></div></div>` + skeleton("list");
  let d;
  try {
    const [st, off] = await Promise.all([fresh || api("/api/storage"), api("/api/offload").catch(() => null)]);
    d = st; state.offload = off;
  }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't read storage", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (parseHash().page !== "storage" || (history.state || {}).sf) return;
  state.storage = d;
  state.shown = new Map();
  let html = `<div class="page-head"><div><h1>${TH("storage")}</h1>${lede("How full each drive is and what's using it.", "<p>You can also set size limits for folders here. Copies, moves and uploads that won't fit are refused before they start.</p>")}</div>
    <button class="btn" data-st-refresh>${ICONS.refresh}Measure again</button></div>`;
  // Computers in the wide column; checks, rules and reports beside them.
  html += `<div class="cols wide-side st-cols"><div class="st-main">`;
  for (const dev of d.devices) html += storageDevice(dev, d);
  html += `</div><aside class="col-side">`;
  html += `<section class="card st-side copies-card" id="copiesCard"><div class="st-head"><span class="off-badge">${ICONS.dup}</span><div class="st-title"><b>Only one copy</b><small>Checking which folders have a copy elsewhere…</small></div></div></section>`;
  html += scrubCard(d.scrub);
  html += offloadCard(state.offload);
  html += viewCacheCard(d.devices);
  html += workingCard(d.working);
  html += offloadReportsCard(d.offload_reports);
  html += `</aside></div>`;
  $("#main").innerHTML = html;
  sizeMeters($("#main"));
  loadCopies();
}
// Which folders have files with no copy on another computer or another
// disk: those are the ones a broken disk would take with it.
async function loadCopies() {
  let r;
  try { r = await api("/api/storage/copies"); } catch { return; }
  const box = $("#copiesCard");
  if (!box || parseHash().page !== "storage") return;
  const list = (r.folders || []).filter((f) => f.bytes > 0);
  const alone = list.filter((f) => f.single_bytes > 0);
  const total = alone.reduce((n, f) => n + f.single_bytes, 0);
  let h = `<div class="st-head"><span class="off-badge">${ICONS.dup}</span><div class="st-title"><b>Only one copy</b>
    <small>${alone.length ? `${fmtSize(total)} in ${alone.length} folder${alone.length === 1 ? "" : "s"} is on one disk only` : list.length ? "Every folder has a copy on another computer or disk" : "Nothing indexed yet"}</small></div></div>`;
  if (alone.length) {
    h += `<div class="copies-rows">` + alone.slice(0, 6).map((f) => `<div class="copies-row"><div class="copies-top"><b>${esc(f.name)}</b><span class="muted">${esc(f.device)}</span><span class="grow"></span>
      <span class="num">${fmtSize(f.single_bytes)}</span></div>${meter(f.single_bytes / Math.max(1, f.bytes), f.single_bytes / f.bytes > 0.5 ? "warn" : "soft")}
      <div class="copies-bot"><small class="muted num">${Math.round(f.single_bytes / f.bytes * 100)}% of ${fmtSize(f.bytes)} only here${f.checking_bytes ? ` · ${fmtSize(f.checking_bytes)} still checking` : ""}</small>
      ${isView() ? "" : `<button class="btn xs ghost" data-copies-backup="${esc(f.share)}" data-name="${esc(f.name)}">${ICONS.flow}Back up…</button>`}</div></div>`).join("") + `</div>`;
  }
  const notes = [];
  if (r.checking) notes.push("Some files are still being compared: look again in a little while.");
  if ((r.offline || []).length) notes.push(`Not counted: ${r.offline.map(esc).join(", ")} (switched off since the hub started).`);
  notes.push("A copy counts when the same file (by fingerprint) is on another computer or another disk. Google Drive isn't counted.");
  h += `<p class="muted st-note">${ICONS.info}<span>${notes.join(" ")}</span></p>`;
  box.innerHTML = h;
  sizeMeters(box);
  box.onclick = (e) => {
    const b = e.target.closest("[data-copies-backup]");
    if (!b) return;
    state.plPrefill = { name: `Back up ${b.dataset.name}`, trigger: { type: "drive" }, sources: [{ share: b.dataset.copiesBackup, path: "" }], only_new: true, layout: "keep" };
    location.hash = "#/pipelines";
  };
}
function storageDevice(dev, d) {
  const dv = devices().find((x) => x.id === dev.dev) || { id: dev.dev, name: dev.name, hue: 0, kind: dev.me ? "hub" : "link" };
  const total = dev.shares.reduce((n, s) => n + (s.size || 0), 0);
  let h = `<section class="st-dev card"><div class="st-head">${chip(dv)}<div class="st-title"><b>${esc(dev.name)}</b>
    <small>${dev.online ? (dev.me ? "This hub" : dv.kind === "cloud" ? "Google Drive" : "Online") : "Offline"}${dev.indexed ? ` · sizes as of ${ago(dev.indexed)}` : ""}</small></div>
    ${dev.online ? "" : `<span class="badge secondary">Offline</span>`}</div>`;
  // drives
  if (dev.disks.length) {
    h += `<div class="st-disks">` + dev.disks.map((k) => {
      const used = k.total ? k.used / k.total : 0;
      const low = k.free < (dev.min_free || 0) * 1.5 ? "bad" : k.free / k.total < 0.1 ? "warn" : "";
      return `<div class="st-disk"><div class="st-disk-top">${ICONS.storage}<b>${esc(k.label)}</b><span class="muted">${k.shares.map(esc).join(", ")}</span><span class="grow"></span>
        ${low ? `<span class="badge ${low === "bad" ? "danger" : "warn"}">${ICONS.note}${low === "bad" ? "Nearly full" : "Getting full"}</span>` : ""}</div>
        ${cargoRing(used)}<div class="st-disk-nums num"><span><b>${fmtSize(k.free)}</b> free</span><span class="muted">${fmtSize(k.used)} used of ${fmtSize(k.total)}</span></div>
        ${freeSpark((dev.history || {})[k.id])}</div>`;
    }).join("") + `</div>`;
  } else if (!dev.online) {
    h += `<p class="muted st-note">${ICONS.info}Free space shows when it's on with the Stargate app open. Folder sizes below are from the last time it was seen.</p>`;
  }
  // space by kind of file
  const groups = SPACE_GROUPS.map(([id, label, kinds]) => {
    const size = kinds.reduce((n, k) => n + ((dev.kinds[k] || {}).size || 0), 0);
    const files = kinds.reduce((n, k) => n + ((dev.kinds[k] || {}).files || 0), 0);
    return { id, label, size, files };
  });
  if (total > 0) {
    h += `<h3 class="st-h">What's using the space <span class="muted num">${fmtSize(total)} in shared folders</span></h3>
      <div class="segbar" role="img" aria-label="Space by kind of file">${groups.filter((g) => g.size > 0).map((g) =>
        `<i class="seg-${g.id}" data-w="${(g.size / total * 100).toFixed(2)}" data-tip="${esc(g.label)}: ${fmtSize(g.size)} (${Math.round(g.size / total * 100)}%)"></i>`).join("")}</div>
      <ul class="st-legend">${groups.filter((g) => g.size > 0).map((g) => `<li><span class="sw seg-${g.id}"></span>${esc(g.label)}<b class="num">${fmtSize(g.size)}</b><span class="muted num">${g.files.toLocaleString()} file${g.files === 1 ? "" : "s"}</span></li>`).join("")}</ul>`;
  } else if (!d.index) {
    h += `<p class="muted st-note">${ICONS.info}Folder sizes need the search index, which this hub's Python doesn't have.</p>`;
  }
  // folders
  const big = Math.max(1, ...dev.shares.map((s) => s.size || 0));
  const limFor = (share, path) => dev.limits.find((l) => l.share === share && l.path === path);
  h += `<h3 class="st-h">Shared folders</h3><div class="st-table">` + dev.shares.map((s) => {
    const lim = limFor(s.share, "");
    return `<button class="st-row" data-st-open="${esc(s.share)}" data-path=""${dev.online || s.size != null ? "" : " disabled"}>${ICONS.folder}<span class="nm">${esc(s.name)}</span>
      <span class="st-bar">${meter((s.size || 0) / big, "soft")}</span><span class="num st-size">${s.size == null ? "–" : fmtSize(s.size)}</span>
      <span class="num muted st-files">${s.files == null ? "" : s.files.toLocaleString() + " files"}</span><span class="st-lim">${lim ? limitBadge(lim) : ""}</span>${ICONS.caret}</button>`;
  }).join("") + `</div>`;
  // folder limits set inside shared folders
  const inner = dev.limits.filter((l) => l.path);
  if (inner.length) {
    h += `<h3 class="st-h">Folder limits</h3><div class="st-table">` + inner.map((l) => `<button class="st-row" data-st-open="${esc(l.share)}" data-path="${esc(l.path)}">${ICONS.gauge}
      <span class="nm">${esc(l.path.split("/").pop())}<small class="muted">${esc(folderName(l.share))} › ${esc(l.path.split("/").join(" › "))}</small></span>
      <span class="st-bar">${meter(l.pct, limitState(l.pct))}</span><span class="st-lim">${limitBadge(l)}</span>${ICONS.caret}</button>`).join("") + `</div>`;
  }
  if (dv.kind === "cloud") h += `<p class="muted st-note">${ICONS.info}Google Drive's own storage limit applies here. Copies that won't fit in it are refused before they start.</p>`;
  else if (!dev.me && dev.online) h += `<p class="muted st-note">${ICONS.info}Limits for ${esc(dev.name)}'s folders are set in the Stargate app on that computer, so it stays in charge of its own disk.</p>`;
  // biggest files
  if (dev.largest.length) {
    const list = dev.largest.map(searchEntry);
    list.forEach((e) => state.shown.set(e.key, e));
    h += `<h3 class="st-h">Biggest files</h3><div class="rows">${list.slice(0, 5).map((e) => resultRow(e, [])).join("")}</div>`;
  }
  const off = state.offload;
  if (off && dev.online) {
    const mode = (off.originals || {})[dev.dev] || "trash";
    h += `<label class="st-orig"><span><b>After a file is moved off ${esc(dev.name)}</b><small class="muted">Once the copy is checked at its new place, the original goes to…</small></span>
      <select data-originals="${esc(dev.dev)}"><option value="trash"${mode === "trash" ? " selected" : ""}>${dv.kind === "cloud" ? "Google Drive's trash (kept 30 days)" : dev.me && !off.trash ? "Deleted (no Recycle Bin support here)" : "The Recycle Bin"}</option>
      <option value="delete"${mode === "delete" ? " selected" : ""}>Deleted straight away</option></select></label>`;
  }
  h += resourceBlock(dev);
  if (dev.dup_bytes > 0) h += `<button class="st-dups" data-st-dups>${ICONS.dup}<span>Likely copies take <b class="num">${fmtSize(dev.dup_bytes)}</b> here. Review duplicates</span>${ICONS.caret}</button>`;
  return h + `</section>`;
}
// Offload rules: move files that match off a computer, by hand or on a schedule.
const OFF_KINDS = [["photos", "Photos"], ["videos", "Videos"], ["audio", "Audio"], ["docs", "Documents"], ["archives", "Archives"]];
const OFF_AGES = [[0, "Any age"], [7, "Older than a week"], [30, "Older than a month"], [90, "Older than 3 months"], [180, "Older than 6 months"], [365, "Older than a year"]];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function offWhen(r) {
  if (r.when === "daily") return `Every night at ${r.at}`;
  if (r.when === "weekly") return `Every ${DAYS[r.day]} at ${r.at}`;
  return "By hand";
}
function offWhat(r) {
  const kinds = r.kinds.length ? r.kinds.map((k) => (OFF_KINDS.find((x) => x[0] === k) || [k, k])[1].toLowerCase()).join(", ") : "all files";
  const age = (OFF_AGES.find((a) => a[0] === r.older_days) || [0, `older than ${r.older_days} days`])[1].toLowerCase();
  return kinds[0].toUpperCase() + kinds.slice(1) + (r.older_days ? ", " + age : "") + (r.min_mb ? `, ${r.min_mb} MB and up` : "");
}
function offloadCard(off) {
  if (!off) return "";
  const rules = off.rules.map((r) => {
    const l = r.last;
    let last = "Hasn't run yet";
    if (r.running) last = `${r.running.status === "running" ? "Moving now" : "Waiting"} · ${fmtSize(r.running.bytes_done)} of ${fmtSize(r.running.bytes_total)}`;
    else if (l && l.note && !l.files) last = `${l.note} · ${ago(l.skipped || l.t)}`;
    else if (l && l.dry) last = `Dry run ${ago(l.t)}: nothing moved`;
    else if (l) last = `Last run ${ago(l.t)}: ${l.moved != null ? l.moved : l.files} file${(l.moved != null ? l.moved : l.files) === 1 ? "" : "s"} moved${l.freed ? `, ${fmtSize(l.freed)} freed${l.to_trash ? " (in the Recycle Bin)" : ""}` : ""}${l.errors ? ` · ${l.errors} problem${l.errors === 1 ? "" : "s"}` : ""}`;
    const review = r.needs_review ? `<small class="off-review">${ICONS.note}<span>${r.dry_report ? `Dry run: it would move <b class="num">${r.dry_report.files.toLocaleString()}</b> file${r.dry_report.files === 1 ? "" : "s"} (${fmtSize(r.dry_report.bytes)}). Check the list, then approve it so the rule can run on its own.` : "New rule: its first run is a dry run that moves nothing. Run it, check the list, then approve it."}</span></small>` : "";
    const paused = r.paused ? `<small class="off-review bad">${ICONS.bad}<span>Paused itself: ${esc(r.paused.why)}. Look at the run report below, fix the cause, then edit the rule and turn it back on.</span></small>` : "";
    return `<div class="off-rule${r.enabled ? "" : " off"}"><span class="off-icon">${ICONS.moveTo}</span><div class="off-main"><b>${esc(r.name)}</b>${review}${paused}
      <small>${esc(r.from_label)} → ${esc(r.to_label)}</small><small class="muted">${esc(offWhat(r))} · ${esc(offWhen(r))}${r.enabled ? "" : " · paused"}${r.next && r.enabled ? ` · next ${fmtWhen(r.next)}` : ""}</small>
      <small class="muted">${esc(last)}</small></div>
      <div class="off-acts">${r.needs_review && r.dry_report ? `<button class="btn small" data-off-dry-see="${esc(r.id)}">${ICONS.info}See the list</button><button class="btn small primary" data-off-ack="${esc(r.id)}">${ICONS.ok}Looks right</button>`
        : `<button class="btn small" data-off-run="${esc(r.id)}"${r.running ? " disabled" : ""}>${ICONS.plane}${r.needs_review ? "Dry run" : "Run now"}</button>`}<button class="btn small ghost" data-off-edit="${esc(r.id)}">${ICONS.pencil}Edit</button></div></div>`;
  }).join("");
  return `<section class="card off-card"><div class="st-head"><span class="off-badge">${ICONS.moveTo}</span><div class="st-title"><b>Offloading</b>
    <small>Move files off a computer to free space. Each file is checked at its new place before the original goes.</small></div>
    <button class="btn primary" data-off-new>${ICONS.plusCircle}New rule</button></div>
    ${rules ? `<div class="off-rules">${rules}</div>` : `<p class="muted st-note">${ICONS.info}No rules yet. Example: photos older than 3 months, laptop → PC, nightly.</p>`}</section>`;
}
function offFolderOptions(sel, needWrite) {
  let h = "";
  for (const d of devices()) {
    if (!d.online && !d.shares.some((f) => f.id === sel)) continue;
    const opts = d.shares.filter((f) => !needWrite || writable(f.id) || f.id === sel)
      .map((f) => `<option value="${esc(f.id)}"${f.id === sel ? " selected" : ""}>${esc(f.name)}</option>`).join("");
    if (opts) h += `<optgroup label="${esc(d.name)}">${opts}</optgroup>`;
  }
  return h;
}
function editOffload(r) {
  const isNew = !r;
  r = r || { name: "", src: "", src_path: "", dest: (devices()[0].shares[0] || {}).id || "", dest_path: "", kinds: ["photos"], older_days: 90, min_mb: 0, when: "daily", at: "01:00", day: 5, originals: "default", enabled: true };
  const hours = Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`);
  const body = openSheet(isNew ? "New offload rule" : "Edit offload rule", `<form class="off-form" id="offForm">
    <label class="field"><span>Name</span><input name="name" value="${esc(r.name)}" placeholder="Laptop photos to the PC" maxlength="80"></label>
    <div class="off-two"><label class="field"><span>Move files from</span><select name="src">${offFolderOptions(r.src, true) || `<option value="">No read-write folders</option>`}</select></label>
      <label class="field"><span>Folder inside (optional)</span><input name="src_path" value="${esc(r.src_path)}" placeholder="e.g. 2026/Holiday"></label></div>
    <div class="off-two"><label class="field"><span>To</span><select name="dest">${offFolderOptions(r.dest, true)}</select></label>
      <label class="field"><span>Folder inside (optional)</span><input name="dest_path" value="${esc(r.dest_path)}" placeholder="e.g. From laptop"></label></div>
    <fieldset class="field"><span>Which files</span><div class="off-kinds">${OFF_KINDS.map(([k, l]) => `<label class="chk"><input type="checkbox" name="kinds" value="${k}"${r.kinds.includes(k) ? " checked" : ""}>${l}</label>`).join("")}</div>
      <small class="muted">None ticked moves every kind of file.</small></fieldset>
    <div class="off-two"><label class="field"><span>Age</span><select name="older_days">${OFF_AGES.map(([v, l]) => `<option value="${v}"${r.older_days === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="field"><span>Only files this big or bigger (MB)</span><input name="min_mb" type="number" min="0" value="${r.min_mb || 0}"></label></div>
    <div class="off-two"><label class="field"><span>When</span><select name="when"><option value="manual"${r.when === "manual" ? " selected" : ""}>By hand (Run now)</option>
      <option value="daily"${r.when === "daily" ? " selected" : ""}>Every night</option><option value="weekly"${r.when === "weekly" ? " selected" : ""}>Every week</option></select></label>
      <div class="off-two tight"><label class="field off-day"><span>Day</span><select name="day">${DAYS.map((d, i) => `<option value="${i}"${r.day === i ? " selected" : ""}>${d}</option>`).join("")}</select></label>
      <label class="field off-at"><span>At</span><select name="at">${hours.map((h) => `<option${r.at === h ? " selected" : ""}>${h}</option>`).join("")}</select></label></div></div>
    <label class="field"><span>Originals, once the copy is checked</span><select name="originals">
      <option value="default"${r.originals === "default" ? " selected" : ""}>Use that computer's setting (Storage page)</option>
      <option value="trash"${r.originals === "trash" ? " selected" : ""}>Move to its Recycle Bin</option>
      <option value="delete"${r.originals === "delete" ? " selected" : ""}>Delete straight away</option></select></label>
    <label class="off-toggle"><span class="switch"><input type="checkbox" name="enabled"${r.enabled ? " checked" : ""}><span></span></span>Rule is on</label>
    <p class="off-preview muted" id="offPreview">${ICONS.info}<span>Checking what it would move…</span></p>
    <div class="row-actions">${isNew ? "" : `<button type="button" class="btn ghost danger" id="offDelete">${ICONS.trash}Delete rule</button>`}<span class="grow"></span>
      <button type="button" class="btn" id="offCancel">Cancel</button><button class="btn primary">${isNew ? "Create rule" : "Save"}</button></div></form>`);
  const f = body.querySelector("#offForm");
  const read = () => ({
    id: r.id, name: f.name.value.trim() || "Offload", src: f.src.value, src_path: f.src_path.value.trim(), dest: f.dest.value, dest_path: f.dest_path.value.trim(),
    kinds: [...f.querySelectorAll("[name=kinds]:checked")].map((x) => x.value), older_days: +f.older_days.value, min_mb: +f.min_mb.value || 0,
    when: f.when.value, at: f.at.value, day: +f.day.value, originals: f.originals.value, enabled: f.enabled.checked,
  });
  const sched = () => { f.querySelector(".off-day").hidden = f.when.value !== "weekly"; f.querySelector(".off-at").hidden = f.when.value === "manual"; };
  sched();
  let seq = 0, timer = null;
  const preview = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const my = ++seq, box = body.querySelector("#offPreview");
      if (!box) return;
      try {
        const p = await postJSON("/api/offload/preview", { rule: read() });
        if (my !== seq) return;
        box.innerHTML = `${ICONS.info}<span>${p.files ? `Right now this would move <b class="num">${p.files.toLocaleString()} file${p.files === 1 ? "" : "s"}</b> (<b class="num">${fmtSize(p.bytes)}</b>)${p.sample.length ? `, like ${p.sample.slice(0, 2).map((x) => esc(x.split("/").pop())).join(", ")}` : ""}.` : "Nothing matches right now."}</span>`;
      } catch (err) { if (my === seq) box.innerHTML = `${ICONS.note}<span>${esc(err.message)}</span>`; }
    }, 350);
  };
  f.addEventListener("change", () => { sched(); preview(); });
  f.addEventListener("input", (e) => { if (e.target.matches("input[type=text], input:not([type])")) preview(); });
  preview();
  body.querySelector("#offCancel").addEventListener("click", closeSheet);
  const del = body.querySelector("#offDelete");
  if (del) del.addEventListener("click", async () => {
    if (!await confirmDialog("Delete this rule?", "Files it already moved stay where they are.", "Delete rule", true)) return;
    await postJSON("/api/offload/delete", { id: r.id }).catch((err) => toast(err.message, { type: "error" }));
    closeSheet(); renderStorage();
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const out = await postJSON("/api/offload/save", { rule: read() });
      closeSheet();
      toast(isNew ? "Offload rule created" : "Rule saved", { type: "success", desc: out.rule.next ? `Next run ${fmtWhen(out.rule.next)}` : "Run it from the Storage page whenever you like." });
      renderStorage();
    } catch (err) { toast(err.message, { type: "error" }); }
  });
}
document.addEventListener("click", async (e) => {
  if (e.target.closest("[data-off-new]")) return editOffload(null);
  const ed = e.target.closest("[data-off-edit]");
  if (ed) return editOffload(state.offload.rules.find((r) => r.id === ed.dataset.offEdit));
  const run = e.target.closest("[data-off-run]");
  if (run) {
    const r = state.offload.rules.find((x) => x.id === run.dataset.offRun);
    run.disabled = true;
    try {
      const out = await postJSON("/api/offload/run", { id: r.id });
      if (!out.job && r.needs_review) { toast("Dry run done: nothing was moved", { type: "info", desc: "Check the list, then press Looks right to let this rule run." }); renderStorage(); return; }
      if (out.job) { toast(`Offloading ${r.name}`, { type: "success", desc: `${out.job.label.replace(/^Offload: [^(]*/, "")} · ${fmtSize(out.job.bytes_total)} to ${out.job.to_label}`, action: { label: "View", fn: () => { location.hash = "#/transfers"; } } }); pollJobs(); }
      else toast("Nothing to move right now", { type: "info", desc: "No files match this rule at the moment." });
    } catch (err) { toast(err.message, { type: "error" }); }
    renderStorage();
  }
});
document.addEventListener("change", async (e) => {
  const s = e.target.closest("[data-originals]");
  if (!s) return;
  try { state.offload = await postJSON("/api/offload/originals", { dev: s.dataset.originals, mode: s.value }); toast("Saved", { type: "success", desc: s.value === "delete" ? "Originals will be deleted straight away after a checked move." : "Originals will go to the Recycle Bin after a checked move." }); }
  catch (err) { toast(err.message, { type: "error" }); }
});
async function renderStorageFolder(sf) {
  $("#main").innerHTML = skeleton("list");
  let r;
  try { r = await postJSON("/api/storage/folder", { share: sf.share, path: sf.path }); }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't measure this folder", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  const cur = (history.state || {}).sf;
  if (parseHash().page !== "storage" || !cur || cur.share !== sf.share || cur.path !== sf.path) return;
  const total = r.folders.reduce((n, f) => n + f.size, 0) + r.loose.size;
  const files = r.folders.reduce((n, f) => n + f.files, 0) + r.loose.files;
  const name = sf.path ? sf.path.split("/").pop() : folderName(sf.share);
  const crumbs = [`<a href="#/storage" data-st-up="top">${ICONS.storage}Storage</a>`, `<span class="muted">${esc(r.device)}</span>`,
    `<a href="#" data-st-open="${esc(sf.share)}" data-path="">${esc(folderName(sf.share))}</a>`];
  let acc = "";
  for (const part of sf.path.split("/").filter(Boolean)) { acc = joinPath(acc, part); crumbs.push(`<a href="#" data-st-open="${esc(sf.share)}" data-path="${esc(acc)}">${esc(part)}</a>`); }
  const lim = r.limit;
  const limBox = r.editable ? `<div class="st-limit card">${ICONS.gauge}<div class="grow"><b>${lim ? `Size limit: ${fmtSize(lim.bytes)}` : "No size limit"}</b>
      <small class="muted">${lim ? `${fmtSize(lim.used)} used (${Math.floor(lim.pct * 100)}%). Files that would go over it are refused; past ${Math.round((state.storage ? state.storage.warn_at : 0.9) * 100)}% you'll see a warning.` : "Give this folder a limit so it can't take more than its share of the drive."}</small>
      ${lim ? meter(lim.pct, limitState(lim.pct)) : ""}</div>
      <div class="st-limit-acts">${lim ? `<button class="btn ghost" data-st-limit="remove">Remove</button>` : ""}<button class="btn" data-st-limit="set">${lim ? "Change" : "Set a limit"}</button></div></div>`
    : `<p class="muted st-note">${ICONS.info}${isRemote(sf.share) ? "Limits for this computer's folders are set in the Stargate app on it." : "This folder can't have a limit."}</p>`;
  const biggest = Math.max(1, ...r.folders.map((f) => f.size), r.loose.size);
  let html = `<nav class="st-crumbs">${crumbs.join(SEP)}</nav>
    <div class="page-head"><div><h1>${esc(name)}</h1><p class="num">${fmtSize(total)} · ${files.toLocaleString()} file${files === 1 ? "" : "s"}</p></div>
    <button class="btn" data-st-browse>${ICONS.folder}Open folder</button></div>${limBox}`;
  if (r.folders.length || r.loose.files) {
    html += `<h3 class="st-h">Inside</h3><div class="st-table">` + r.folders.map((f) => `<button class="st-row" data-st-open="${esc(sf.share)}" data-path="${esc(f.path)}">${ICONS.folder}
      <span class="nm">${esc(f.name)}</span><span class="st-bar">${meter(f.size / biggest, "soft")}</span><span class="num st-size">${fmtSize(f.size)}</span>
      <span class="num muted st-files">${f.files.toLocaleString()} files</span><span class="st-lim"></span>${ICONS.caret}</button>`).join("")
      + (r.loose.files ? `<div class="st-row static">${ICONS.file}<span class="nm muted">Files directly in this folder</span><span class="st-bar">${meter(r.loose.size / biggest, "soft")}</span>
      <span class="num st-size">${fmtSize(r.loose.size)}</span><span class="num muted st-files">${r.loose.files.toLocaleString()} files</span><span class="st-lim"></span><span></span></div>` : "") + `</div>`;
  } else html += emptyState(ICONS.folder, "Nothing measured here yet", "New files are counted within a few minutes.");
  if (r.largest.length) {
    const list = r.largest.map(searchEntry);
    state.shown = new Map(list.map((e) => [e.key, e]));
    state.media = list.filter((e) => (e.kind === "image" || e.kind === "video") && e.online !== false);
    html += `<h3 class="st-h">Biggest files here</h3><div class="rows">${list.map((e) => resultRow(e, [])).join("")}</div>`;
  }
  $("#main").innerHTML = html;
  sizeMeters($("#main"));
}
async function setFolderLimit(share, path, remove) {
  let bytes = 0;
  if (!remove) {
    const cur = state.storage && state.storage.devices[0].limits.find((l) => l.share === share && l.path === path);
    const v = await promptDialog("Folder size limit", cur ? fmtSize(cur.bytes) : "10 GB", "Set limit",
      `For “${path ? path.split("/").pop() : folderName(share)}”. Type a size like 500 MB, 20 GB or 1 TB.`);
    if (v === null || v === undefined) return;
    bytes = parseSize(v);
    if (!(bytes >= 1 << 20)) return toast("That isn't a size", { type: "error", desc: "Type a size like 500 MB or 20 GB (at least 1 MB)." });
  }
  try {
    const r = await postJSON("/api/storage/limit", { share, path, bytes });
    toast(remove ? "Limit removed" : `Limit set to ${fmtSize(bytes)}`, { type: "success", desc: remove ? "" : `${fmtSize(r.used)} is used now.` });
    state.storage = null;
    renderStorage();
  } catch (err) { toast(err.message, { type: "error" }); }
}
document.addEventListener("click", (e) => {
  const o = e.target.closest("[data-st-open]");
  if (o && !o.disabled) { e.preventDefault(); history.pushState({ sf: { share: o.dataset.stOpen, path: o.dataset.path || "" } }, "", "#/storage"); return renderStorage(); }
  if (e.target.closest("[data-st-up]")) { e.preventDefault(); history.pushState({}, "", "#/storage"); return renderStorage(); }
  if (e.target.closest("[data-st-refresh]")) {
    const b = e.target.closest("[data-st-refresh]"); b.disabled = true; b.innerHTML = `${ICONS.spin}Measuring…`;
    Promise.all((state.storage ? state.storage.devices.filter((d) => d.online) : [{ dev: "hub" }]).map((d) => postJSON("/api/storage/refresh", { dev: d.dev }).catch(() => {})))
      .then(() => renderStorage());
    return;
  }
  const l = e.target.closest("[data-st-limit]");
  if (l) { const sf = (history.state || {}).sf; if (sf) setFolderLimit(sf.share, sf.path, l.dataset.stLimit === "remove"); return; }
  if (e.target.closest("[data-st-browse]")) { const sf = (history.state || {}).sf; if (sf) go(sf.share, sf.path); return; }
  if (e.target.closest("[data-st-dups]")) openSearch("", "dups");
});

async function renderLanding(liveUpdate = false) {
  if (!liveUpdate) $("#main").innerHTML = '<p class="empty">Loading…</p>';
  const d = await api("/api/landing");
  if (parseHash().page !== "landing") return;
  const before = new Set([...$("#main").querySelectorAll("[data-lkey]")].map((x) => x.dataset.lkey));
  if (liveUpdate) {
    // Rows that left (delivered, deleted) fade out before the list is redrawn
    const now = new Set([...d.items.map((it) => "w" + it.id), ...(d.recent || []).map((it) => "d" + it.id)]);
    const going = [...$("#main").querySelectorAll("[data-lkey]")].filter((x) => !now.has(x.dataset.lkey));
    going.forEach((x) => x.classList.add("live-out"));
    if (going.length && !reducedMotion()) await sleep(220);
    if (parseHash().page !== "landing") return;
  }
  const fresh = (k) => liveUpdate && !before.has(k) ? " live-in" : "";
  const intro = d.scanner
    ? lede(`Arriving files wait here while <b>${esc(d.scanner)}</b> checks them. Only clean files move on.`, "<p>Files the scanner flags can only be deleted here, never opened. Deleting from the landing zone is permanent, so a flagged file doesn't end up in the Recycle Bin.</p>")
    : `<p class="notice">No virus scanner was found on the PC, so incoming files wait here until you release them. On Windows, Microsoft Defender is used automatically when it's on. Otherwise install ClamAV (see the user guide, docs/guide.md).</p>`;
  const rows = d.items.map((it) => {
    const actions = [];
    if (it.status === "held" || it.status === "error") actions.push(`<button class="btn" data-land="rescan" data-id="${it.id}">Check again</button>`,
      `<button class="btn" data-land="release" data-id="${it.id}">Release</button>`);
    if (it.status !== "waiting" && it.status !== "scanning") actions.push(`<button class="btn ghost danger" data-land="delete" data-id="${it.id}">Delete</button>`);
    return `<div class="row land ${it.status}${fresh("w" + it.id)}" data-lkey="w${it.id}">${ICONS.shield}<span class="nm">${esc(it.name)}
      <br><small class="meta"><b>${LANDING_STATUS[it.status] || esc(it.status)}</b>${it.detail ? " · " + esc(it.detail) : ""}</small>
      <br><small class="meta">Going to ${esc(it.where)}${it.kind === "drive" ? " · saved through the network drive" : it.kind === "edit" ? " · edited in the browser" : ""}${it.from ? " · from " + esc(it.from) : ""} · ${fmtSize(it.size)} · ${ago(it.received)}</small></span>
      <span class="land-actions">${actions.join("")}</span></div>`;
  }).join("");
  const recent = (d.recent || []).map((it) => `<div class="row land delivered${fresh("d" + it.id)}" data-lkey="d${it.id}">${ICONS.ok}<span class="nm">${esc(it.name)}
      <br><small class="meta"><b>${it.outcome === "identical" ? "Already there" : "Delivered"}</b> to ${esc(it.where)}${it.from ? " · from " + esc(it.from) : ""} · ${fmtSize(it.size)} · ${ago(it.delivered)}</small></span></div>`).join("");
  const y = scrollY;
  $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("landing")}</h1>${intro}</div></div>
    ${d.items.length ? `<div class="rows">${rows}</div>` : `<p class="empty">Nothing is waiting. Everything that arrived was clean and delivered.</p>`}
    ${recent ? `<h2 class="section-title land-recent-title"><span class="live-dot" aria-hidden="true"></span>Just landed <small class="muted">last 2 minutes</small></h2><div class="rows" aria-live="polite">${recent}</div>` : ""}`;
  if (liveUpdate) scrollTo(0, y);
  // what "just landed" ages out of the list, even when nothing else arrives
  clearTimeout(live.landingAge);
  if (recent) live.landingAge = setTimeout(() => { if (parseHash().page === "landing") renderLanding(true).catch(() => {}); }, 20000);
}
$("#main").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-land]");
  if (!b) return;
  const act = b.dataset.land;
  if (act === "release" && !await confirmDialog("Release without a clean check?", "This file hasn't passed a virus check. Only release it if you trust where it came from.", "Release", true)) return;
  if (act === "delete" && !await confirmDialog("Delete this file permanently?", "Files in the landing zone skip the Recycle Bin.", "Delete", true)) return;
  b.disabled = true;
  try {
    const r = await postJSON("/api/landing/" + act, { id: b.dataset.id });
    if (act === "rescan") toast(r.status === "delivered" ? "Clean. It's been delivered." : LANDING_STATUS[r.status] || r.status);
    if (act === "release") toast(r.ok ? "Released and delivered." : r.detail || "Couldn't deliver it");
    if (act === "delete") toast("Deleted");
  } catch (err) { toast(err.message); }
  state.info = await api("/api/shares").catch(() => state.info);
  renderLanding();
});

/* ------------------------------------------------------------ health (experimental) */
// Diagnostics: one page that says what needs a look. The hub works it out
// (stargate_health.py); the sidebar shows only the worst level and a count.
const HL_ICON = { ok: "ok", info: "info", warn: "note", bad: "bad" };
const HL_WORD = { ok: "All good", info: "Good to know", warn: "Worth a look", bad: "Needs attention" };
function healthBadge(h) {
  if (!h || h.level === "ok" || h.level === "info") return "";
  return `<b class="badge-n ${h.level === "bad" ? "alert" : "warnb"} num" aria-label="${h.count} to look at">${h.count || "!"}</b>`;
}
let hlSeq = 0;
async function renderHealth(fresh) {
  const seq = ++hlSeq;
  if (!$("#main").querySelector(".hl")) $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("health")}</h1><p>Checking…</p></div></div>` + skeleton("list");
  let r;
  try { r = await api("/api/health" + (fresh ? "?fresh=1" : "")); }
  catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't check the hub", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (seq !== hlSeq || parseHash().page !== "health") return;
  const need = r.areas.reduce((n, a) => n + a.checks.filter((c) => c.level === "warn" || c.level === "bad").length, 0);
  const summary = r.level === "ok" || r.level === "info"
    ? "Everything Stargate can check looks fine."
    : `${need} thing${need === 1 ? "" : "s"} to look at.`;
  const row = (c) => `<li class="hl-row ${c.level}"><span class="hl-ic" aria-hidden="true">${ICONS[HL_ICON[c.level]]}</span>
      <span class="hl-txt"><b>${esc(c.title)}</b>${c.detail ? `<small>${esc(c.detail)}</small>` : ""}</span>
      ${c.go && c.go !== "#/health" ? `<a class="btn small ghost" href="${esc(c.go)}">Open</a>` : ""}</li>`;
  const area = (a) => `<section class="card hl-area ${a.level}" aria-labelledby="hl-${a.id}">
      <div class="hl-h"><span class="hl-dot" aria-hidden="true"></span><h2 id="hl-${a.id}">${esc(a.title)}</h2><span class="hl-word">${HL_WORD[a.level]}</span></div>
      ${a.checks.length ? `<ul class="hl-list">${a.checks.map(row).join("")}</ul>` : `<p class="muted hl-fine">${ICONS.ok}Nothing to report.</p>`}</section>`;
  const order = { bad: 0, warn: 1, info: 2, ok: 3 };
  const areas = [...r.areas].sort((a, b) => order[a.level] - order[b.level]);
  const okAreas = areas.filter((a) => a.level === "ok");
  const ab = r.autobackup || {};
  $("#main").innerHTML = `<div class="hl">
    <div class="page-head"><div><h1>${TH("health")}</h1>${lede("What needs a look across the hub, its drives, wormholes, certificates and backups.", "<p>Worked out on the hub from what it already knows. Nothing is sent anywhere to check it. The sidebar shows a number when something is worth a look.</p>")}</div>
      <div class="head-acts"><button class="btn small" data-hl-fresh>${ICONS.refresh}Check again</button></div></div>
    <div class="cols wide-side">
      <div>
        <div class="hl-sum ${r.level}" role="status"><span class="hl-ring" aria-hidden="true"><svg viewBox="0 0 36 36"><circle cx="18" cy="18" r="15.5"/></svg>${ICONS[HL_ICON[r.level]]}</span>
          <span><b>${HL_WORD[r.level]}</b><small>${summary} Checked ${new Date(r.checked * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.</small></span></div>
        <div class="hl-grid">${areas.filter((a) => a.level !== "ok").map(area).join("")}
          ${okAreas.length ? `<section class="card hl-area ok hl-oks"><div class="hl-h"><span class="hl-dot" aria-hidden="true"></span><h2>All good</h2><span class="hl-word">${okAreas.length} checked</span></div>
            <ul class="hl-chips">${okAreas.map((a) => `<li><a href="${esc(a.go)}">${ICONS.ok}${esc(a.title)}</a></li>`).join("")}</ul></section>` : ""}</div>
      </div>
      <div class="col-side">
        <section class="card comp-sec hl-side" id="hlAuto">${autoBackupCard(ab)}</section>
        <section class="card comp-sec hl-side"><h2>Recovery sheet</h2>
          <p class="muted">One page for a drawer: how to recognise this hub, where its backups are, and the steps to bring it back on a new PC. No passphrase, PIN or key is printed.</p>
          <div class="row-actions"><button class="btn small" data-hl-print>${ICONS.doc}Print the recovery sheet…</button></div></section>
      </div>
    </div></div>`;
}
function autoBackupCard(ab) {
  const every = { 6: "every 6 hours", 24: "once a day", 168: "once a week" };
  if (!ab.on) return `<h2>Automatic backup</h2>
    <p class="muted">Choose a USB drive and a passphrase once. Whenever that drive is plugged into the hub PC, Stargate writes an encrypted backup of the hub's settings and keys to it (not your files), and keeps the newest few.</p>
    ${ab.last ? `<p class="muted st-note">${ICONS.info}Last backup: ${fmtDate(ab.last)} (${ab.last_how === "auto" ? "automatic" : "by hand"}).</p>` : ""}
    <div class="row-actions"><button class="btn small primary" data-hl-auto>${ICONS.usb}Set up automatic backup…</button></div>`;
  return `<h2>Automatic backup</h2>
    <div class="hl-ab ${ab.error ? "bad" : ab.drive_here ? "on" : ""}"><span class="hl-ab-ic" aria-hidden="true">${ab.running ? ICONS.spin : ICONS.usb}</span>
      <span><b>${esc(ab.drive_name || "Backup drive")}</b><small>${ab.running ? "Backing up now…" : ab.drive_here ? "Plugged in" : "Not plugged in"} · ${every[ab.every_h] || "once a day"} · keeps ${ab.keep}</small></span></div>
    ${ab.error ? `<p class="st-note bad">${ICONS.bad}<span>${esc(ab.error)}</span></p>` : ""}
    <p class="muted st-note">${ICONS.info}${ab.auto_last ? `Last automatic backup ${ago(ab.auto_last)}, in “${esc(ab.folder)}” on the drive.` : `No automatic backup yet. ${ab.drive_here ? "It starts in a few seconds." : "Plug the drive into the hub PC."}`}</p>
    <div class="row-actions"><button class="btn small" data-hl-autonow${ab.drive_here && !ab.running ? "" : " disabled"}>${ICONS.archive}Back up now</button><button class="btn small ghost" data-hl-auto>${ICONS.pencil}Change…</button><span class="grow"></span><button class="btn small ghost danger" data-hl-autooff>Turn off</button></div>`;
}
async function autoBackupSheet() {
  let ab;
  try { ab = await api("/api/autobackup"); } catch (err) { return toast(err.message, { type: "error" }); }
  const rw = ab.drives.filter((d) => !d.readonly), ro = ab.drives.filter((d) => d.readonly);
  if (!ab.drives.length) {
    return openSheet("Automatic backup", `<p>First plug the USB drive into the hub PC and approve it under <a href="#/drives">${esc(N("drives"))}</a> as <b>read-write</b>. Then come back here.</p>`);
  }
  const opt = (d) => `<option value="${esc(d.id)}"${d.id === ab.drive ? " selected" : ""}${d.readonly ? " disabled" : ""}>${esc(d.name)}${d.readonly ? " (read-only: make it read-write first)" : d.connected ? " · plugged in" : ""}</option>`;
  const body = openSheet(ab.on ? "Change automatic backup" : "Set up automatic backup", `<form class="off-form" id="abForm">
    <label class="field"><span>Drive</span><select name="drive">${[...rw, ...ro].map(opt).join("")}</select></label>
    <label class="field"><span>How often</span><select name="every">${[[6, "Every 6 hours"], [24, "Once a day"], [168, "Once a week"]].map(([v, t]) => `<option value="${v}"${(ab.every_h || 24) === v ? " selected" : ""}>${t}, while it's plugged in</option>`).join("")}</select></label>
    <label class="field"><span>Keep the newest</span><select name="keep">${[3, 5, 10, 20].map((v) => `<option value="${v}"${(ab.keep || 5) === v ? " selected" : ""}>${v} backups</option>`).join("")}</select></label>
    ${ab.on ? `<label class="chk"><input type="checkbox" name="newpw">Use a new passphrase</label>` : ""}
    <div id="abPw"${ab.on ? " hidden" : ""}>
      <label class="field"><span>Backup passphrase (at least 10 characters)</span><input name="p1" type="password" autocomplete="new-password" minlength="10"></label>
      <label class="field"><span>Type it again</span><input name="p2" type="password" autocomplete="new-password" minlength="10"></label>
      <p class="muted">You type it once. The hub keeps only a key made from it${navigator.platform.startsWith("Win") ? ", locked to your Windows account," : ""} so it can write backups by itself. You'll need the passphrase itself to restore.</p>
    </div>
    <div class="alert warn">${ICONS.note}<span><b>Write the passphrase down somewhere safe</b><small>Without it, the backups can't be opened by anyone, you included. The drive itself reveals nothing.</small></span></div>
    <p class="muted" id="abErr" role="alert"></p>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" id="abCancel">Cancel</button><button class="btn primary" id="abGo">${ICONS.save}${ab.on ? "Save" : "Turn on"}</button></div></form>`);
  const f = body.querySelector("#abForm");
  body.querySelector("#abCancel").addEventListener("click", closeSheet);
  if (f.newpw) f.newpw.addEventListener("change", () => { body.querySelector("#abPw").hidden = !f.newpw.checked; });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = body.querySelector("#abErr");
    err.textContent = "";
    const pw = !ab.on || (f.newpw && f.newpw.checked);
    if (pw) {
      if (f.p1.value.length < 10) { err.textContent = "Use at least 10 characters."; f.p1.focus(); return; }
      if (f.p1.value !== f.p2.value) { err.textContent = "The two passphrases don't match."; f.p2.focus(); return; }
    }
    const go = body.querySelector("#abGo");
    go.disabled = true; go.innerHTML = `${ICONS.spin}Saving…`;
    const opts = { drive: f.drive.value, every_h: +f.every.value, keep: +f.keep.value };
    try {
      if (pw) await postJSON("/api/autobackup/setup", { ...opts, passphrase: f.p1.value });
      else await postJSON("/api/autobackup/change", opts);
    } catch (x) { go.disabled = false; go.innerHTML = `${ICONS.save}${ab.on ? "Save" : "Turn on"}`; err.textContent = x.message || ""; return; }
    if (f.p1) f.p1.value = f.p2.value = "";
    closeSheet();
    toast(ab.on ? "Automatic backup saved" : "Automatic backup is on", { type: "success", desc: "It runs whenever the drive is plugged into the hub PC and a backup is due." });
    afterAutoBackup();
  });
}
function afterAutoBackup() {
  refreshInfo();
  if (parseHash().page === "health") renderHealth(true);
}
// The recovery sheet: printed from the browser, nothing secret on it.
async function printRecovery() {
  let r;
  try { r = await api("/api/recovery"); } catch (err) { return toast(err.message, { type: "error" }); }
  const fp = (r.ca_fingerprint || "").toUpperCase().match(/.{2}/g) || [];
  const fpLines = [];
  for (let i = 0; i < fp.length; i += 16) fpLines.push(fp.slice(i, i + 16).join(":"));
  const blank = (t) => `<div class="rs-blank"><span>${t}</span><i></i></div>`;
  const ab = r.autobackup || {};
  let el = $("#recoverySheet");
  if (!el) { el = document.createElement("div"); el.id = "recoverySheet"; el.className = "rs"; document.body.appendChild(el); }
  el.innerHTML = `<header class="rs-head"><div><h1>Stargate recovery sheet</h1><p>${esc(r.name)} · printed ${fmtDate(r.made)} · Stargate ${esc(r.version)}</p></div><span class="rs-mark" aria-hidden="true">${ICONS.hub}</span></header>
    <section><h2>1. Recognise your hub</h2>
      <table class="rs-t"><tr><th>Name</th><td>${esc(r.name)}</td></tr>
      <tr><th>Addresses</th><td class="num">${r.urls.map(esc).join("<br>") || "—"}</td></tr>
      <tr><th>Certificate authority fingerprint (SHA-256)</th><td class="num rs-fp">${fpLines.map(esc).join("<br>") || "—"}</td></tr>
      <tr><th>Certificate authority valid until</th><td>${r.ca_expires ? fmtDate(r.ca_expires) : "—"}</td></tr></table>
      <p>The hub's <i>Set up this device</i> page (in the menu) shows the same fingerprint. If it ever differs, don't type your PIN: something else is pretending to be your hub.</p></section>
    <section><h2>2. Your backups</h2>
      <table class="rs-t"><tr><th>Last backup</th><td>${r.last_backup ? fmtDate(r.last_backup) : "None yet"}</td></tr>
      <tr><th>Automatic backup</th><td>${ab.on ? `To “${esc(ab.drive_name || "the backup drive")}”, folder “${esc(ab.folder)}”, newest ${ab.keep} kept` : "Off"}</td></tr>
      ${r.vault ? `<tr><th>Encrypted Drive folders</th><td>Yes: you also need their recovery key${r.vault_confirmed ? "" : " (not confirmed yet!)"}</td></tr>` : ""}</table>
      ${blank("Where I keep the backup passphrase")}${blank("Other copies of backup files")}${r.vault ? blank("Where I keep the Drive recovery key") : ""}</section>
    <section><h2>3. Bring the hub back on a new PC</h2><ol class="rs-steps">
      <li>Download Stargate and check its signature (README, “Is this download genuine?”).</li>
      <li>Unzip it and run <b>start-windows.bat</b> (or start.sh / start.command). Don't pair anything yet.</li>
      <li>On the welcome page choose <b>Restore from a backup</b>, pick the newest <span class="num">.sgb</span> file and type the backup passphrase.</li>
      <li>Open <i>Set up this device</i> on the new hub and check that its fingerprint matches the one above.</li>
      <li>Add the shared folders again if their drive letters changed (This computer › Shared folders).</li>
      <li>Phones and linked computers reconnect by themselves. Sign in to Google Drive again under Stars if you used it.</li></ol></section>
    <section><h2>4. What's shared</h2><table class="rs-t">${r.shares.map((x) => `<tr><th>${esc(x.name)}</th><td class="num">${esc(x.path || "")}</td></tr>`).join("")}
      <tr><th>Paired devices</th><td>${r.devices}</td></tr><tr><th>Linked computers</th><td>${r.computers.map(esc).join(", ") || "None"}</td></tr></table></section>
    <footer class="rs-foot">Keep this page somewhere safe. It holds no passwords, PINs or keys, but it does say where things are.</footer>`;
  document.body.classList.add("printing-rs");
  const done = () => { document.body.classList.remove("printing-rs"); window.removeEventListener("afterprint", done); };
  window.addEventListener("afterprint", done);
  setTimeout(() => window.print(), 50);
}
document.addEventListener("click", async (e) => {
  if (e.target.closest("[data-hl-fresh]")) return renderHealth(true);
  if (e.target.closest("[data-hl-auto]")) return autoBackupSheet();
  if (e.target.closest("[data-hl-print]")) return printRecovery();
  const now = e.target.closest("[data-hl-autonow]");
  if (now) {
    now.disabled = true;
    try { await postJSON("/api/autobackup/now", {}); toast("Backing up to the drive…", { type: "info" }); }
    catch (err) { toast(err.message, { type: "error" }); }
    setTimeout(afterAutoBackup, 1500);
    return;
  }
  if (e.target.closest("[data-hl-autooff]")) {
    if (!await confirmDialog("Turn off automatic backup?", "Backups already on the drive stay there. The hub forgets the key it kept, so you'd type a passphrase again to turn it back on.", "Turn off", true)) return;
    try { await postJSON("/api/autobackup/off", {}); toast("Automatic backup is off"); } catch (err) { toast(err.message, { type: "error" }); }
    afterAutoBackup();
  }
});

/* ------------------------------------------------------------ network drive */

async function renderDrive(fresh) {
  const d = fresh || await api("/api/drive");
  if (!d.available) {
    $("#main").innerHTML = `<div class="page-head"><div><h1>Network drive</h1>${lede("Your shared folders as a drive letter in File Explorer or Finder.")}</div></div>` +
      emptyState(ICONS.storage, "The network drive is off", `Turn it on in <a href="#/computer">This computer</a> › Privacy and features (on the hub PC), or set <code>"network_drive": true</code> in config.json.`);
    return;
  }
  const win = /Windows/.test(navigator.userAgent), mac = /Macintosh/.test(navigator.userAgent) && !("ontouchend" in document);
  const field = (label, value, id) => `<label class="field"><span>${label}</span>
      <span class="copyrow"><input readonly value="${esc(value)}" id="${id}"><button class="btn" data-copy="${id}">Copy</button></span></label>`;
  let creds = "";
  if (d.password) {
    creds = `<div class="creds">${field("Address", d.url, "dUrl")}${field("User name", d.username, "dUser")}${field("Password", d.password, "dPass")}
      <p class="notice">Copy the password now. It's only shown once (the hub keeps just a scrambled version). You can make a new one any time, which stops the old one working.</p></div>`;
  } else {
    creds = `<div class="creds">${field("Address", d.url, "dUrl")}${field("User name", d.username, "dUser")}
      <p class="hint">${d.has_password ? "This device already has a drive password. Make a new one if you've lost it." : "This device doesn't have a drive password yet."}</p></div>`;
  }
  const winSteps = `<h3>Windows</h3><ol>
      <li><b>Trust the hub's certificate</b> (once): use <b>Download certificate</b> above, open it, choose <b>Install Certificate › Current User › Place all certificates in the following store › Trusted Root Certification Authorities</b>. If Windows later says the certificate isn't trusted, repeat this with <b>Local Machine</b> instead of Current User.</li>
      <li>Open <b>File Explorer</b>, right-click <b>This PC</b>, choose <b>Map network drive</b>.</li>
      <li>Paste the address into <b>Folder</b>, tick <b>Reconnect at sign-in</b>, and click <b>Finish</b>.</li>
      <li>Enter the user name and password. Tick <b>Remember my credentials</b>.</li></ol>
      <p class="hint">Windows' built-in drive support stops at 50 MB per file. To raise it to 4 GB, run this once in an administrator Command Prompt, then restart:<br>
      <code>reg add HKLM\\SYSTEM\\CurrentControlSet\\Services\\WebClient\\Parameters /v FileSizeLimitInBytes /t REG_DWORD /d 4294967295 /f</code></p>
      <p class="hint">For big files or the best speed, the free open-source tool <b>rclone</b> can mount the same address (see the user guide, docs/guide.md).</p>`;
  const macSteps = `<h3>Mac</h3><ol>
      <li><b>Trust the hub's certificate</b> (once): use <b>Download certificate</b> above, double-click it to add it to Keychain Access, then open it there and set <b>When using this certificate</b> to <b>Always Trust</b>.</li>
      <li>In Finder choose <b>Go › Connect to Server</b> (⌘K), paste the address, and click <b>Connect</b>.</li>
      <li>Choose <b>Registered User</b> and enter the user name and password.</li></ol>`;
  $("#main").innerHTML = `<div class="page-head"><div><h1>Network drive</h1>${lede("Your shared folders as a drive in File Explorer or Finder. Deleted files go to the hub PC's Recycle Bin.")}</div></div>
    <div class="cols even drive-cols"><section class="panel setup">
    ${creds}
    <p><button class="btn primary" id="newDrivePw">${d.has_password ? "Make a new password" : "Make a drive password"}</button>
       <a class="btn" href="/ca.crt" download>Download certificate</a></p>
    <p class="hint">Only paired devices can get a drive password. Removing a device under Devices also disconnects its drive.</p></section>
    <section class="panel setup">${mac ? macSteps + winSteps : winSteps + macSteps}</section></div>`;
  $("#newDrivePw").addEventListener("click", async () => {
    if (d.has_password && !await confirmDialog("Make a new password?", "The current one stops working on this device's drive.", "Make new password")) return;
    try { renderDrive(await api("/api/drive/password", { method: "POST" })); } catch (err) { toast(err.message); }
  });
  $("#main").querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    const inp = document.getElementById(b.dataset.copy);
    try { await navigator.clipboard.writeText(inp.value); toast("Copied"); } catch { inp.select(); toast("Selected. Press Ctrl+C to copy."); }
  }));
}
