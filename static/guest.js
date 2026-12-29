/* Stargate guest page: one folder or album, read-only, until the link
   expires. The secret arrives after "#" (never sent in a request line) and
   is swapped once for a cookie that only /g/ addresses receive. */
"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtSize = (n) => { if (!n) return "0 B"; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return `${n < 10 && i ? n.toFixed(1) : Math.round(n)} ${u[i]}`; };
  let info = null, path = "", media = [], at = -1, timer = null;

  async function api(url, body) {
    const r = await fetch(url, body === undefined ? { credentials: "same-origin" }
      : { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Stargate": "1" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (r.status === 401 || r.status === 410) { ended(j.error); throw new Error("ended"); }
    if (!r.ok) throw new Error(j.error || "Something went wrong");
    return j;
  }

  function ended(msg) {
    clearInterval(timer);
    if (es) { es.close(); es = null; }
    closeView();
    $("gZip").hidden = true;
    $("gCrumbs").innerHTML = "";
    $("gName").textContent = "This link has ended";
    $("gSub").textContent = "";
    $("gBody").innerHTML = `<div class="empty"><b>Nothing to show</b><p>${esc(msg || "The link expired or the owner stopped it. Ask them for a new one.")}</p></div>`;
  }

  function untilText() {
    const left = info.exp * 1000 - Date.now();
    if (left <= 0) return ended();
    const t = new Date(info.exp * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    const mins = Math.round(left / 60000);
    const rel = mins < 60 ? `${mins} min left` : `${Math.round(mins / 60)} h left`;
    $("gSub").textContent = `Shared from ${info.from} · works until ${t} (${rel})`;
  }

  async function start() {
    const m = location.hash.match(/t=([\w.-]+)/);
    try {
      if (m) {
        history.replaceState(null, "", "/g/");  // the secret leaves the address bar and history
        info = await api("/g/api/open", { t: m[1] });
      } else {
        info = await api("/g/api/info");
      }
    } catch (e) { if (e.message !== "ended") ended(e.message); return; }
    document.title = info.name;
    $("gName").textContent = info.name;
    $("gZip").hidden = !info.zip;
    if (info.once) $("gFoot").textContent = info.kind === "file"
      ? "This is a one-time link: it works on this device only, and stops working once the download finishes."
      : "This is a one-time link: it works on this device only. Look around, then save everything as one ZIP; the link stops working once that download finishes.";
    untilText();
    timer = setInterval(untilText, 30000);
    if (info.kind === "file") return loadFile();
    if (info.kind === "drop") return loadDrop();
    load("");
    if (info.kind === "folder") liveOpen();
  }

  // The folder updates by itself as files arrive or go (no names in
  // the event: the page just lists the folder again).
  let es = null, liveId = null, liveT = 0, later = false, known = null;
  function liveOpen() {
    if (!window.EventSource) return;
    es = new EventSource("/g/api/live");
    es.addEventListener("hello", (e) => { try { liveId = JSON.parse(e.data).id; } catch { return; } liveWatch(); });
    es.addEventListener("folder", () => { clearTimeout(liveT); liveT = setTimeout(liveRefresh, 400); });
  }
  function liveWatch() { if (liveId) api("/g/api/live/watch", { id: liveId, path }).catch(() => {}); }
  function liveRefresh() {
    if (document.hidden || at >= 0) { later = true; return; }  // not under the open viewer
    load(path, true);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden && later) { later = false; liveRefresh(); } });

  async function load(p, quiet = false) {
    const moved = p !== path || !quiet;
    path = p;
    if (moved) { zipTok = null; $("gZip").textContent = "Save all as ZIP"; liveWatch(); }
    let r;
    try { r = await api("/g/api/list", { path: p }); } catch (e) { if (e.message !== "ended" && !quiet) $("gBody").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (p !== path) return;
    const before = quiet ? known : null, y = scrollY;
    known = new Set(r.entries.map((e) => e.name));
    const neu = (n) => before && !before.has(n) ? " live-in" : "";
    crumbs();
    const byName = new Intl.Collator(undefined, { numeric: true }).compare;  // one collator, not one per comparison
    const ents = r.entries.slice().sort((a, b) => (b.dir - a.dir) || byName(a.name, b.name));
    const dirs = ents.filter((e) => e.dir);
    media = ents.filter((e) => !e.dir && (e.kind === "image" || e.kind === "video"));
    const other = ents.filter((e) => !e.dir && !(e.kind === "image" || e.kind === "video"));
    let h = "";
    if (dirs.length) h += `<div class="folders">${dirs.map((d) => `<button class="folder${neu(d.name)}" data-dir="${esc(d.name)}"><span>${esc(d.name)}</span></button>`).join("")}</div>`;
    if (media.length) h += `<div class="grid g-grid">${media.map((m, i) => `<button class="tile${m.kind === "video" ? " loaded" : ""}${neu(m.name)}" data-i="${i}" aria-label="${esc(m.name)}">${m.kind === "image" ? `<img loading="lazy" alt="" src="/g/t/${esc(m.id)}">` : `<span class="badge">Video</span>`}</button>`).join("")}</div>`;
    if (other.length) h += `<div class="rows g-rows">${other.map((f) => `<div class="g-row${neu(f.name)}"><span class="grow">${esc(f.name)}</span><span class="hint">${fmtSize(f.size)}</span>${info.once ? "" : `<a class="btn xs" href="/g/f/${esc(f.id)}?dl=1" download>Save</a>`}</div>`).join("")}</div>`;
    if (!h) h = `<div class="empty"><b>This folder is empty</b></div>`;
    $("gBody").innerHTML = h;
    if (quiet) scrollTo(0, y);
    $("gBody").querySelectorAll(".tile img").forEach((img) => img.addEventListener("load", () => { img.classList.add("ok"); img.parentNode.classList.add("loaded"); }));
  }

  // A one-time link to one file
  async function loadFile() {
    let r;
    try { r = await api("/g/api/list", { path: "" }); } catch (e) { if (e.message !== "ended") $("gBody").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    const f = r.entries[0];
    if (!f) return ended("The file isn't there any more. Ask for a new link.");
    $("gBody").innerHTML = `<div class="g-file">${f.kind === "image" ? `<img class="g-file-thumb" alt="" src="/g/t/${esc(f.id)}">` : ""}
      <b>${esc(f.name)}</b><span class="hint">${fmtSize(f.size)}</span>
      <a class="btn primary" id="gFileDl" href="/g/f/${esc(f.id)}?dl=1" download>Download</a>
      <p class="hint" id="gFileNote">${info.once ? "One download. When it finishes, this link stops working." : ""}</p></div>`;
    $("gFileDl").addEventListener("click", () => {
      if (!info.once) return;
      setTimeout(() => { $("gFileDl").classList.remove("primary"); $("gFileDl").textContent = "Downloading…"; $("gFileNote").textContent = "If the download fails, tap it again. Once it finishes, the link is used up."; }, 50);
    });
  }

  // A drop link: the visitor sends files to the owner. They see only what
  // they sent themselves; nothing on the hub is listed.
  let sending = false;
  function loadDrop() {
    const d = info.drop;
    $("gFoot").textContent = "Only this device can use this link. The owner sees your files after their virus check, and decides what to keep. You can't see anything else on their computer.";
    if (d.done) return dropDone();
    $("gBody").innerHTML = `<div class="g-drop" id="gDrop">
      <label class="g-drop-zone" id="gDropZone"><input type="file" id="gDropPick" multiple hidden>
        <b>Choose files to send</b><span class="hint">or drop them here · up to <span id="gDropLeft">${fmtSize(d.left)}</span> more</span></label>
      <div class="rows g-rows" id="gDropList">${d.sent.map((f) => sentRow(f.name, f.size, "Sent")).join("")}</div>
      <button class="btn primary" id="gDropDone"${d.sent.length ? "" : " hidden"}>Done: I've sent everything</button>
    </div>`;
    $("gDropPick").addEventListener("change", (e) => { sendFiles([...e.target.files]); e.target.value = ""; });
    const z = $("gDropZone");
    z.addEventListener("dragover", (e) => { e.preventDefault(); z.classList.add("over"); });
    z.addEventListener("dragleave", () => z.classList.remove("over"));
    z.addEventListener("drop", (e) => { e.preventDefault(); z.classList.remove("over"); sendFiles([...e.dataTransfer.files]); });
    $("gDropDone").addEventListener("click", async () => {
      if (sending) return;
      try { info = await api("/g/api/drop/done", {}); dropDone(); } catch (e) { if (e.message !== "ended") alertBox(e.message); }
    });
  }
  function sentRow(name, size, state, id) {
    return `<div class="g-row"${id ? ` id="${id}"` : ""}><span class="grow">${esc(name)}</span><span class="hint">${fmtSize(size)}</span><span class="badge${state === "Sent" ? "" : " secondary"}">${esc(state)}</span></div>`;
  }
  function dropDone() {
    const n = info.drop.sent.length;
    $("gBody").innerHTML = `<div class="g-file"><b>Thanks, that's everything</b><span class="hint">${n} file${n === 1 ? "" : "s"} sent (${fmtSize(info.drop.sent.reduce((a, f) => a + f.size, 0))}). You can close this page.</span></div>`;
  }
  async function sendFiles(files) {
    if (!files.length) return;
    sending = true;
    $("gDropDone").hidden = true;
    for (const f of files) {
      const id = "s" + Math.random().toString(36).slice(2);
      $("gDropList").insertAdjacentHTML("beforeend", sentRow(f.name, f.size, "Waiting", id));
    }
    const rows = [...$("gDropList").querySelectorAll(".g-row[id]")].slice(-files.length);
    for (let i = 0; i < files.length; i++) {
      const f = files[i], row = rows[i], badge = row.querySelector(".badge");
      badge.textContent = "Sending…";
      try {
        const r = await upload(f, (p) => { badge.textContent = `${Math.round(p * 100)}%`; });
        badge.textContent = "Sent"; badge.classList.remove("secondary");
        $("gDropLeft").textContent = fmtSize(r.left);
        row.removeAttribute("id");
      } catch (e) {
        if (e.message === "ended") return;
        badge.textContent = "Not sent"; row.title = e.message;
        row.insertAdjacentHTML("beforeend", `<small class="hint g-drop-err">${esc(e.message)}</small>`);
      }
    }
    sending = false;
    $("gDropDone").hidden = false;
  }
  // One file per request, with progress. XHR, because fetch can't report upload progress.
  function upload(file, progress) {
    return new Promise((ok, fail) => {
      const x = new XMLHttpRequest();
      x.open("POST", "/g/api/drop");
      x.withCredentials = true;
      x.setRequestHeader("X-Stargate", "1");
      x.setRequestHeader("X-Name", encodeURIComponent(file.name));
      x.setRequestHeader("Content-Type", "application/octet-stream");
      x.upload.onprogress = (e) => { if (e.lengthComputable) progress(e.loaded / e.total); };
      x.onload = () => {
        let j = {};
        try { j = JSON.parse(x.responseText || "{}"); } catch { /* not JSON */ }
        if (x.status === 401 || (x.status === 410 && !info.drop.done && /expired|stopped/.test(j.error || ""))) { ended(j.error); return fail(new Error("ended")); }
        if (x.status !== 200) return fail(new Error(j.error || "It didn't arrive. Try again."));
        ok(j);
      };
      x.onerror = () => fail(new Error("The connection dropped. Try that file again."));
      x.send(file);
    });
  }

  function crumbs() {
    if (info.kind !== "folder" || !path) { $("gCrumbs").innerHTML = ""; return; }
    const parts = path.split("/");
    $("gCrumbs").innerHTML = `<button class="linkish" data-to="">${esc(info.name)}</button>` +
      parts.map((p, i) => ` / <button class="linkish" data-to="${esc(parts.slice(0, i + 1).join("/"))}">${esc(p)}</button>`).join("");
  }

  function show(i) {
    at = (i + media.length) % media.length;
    const m = media[at];
    $("gViewName").textContent = m.name;
    $("gViewSave").href = `/g/f/${m.id}?dl=1`;
    $("gViewSave").hidden = !!info.once;
    $("gViewStage").innerHTML = m.kind === "video" ? `<video controls autoplay playsinline src="/g/f/${esc(m.id)}"></video>` : `<img alt="" src="/g/f/${esc(m.id)}">`;
    $("gView").hidden = false;
  }
  function closeView() { $("gView").hidden = true; $("gViewStage").innerHTML = ""; at = -1; }

  $("gBody").addEventListener("click", (e) => {
    const d = e.target.closest("[data-dir]");
    if (d) return load(path ? `${path}/${d.dataset.dir}` : d.dataset.dir);
    const t = e.target.closest(".tile");
    if (t) show(+t.dataset.i);
  });
  $("gCrumbs").addEventListener("click", (e) => { const b = e.target.closest("[data-to]"); if (b) load(b.dataset.to); });
  $("gViewClose").addEventListener("click", closeView);
  $("gPrev").addEventListener("click", () => show(at - 1));
  $("gNext").addEventListener("click", () => show(at + 1));
  document.addEventListener("keydown", (e) => {
    if (at < 0) return;
    if (e.key === "Escape") closeView();
    if (e.key === "ArrowLeft") show(at - 1);
    if (e.key === "ArrowRight") show(at + 1);
  });
  let x0 = null;
  $("gViewStage").addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
  $("gViewStage").addEventListener("touchend", (e) => {
    if (x0 === null) return;
    const dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 50) show(at + (dx < 0 ? 1 : -1));
  });
  // First tap: work out the size. Second tap: download (the total is
  // shown before anything is fetched).
  let zipTok = null;
  $("gZip").addEventListener("click", async () => {
    const b = $("gZip");
    if (zipTok) { location.href = `/g/z/${zipTok}`; zipTok = null; b.textContent = "Save all as ZIP"; return; }
    b.disabled = true;
    try {
      const z = await api("/g/api/zip", { paths: [info.once ? "" : path] });  // a one-time link saves the whole folder
      zipTok = z.token;
      b.textContent = `Download ${z.files} files (${fmtSize(z.bytes)})`;
    } catch (e) { if (e.message !== "ended") alertBox(e.message); } finally { b.disabled = false; }
  });
  function alertBox(msg) { $("gBody").insertAdjacentHTML("afterbegin", `<p class="error">${esc(msg)}</p>`); }
  start();
})();
