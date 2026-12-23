/* Stargate's page script, continued (app-hub.js): Wormholes (pipelines), remote computers, This PC, text files, This computer.
   The page script is split over several files that index.html loads in order: app.js first, then
   app-storage.js, app-sharing.js, app-manage.js, app-hub.js, app-timeline.js, and app-start.js, which
   starts the page once everything is defined. They share one global scope, like one file. */
"use strict";
/* ------------------------------------------------------------ Pipelines */

const PL_TRIGGERS = [["drive", "A drive is plugged in"], ["device", "A computer comes online"], ["phone", "My phone is home on Wi-Fi"],
  ["folder", "Files are added to a folder"], ["schedule", "On a schedule"], ["manual", "Only when I press Run now"]];
function plWhen(p) {
  const t = p.trigger, pl = state.pipelines || {};
  if (t.type === "drive") return `When ${esc(((pl.drives || []).find((d) => d.id === t.drive) || { name: "the drive" }).name)} is plugged into any computer`;
  if (t.type === "device") return `When ${esc(((pl.computers || []).find((d) => d.id === t.dev) || { name: "the computer" }).name)} comes online`;
  if (t.type === "phone") return `When ${esc(((pl.phones || []).find((d) => d.id === t.dev) || { name: "the phone" }).name)} is home on Wi-Fi${p.phone && p.phone.when === "charging_or_30" ? " (charging, or above 30% battery)" : ""}`;
  if (t.type === "folder") return `When files are added to ${esc(p.from_label)} (after ${t.settle} s without changes)`;
  if (t.type === "schedule") return t.when === "weekly" ? `Every ${DAYS[t.day]} at ${t.at}` : `Every day at ${t.at}`;
  return "Only when you press Run now";
}
function plWhat(p) {
  const kinds = p.trigger.type === "phone" ? [p.phone.photos && "photos", p.phone.videos && "videos"].filter(Boolean).join(" and ")
    : p.kinds.length ? p.kinds.map((k) => (OFF_KINDS.find((x) => x[0] === k) || [k, k])[1].toLowerCase()).join(", ") : "all files";
  const bits = [`${p.action === "move" ? "Move" : "Copy"} ${kinds}`];
  if (p.only_new) bits.push(p.action === "move" ? "" : "only new or changed ones");
  if (p.older_days) bits.push(`older than ${p.older_days} days`);
  if (p.min_mb) bits.push(`${p.min_mb} MB and up`);
  bits.push({ date: "sorted into year/month folders", flat: "all in one folder", keep: "keeping their folders" }[p.layout]);
  if (p.eject_after) bits.push("then eject the drive");
  return bits.filter(Boolean).join(", ");
}
// What a wormhole did last, in one line (the list's cards and the map's panel)
function plLast(p) {
  const l = p.last;
  if (p.running) return `${p.running.status === "running" ? "Running" : "Waiting"} · ${p.running.files_done.toLocaleString()} of ${p.running.files_total.toLocaleString()} files · ${fmtSize(p.running.bytes_done)} of ${fmtSize(p.running.bytes_total)}`;
  if (p.waiting) return `Waiting: ${p.waiting}`;
  if (l && l.dry) return `Dry run ${ago(l.t)}: nothing copied`;
  if (l && l.note) return `${l.note} · ${ago(l.t)}`;
  if (l) return `Last run ${ago(l.t)}${l.reason && l.reason !== "manual" ? ` (${({ drive: "drive plugged in", device: "came online", folder: "new files", schedule: "schedule", phone: "from the phone" })[l.reason] || l.reason})` : ""}: ${(l.copied != null ? l.copied : l.files).toLocaleString()} file${(l.copied != null ? l.copied : l.files) === 1 ? "" : "s"}${l.failed ? ` · ${l.failed} failed` : ""}`;
  return "Hasn't run yet";
}
// The other half of a two-way wormhole, and whether p is the half shown.
function plPartner(p, list) {
  const o = p.pair && (list || []).find((x) => x.id === p.pair);
  return o && o.pair === p.id ? o : null;
}
function plIsBack(p, list) {
  const o = plPartner(p, list);
  if (!o) return false;
  const a = / \(back\)$/.test(p.name || ""), b = / \(back\)$/.test(o.name || "");
  return a !== b ? a : p.id > o.id;
}
// Map or list: the map on a desktop with a mouse, the list on phones (and
// for keyboard users who prefer it). Both edit the same wormholes.
function plView() {
  const v = localGet("plView");
  if (v === "map" || v === "list") return v;
  return innerWidth >= 900 && matchMedia("(pointer: fine)").matches ? "map" : "list";
}
let wmLoading = null;
function wmLib() {
  if (!wmLoading) wmLoading = loadScript("/wormmap.js").catch((e) => { wmLoading = null; throw e; });
  return wmLoading;
}
function plRunsHTML(d) {
  const reps = d.reports || [];
  const st = (r) => r.dry ? `<span class="badge secondary">Dry run</span>` : !r.final ? `<span class="badge">Running</span>` : r.failed ? `<span class="badge danger">${r.failed} failed</span>` : `<span class="badge success">Done</span>`;
  return reps.length ? `<section class="card st-dev"><div class="st-head"><span class="off-badge">${ICONS.clock}</span><div class="st-title"><b>Runs</b><small>Every run leaves a report. A pipeline pauses itself if more than ${Math.round(d.pause_at * 100)}% of a run's files fail.</small></div></div>
      <div class="rows">${reps.slice(0, 25).map((r) => `<div class="row"><span class="nm"><b>${esc(r.name || "Pipeline")}</b> ${st(r)}
        <br><small class="meta">${fmtStamp(r.t)} · ${r.dry ? `would take ${r.files.toLocaleString()} file${r.files === 1 ? "" : "s"} (${fmtSize(r.bytes || 0)})`
          : r.final ? `${(r.copied || 0).toLocaleString()} done · ${(r.skipped || 0).toLocaleString()} already there${r.held ? ` · ${r.held} held for the virus check` : ""} · ${(r.failed || 0).toLocaleString()} failed` : `${r.files.toLocaleString()} files, ${fmtSize(r.bytes || 0)}`}${r.note ? " · " + esc(r.note) : ""}</small>
        ${r.pause ? `<br><small class="meta bad">${ICONS.bad}The pipeline paused itself after this run.</small>` : ""}
        ${(r.errors || []).length ? `<details><summary class="meta">What went wrong</summary><ul class="meta">${r.errors.slice(0, 20).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` : ""}</span>
        ${r.list ? `<button class="btn small ghost" data-pl-report="${esc(r.id)}">See the list</button>` : ""}</div>`).join("")}</div></section>` : "";
}
async function renderPipelines() {
  const view = plView();
  // On the map, actions only refresh what's drawn (the side panel's form and the view stay put).
  if (view === "map" && window.WormMap && WormMap.mounted() && $("#wmHost")) {
    let d;
    try { d = await api("/api/pipelines"); } catch { return; }
    if (parseHash().page !== "pipelines" || !$("#wmHost")) return;
    state.pipelines = d;
    WormMap.update(d);
    $("#plRuns").innerHTML = plRunsHTML(d);
    return;
  }
  if (window.WormMap) WormMap.unmount();
  $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("pipelines")}</h1><p>Loading…</p></div></div>` + skeleton("list");
  let d;
  try { d = await api("/api/pipelines"); } catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't load pipelines", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (parseHash().page !== "pipelines") return;
  state.pipelines = d;
  const edit = d.can_edit;
  const toggle = `<div class="seg pl-viewseg" role="group" aria-label="Show as"><button class="${view === "map" ? "on" : ""}" data-pl-view="map" aria-pressed="${view === "map"}">${ICONS.flow}Map</button><button class="${view === "list" ? "on" : ""}" data-pl-view="list" aria-pressed="${view === "list"}">${ICONS.list}List</button></div>`;
  const head = `<div class="page-head"><div><h1>${TH("pipelines")}</h1>${lede(view === "map" ? "Drag from one folder to another to make a wormhole. Click a line to change it." : "Copies and moves that run on their own.", "<p>A wormhole can start when a drive is plugged in, a computer or your phone comes home, files land in a folder, or on a schedule. Each one starts with a dry run you approve, and every file is checked when it arrives.</p>")}</div>
    <div class="pl-headacts">${toggle}${edit ? `<button class="btn primary" data-pl-new>${ICONS.plusCircle}New pipeline</button>` : ""}</div></div>`;
  if (view === "map") {
    $("#main").innerHTML = head + `<div class="wm-host" id="wmHost"></div><div id="plRuns">${plRunsHTML(d)}</div>`;
    try { await wmLib(); } catch (err) { localSet("plView", "list"); toast("Couldn't load the map, showing the list", { type: "error" }); return renderPipelines(); }
    if (parseHash().page !== "pipelines" || !$("#wmHost")) return;
    WormMap.mount($("#wmHost"), d);
    plOpenPrefill();
    return;
  }
  const card = (p) => {
    const bk = plPartner(p, d.pipelines);
    const halves = [p, bk].filter(Boolean);
    const rv = halves.filter((x) => x.needs_review), dry = rv.filter((x) => x.dry_report);
    const last = halves.map((x) => (bk ? (x === p ? "There: " : "Back: ") : "") + plLast(x)).join(" · ");
    const both = bk ? ` data-pl-both="1"` : "";
    const review = rv.length ? `<small class="off-review">${ICONS.note}<span>${dry.length ? `Dry run: ${dry.map((x) => `it would ${x.action} <b class="num">${x.dry_report.files.toLocaleString()}</b> file${x.dry_report.files === 1 ? "" : "s"}${bk ? ` ${x === p ? "there" : "back"}` : ""} (${fmtSize(x.dry_report.bytes)})${(x.dry_report.offline || []).length ? `. Not connected right now: ${esc(x.dry_report.offline.join(", "))}` : ""}`).join("; ")}. Check the list, then approve it so it can run on its own.`
      : p.trigger.type === "phone" ? "New pipeline: the phone does a dry run the next time it's home on Wi-Fi (or open the Stargate app on it). Then check the list here and approve it." : "New pipeline: its first run is a dry run that copies nothing. Run it, check the list, then approve it."}</span></small>` : "";
    const paused = halves.filter((x) => x.paused).map((x) => `<small class="off-review bad">${ICONS.bad}<span>Paused itself: ${esc(x.paused.why)}. See the run report below, fix the cause, then turn it back on.</span></small>`).join("");
    return `<div class="off-rule${p.enabled ? "" : " off"}"><span class="off-icon">${ICONS.flow}</span><div class="off-main"><b>${esc(p.name)}${bk ? ` <span class="badge secondary" title="Two-way">⇄ both ways</span>` : ""}</b>${review}${paused}
      <small>${esc(p.from_label)} ${bk ? "⇄" : "→"} ${esc(p.to_label)}</small><small class="muted">${plWhen(p)}${p.enabled ? "" : " · off"}${p.next && p.enabled ? ` · next ${fmtWhen(p.next)}` : ""}</small>
      <small class="muted">${esc(plWhat(p))}</small><small class="muted">${esc(last)}</small></div>
      ${edit ? `<div class="off-acts">${dry.length ? `<button class="btn small" data-pl-see="${esc(dry[0].id)}"${dry.length > 1 ? both : ""}>${ICONS.info}See the list</button><button class="btn small primary" data-pl-ack="${esc(dry[0].id)}"${dry.length > 1 ? both : ""}>${ICONS.ok}Looks right</button>` : ""}
        ${p.trigger.type === "phone" || (dry.length && dry.length === halves.length) ? "" : `<button class="btn small" data-pl-run="${esc(p.id)}"${both}${p.running ? " disabled" : ""}>${ICONS.plane}${rv.length ? "Dry run" : "Run now"}</button>`}
        <button class="btn small ghost" data-pl-edit="${esc(p.id)}">${ICONS.pencil}Edit</button></div>` : ""}</div>`;
  };
  const shown = d.pipelines.filter((p) => !plIsBack(p, d.pipelines));
  $("#main").innerHTML = head + `
    <div class="cols pl-cols"><div class="pl-main">
    <section class="card off-card">${shown.length ? `<div class="off-rules">${shown.map(card).join("")}</div>` : `<p class="muted st-note">${ICONS.info}No ${esc(N("pipelines").toLowerCase())} yet. Start from a template, or make your own.</p>`}</section>
    <div id="plRuns">${plRunsHTML(d)}</div>
    </div><aside class="col-side">
    ${edit && d.templates.length ? `<section class="card pl-tpls"><div class="st-head"><span class="off-badge">${ICONS.star}</span><div class="st-title"><b>Start from a template</b><small>Filled in with what this hub knows.</small></div></div>
      <div class="pl-tpl-row">${d.templates.map((t) => `<button class="pl-tpl" data-pl-tpl="${esc(t.key)}"><b>${esc(t.title)}</b><small>${esc(t.text)}</small></button>`).join("")}</div></section>` : ""}
    </aside></div>`;
  if (edit) plOpenPrefill();
}
// "Back up…" on Storage's Only one copy card opens a new wormhole from that folder.
function plOpenPrefill() {
  const p = state.plPrefill;
  if (!p || isView()) return;
  state.plPrefill = null;
  editPipeline(p, true);
}
function plFolderOptions(sel, needWrite) {
  let h = offFolderOptions(sel, needWrite);
  const drives = (state.pipelines && state.pipelines.drives) || [];
  if (drives.length) h += `<optgroup label="External drives (wherever they're plugged in)">${drives.map((d) => `<option value="@drive:${esc(d.id)}"${sel === "@drive:" + d.id ? " selected" : ""}>${esc(d.name)} (drive)</option>`).join("")}</optgroup>`;
  if (sel && !h.includes(`value="${esc(sel)}"`)) h += `<option value="${esc(sel)}" selected>${esc(sel)}</option>`;
  return h;
}
// opts.host draws the form in the map's side panel instead of a
// sheet; opts.both starts it as a two-way wormhole, opts.canBoth offers that.
function editPipeline(p, fromTemplate, opts = {}) {
  const pl = state.pipelines;
  const isNew = !p || fromTemplate;
  const host = opts.host || null;
  const partner = !isNew && p ? plPartner(p, pl.pipelines) : null;
  const both0 = opts.both != null ? opts.both : !!partner;
  p = Object.assign({ name: "", enabled: true, trigger: { type: "drive" }, sources: [{ share: "", path: "" }], dest: { share: "", path: "" }, action: "copy", kinds: [],
    older_days: 0, min_mb: 0, only_new: true, layout: "keep", conflict: "keep_both", originals: "default", cooldown_min: 60, eject_after: false, notify: true,
    phone: { photos: true, videos: true, from: "all", when: "charging_or_30" } }, JSON.parse(JSON.stringify(p || {})));
  if (!p.sources.length) p.sources = [{ share: "", path: "" }];
  p.name = String(p.name || "").replace(/( \(back\))+$/, "");
  const t = p.trigger;
  const canBoth = opts.canBoth != null ? opts.canBoth : (both0 || p.trigger.type !== "phone");
  const hours = Array.from({ length: 48 }, (_, i) => `${String(i >> 1).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);
  const opt = (list, val) => list.map((x) => `<option value="${esc(x.id)}"${x.id === val ? " selected" : ""}>${esc(x.name)}</option>`).join("");
  const srcRow = (s, i) => `<div class="off-two pl-src" data-i="${i}"><label class="field"><span>${i ? "And from" : "Take files from"}</span><select name="src">${plFolderOptions(s.share, false)}</select></label>
    <label class="field"><span>Folder inside (optional)</span><input name="src_path" value="${esc(s.path)}" placeholder="e.g. Projects"></label></div>`;
  const formHTML = `<form class="off-form" id="plForm">
    <label class="field"><span>Name</span><input name="name" value="${esc(p.name)}" placeholder="Back up to the SSD" maxlength="80"></label>
    ${canBoth ? `<fieldset class="field pl-dir"><span>Direction</span><div class="seg" role="radiogroup" aria-label="Direction">
      <label class="${both0 ? "" : "on"}"><input type="radio" name="both" value="0"${both0 ? "" : " checked"}>One way →</label><label class="${both0 ? "on" : ""}"><input type="radio" name="both" value="1"${both0 ? " checked" : ""}>Both ways ⇄</label></div>
      <small class="muted pl-bothnote">Both ways copies new files in each direction. A file whose name is already on the other side is skipped, so nothing bounces back and forth. Both folders must be read-write.</small></fieldset>` : ""}
    <label class="field"><span>Start it</span><select name="ttype">${PL_TRIGGERS.map(([k, l]) => `<option value="${k}"${t.type === k ? " selected" : ""}>${l}</option>`).join("")}</select></label>
    <div class="pl-t" data-for="drive"><label class="field"><span>Which drive</span><select name="tdrive">${opt(pl.drives, t.drive) || `<option value="">No shared drives yet: approve one under External drives</option>`}</select></label></div>
    <div class="pl-t" data-for="device"><label class="field"><span>Which computer</span><select name="tdev">${opt(pl.computers, t.dev) || `<option value="">No linked computers yet</option>`}</select>
      <small class="muted">Also works for a phone sharing its folders with the hub. Starts each time it connects, at most once per cool-down.</small></label></div>
    <div class="pl-t" data-for="phone"><label class="field"><span>Which phone</span><select name="tphone">${opt(pl.phones, t.dev) || `<option value="">Open the Stargate app on your phone once so it shows here</option>`}</select></label>
      <fieldset class="field"><span>What it sends</span><div class="off-kinds"><label class="chk"><input type="checkbox" name="ph_photos"${p.phone.photos ? " checked" : ""}>Photos</label><label class="chk"><input type="checkbox" name="ph_videos"${p.phone.videos ? " checked" : ""}>Videos</label></div></fieldset>
      <div class="off-two"><label class="field"><span>Which ones</span><select name="ph_from"><option value="all"${p.phone.from === "all" ? " selected" : ""}>Everything on the phone (already there are skipped)</option><option value="new"${p.phone.from === "new" ? " selected" : ""}>Only ones taken from now on</option></select></label>
      <label class="field"><span>When</span><select name="ph_when"><option value="charging_or_30"${p.phone.when === "charging_or_30" ? " selected" : ""}>Charging, or above 30% battery</option><option value="any"${p.phone.when === "any" ? " selected" : ""}>Any time on home Wi-Fi</option></select></label></div>
      <small class="muted">The phone sends them itself over its paired connection; Android decides exactly when background work runs, so it can be a few minutes after you get home. Opening the app runs it straight away. Phone pipelines only copy.</small></div>
    <div class="pl-t" data-for="folder"><div class="off-two"><label class="field"><span>Watch this folder</span><select name="wshare">${plFolderOptions(t.share || "", false)}</select></label>
      <label class="field"><span>Folder inside (optional)</span><input name="wpath" value="${esc(t.path || "")}" placeholder="e.g. Scans"></label></div>
      <label class="field"><span>Wait until new files stop changing for (seconds)</span><input name="settle" type="number" min="5" max="3600" value="${t.settle || 30}"></label>
      <small class="muted">Files already there when you approve it don't count. Linked computers' folders are checked every 30 seconds, this hub's every 10.</small></div>
    <div class="pl-t" data-for="schedule"><div class="off-two"><label class="field"><span>How often</span><select name="when"><option value="daily"${t.when !== "weekly" ? " selected" : ""}>Every day</option><option value="weekly"${t.when === "weekly" ? " selected" : ""}>Every week</option></select></label>
      <div class="off-two tight"><label class="field pl-day"><span>Day</span><select name="day">${DAYS.map((d, i) => `<option value="${i}"${t.day === i ? " selected" : ""}>${d}</option>`).join("")}</select></label>
      <label class="field"><span>At</span><select name="at">${hours.map((h) => `<option${(t.at || "02:00") === h ? " selected" : ""}>${h}</option>`).join("")}</select></label></div></div></div>
    <div class="pl-srcs" id="plSrcs">${p.sources.map(srcRow).join("")}</div>
    <button type="button" class="btn small ghost pl-addsrc" id="plAddSrc">${ICONS.plus}Another folder</button>
    <div class="off-two"><label class="field"><span>Put them in</span><select name="dest">${plFolderOptions(p.dest.share, true)}</select></label>
      <label class="field"><span>Folder inside (optional)</span><input name="dest_path" value="${esc(p.dest.path)}" placeholder="e.g. Backup"></label></div>
    <div class="off-two pl-nophone"><label class="field"><span>Copy or move</span><select name="action"><option value="copy"${p.action === "copy" ? " selected" : ""}>Copy (originals stay)</option><option value="move"${p.action === "move" ? " selected" : ""}>Move (removes originals)</option></select></label>
      <label class="field"><span>Folders at the destination</span><select name="layout"><option value="keep"${p.layout === "keep" ? " selected" : ""}>Keep the folders they were in</option><option value="date"${p.layout === "date" ? " selected" : ""}>Sort by month taken (2026/11)</option><option value="flat"${p.layout === "flat" ? " selected" : ""}>All in one folder</option></select></label></div>
    <fieldset class="field pl-nophone"><span>Which files</span><div class="off-kinds">${OFF_KINDS.map(([k, l]) => `<label class="chk"><input type="checkbox" name="kinds" value="${k}"${p.kinds.includes(k) ? " checked" : ""}>${l}</label>`).join("")}</div>
      <small class="muted">None ticked takes every kind of file.</small></fieldset>
    <div class="off-two pl-nophone"><label class="field"><span>Age</span><select name="older_days">${OFF_AGES.map(([v, l]) => `<option value="${v}"${p.older_days === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="field"><span>Only files this big or bigger (MB)</span><input name="min_mb" type="number" min="0" value="${p.min_mb || 0}"></label></div>
    <label class="off-toggle pl-nophone"><span class="switch"><input type="checkbox" name="only_new"${p.only_new ? " checked" : ""}><span></span></span>Only new or changed files (remembers what it already copied)</label>
    <div class="off-two"><label class="field"><span>If a file with that name is already there</span><select name="conflict"><option value="keep_both"${p.conflict === "keep_both" ? " selected" : ""}>Keep both (adds a number)</option><option value="skip"${p.conflict === "skip" ? " selected" : ""}>Skip it</option><option value="replace"${p.conflict === "replace" ? " selected" : ""}>Replace it (the old one goes to the Recycle Bin)</option></select></label>
      <label class="field"><span>At most once every (minutes)</span><input name="cooldown_min" type="number" min="0" max="10080" value="${p.cooldown_min}"><small class="muted">So a phone dropping off Wi-Fi five times starts one run, not five.</small></label></div>
    <label class="field pl-move"><span>Originals, once the copy is checked</span><select name="originals">
      <option value="default"${p.originals === "default" ? " selected" : ""}>Use that computer's setting (Storage page)</option><option value="trash"${p.originals === "trash" ? " selected" : ""}>Move to its Recycle Bin</option><option value="delete"${p.originals === "delete" ? " selected" : ""}>Delete straight away</option></select></label>
    <label class="off-toggle pl-eject"><span class="switch"><input type="checkbox" name="eject_after"${p.eject_after ? " checked" : ""}><span></span></span>Eject the drive when it's done (if nothing failed)</label>
    <label class="off-toggle"><span class="switch"><input type="checkbox" name="notify"${p.notify ? " checked" : ""}><span></span></span>Tell me when it starts and finishes</label>
    <label class="off-toggle"><span class="switch"><input type="checkbox" name="enabled"${p.enabled ? " checked" : ""}><span></span></span>Pipeline is on</label>
    <p class="hint">${ICONS.shield}A new or changed pipeline does a dry run first and only runs for real once you approve it with your PIN. Files arriving on a computer go through the landing zone's virus check.</p>
    <div class="row-actions">${isNew ? "" : `<button type="button" class="btn ghost danger" id="plDelete">${ICONS.trash}Delete</button>${p.only_new ? `<button type="button" class="btn ghost" id="plReset" data-tip="Forget what it already copied, so everything counts as new">Start over</button>` : ""}`}<span class="grow"></span>
      <button type="button" class="btn" id="plCancel">Cancel</button><button class="btn primary">${isNew ? (host ? "Create wormhole" : "Create pipeline") : "Save"}</button></div></form>`;
  let body;
  if (host) { host.innerHTML = formHTML; body = host; } else body = openSheet(isNew ? "New pipeline" : "Edit pipeline", formHTML);
  const finish = (out) => { if (host) { if (opts.onDone) opts.onDone(out); } else { closeSheet(); renderPipelines(); } };
  const cancel = () => { if (host) { if (opts.onCancel) opts.onCancel(); } else closeSheet(); };
  const f = body.querySelector("#plForm");
  const show = () => {
    const ty = f.ttype.value;
    f.querySelectorAll(".pl-t").forEach((x) => { x.hidden = x.dataset.for !== ty; });
    f.querySelector(".pl-day").hidden = f.when.value !== "weekly";
    const phone = ty === "phone";
    f.querySelectorAll(".pl-nophone, .pl-srcs, .pl-addsrc").forEach((x) => { x.hidden = phone; });
    $("#plSrcs").hidden = phone || ty === "folder"; f.querySelector("#plAddSrc").hidden = phone || ty === "folder";
    f.querySelector(".pl-move").hidden = phone || f.action.value !== "move";
    f.querySelector(".pl-eject").hidden = !(ty === "drive" || /@drive:/.test(f.dest.value));
    const both = !!(f.both && f.both.value === "1") && !phone;
    if (f.both) {
      f.querySelector(".pl-dir").hidden = phone;
      f.querySelectorAll(".pl-dir .seg label").forEach((x) => x.classList.toggle("on", x.querySelector("input").checked));
      if (both) { f.action.value = "copy"; if (f.conflict.value === "keep_both") f.conflict.value = "skip"; while (f.querySelectorAll(".pl-src").length > 1) f.querySelector(".pl-src:last-child").remove(); }
      f.action.closest("label").hidden = both;
      f.conflict.querySelector('[value="keep_both"]').disabled = both;
      f.querySelector("#plAddSrc").hidden = f.querySelector("#plAddSrc").hidden || both;
      f.querySelector(".pl-move").hidden = f.querySelector(".pl-move").hidden || both;
    }
  };
  show();
  f.addEventListener("change", show);
  body.querySelector("#plAddSrc").addEventListener("click", () => {
    const n = f.querySelectorAll(".pl-src").length;
    if (n >= 10) return;
    $("#plSrcs").insertAdjacentHTML("beforeend", srcRow({ share: "", path: "" }, n));
  });
  const read = () => {
    const ty = f.ttype.value;
    const trig = { type: ty };
    if (ty === "drive") trig.drive = f.tdrive.value;
    if (ty === "device") trig.dev = f.tdev.value;
    if (ty === "phone") trig.dev = f.tphone.value;
    if (ty === "folder") Object.assign(trig, { share: f.wshare.value, path: f.wpath.value.trim(), settle: +f.settle.value || 30 });
    if (ty === "schedule") Object.assign(trig, { when: f.when.value, day: +f.day.value, at: f.at.value });
    const sources = ty === "folder" ? [] : [...f.querySelectorAll(".pl-src")].map((r) => ({ share: r.querySelector("[name=src]").value, path: r.querySelector("[name=src_path]").value.trim() })).filter((s) => s.share);
    return { id: fromTemplate ? undefined : p.id, name: f.name.value.trim(), trigger: trig, sources, dest: { share: f.dest.value, path: f.dest_path.value.trim() },
      action: f.action.value, layout: f.layout.value, kinds: [...f.querySelectorAll("[name=kinds]:checked")].map((x) => x.value), older_days: +f.older_days.value,
      min_mb: +f.min_mb.value || 0, only_new: f.only_new.checked, conflict: f.conflict.value, cooldown_min: +f.cooldown_min.value || 0, originals: f.originals.value,
      eject_after: f.eject_after.checked, notify: f.notify.checked, enabled: f.enabled.checked,
      phone: { photos: f.ph_photos.checked, videos: f.ph_videos.checked, from: f.ph_from.value, when: f.ph_when.value } };
  };
  body.querySelector("#plCancel").addEventListener("click", cancel);
  const del = body.querySelector("#plDelete");
  if (del) del.addEventListener("click", async () => {
    if (!await confirmDialog(partner ? "Delete this two-way wormhole?" : "Delete this pipeline?", `${partner ? "Both directions are deleted. " : ""}Files it already copied or moved stay where they are.`, "Delete", true)) return;
    await postJSON("/api/pipelines/delete", { id: p.id }).catch((err) => toast(err.message, { type: "error" }));
    finish(null);
  });
  const reset = body.querySelector("#plReset");
  if (reset) reset.addEventListener("click", async () => {
    if (!await confirmDialog("Start over?", "It forgets which files it already copied, so its next run takes everything that matches again (files already at the destination are recognised and skipped).", "Start over")) return;
    await postJSON("/api/pipelines/reset", { id: p.id }).catch((err) => toast(err.message, { type: "error" }));
    toast("It will treat every file as new next time", { type: "success" });
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const both = !!(f.both && f.both.value === "1") && f.ttype.value !== "phone";
    try {
      const out = both || partner || host ? await postJSON("/api/pipelines/pair", { pipeline: read(), both })
        : await postJSON("/api/pipelines/save", { pipeline: read() });
      const word = host || both || partner ? "Wormhole" : "Pipeline";
      const acked = out.pipeline.acked && (!out.back || out.back.acked);
      toast(isNew ? `${word} created` : `${word} saved`, { type: "success", desc: acked ? "No changes to what it does, so it stays approved." : out.pipeline.trigger.type === "phone" ? "The phone does a dry run next time it's home. Check it here, then approve." : `Next: run it once as a dry run${both ? " (each way)" : ""}, check the list and approve it.` });
      finish(out);
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
// "Add to the wormhole map" in the file browser's menus
function wmPlace(share) { return !!share && !["@pc", "@inbox"].includes(share) && !String(share).startsWith("@guest"); }
async function wmAdd(share, path) {
  try {
    await wmLib();
    const added = await WormMap.addFromBrowser(share, path);
    toast(added ? "Added to the wormhole map" : "Already on the wormhole map", { type: added ? "success" : "info", desc: "Drag from it to another folder to make a wormhole.",
      action: { label: "Open the map", fn: () => { localSet("plView", "map"); location.hash = "#/pipelines"; } } });
  } catch (err) { toast(err.message || "Couldn't add it", { type: "error" }); }
}
function showPipelineList(rep, rep2) {
  const one = (r) => `<p class="hint">${r.files.toLocaleString()} file${r.files === 1 ? "" : "s"}, ${fmtSize(r.bytes)}, from ${esc(r.from || "")} to ${esc(r.to || "")}. Nothing was copied.${r.files > r.list.length ? ` The first ${r.list.length} are listed.` : ""}${(r.offline || []).length ? ` Not connected at the time: ${esc(r.offline.join(", "))}.` : ""}</p>
    <div class="rows">${r.list.map(([p, sz]) => `<div class="row"><span class="nm">${esc(p)}</span><span class="num muted">${fmtSize(sz)}</span></div>`).join("")}</div>`;
  openSheet(`${rep.name.replace(/ \(back\)$/, "")}: what it would do`, rep2 ? `<h3 class="wm-h3">There</h3>${one(rep)}<h3 class="wm-h3">Back</h3>${one(rep2)}` : one(rep));
}
document.addEventListener("click", async (e) => {
  const pl = state.pipelines;
  const vw = e.target.closest("[data-pl-view]");
  if (vw) { localSet("plView", vw.dataset.plView); if (window.WormMap) WormMap.unmount(); return renderPipelines(); }
  // a two-way wormhole: act on both halves
  const halves = (el) => { const p = pl.pipelines.find((x) => x.id === el.dataset.plSee || x.id === el.dataset.plAck || x.id === el.dataset.plRun); const o = p && el.dataset.plBoth ? plPartner(p, pl.pipelines) : null; return [p, o].filter(Boolean); };
  if (e.target.closest("[data-pl-new]")) return editPipeline(null);
  const tp = e.target.closest("[data-pl-tpl]");
  if (tp) return editPipeline(pl.templates.find((t) => t.key === tp.dataset.plTpl).pipeline, true);
  const ed = e.target.closest("[data-pl-edit]");
  if (ed) return editPipeline(pl.pipelines.find((p) => p.id === ed.dataset.plEdit));
  const see = e.target.closest("[data-pl-see]");
  if (see) { const reps = halves(see).filter((x) => x.dry_report).map((x) => x.dry_report); if (reps.length) showPipelineList(reps[0], reps[1]); return; }
  const rep = e.target.closest("[data-pl-report]");
  if (rep) { const r = pl.reports.find((x) => x.id === rep.dataset.plReport); if (r) showPipelineList(r); return; }
  const ack = e.target.closest("[data-pl-ack]");
  if (ack) {
    try {
      for (const x of halves(ack).filter((y) => y.needs_review && y.dry_report)) await postJSON("/api/pipelines/ack", { id: x.id });
      toast("Approved", { type: "success", desc: "It now runs on its own. Every run leaves a report on this page." }); renderPipelines();
    }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  const run = e.target.closest("[data-pl-run]");
  if (run) {
    run.disabled = true;
    for (const p of halves(run)) {
      try {
        const out = await postJSON("/api/pipelines/run", { id: p.id });
        if (!out.job && p.needs_review) toast("Dry run done: nothing was copied", { type: "info", desc: "Check the list, then press Looks right to let it run on its own." });
        else if (out.job) { toast(`Running ${p.name}`, { type: "success", desc: `${out.job.files_total || ""} ${fmtSize(out.job.bytes_total)} to ${out.job.to_label}`, action: { label: "View", fn: () => { location.hash = "#/transfers"; } } }); pollJobs(); }
        else toast(`Nothing new to do: ${p.name}`, { type: "info", desc: "Everything it would copy is already there." });
      } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    }
    renderPipelines();
  }
});



/* ------------------------------------------------------------ remote computers */

// A remote computer (a cloud VM) can't accept connections, so it dials out to
// this hub over the overlay and keeps that channel open. It shares one
// read-only folder and one Inbox that takes files but never shows them.
function isDeposit(share) {
  if (!isRemote(share)) return false;
  const [, id, ...rest] = share.split(":");
  const l = ((state.info && state.info.links) || []).find((x) => x.id === id);
  return !!(l && (l.deposit || []).includes(rest.join(":")));
}
function renderDeposit(share) {
  const name = share.split(":").slice(2).join(":"), dev = deviceOf(share);
  $("#toolbar").hidden = true;
  $("#uploadFab").hidden = isView() || !writable(share);
  $("#folderStats").textContent = "";
  $("#main").innerHTML = emptyState(ICONS.upload, `${esc(name)} on ${esc(dev ? dev.name : "the remote computer")}: send files here`,
    "This Inbox takes files but never shows them, not even the ones you just sent. Each file is virus-checked on that computer before it's put in. If a name is already taken there, yours gets a number added: nothing is ever replaced. If the connection drops mid-way, the file is marked interrupted and isn't sent again by itself.",
    isView() || !writable(share) ? (dev && !dev.online ? "<p class=\"hint\">That computer is offline right now.</p>" : "") : `<button class="btn primary" data-act="deposit-pick">${ICONS.upload}Choose files to send</button>`);
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-act='deposit-pick']")) return;
  const inp = document.createElement("input");
  inp.type = "file"; inp.multiple = true;
  inp.addEventListener("change", () => enqueue([...inp.files], { share: state.share, path: "" }));
  inp.click();
});
const TAILNET_HALF = { present: "on the tailnet", absent: "not on the tailnet", unknown: "unknown (this PC's tailnet is down)", "not-seen": "hasn't connected yet" };
const CERT_WORD = { "waiting-for-approval": "waiting for approval", active: "active", revoked: "revoked" };
const HALF_WORD = { revoked: "revoked", removed: "removed", "still-present": "still on the tailnet", unknown: "can't check (tailnet down)", "still-accepted": "still accepted" };
async function paintRemote() {
  const box = $("#remoteBox");
  let r;
  try { r = await api("/api/remote"); }
  catch (err) { if (box) box.innerHTML = `<p class="hint">Couldn't read the remote channel's state: ${esc(err.message)}</p>`; return; }
  if (!$("#remoteBox")) return;
  const o = r.overlay || {}, co = o.coordinator || {};
  const half = (h, okWord) => `<span class="badge ${h === okWord ? "secondary" : "warn"}">${esc(HALF_WORD[h] || h)}</span>`;
  $("#remoteBox").innerHTML = `<p class="hint">These computers can't accept a connection, so each one dials out to this hub over the tailnet and keeps that channel open. Nothing is opened to the internet, and the channel listens on this PC's tailnet address only.</p>
    <div class="rows">
      <div class="row rc-row"><span class="nm">Channel</span><span class="meta num">${r.listening ? `<span class="badge secondary">listening</span> ${esc(r.address)}:${esc(String(r.port))} only` : `<span class="badge warn">not listening</span> ${esc(r.problem || "")}`}</span></div>
      <div class="row rc-row"><span class="nm">Tailnet on this PC</span><span class="meta">${o.up ? `<span class="badge secondary">up</span>` : `<span class="badge warn">down: remote computers show as offline</span>`} <b>${esc(co.label || "unknown coordinator")}</b>${co.kind === "tailscale" ? " · Tailscale Inc. sees which devices are on the tailnet and when they connect (never file contents)" : ""}</span></div>
      ${o.key_problem ? `<div class="row rc-row"><span class="nm">This PC's tailnet key</span><span class="meta"><span class="badge warn">${esc(o.key_problem)}</span></span></div>` : ""}
    </div>
    <div class="rows">${r.computers.map((l) => `<div class="row dev-row"><span class="nm">${esc(l.name)} <small class="muted">${esc(l.id)}</small>
        <br><small class="meta">${l.pending ? (l.waiting_online ? "Linked and calling in: waiting for your approval" : "Linked: waiting for your approval") : (l.online ? "Remote (outbound channel) · online" : "Remote computer offline")}
        · Certificate: ${esc(CERT_WORD[l.cert] || l.cert)} · Tailnet: ${esc(TAILNET_HALF[l.overlay] || l.overlay)}${l.overlay_name ? " (" + esc(l.overlay_name) + ")" : ""}</small>
        <br><small class="meta">${(l.shares || []).map((n) => `${esc(n)} (${(l.deposit || []).includes(n) ? "takes files, never shows them" : "read only"})`).join(", ") || (l.pending ? "Its folders show once you approve it" : "Its folders show when it's on")}</small></span>
        <span class="dev-ctl">${l.pending ? `<button class="btn primary" data-remote-approve="${esc(l.id)}" data-name="${esc(l.name)}">Approve</button>` : ""}
        <button class="btn ghost danger" data-remote-remove="${esc(l.id)}" data-name="${esc(l.name)}">Remove remote access</button></span></div>`).join("") || `<p class="hint">No remote computers yet.</p>`}</div>
    ${r.removed.length ? `<h3>Removed</h3><div class="rows">${r.removed.slice().reverse().map((x) => `<div class="row rc-row"><span class="nm">${esc(x.name || x.id)}<br><small class="meta">${fmtStamp(x.at)}</small></span>
        <span class="meta">Certificate ${half(x.cert, "revoked")} · Tailnet node ${half(x.overlay, "removed")}</span></div>`).join("")}</div>
      ${r.removed.some((x) => x.overlay !== "removed") ? `<p class="hint">A tailnet node that isn't confirmed removed still needs removing: ask the VM's owner to disconnect it from the tailnet on the VM platform, or remove it in the Tailscale admin console (Machines › the VM › Remove). This page checks again each time you open it.</p>` : ""}` : ""}
    <div id="remoteLinkBox"></div>
    <p><button class="btn" id="remoteNew">Link a remote computer</button></p>`;
  $("#remoteNew").addEventListener("click", async () => {
    try {
      const x = await postJSON("/api/remote/new", {});
      $("#remoteLinkBox").innerHTML = `<div class="setup"><h3>On the remote computer</h3><ol>
        <li>Set it up with <b>deploy/vm-outbound/setup-vm.sh</b> (its two folders, the proxy, the virus scanner).</li>
        <li>Run this once, within 10 minutes:<span class="copyrow"><input readonly id="remoteCode" value="${esc(x.command)}"><button class="btn" data-copy="remoteCode">Copy</button></span></li>
        <li>Come back here and click <b>Approve</b> next to it. Until you do, this hub asks it for nothing.</li></ol></div>`;
      $("#remoteLinkBox [data-copy]").addEventListener("click", async () => {
        const inp = $("#remoteCode");
        try { await navigator.clipboard.writeText(inp.value); toast("Copied"); } catch { inp.select(); toast("Selected. Press Ctrl+C to copy."); }
      });
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}
document.addEventListener("click", async (e) => {
  const a = e.target.closest("[data-remote-approve]");
  if (a) {
    if (!await confirmDialog(`Approve ${a.dataset.name}?`, "From its next call this hub can browse its read-only folder and send files to its Inbox. Only approve a computer you just linked yourself.", "Approve")) return;
    try { await postJSON("/api/remote/approve", { id: a.dataset.remoteApprove }); toast("Approved"); state.info = await api("/api/shares").catch(() => state.info); paintRemote(); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  const b = e.target.closest("[data-remote-remove]");
  if (!b) return;
  if (!await confirmDialog(`Remove ${b.dataset.name}'s remote access?`, "Its certificate stops working at once and its channel is closed. Its tailnet node is then checked: if it's still there, you'll see what's left to do.", "Remove access", true)) return;
  try {
    const r = await postJSON("/api/remote/remove", { id: b.dataset.remoteRemove });
    const ok = r.cert === "revoked" && r.overlay === "removed";
    toast(ok ? "Remote access removed" : "Removed here, but one half isn't confirmed", { type: ok ? "success" : "error", desc: `Certificate: ${r.cert}. Tailnet node: ${r.overlay}.` });
    state.info = await api("/api/shares").catch(() => state.info);
    paintRemote();
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
});

/* ------------------------------------------------------------ How a sign-in was counted */

// Says plainly whether this browser became a new device or is one already
// paired, so the device count never grows by surprise.
function signInToast(d) {
  if (!d) return toast("Signed in.");
  const on = d.on ? ` on ${d.on}` : "";
  if (d.outcome === "new") toast(`Added as a new device: ${d.name}${on}`, { type: "success", desc: "You'll see it under Devices. Signing in again from this browser keeps it the same device." });
  else if (d.outcome === "reused") toast(`Signed in as ${d.name}${on}`, { desc: "This browser on this computer was already paired, so no new device was added." });
  else toast(`Welcome back: ${d.name}`, { desc: "Same device as before; nothing new was added." });
}

/* ------------------------------------------------------------ This PC */

function pcHeader() {
  if (state.share !== "@pc") return "";
  const places = (state.info && state.info.pc_places) || [];
  return `<div class="pc-head"><p class="hint">${ICONS.lock}<span><b>This PC</b> shows every folder on this computer, to you, in a browser on this computer only. Phones, linked computers and other browsers can't open it.
    Deleted files go to this computer's Recycle Bin.</span></p>
    <div class="pc-places">${places.map((p) => navLink("@pc", p.rel, `${p.kind === "drive" ? ICONS.drive : ICONS.folder}<span>${esc(p.name)}</span>`, "chip-place" + (state.path === p.rel ? " on" : ""))).join("")}
    <button type="button" class="chip-place chip-recheck" data-pc-recheck title="Plugged in a drive? Look for drives again">${ICONS.refresh}<span>Check drives again</span></button></div></div>`;
}
// Drives are remembered (and looked at again quietly every couple of
// minutes), so opening This PC doesn't wait on them. This asks right now.
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-pc-recheck]");
  if (!b) return;
  b.disabled = true;
  try {
    state.info = await api("/api/shares?pc_refresh=1");
    renderSide();
    if (state.share === "@pc") await render();
    toast("Drives checked", { type: "success" });
  } catch (err) { toast(err.message || "Couldn't check the drives", { type: "error" }); }
  finally { b.disabled = false; }
});

/* ------------------------------------------------------------ Text files */

const EDIT_EXT = new Set(("txt md markdown csv tsv json jsonc xml yml yaml toml ini cfg conf log py pyw js mjs ts tsx jsx css scss less html htm svg sh bash zsh bat cmd ps1 psm1 " +
  "c h cpp hpp cc java kt cs go rs rb php pl lua sql r m swift gradle properties env gitignore gitattributes editorconfig dockerfile makefile tex bib srt vtt nfo diff patch").split(" "));
function isEditable(f) {
  if (!f || f.dir || isRemote(f.share)) return false;
  const n = f.name.toLowerCase(), ext = n.includes(".") ? n.split(".").pop() : n;
  return (EDIT_EXT.has(ext) || ["readme", "license"].includes(n)) && (f.size || 0) <= 2 * 1024 * 1024;
}
async function newTextFile() {
  if (!state.share || isRemote(state.share)) return toast("New files can be made on this hub (and This PC) for now.");
  const name = await promptDialog("New text file", "New text file.txt", "Create", `In ${destLabel(destOf(state.share, state.path))}. Ends in .txt, .md, .csv…`);
  if (!name) return;
  try {
    const r = await postJSON("/api/text/new", { share: state.share, path: state.path, name });
    const f = decorate({ ...r.entry }, state.share, state.path);
    toast(`Created “${f.name}”`, { type: "success" });
    await render();
    openEditor(shown(f.key) || f);
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
}
// The editor: the file's text in a plain text box, saved through the same
// virus check as any arrival. The first save keeps the version from before
// in the Trash (or this computer's Recycle Bin for This PC).
async function openEditor(f) {
  if (!f || !f.id) return;
  let doc;
  try { doc = await postJSON("/api/text/open", { id: f.id }); }
  catch (err) { return toast(err.message || "Couldn't open it", { type: "error" }); }
  if (!$("#viewer").hidden) vCleanup();
  state.vList = [f]; state.vIndex = 0; state.vSource = null;
  if ($("#viewer").hidden) {
    $("#viewer").hidden = false;
    document.body.style.overflow = "hidden";
    history.pushState({ ...(history.state || {}), viewer: true }, "", "#/browse");
  }
  $("#vName").textContent = f.name;
  $("#vCount").textContent = "";
  $("#vPrev").hidden = $("#vNext").hidden = true;
  $("#vMeta").textContent = `Editing · ${esc(shareLabel(f.share))}`;
  $("#vFull").hidden = true;
  const stage = $("#vStage");
  stage.className = "v-stage is-doc";
  let saved = doc.text, stamp = doc.stamp, first = true, wrap = localGet("edWrap") !== "0";
  const tools = `<button class="btn primary small" data-ed="save">${ICONS.save}Save</button><span class="ed-state" aria-live="polite">Saved</span>
    <label class="menu-check v-wrap"><span class="switch"><input type="checkbox" data-ed="wrap"${wrap ? " checked" : ""}><span></span></span>Wrap lines</label>
    <span class="grow"></span><span class="v-note">${doc.newline === "\r\n" ? "Windows line endings" : "Unix line endings"} · UTF-8 · Ctrl+S saves</span>
    <button class="btn small" data-ed="close">Close</button>`;
  const d = vDoc(stage, tools, `<textarea class="ed-text${wrap ? " wrap" : ""}" spellcheck="false" aria-label="Text of ${esc(f.name)}"></textarea>`, "v-src v-edit");
  const ta = d.querySelector("textarea"), st = d.querySelector(".ed-state");
  ta.value = doc.text;
  ta.readOnly = !doc.writable;
  if (!doc.writable) st.textContent = "Read only";
  setTimeout(() => ta.focus(), 30);
  const dirty = () => ta.value !== saved;
  const paint = () => { if (doc.writable) { st.textContent = dirty() ? "Unsaved changes" : "Saved"; st.classList.toggle("dirty", dirty()); } };
  ta.addEventListener("input", paint);
  ta.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); }
    if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); const a = ta.selectionStart; ta.setRangeText("\t", a, ta.selectionEnd, "end"); paint(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  });
  async function save(force) {
    if (!doc.writable) return;
    st.textContent = "Saving…";
    try {
      const r = await postJSON("/api/text/save", { id: f.id, text: ta.value, stamp, newline: doc.newline, bom: doc.bom, keep_original: first, force: !!force });
      saved = ta.value; stamp = r.stamp; first = false; f.size = r.size; f.mtime = r.mtime;
      paint();
      return true;
    } catch (err) {
      paint();
      if (err.data && err.data.changed) {
        if (await confirmDialog("This file changed since you opened it", "Something else saved it meanwhile. Save yours over it? (The other version goes to the Trash.)", "Save mine", true)) return save(true);
        return false;
      }
      if (err.message) toast(err.message, { type: "error", desc: err.data && err.data.landing ? "Nothing was changed in the file." : "" });
      return false;
    }
  }
  async function close() {
    if (dirty() && doc.writable) {
      const ok = await openDialog({ title: "Save your changes?", text: `“${f.name}” has changes that aren't saved.`, ok: "Save", danger: false });
      if (ok) { if (!await save()) return; }
      else if (!await confirmDialog("Close without saving?", "Your changes are lost.", "Discard changes", true)) return;
    }
    state.vEditor = null;
    closeViewer();
    if (state.share && !parseHash().page) render();
  }
  d.querySelector("[data-ed='save']").addEventListener("click", () => save());
  d.querySelector("[data-ed='close']").addEventListener("click", close);
  d.querySelector("[data-ed='wrap']").addEventListener("change", (e) => { wrap = e.target.checked; localSet("edWrap", wrap ? "1" : "0"); ta.classList.toggle("wrap", wrap); });
  state.vEditor = { close, dirty };
  const vBottom = document.querySelector("#viewer .viewer-bottom");
  if (vBottom) vBottom.hidden = true;  // one Save only: the editor's
  state.vClean = () => { state.vEditor = null; if (vBottom) vBottom.hidden = false; };
}

/* ------------------------------------------------------------ This computer (the hub's own controls) */
// Everything the old Stargate window had, in the browser: the connection
// switch, shared folders, privacy switches, start at sign-in, stopping the hub.
// Only a browser on the hub computer itself gets here (the server checks).
let compSeq = 0;
// The Smart search setting's line: off, getting ready, how far it got, or why it can't.
function smartLine(sm) {
  if (!sm || sm.state === "off") return "Off. Find photos by what's in them, like “dog on the beach”. Downloads about 630 MB once; everything stays on this PC.";
  const waits = (sm.waiting || []).map((n) => `${esc(n)} needs Stargate 17.29`)
    .concat((sm.offline || []).map((n) => `${esc(n)} is offline: its photos wait`));
  return [esc(sm.message || (sm.state === "ready" ? "Ready" : "Getting ready")), ...waits].join(" · ") + (sm.state === "error" ? " Turn it off and on to try again." : "");
}
// The Text in photos and scans setting's line, the same way.
function ocrLine(oc, docs) {
  if (!oc || oc.state === "off") return `Off. Search finds the words in screenshots, receipts, signs and notes${docs ? ", and in scanned PDFs" : ""}. Downloads about 115 MB once; everything stays on this PC.`;
  const waits = (oc.waiting || []).map((n) => `${esc(n)} needs this version of Stargate`)
    .concat((oc.offline || []).map((n) => `${esc(n)} is offline: its photos wait`));
  const pdf = oc.state === "ready" && !docs ? " Scanned PDFs are read too while Search inside documents is on." : "";
  return [esc(oc.message || (oc.state === "ready" ? "Ready" : "Getting ready")), ...waits].join(" · ") + pdf + (oc.state === "error" ? " Turn it off and on to try again." : "");
}
const bgWorking = (x) => !!x && (x.state === "setting up" || (x.state === "ready" && x.done < x.total));
// While they get ready or work through the photos, the lines keep up (only the lines: the page isn't redrawn).
function smartWatch(seq) {
  clearTimeout(state.smartTimer);
  state.smartTimer = setTimeout(async () => {
    if (seq !== compSeq || parseHash().page !== "computer") return;
    let s; try { s = await api("/api/local/status"); } catch { return smartWatch(seq); }
    if (seq !== compSeq) return;
    const t = $("#smartTxt"), o = $("#ocrTxt");
    if (!t && !o) return;
    if (t) t.innerHTML = smartLine(s.smart);
    if (o) o.innerHTML = ocrLine(s.ocr, s.index_contents);
    if (bgWorking(s.smart) || bgWorking(s.ocr)) smartWatch(seq);
  }, 3000);
}
async function renderComputer() {
  const seq = ++compSeq;
  if (!$("#main").querySelector(".comp")) $("#main").innerHTML = `<div class="page-head"><div><h1>This computer</h1><p>Loading…</p></div></div>` + skeleton("list");
  let s;
  try { s = await api("/api/local/status"); } catch (err) { $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't load this computer's settings", esc(err.message), `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`); return; }
  if (seq !== compSeq || parseHash().page !== "computer") return;
  if (!s.here) {
    $("#main").innerHTML = emptyState(ICONS.lock, "Only on the Gateway itself", "These controls open only in a browser on the hub computer, so nobody on the network can change them. On that computer, run Stargate (start-windows.bat) and it opens here signed in.");
    return;
  }
  state.comp = s;
  smartWatch(seq);
  const sw = (key, on, title, text, dis = false) => `<label class="set-sw${dis ? " dis" : ""}"><span class="set-txt"><b>${title}</b><small>${text}</small></span>
    <span class="switch"><input type="checkbox" data-comp-set="${key}"${on ? " checked" : ""}${dis ? " disabled" : ""}><span></span></span></label>`;
  const c = s.counts;
  const folder = (x) => `<div class="row comp-folder${x.missing ? " ro" : ""}"><span class="thumb">${ICONS.folder}</span>
      <span class="nm"><b>${esc(x.name)}</b>${x.upload ? ` <span class="badge outline">${ICONS.upload}Arrivals land here</span>` : ""}<small class="where">${esc(x.path)}${x.missing ? " · can't be found" : ""}</small></span>
      <span class="badge${x.readonly ? " secondary" : ""}">${x.readonly ? ICONS.lock + "Read only" : ICONS.pencil + "Read-write"}</span>
      ${x.limit ? `<span class="meta" title="Size limit">≤ ${fmtSize(x.limit)}</span>` : ""}
      <button class="icon-btn small" data-comp-folder="${esc(x.name)}" aria-label="Change ${esc(x.name)}" data-tip="Change">${ICONS.pencil}</button></div>`;
  const shortcut = (href, icon, title, sub, warn) => `<a class="alert${warn ? " warn" : ""}" href="${href}">${icon}<span><b>${title}</b><small>${sub}</small></span></a>`;
  $("#main").innerHTML = `<div class="comp">
    <div class="page-head"><div><h1>This computer</h1>${lede(`Settings for ${esc(s.name || "this hub")}, the Gateway. Only a browser on this PC can open this page.`)}</div></div>

    <section class="card conn-card ${s.online ? "on" : "off"}">
      <span class="conn-orb" aria-hidden="true">${ICONS.hub}</span>
      <div class="conn-txt"><b>${s.online ? "Connected" : "Disconnected"}</b>
        <small>${s.online ? `Your phones and linked computers can reach Stargate on this network${s.urls && s.urls.length ? ` at <span class="num">${s.urls.map(esc).join(", ")}</span>` : ""}.`
          : "Stargate is still running, but only this computer can open it. Phones, linked computers and the network drive can't reach it until you connect again."}</small></div>
      <button class="btn ${s.online ? "" : "primary"} conn-btn" data-comp-conn="${s.online ? "0" : "1"}">${s.online ? "Disconnect" : "Connect"}</button>
    </section>

    <div class="comp-grid">
      <section class="card comp-sec">
        <div class="comp-h"><h2>Shared folders</h2><button class="btn small primary" data-comp-add>${ICONS.folderPlus}Add a folder…</button></div>
        <p class="muted">Your devices can open these. Everything else on this PC stays private.</p>
        <div class="rows">${s.shares.length ? s.shares.map(folder).join("") : `<p class="muted pad">No folders yet.</p>`}</div>
      </section>

      <section class="card comp-sec">
        <h2>Shortcuts</h2>
        <div class="comp-links">
          ${shortcut("#/add-device", ICONS.phone, esc(N("pair")), "Show a code to scan")}
          ${shortcut("#/devices", ICONS.link, "Devices", `${c.links} linked computer${c.links === 1 ? "" : "s"} (${c.online_links} online) · ${c.shuttles} shuttle${c.shuttles === 1 ? "" : "s"} · ${c.here} browser${c.here === 1 ? "" : "s"} here${c.no_cert ? ` · ${c.no_cert} without a certificate` : ""}`, c.no_cert > 0)}
          ${shortcut("#/drives", ICONS.usb, `Cargo pods · ${c.drives}`, c.new_drives ? `${c.new_drives} new, not shared yet` : "External drives", c.new_drives > 0)}
          ${shortcut("#/pipelines", ICONS.flow, `Wormholes · ${c.pipelines}`, c.paused ? `${c.paused} paused` : "Automatic copies between folders")}
          ${shortcut("#/landing", ICONS.shield, "Airlock", c.held ? `${c.held} file${c.held === 1 ? "" : "s"} held back` : `Virus check: ${esc(s.scanner || "none found")}`, c.held > 0)}
        </div>
      </section>

      <section class="card comp-sec">
        <h2>Privacy and features</h2>
        ${sw("network_drive", s.network_drive, "Network drive", s.network_drive ? (s.drive_running ? `Running on port ${s.drive_port}. Open it from File Explorer.` : "On, but not running right now.") : "Off. Map your folders as a drive letter on other computers.")}
        ${sw("index_contents", s.index_contents, "Search inside documents", "Search finds words inside documents. The index stays on this PC.")}
        ${sw("places", s.places, "Places", s.places ? "Photos are grouped by the town they were taken in (Search › Places). Positions and names stay in this PC's index; nothing is sent anywhere. Turning this off forgets them." : "Off. Turn on to group photos by where they were taken, worked out on this PC from its own list of towns.")}
        ${sw("keep_medium", s.keep_medium, "Keep medium images", s.keep_medium ? "Photos open at once: screen-size copies are kept, encrypted (about 15% of the photos' size). Turning this off deletes them." : "Off. Photos are resized each time you open them.")}
        ${sw("smart", s.smart && s.smart.state !== "off", "Smart search", `<span id="smartTxt">${smartLine(s.smart)}</span>`)}
        ${sw("ocr", s.ocr && s.ocr.state !== "off", "Text in photos and scans", `<span id="ocrTxt">${ocrLine(s.ocr, s.index_contents)}</span>`)}
        ${sw("client_certs", s.client_certs, "Device certificates", "Anything without its own certificate is refused. Leave on.")}
        ${sw("keep_awake", s.keep_awake, "Keep awake during work", keepAwakeLine(s), !(s.keep_awake_now && s.keep_awake_now.supported) && !s.keep_awake)}
        ${sw("versions", s.versions, "Keep older versions", s.versions ? `A file replaced or saved over keeps the one before for ${s.versions_days || 30} days (Info › Versions)${s.versions_usage && s.versions_usage.count ? `: ${s.versions_usage.count.toLocaleString()} kept, ${fmtSize(s.versions_usage.size)}` : ""}.` : "Off. A replaced file goes to the Recycle Bin instead.")}
        ${sw("guard", s.guard, "Pause a device that changes lots of files", s.guard ? `A device whose network drive saves over, renames or deletes ${s.guard_files || 200} files in ${s.guard_minutes || 5} minutes is paused until you allow it again.` : "Off. A program gone wrong on another computer can change every file on the drive.")}
        ${sw("pc_view", s.pc_view, "This PC", "Browse every folder on this PC, in this browser only.")}
        ${sw("autostart", s.autostart, "Start when I sign in", "Runs in the background from sign-in.")}
        ${s.sendto_ok ? sw("sendto", s.sendto, "Send to Stargate", "Right-click files in File Explorer › Send to › Stargate puts them in your upload folder here, through the virus check.") : ""}
        ${sw("clipboard_sync", s.clipboard_sync, "Portals with this computer's clipboard", s.clipboard_ok ? "Text you copy here appears on your other devices, and back." : "This PC has no clipboard Stargate can use.", !s.clipboard_ok && !s.clipboard_sync)}
      </section>

      <section class="card comp-sec">
        <h2>Security</h2>
        <div class="set-act"><span class="set-txt"><b>Trust Stargate's certificate</b><small>No more “Not secure” warning here.${s.trust_auto ? "" : " Added by hand on this system."}</small></span><button class="btn small" data-comp-trust>${ICONS.shield}Trust</button></div>
        <div class="set-act"><span class="set-txt"><b>Change the PIN</b><small>Signs in new devices and confirms changes.</small></span><button class="btn small" data-comp-pin>${ICONS.lock}Change</button></div>
        <div class="set-act"><span class="set-txt"><b>Name</b><small>${esc(s.name || "")}</small></span><button class="btn small" data-comp-name>${ICONS.pencil}Rename</button></div>
        ${s.secrets_warning ? `<p class="muted st-note">${ICONS.note}${esc(s.secrets_warning)}</p>` : ""}
        <div class="set-act stop"><span class="set-txt"><b>Stop Stargate</b><small>Everything disconnects until you start it again.</small></span><button class="btn small danger" data-comp-stop>Stop</button></div>
        <p class="muted st-note">Stargate ${esc(s.version)} · port <span class="num">${s.port}</span></p>
      </section>

      <section class="card comp-sec">
        <h2>Backup</h2>
        <div class="set-act"><span class="set-txt"><b>Back up this hub</b><small>One encrypted file with the hub's settings and keys (not your files), so a new PC can take over without pairing again.</small></span><button class="btn small" data-comp-backup>${ICONS.archive}Back up…</button></div>
        <div class="set-act"><span class="set-txt"><b>Automatic backup to a USB drive</b><small>The same encrypted file, written by itself whenever the drive you choose is plugged in.</small></span><button class="btn small" data-hl-auto>${ICONS.usb}Set up…</button></div>
        <div class="set-act"><span class="set-txt"><b>Recovery sheet</b><small>One page to print and keep: how to recognise this hub and bring it back on a new PC.</small></span><button class="btn small" data-hl-print>${ICONS.doc}Print…</button></div>
        <p class="muted st-note">${ICONS.info}To restore: install Stargate on the new PC and choose “Restore from a backup”.</p>
      </section>

      <section class="card comp-sec">
        <h2>Updates</h2>
        <p class="muted">Stargate never checks by itself. Point it at a folder, a USB stick or an https:// link to a release .zip. Only releases signed with the Stargate key install.</p>
        <form class="upd-form" id="updForm"><label class="field"><span>Where to look</span><input id="updSrc" value="${esc(s.update.source)}" placeholder="D:\Stargate releases  or  https://…/stargate.zip" spellcheck="false" autocomplete="off"></label>
          <button class="btn small primary">${ICONS.refresh}Check for updates</button></form>
        <div id="updOut" role="status" aria-live="polite"></div>
        ${s.update.previous ? `<div class="set-act"><span class="set-txt"><b>Roll back</b><small>Go back to Stargate ${esc(s.update.previous)}. Your settings and keys stay as they are.</small></span><button class="btn small" data-comp-rollback>${ICONS.undo}Roll back</button></div>` : ""}
      </section>
    </div></div>`;
}
// Keep awake (stargate_power): optional, off until the owner turns it on.
function keepAwakeLine(s) {
  const k = s.keep_awake_now || {};
  if (!k.supported) return "This PC has no way for Stargate to stop it sleeping.";
  if (!s.keep_awake) return "Off. This PC may go to sleep in the middle of a transfer, a wormhole or a backup, and they carry on when it wakes.";
  return k.active ? "Keeping this PC awake now, until the work in progress finishes."
    : "On. While transfers, wormholes or backups run or wait for tonight, this PC won't sleep by itself. The screen can still turn off.";
}
async function compPost(path, body, ok) {
  try {
    const r = await postJSON(path, body);
    if (ok) toast(ok, { type: "success" });
    await refreshInfo();
    if (parseHash().page === "computer") renderComputer();
    return r || true;
  } catch (err) { if (err.message) toast(err.message, { type: "error" }); if (parseHash().page === "computer") renderComputer(); return null; }
}
// U: updates by hand, from a place the owner chose; signed releases only.
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "updForm") return;
  e.preventDefault();
  const out = $("#updOut"), btn = e.target.querySelector("button");
  out.innerHTML = `<p class="muted">${ICONS.spin}Checking…</p>`;
  btn.disabled = true;
  try {
    const r = await postJSON("/api/local/update", { op: "check", source: $("#updSrc").value });
    out.innerHTML = r.newer
      ? `<div class="alert">${ICONS.ok}<span><b>Stargate ${esc(r.version)} is ready to install</b><small>${esc(r.file)} · ${fmtSize(r.size)} · signed with the Stargate release key. This is ${esc(r.current)}.</small></span><button class="btn small primary" data-comp-update="${esc(r.version)}">Install and restart</button></div>`
      : `<p class="muted">${ICONS.ok}You're up to date: the newest signed release there is ${esc(r.version)}, and this is ${esc(r.current)}.</p>`;
  } catch (err) {
    out.innerHTML = `<div class="alert warn">${ICONS.bad}<span><b>Not installed</b><small>${esc(err.message)}</small></span></div>`;
  }
  btn.disabled = false;
});
async function updRun(body) {
  let r;
  try { r = await postJSON("/api/local/update", body); } catch (err) { if (err.message) toast(err.message, { type: "error", ms: 12000 }); return; }
  $("#main").innerHTML = emptyState(ICONS.refresh, `Restarting with Stargate ${esc(r.version)}…`, r.restarting ? "This page reloads by itself when it's back." : "Start Stargate again to use it.");
  if (!r.restarting) return;
  const t0 = Date.now();
  const again = async () => {
    try { const i = await api("/api/me"); if (i && i.version === r.version) return location.reload(); } catch { /* still restarting */ }
    if (Date.now() - t0 < 90000) setTimeout(again, 1500);
    else $("#main").innerHTML = emptyState(ICONS.bad, "Stargate didn't come back", "Start it again with its shortcut. If it won't start, the previous version is in the .updates folder next to Stargate's settings.");
  };
  setTimeout(again, 2500);
}

// An encrypted backup of the hub's identity. Always encrypted; the
// folders' contents are never in it, the search index only if ticked.
function backupSheet() {
  const body = openSheet("Back up this hub", `<form class="off-form" id="bkForm">
    <p><b>What's in it:</b> the hub's settings and keys, paired devices, linked computers, guest links, the vault's keys, albums, and wormholes with what they've already copied.</p>
    <p class="muted"><b>Not in it:</b> anything inside your shared folders. Back those up separately. Google sign-ins aren't in it either: sign in again after a restore.</p>
    <label class="chk"><input type="checkbox" name="index">Include the search index (off by default: it can be large, and the hub rebuilds it by itself)</label>
    <label class="field"><span>Passphrase (at least 10 characters)</span><input name="p1" type="password" autocomplete="new-password" minlength="10" required></label>
    <label class="field"><span>Type it again</span><input name="p2" type="password" autocomplete="new-password" minlength="10" required></label>
    <div class="alert warn">${ICONS.note}<span><b>Keep the file and the passphrase safe.</b><small>If this PC, the backup file and the passphrase are all lost, you start over and pair every device again. Nobody can recover the passphrase. Keep a copy of the file off this PC: it's encrypted, so a cloud drive or a USB stick is fine.</small></span></div>
    <p class="muted" id="bkErr" role="alert"></p>
    <div class="row-actions"><span class="grow"></span><button type="button" class="btn" id="bkCancel">Cancel</button><button class="btn primary" id="bkGo">${ICONS.save}Make the backup</button></div></form>`);
  const f = body.querySelector("#bkForm");
  body.querySelector("#bkCancel").addEventListener("click", closeSheet);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = body.querySelector("#bkErr");
    err.textContent = "";
    if (f.p1.value.length < 10) { err.textContent = "Use at least 10 characters."; f.p1.focus(); return; }
    if (f.p1.value !== f.p2.value) { err.textContent = "The two passphrases don't match."; f.p2.focus(); return; }
    const go = body.querySelector("#bkGo");
    go.disabled = true;
    go.innerHTML = `${ICONS.spin}Encrypting…`;
    let r;
    try { r = await postJSON("/api/local/backup", { passphrase: f.p1.value, include_index: f.index.checked }); }
    catch (x) { go.disabled = false; go.innerHTML = `${ICONS.save}Make the backup`; err.textContent = x.message || ""; return; }
    f.p1.value = f.p2.value = "";
    const a = document.createElement("a");
    a.href = r.url; a.download = r.name;
    document.body.appendChild(a); a.click(); a.remove();
    closeSheet();
    toast(`Saved ${r.name}`, { type: "success", ms: 12000, desc: `${fmtSize(r.size)}${r.index ? ", with the search index" : ""}. Now copy it somewhere off this PC.` });
  });
  setTimeout(() => f.p1.focus(), 30);
}
function pickPcFolder(onPick) {
  // A folder chooser over This PC (folders only), starting at the places list.
  const body = openSheet("Choose a folder", `<div class="fp"><div class="fp-path num" id="fpPath"></div><div class="rows fp-list" id="fpList"></div>
    <label class="field"><span>Show it as</span><input id="fpAs" maxlength="60" placeholder="The folder's own name"></label>
    <div class="row-actions"><span class="grow"></span><button class="btn" id="fpCancel">Cancel</button><button class="btn primary" id="fpOk" disabled>Share this folder</button></div></div>`);
  let cur = null;
  // rel null = the list of places; "" = the top of the file system (or, on
  // Windows, the list of drives).
  const load = async (rel) => {
    let d;
    try { d = await api(`/api/local/folders?rel=${encodeURIComponent(rel || "")}`); } catch (err) { toast(err.message, { type: "error" }); return; }
    cur = rel === null ? null : d;
    body.querySelector("#fpPath").textContent = rel === null ? "Choose a place to start" : d.path || "This PC";
    body.querySelector("#fpOk").disabled = rel === null || !d.path;
    const upTo = rel === null ? undefined : rel === "" ? null : rel.includes("/") ? rel.slice(0, rel.lastIndexOf("/")) : (/^[A-Za-z]:$/.test(rel) ? "" : "");
    const up = upTo !== undefined ? `<button class="row" data-fp-up="${upTo === null ? "places" : esc(upTo)}">${ICONS.caret}<span class="nm">Up one level</span></button>` : "";
    const list = rel === null ? d.places.map((p) => ({ name: p.name, rel: p.rel })) : d.folders;
    body.querySelector("#fpList").innerHTML = up + (list.length ? list.map((x) => `<button class="row" data-fp="${esc(x.rel)}"><span class="dir-icon">${ICONS.folder}</span><span class="nm">${esc(x.name)}</span>${ICONS.chev}</button>`).join("") : `<p class="muted pad">No folders inside.</p>`);
    body.querySelector("#fpAs").placeholder = rel ? rel.split("/").filter(Boolean).pop() || rel : "The folder's own name";
  };
  body.addEventListener("click", (e) => {
    const u = e.target.closest("[data-fp-up]");
    if (u) return load(u.dataset.fpUp === "places" ? null : u.dataset.fpUp);
    const b = e.target.closest("[data-fp]");
    if (b) return load(b.dataset.fp);
    if (e.target.closest("#fpCancel")) return closeSheet();
    if (e.target.closest("#fpOk") && cur) onPick(cur.rel, body.querySelector("#fpAs").value.trim());
  });
  load(null);
}
function editCompFolder(x) {
  const body = openSheet(x.name, `<form class="off-form" id="cfForm">
    <p class="where-line">${esc(x.path)}</p>
    <label class="field"><span>Name</span><input name="name" value="${esc(x.name)}" maxlength="60"></label>
    <fieldset class="field"><span>Access for your devices</span>
      <label class="chk"><input type="radio" name="mode" value="ro"${x.readonly ? " checked" : ""}>Read only: open and copy files</label>
      <label class="chk"><input type="radio" name="mode" value="rw"${x.readonly ? "" : " checked"}>Read-write: also add, rename and delete</label></fieldset>
    <label class="field"><span>Size limit</span><input name="limit" value="${x.limit ? esc(fmtSize(x.limit)) : ""}" placeholder="No limit (for example 20 GB)"></label>
    <div class="row-actions">${x.upload ? "" : `<button type="button" class="btn ghost danger" id="cfRemove">Stop sharing</button>`}<span class="grow"></span>
      <button type="button" class="btn" id="cfCancel">Cancel</button><button class="btn primary">Save</button></div></form>`);
  const f = body.querySelector("#cfForm");
  body.querySelector("#cfCancel").addEventListener("click", closeSheet);
  const rm = body.querySelector("#cfRemove");
  if (rm) rm.addEventListener("click", async () => {
    if (!await confirmDialog(`Stop sharing ${x.name}?`, "Your devices can't open it any more. The folder and its files stay on this computer.", "Stop sharing", true)) return;
    closeSheet(); compPost("/api/local/shares", { op: "remove", name: x.name }, `${x.name} is no longer shared`);
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    let name = x.name;
    const nn = f.name.value.trim(), ro = f.mode.value === "ro", lim = f.limit.value.trim();
    if (nn && nn !== name) { if (!await compPost("/api/local/shares", { op: "rename", name, new_name: nn })) return; name = nn; }
    if (ro !== x.readonly && !await compPost("/api/local/shares", { op: "access", name, readonly: ro })) return;
    if (lim !== (x.limit ? fmtSize(x.limit) : "") && !await compPost("/api/local/shares", { op: "limit", name, limit: lim })) return;
    closeSheet(); toast("Saved", { type: "success" });
  });
}
document.addEventListener("click", async (e) => {
  if (!e.target.closest(".comp")) return;
  const s = state.comp;
  const conn = e.target.closest("[data-comp-conn]");
  if (conn) {
    const on = conn.dataset.compConn === "1";
    if (!on && !await confirmDialog("Disconnect Stargate?", "Phones and linked computers lose their connection until you connect again. This computer keeps working.", "Disconnect", true)) return;
    conn.disabled = true;
    return compPost("/api/local/connection", { on }, on ? "Connected" : "Disconnected: only this computer can open Stargate");
  }
  if (e.target.closest("[data-comp-add]")) return pickPcFolder(async (rel, as) => { if (await compPost("/api/local/shares", { op: "add", rel, as }, "Folder shared")) closeSheet(); });
  const fb = e.target.closest("[data-comp-folder]");
  if (fb) return editCompFolder(s.shares.find((x) => x.name === fb.dataset.compFolder));
  if (e.target.closest("[data-comp-backup]")) return backupSheet();
  if (e.target.closest("[data-comp-update]")) {
    if (!await confirmDialog(`Install Stargate ${e.target.closest("[data-comp-update]").dataset.compUpdate}?`, "Stargate restarts, so every device disconnects for a few seconds. Your settings, keys and files aren't touched, and you can roll back from this page.", "Install and restart")) return;
    return updRun({ op: "apply" });
  }
  if (e.target.closest("[data-comp-rollback]")) {
    if (!await confirmDialog(`Go back to Stargate ${s.update.previous}?`, "Stargate restarts with the previous version. Your settings, keys and files aren't touched.", "Roll back")) return;
    return updRun({ op: "rollback" });
  }
  if (e.target.closest("[data-comp-trust]")) {
    try { const r = await postJSON("/api/local/trust", {}); toast(r.msg || (r.ok ? "Done" : "That didn't work"), { type: r.ok ? "success" : "error", desc: r.manual ? `File: ${r.manual}` : "", ms: 9000 }); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
    return;
  }
  if (e.target.closest("[data-comp-pin]")) {
    const pin = await openDialog({ title: "New PIN", text: "At least 6 characters. Devices already paired stay paired.", ok: "Change PIN", input: "", password: true });
    if (pin) compPost("/api/local/pin", { pin }, "PIN changed");
    return;
  }
  if (e.target.closest("[data-comp-name]")) {
    const name = await openDialog({ title: "Rename this computer", text: "How it shows on your devices.", ok: "Rename", input: s.name || "" });
    if (name) compPost("/api/local/settings", { name }, "Renamed");
    return;
  }
  if (e.target.closest("[data-comp-stop]")) {
    if (!await confirmDialog("Stop Stargate?", "Every device disconnects and this page stops working until you start Stargate again.", "Stop Stargate", true)) return;
    try { await postJSON("/api/local/stop", {}); } catch (err) { if (err.message) return toast(err.message, { type: "error" }); }
    $("#main").innerHTML = emptyState(ICONS.hub, "Stargate has stopped", "Start it again with start-windows.bat, or Stargate in the Start menu.");
  }
});
document.addEventListener("change", (e) => {
  const t = e.target.closest("[data-comp-set]");
  if (!t) return;
  const key = t.dataset.compSet, on = t.checked;
  compPost("/api/local/settings", { [key]: on }, null);
});
